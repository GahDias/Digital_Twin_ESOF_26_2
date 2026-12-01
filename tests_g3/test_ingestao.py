import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from threading import Barrier

import pytest
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
CONTRATO = yaml.safe_load((ROOT / "openapi/ingestao.openapi.yaml").read_text(encoding="utf-8"))
EXEMPLOS = CONTRATO["components"]["examples"]
IDENTIDADES = {
    "token-autor": {"usuario": "autora", "perfil": "autor"},
    "token-outro": {"usuario": "outra-pessoa", "perfil": "autor"},
    "token-revisor": {"usuario": "revisor", "perfil": "revisor"},
}
AUTOR = {"Authorization": "Bearer token-autor"}
OUTRO = {"Authorization": "Bearer token-outro"}
REVISOR = {"Authorization": "Bearer token-revisor"}
DECISAO = REVISOR | {"If-Match": '"1"'}
ROTA = "/v1/submissoes"


def exemplo(nome):
    return deepcopy(EXEMPLOS[nome]["value"])


def cliente(db):
    from campus_ingestao.api import criar_app

    return TestClient(criar_app(caminho_db=db, identidades=IDENTIDADES, origens=["http://localhost:5173"]))


@pytest.fixture
def ambiente(tmp_path):
    db = tmp_path / "g3.sqlite3"
    with cliente(db) as api:
        yield api, db


def criar(api, corpo=None, chave="teste", headers=AUTOR):
    return api.post(ROTA, json=corpo if corpo is not None else exemplo("CadastroPonto"),
                    headers=headers | {"Idempotency-Key": chave})


def verificar_resposta(resposta, rota, metodo, status):
    assert resposta.status_code == status, resposta.text
    resposta_contrato = CONTRATO["paths"][rota][metodo]["responses"][str(status)]
    if "$ref" in resposta_contrato:
        nome = resposta_contrato["$ref"].rsplit("/", 1)[1]
        resposta_contrato = CONTRATO["components"]["responses"][nome]
    schema = resposta_contrato["content"]["application/json"]["schema"]
    Draft202012Validator(
        {"$ref": "#/$defs/resposta", "$defs": {"resposta": schema}, "components": CONTRATO["components"]},
        format_checker=FormatChecker(),
    ).validate(resposta.json())


def registros(db, consulta):
    with closing(sqlite3.connect(db)) as conexao:
        return conexao.execute(consulta).fetchall()


def test_fluxo_de_cadastro_grava_historico_e_evento_valido(ambiente):
    from campus_domain import validar_evento, validar_historico

    api, db = ambiente
    envio = criar(api)
    verificar_resposta(envio, ROTA, "post", 201)
    destino = envio.headers["Location"]
    assert envio.headers["ETag"] == '"1"'
    assert envio.json()["estado"] == "PENDENTE"
    assert registros(db, "SELECT evento FROM eventos_pendentes") == []

    detalhe = api.get(destino, headers=AUTOR)
    verificar_resposta(detalhe, ROTA + "/{id}", "get", 200)
    assert detalhe.json()["proposta"] == exemplo("CadastroPonto")["feature"]

    aprovacao = api.post(destino + "/aprovar", headers=DECISAO)
    verificar_resposta(aprovacao, ROTA + "/{id}/aprovar", "post", 200)
    assert aprovacao.headers["ETag"] == '"2"'
    resultado = aprovacao.json()["resultado"]
    assert resultado == {"objetoId": envio.json()["objetoId"], "versao": 1}
    assert api.get(destino, headers=REVISOR).json()["estado"] == "APROVADA"
    assert api.get(destino, headers=AUTOR).headers["ETag"] == '"2"'

    [(chave, evento)] = registros(db, "SELECT chave_roteamento, evento FROM eventos_pendentes")
    evento = json.loads(evento)
    assert chave == "campus.ObjetoUrbanoCadastrado"
    assert evento["objetoId"] == resultado["objetoId"]
    assert validar_evento(evento).valido
    with closing(sqlite3.connect(db)) as conexao:
        [(conteudo, historico)] = conexao.execute(
            "SELECT documento, historico FROM objetos WHERE id = ?", (resultado["objetoId"],)
        )
    assert json.loads(conteudo)["crs"] == "EPSG:31983"
    assert json.loads(conteudo)["metadados"]["alteradoPor"] == "revisor"
    assert validar_historico(json.loads(historico)).valido


def test_reenvio_retorna_recibo_original_e_isola_a_chave_por_autor(ambiente):
    api, _ = ambiente
    envio = criar(api)
    destino = envio.headers["Location"]
    assert api.post(destino + "/aprovar", headers=DECISAO).status_code == 200
    repeticao = criar(api)
    assert (repeticao.status_code, repeticao.headers["Location"], repeticao.headers["ETag"]) == (201, destino, '"1"')
    assert repeticao.json() == envio.json()

    outro_corpo = exemplo("CadastroPonto")
    outro_corpo["feature"]["properties"]["nome"] = "Outra submissão"
    colisao = criar(api, outro_corpo)
    verificar_resposta(colisao, ROTA, "post", 409)
    assert colisao.json()["codigo"] == "CHAVE_IDEMPOTENCIA_REUTILIZADA"
    assert criar(api, outro_corpo, headers=OUTRO).status_code == 201


def test_rejeicao_exige_revisor_e_respeita_a_revisao(ambiente):
    api, db = ambiente
    caminho = criar(api).headers["Location"] + "/rejeitar"
    motivo = {"justificativa": "Ajustar a posição."}
    assert api.post(caminho, json=motivo, headers=AUTOR | {"If-Match": '"1"'}).status_code == 403
    assert api.post(caminho, json=motivo, headers=REVISOR).status_code == 428
    assert api.post(caminho, json=motivo, headers=REVISOR | {"If-Match": "1"}).status_code == 400
    assert api.post(caminho, json=motivo, headers=REVISOR | {"If-Match": '"5"'}).status_code == 412
    assert api.post(caminho, json={"justificativa": " "}, headers=DECISAO).status_code == 400
    decisao = api.post(caminho, json=motivo, headers=DECISAO)
    verificar_resposta(decisao, ROTA + "/{id}/rejeitar", "post", 200)
    assert decisao.json()["decisao"]["justificativa"] == motivo["justificativa"]
    assert api.post(caminho, json=motivo, headers=REVISOR | {"If-Match": '"2"'}).status_code == 409
    assert registros(db, "SELECT evento FROM eventos_pendentes") == []


def test_acesso_a_consulta_e_lista_paginada_de_pendencias(ambiente):
    api, _ = ambiente
    sem_token = api.get(ROTA)
    assert sem_token.status_code == 401
    assert sem_token.headers["WWW-Authenticate"] == "Bearer"
    envio = criar(api)
    criar(api, chave="segundo")
    assert api.get(envio.headers["Location"], headers=OUTRO).status_code == 403
    assert api.get(ROTA + "/id-invalido", headers=AUTOR).status_code == 404
    assert api.get(ROTA, headers=AUTOR).status_code == 403
    assert api.get(ROTA + "?limite=0", headers=REVISOR).status_code == 400
    assert api.get(ROTA + "?estado=REJEITADA", headers=REVISOR).status_code == 400
    pagina = api.get(ROTA + "?pagina=2&limite=1", headers=REVISOR)
    verificar_resposta(pagina, ROTA, "get", 200)
    assert pagina.json()["total"] == 2
    assert len(pagina.json()["itens"]) == 1


def test_validacao_preserva_erros_do_g1_e_rejeita_referencia_orfa(ambiente):
    api, _ = ambiente
    corpo = exemplo("CadastroPonto")
    corpo["feature"]["properties"]["categoria"] = "desconhecida"
    invalida = criar(api, corpo)
    verificar_resposta(invalida, ROTA, "post", 422)
    assert invalida.json()["detalhes"][0].items() >= {"codigo": "G1-SCH-001", "regra": "INV-09", "local": "/categoria"}.items()
    fora_do_campus = exemplo("CadastroPonto")
    fora_do_campus["feature"]["geometry"]["coordinates"] = [-47.0, -23.55]
    assert criar(api, fora_do_campus).json()["detalhes"][0]["regra"] == "INV-02"
    corpo["feature"]["properties"].update(categoria="atendimento", edificacaoRef="urn:upm:campus-hig:edificacao:999")
    sem_referencia = criar(api, corpo)
    assert sem_referencia.status_code == 422
    assert sem_referencia.json()["codigo"] == "REFERENCIA_INDISPONIVEL"


def test_duas_aprovacoes_simultaneas_na_mesma_versao_gravam_uma_vez(ambiente):
    from campus_domain import validar_historico

    api, db = ambiente
    destinos = [criar(api, exemplo("AtualizacaoPonto"), chave=f"atualizacao-{i}").headers["Location"] for i in range(2)]
    barreira = Barrier(2)

    def aprovar(destino):
        with cliente(db) as outra_instancia:
            barreira.wait(timeout=10)
            return outra_instancia.post(destino + "/aprovar", headers=DECISAO)

    with ThreadPoolExecutor(max_workers=2) as execucao:
        respostas = list(execucao.map(aprovar, destinos))
    assert sorted(r.status_code for r in respostas) == [200, 409]
    conflito = next(r.json() for r in respostas if r.status_code == 409)
    assert conflito["codigo"] == "VERSAO_OBJETO_DESATUALIZADA"
    assert (conflito["versaoEsperada"], conflito["versaoAtual"]) == (1, 2)
    estados = {api.get(url, headers=AUTOR).json()["estado"] for url in destinos}
    assert estados == {"APROVADA", "CONFLITO"}
    [(evento,)] = registros(db, "SELECT evento FROM eventos_pendentes")
    assert json.loads(evento)["tipo"] == "GeometriaAtualizada"
    [(historico,)] = registros(db, "SELECT historico FROM objetos WHERE id LIKE '%:poi:achados-e-perdidos'")
    historico = json.loads(historico)
    assert [v["versao"] for v in historico["versoes"]] == [1, 2]
    assert validar_historico(historico).valido


def test_contrato_servido_e_cors_expoem_os_cabecalhos_da_revisao(ambiente):
    api, _ = ambiente
    assert api.get("/openapi.json").json()["paths"] == CONTRATO["paths"]
    envio = criar(api, headers=AUTOR | {"Origin": "http://localhost:5173"})
    assert envio.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
    assert {v.strip().lower() for v in envio.headers["Access-Control-Expose-Headers"].split(",")} == {"etag", "location"}


def test_conversao_unitaria_recusa_coordenadas_nao_projetaveis():
    from campus_ingestao.servico import ErroIngestao, converter_proposta

    feature = exemplo("CadastroPonto")["feature"]
    feature["geometry"]["coordinates"] = [45, 0]
    with pytest.raises(ErroIngestao) as exc:
        converter_proposta(feature, "urn:upm:campus-hig:poi:teste")
    assert exc.value.status == 422
    assert exc.value.corpo["codigo"] == "OBJETO_INVALIDO"


def test_servico_revalida_referencia_no_momento_da_aprovacao(tmp_path):
    from campus_ingestao.repositorio import RepositorioSQLite
    from campus_ingestao.servico import ErroIngestao, Identidade, ServicoIngestao

    modelo = json.loads((ROOT / "examples/valid/modelo-campus-higienopolis.json").read_text(encoding="utf-8"))
    db = tmp_path / "g3.sqlite3"
    servico = ServicoIngestao(RepositorioSQLite(db, modelo))
    autor, revisor = Identidade("autora", "autor"), Identidade("revisor", "revisor")
    corpo = exemplo("CadastroPonto")
    envio = servico.criar(autor, "ref", corpo)
    referencia = corpo["feature"]["properties"]["edificacaoRef"]
    with closing(sqlite3.connect(db)) as conexao, conexao:
        conexao.execute("DELETE FROM objetos WHERE id = ?", (referencia,))

    with pytest.raises(ErroIngestao) as erro:
        servico.decidir(revisor, envio["id"], 1)
    assert erro.value.status == 409
    assert erro.value.corpo["codigo"] == "REFERENCIA_INDISPONIVEL"
    assert servico.consultar(autor, envio["id"])["estado"] == "CONFLITO"
    assert registros(db, "SELECT evento FROM eventos_pendentes") == []


def test_falha_ao_registrar_evento_desfaz_escrita_e_permite_nova_tentativa(ambiente):
    api, db = ambiente
    envio = criar(api)
    destino = envio.headers["Location"]
    with closing(sqlite3.connect(db)) as conexao, conexao:
        conexao.execute("""
            CREATE TRIGGER simular_falha BEFORE INSERT ON eventos_pendentes
            BEGIN SELECT RAISE(ABORT, 'falha de escrita'); END;
        """)
    with pytest.raises(sqlite3.IntegrityError, match="falha de escrita"):
        api.post(destino + "/aprovar", headers=DECISAO)
    assert api.get(destino, headers=AUTOR).json()["estado"] == "PENDENTE"
    with closing(sqlite3.connect(db)) as conexao, conexao:
        assert conexao.execute("SELECT 1 FROM objetos WHERE id = ?", (envio.json()["objetoId"],)).fetchone() is None
        conexao.execute("DROP TRIGGER simular_falha")
    assert api.post(destino + "/aprovar", headers=DECISAO).status_code == 200
    assert len(registros(db, "SELECT evento FROM eventos_pendentes")) == 1


def test_atualizacao_textual_gera_versao_sem_evento_de_geometria(ambiente):
    api, db = ambiente
    corpo = exemplo("AtualizacaoEdificacao")
    atributos = corpo["feature"]["properties"]
    atributos["nome"] = "Faculdade de Computação"
    atributos.pop("homenageado")
    envio = criar(api, corpo)
    assert envio.status_code == 201
    destino = envio.headers["Location"]
    assert api.post(destino + "/aprovar", headers=DECISAO).json()["resultado"]["versao"] == 2
    assert registros(db, "SELECT evento FROM eventos_pendentes") == []
    [(retrato,)] = registros(db, "SELECT documento FROM objetos WHERE id LIKE '%:edificacao:31'")
    objeto = json.loads(retrato)
    assert objeto["nome"] == "Faculdade de Computação"
    assert "homenageado" not in objeto


def test_json_malformado_ou_nao_finito_recebe_400(ambiente):
    api, _ = ambiente
    headers = AUTOR | {"Idempotency-Key": "invalido", "Content-Type": "application/json"}
    for corpo in ('{', '{"valor": NaN}', '{"valor": 1e999}'):
        resposta = api.post(ROTA, content=corpo, headers=headers)
        verificar_resposta(resposta, ROTA, "post", 400)


def test_unicode_invalido_rejeita_requisicao_antes_de_gravar(ambiente):
    api, db = ambiente
    corpo = exemplo("CadastroPonto")
    corpo["feature"]["properties"]["nome"] = chr(0xD800)
    headers = AUTOR | {"Idempotency-Key": "unicode", "Content-Type": "application/json"}
    resposta = api.post(ROTA, headers=headers, content=json.dumps(corpo))
    verificar_resposta(resposta, ROTA, "post", 400)
    assert registros(db, "SELECT id FROM submissoes") == []

    envio = criar(api)
    resposta = api.post(
        envio.headers["Location"] + "/rejeitar",
        headers=DECISAO | {"Content-Type": "application/json"},
        content=json.dumps({"justificativa": chr(0xD800)}),
    )
    verificar_resposta(resposta, ROTA + "/{id}/rejeitar", "post", 400)
    assert api.get(envio.headers["Location"], headers=AUTOR).json()["estado"] == "PENDENTE"


@pytest.mark.parametrize("valor", ["texto", 4])
def test_posicao_invalida_em_pavimento_recebe_422(ambiente, valor):
    from campus_domain import para_geojson

    api, _ = ambiente
    original = json.loads((ROOT / "examples/valid/edificacao-41.json").read_text(encoding="utf-8"))
    feature = para_geojson(original)["features"][0]
    identificador = feature.pop("id")
    feature["properties"].pop("metadados")
    posicao = feature["properties"]["pavimentos"][0]["geometria"]["coordinates"][0][0]
    if isinstance(valor, str):
        posicao[0] = valor
    else:
        posicao.append(valor)

    corpo = {"operacao": "ATUALIZACAO", "objetoId": identificador, "versaoEsperada": 1, "feature": feature}
    verificar_resposta(criar(api, corpo), ROTA, "post", 422)
