"""Cenários de aceitação CT-01 a CT-16 contra a API real, com o corpo de cada resposta validado pelo contrato."""

import copy
import json
import logging
from urllib.parse import quote

import pytest
from apoio import (
    ACHADOS,
    ED41,
    LEITOR,
    ORIGEM_G5,
    VISITANTE,
    RepositorioFalho,
    RepositorioTrocavel,
    area_verde_utm,
    carregar,
    criar_cliente,
    ponto,
    ponto_utm,
    repositorio_com,
    verificar_resposta,
)

from campus_catalog.espacial import para_canonico
from campus_catalog.projecao import _area_assinada
from campus_catalog.repositorio import DependenciaIndisponivel, RepositorioEmMemoria, carregar_padrao

BUSCA = "/v1/objetos"
OBJETO = "/v1/objetos/{objetoId}"
VERSOES = "/v1/objetos/{objetoId}/versoes"
VERSAO = "/v1/objetos/{objetoId}/versoes/{versao}"
MODELO = carregar("examples/valid/modelo-campus-higienopolis.json")
HISTORICO_41 = carregar("examples/valid/historico-edificacao-41.json")


@pytest.fixture
def api():
    with criar_cliente() as cliente:
        yield cliente


def buscar(api, consulta="", status=200, cabecalhos=LEITOR):
    return verificar_resposta(api.get(f"{BUSCA}?{consulta}", headers=cabecalhos), BUSCA, status)


def ids(colecao):
    return [f["id"] for f in colecao["features"]]


def locais(erro):
    return [e["local"] for e in erro.get("erros", [])]


# CT-01
def test_consulta_sem_filtros_retorna_os_quatro_tipos_publicados(api):
    colecao = buscar(api, "limite=100")
    assert colecao["paginacao"] == {"limite": 100, "deslocamento": 0, "total": len(MODELO["objetos"])}
    assert {f["properties"]["tipo"] for f in colecao["features"]} == {"Edificacao", "Via", "PontoDeInteresse", "AreaVerde"}
    assert sorted(ids(colecao)) == sorted(o["id"] for o in MODELO["objetos"])


def test_catalogo_so_expoe_o_que_o_repositorio_publicou():
    # O G4 lê apenas o repositório de publicados (G2). Propostas do G3 não passam por ele.
    with criar_cliente(repositorio_com(ponto(ACHADOS, -46.6517, -23.5477, categoria="achados-e-perdidos"))) as api:
        assert ids(buscar(api)) == [ACHADOS]


# CT-02
@pytest.mark.parametrize("q, esperados", [
    ("computacao", ["urn:upm:campus-hig:edificacao:31"]),
    ("COMPUTAÇÃO", ["urn:upm:campus-hig:edificacao:31"]),
    ("calvino reitoria", [ED41]),
    ("achados", [ACHADOS]),
    ("calvino biblioteca", []),
])
def test_busca_textual(api, q, esperados):
    assert ids(buscar(api, f"q={quote(q)}")) == esperados


def test_busca_textual_combina_com_os_demais_filtros(api):
    assert ids(buscar(api, "q=consolacao&tipo=Via")) == ["urn:upm:campus-hig:via:rua-da-consolacao"]
    assert len(buscar(api, "q=consolacao")["features"]) > 1


# CT-03
@pytest.mark.parametrize("consulta, tipo, geometria, atributo", [
    ("tipo=Edificacao&categoriaUso=administrativo", "Edificacao", "Polygon", "categoriaUso"),
    ("tipo=Via&classe=publica", "Via", "LineString", "classe"),
    ("tipo=PontoDeInteresse&categoria=portaria", "PontoDeInteresse", "Point", "categoria"),
    ("tipo=AreaVerde&cobertura=arborea", "AreaVerde", "Polygon", "cobertura"),
])
def test_cada_tipo_usa_sua_classificacao_e_geometria(api, consulta, tipo, geometria, atributo):
    colecao = buscar(api, consulta)
    assert colecao["features"]
    valor = consulta.split("=")[-1]
    for feature in colecao["features"]:
        assert feature["properties"]["tipo"] == tipo
        assert feature["properties"][atributo] == valor
        assert feature["geometry"]["type"] == geometria
        if geometria == "Polygon":
            anel = feature["geometry"]["coordinates"][0]
            assert anel[0] == anel[-1] and _area_assinada(anel) > 0


def test_edificacao_preserva_pavimentos(api):
    feature = verificar_resposta(api.get(f"/v1/objetos/{ED41}", headers=LEITOR), OBJETO, 200)
    assert [p["numero"] for p in feature["properties"]["pavimentos"]] == [0, 8]
    assert feature["properties"]["metadados"]["versao"] == 2  # retrato corrente = última versão do histórico


# CT-04
@pytest.mark.parametrize("consulta, local", [
    ("categoriaUso=ensino", "categoriaUso"),
    ("tipo=Edificacao&categoriaUso=desconhecida", "categoriaUso"),
    ("tipo=Via&situacao=ativo", "situacao"),
    ("tipo=Edificacao&tipo=Via", "tipo"),
    ("tipo=Edificacao&tipo=Edificacao", "tipo"),
    ("formato=geojson", "formato"),
])
def test_filtros_invalidos_retornam_400(api, consulta, local):
    erro = buscar(api, consulta, 400)
    assert erro["codigo"] == "PARAMETRO_INVALIDO" and local in locais(erro)


# CT-07
@pytest.mark.parametrize("consulta, local", [
    ("bbox=-46.65,-23.54,-46.64", "bbox"),
    ("bbox=-46.650,-23.546,-46.653,-23.549", "bbox"),
    ("bbox=-200,-23.55,-46.64,-23.54", "bbox"),
    ("bbox=nan,-23.55,-46.64,-23.54", "bbox"),
    ("centro=-46.65,-23.54&raio=0", "raio"),
    ("centro=-46.65,-23.54&raio=-5", "raio"),
    ("centro=-46.65,-23.54&raio=5001", "raio"),
    ("centro=-46.65,-23.54&raio=inf", "raio"),
    ("centro=-46.65,-23.54", "raio"),
    ("raio=10", "centro"),
    ("bbox=-46.66,-23.55,-46.64,-23.54&centro=-46.65,-23.54&raio=10", "bbox"),
    ("limite=0", "limite"),
    ("limite=101", "limite"),
    ("deslocamento=-1", "deslocamento"),
    ("limite=" + "9" * 5000, "limite"),
    ("deslocamento=" + "9" * 5000, "deslocamento"),
    ("tipo=Edificacao&numeroMapa=" + "9" * 5000, "numeroMapa"),
    ("centro=-46.65,-23.54&raio=" + "9" * 5000, "raio"),
])
def test_parametros_espaciais_e_de_paginacao_invalidos_retornam_400(api, consulta, local):
    assert local in locais(buscar(api, consulta, 400))


# CT-05 e CT-06 pela API
def test_bbox_e_raio_pela_api():
    x, y = para_canonico(-46.6515, -23.5478)
    perto = ponto_utm("urn:upm:campus-hig:poi:a-99m", x + 99, y)
    longe = ponto_utm("urn:upm:campus-hig:poi:a-101m", x + 101, y)
    area = area_verde_utm("urn:upm:campus-hig:area-verde:larga", x - 500, y + 200, x + 500, y + 300)
    with criar_cliente(repositorio_com(perto, longe, area)) as api:
        assert ids(buscar(api, "centro=-46.6515,-23.5478&raio=100")) == ["urn:upm:campus-hig:poi:a-99m"]
        assert ids(buscar(api, "centro=-46.6515,-23.5478&raio=101")) == [
            "urn:upm:campus-hig:poi:a-101m", "urn:upm:campus-hig:poi:a-99m"]
        assert "urn:upm:campus-hig:area-verde:larga" in ids(buscar(api, "centro=-46.6515,-23.5478&raio=200"))
        # bbox pequena no meio da área: cruza a geometria sem conter nenhum vértice
        assert ids(buscar(api, "bbox=-46.6516,-23.5454,-46.6514,-23.5452")) == ["urn:upm:campus-hig:area-verde:larga"]


def test_exemplo_da_especificacao(api):
    consulta = "tipo=PontoDeInteresse&categoria=achados-e-perdidos&bbox=-46.653,-23.549,-46.650,-23.546&limite=20&deslocamento=0"
    colecao = buscar(api, consulta)
    assert ids(colecao) == [ACHADOS]
    assert colecao["paginacao"] == {"limite": 20, "deslocamento": 0, "total": 1}


# CT-08
def test_edificacao_externa_e_pesquisavel_e_fora_da_area_retorna_vazio(api):
    externas = buscar(api, "tipo=Edificacao&localizacao=externa")
    assert len(externas["features"]) == 2
    maria_borba = next(f for f in externas["features"] if f["id"].endswith("ext-maria-borba-40"))
    lon, lat = maria_borba["geometry"]["coordinates"][0][0]
    assert maria_borba["id"] in ids(buscar(api, f"bbox={lon - 1e-4},{lat - 1e-4},{lon + 1e-4},{lat + 1e-4}"))
    vazio = buscar(api, "bbox=-43.2,-22.95,-43.1,-22.9")  # Rio de Janeiro
    assert vazio == {"type": "FeatureCollection", "features": [], "paginacao": {"limite": 20, "deslocamento": 0, "total": 0}}


# CT-09
def test_numero_do_mapa_nao_e_identificador(api):
    quarenta = buscar(api, "tipo=Edificacao&numeroMapa=40")
    assert ids(quarenta) == ["urn:upm:campus-hig:edificacao:40", "urn:upm:campus-hig:edificacao:ext-maria-borba-40"]
    assert {f["properties"]["localizacao"] for f in quarenta["features"]} == {"interna", "externa"}
    erro = verificar_resposta(api.get("/v1/objetos/40", headers=LEITOR), OBJETO, 400)
    assert erro["codigo"] == "IDENTIFICADOR_INVALIDO"


# CT-10
def test_paginacao_ordenada_sem_repeticao_e_total_antes_do_recorte(api):
    vistos = []
    for deslocamento in range(0, 15, 5):
        pagina = buscar(api, f"limite=5&deslocamento={deslocamento}")
        assert pagina["paginacao"]["total"] == 12
        vistos += ids(pagina)
    assert vistos == sorted(vistos) and len(vistos) == len(set(vistos)) == 12
    alem = buscar(api, "limite=5&deslocamento=50")
    assert alem["features"] == [] and alem["paginacao"]["total"] == 12


# CT-11
def test_objeto_inexistente_iri_invalido_e_busca_vazia(api):
    erro = verificar_resposta(api.get("/v1/objetos/urn:upm:campus-hig:edificacao:999", headers=LEITOR), OBJETO, 404)
    assert erro["codigo"] == "OBJETO_NAO_ENCONTRADO"
    invalidos = ["urn:upm:campus-hig:pavimento:41-8", "urn:upm:campus-hig:campus:higienopolis", "edificacao:41",
                 "urn:upm:campus-hig:edificacao:41A"]
    for invalido in invalidos:
        assert verificar_resposta(api.get(f"/v1/objetos/{invalido}", headers=LEITOR), OBJETO, 400)["codigo"] == "IDENTIFICADOR_INVALIDO"
    assert buscar(api, "q=inexistente")["features"] == []
    assert api.get(f"/v1/objetos/{ED41}?formato=x", headers=LEITOR).status_code == 400


# CT-12
def test_historico_em_ordem_decrescente_e_versao_especifica(api):
    pagina = verificar_resposta(api.get(f"/v1/objetos/{ED41}/versoes", headers=LEITOR), VERSOES, 200)
    assert [v["versao"] for v in pagina["versoes"]] == [2, 1]
    assert "validoAte" not in pagina["versoes"][0]
    assert pagina["paginacao"]["total"] == 2
    v1 = verificar_resposta(api.get(f"/v1/objetos/{ED41}/versoes/1", headers=LEITOR), VERSAO, 200)
    original = HISTORICO_41["versoes"][0]
    assert (v1["validoDe"], v1["validoAte"], v1["motivo"], v1["alteradoPor"]) == (
        original["validoDe"], original["validoAte"], original["motivo"], original["alteradoPor"])
    assert v1["feature"]["properties"]["metadados"]["versao"] == 1
    assert "unidadesOcupantes" not in v1["feature"]["properties"]["pavimentos"][1]
    erro = verificar_resposta(api.get(f"/v1/objetos/{ED41}/versoes/3", headers=LEITOR), VERSAO, 404)
    assert erro["codigo"] == "VERSAO_NAO_ENCONTRADA"
    assert verificar_resposta(api.get(f"/v1/objetos/{ED41}/versoes/0", headers=LEITOR), VERSAO, 400)
    assert verificar_resposta(api.get("/v1/objetos/urn:upm:campus-hig:via:x/versoes/1", headers=LEITOR), VERSAO, 404)
    um = verificar_resposta(api.get(f"/v1/objetos/{ED41}/versoes?limite=1&deslocamento=1", headers=LEITOR), VERSOES, 200)
    assert [v["versao"] for v in um["versoes"]] == [1] and um["paginacao"]["total"] == 2


# CT-13
def test_alteracao_aprovada_fica_corrente_sem_evento_e_versao_anterior_nao_muda():
    repositorio = RepositorioTrocavel(carregar_padrao())
    with criar_cliente(repositorio) as api:
        antes = api.get(f"/v1/objetos/{ED41}/versoes/2", headers=LEITOR).json()
        historico = copy.deepcopy(HISTORICO_41)
        vigente = historico["versoes"][-1]
        vigente["validoAte"] = "2026-12-01T10:00:00-03:00"
        nova = copy.deepcopy(vigente["objeto"])
        nova["nome"] = "Edifício João Calvino (Reitoria)"  # alteração apenas textual
        nova["metadados"] = {**nova["metadados"], "versao": 3, "atualizadoEm": "2026-12-01T10:00:00-03:00"}
        historico["versoes"].append({"versao": 3, "validoDe": "2026-12-01T10:00:00-03:00", "alteradoPor": "revisor.g3",
                                     "motivo": "Submissão aprovada no G3", "objeto": nova})
        repositorio.interno = RepositorioEmMemoria(MODELO["objetos"], [historico])

        assert api.get(f"/v1/objetos/{ED41}", headers=LEITOR).json()["properties"]["nome"].endswith("(Reitoria)")
        assert ids(buscar(api, "q=calvino reitoria")) == [ED41]
        assert [v["versao"] for v in api.get(f"/v1/objetos/{ED41}/versoes", headers=LEITOR).json()["versoes"]] == [3, 2, 1]
        depois = api.get(f"/v1/objetos/{ED41}/versoes/2", headers=LEITOR).json()
        assert depois["feature"] == antes["feature"]
        assert depois["validoAte"] == "2026-12-01T10:00:00-03:00" and "validoAte" not in antes


def test_consultas_nao_alteram_versoes(api):
    for _ in range(3):
        api.get(f"/v1/objetos/{ED41}/versoes/1", headers=LEITOR)
        api.get(f"/v1/objetos/{ED41}", headers=LEITOR)
    assert api.get(f"/v1/objetos/{ED41}", headers=LEITOR).json()["properties"]["metadados"]["versao"] == 2


# CT-14
def test_ausencia_de_metadados_e_de_historico_nao_e_inventada():
    sem_metadados = ponto("urn:upm:campus-hig:poi:sem-metadados", -46.6517, -23.5477)
    with criar_cliente(repositorio_com(sem_metadados)) as api:
        feature = verificar_resposta(api.get("/v1/objetos/urn:upm:campus-hig:poi:sem-metadados", headers=LEITOR), OBJETO, 200)
        assert "metadados" not in feature["properties"]
        for rota, modelo in [("/versoes", VERSOES), ("/versoes/1", VERSAO)]:
            resposta = api.get(f"/v1/objetos/urn:upm:campus-hig:poi:sem-metadados{rota}", headers=LEITOR)
            assert verificar_resposta(resposta, modelo, 503)["codigo"] == "HISTORICO_INDISPONIVEL"


def test_versao_do_historico_divergente_dos_metadados_e_503():
    historico = copy.deepcopy(HISTORICO_41)
    historico["versoes"][0]["objeto"]["metadados"]["versao"] = 7
    with criar_cliente(RepositorioEmMemoria(MODELO["objetos"], [historico])) as api:
        resposta = api.get(f"/v1/objetos/{ED41}/versoes/1", headers=LEITOR)
        assert verificar_resposta(resposta, VERSAO, 503)["codigo"] == "DADOS_INVALIDOS"


# CT-15
@pytest.mark.parametrize("excecao", [DependenciaIndisponivel("g2 fora"), TimeoutError(), ConnectionError("recusada")])
def test_falha_da_dependencia_e_503_e_nunca_sucesso_vazio(excecao, caplog):
    with criar_cliente(RepositorioFalho(excecao)) as api, caplog.at_level(logging.WARNING, "campus_catalog"):
        resposta = api.get(f"{BUSCA}?q=fci", headers={**LEITOR, "X-Request-Id": "req-123"})
        erro = verificar_resposta(resposta, BUSCA, 503)
        assert erro["codigo"] == "DEPENDENCIA_INDISPONIVEL"
        assert "features" not in erro
        assert resposta.headers["X-Request-Id"] == "req-123"
        outras = [(OBJETO, f"/v1/objetos/{ED41}"), (VERSOES, f"/v1/objetos/{ED41}/versoes"), (VERSAO, f"/v1/objetos/{ED41}/versoes/1")]
        for rota, caminho in outras:
            assert verificar_resposta(api.get(caminho, headers=LEITOR), rota, 503)["codigo"] == "DEPENDENCIA_INDISPONIVEL"
    registros = [json.loads(r.getMessage()) for r in caplog.records]
    assert registros[0]["evento"] == "dependencia_indisponivel" and registros[0]["requisicao"] == "req-123"
    assert "token-leitor" not in caplog.text


def test_geometria_invalida_vinda_da_dependencia_e_503():
    quebrado = ponto("urn:upm:campus-hig:poi:quebrado", -46.65, -23.54)
    quebrado["geometria"]["coordinates"] = [float("nan"), 7394900.0]
    with criar_cliente(repositorio_com(quebrado)) as api:
        assert verificar_resposta(api.get(BUSCA, headers=LEITOR), BUSCA, 503)["codigo"] == "DADOS_INVALIDOS"
        resposta = api.get("/v1/objetos/urn:upm:campus-hig:poi:quebrado", headers=LEITOR)
        assert verificar_resposta(resposta, OBJETO, 503)["codigo"] == "DADOS_INVALIDOS"


def test_falha_inesperada_e_500_sem_detalhes_internos():
    with criar_cliente(RepositorioFalho(RuntimeError("senha=segredo host=db"))) as api:
        resposta = api.get(BUSCA, headers=LEITOR)
        erro = verificar_resposta(resposta, BUSCA, 500)
        assert erro == {"codigo": "ERRO_INTERNO", "mensagem": "Falha interna não prevista."}
        assert "segredo" not in resposta.text and "Traceback" not in resposta.text


def test_erro_500_tem_correlacao_e_cors_para_o_g5():
    with criar_cliente(RepositorioFalho(RuntimeError("inesperado"))) as api:
        resposta = api.get(BUSCA, headers={**LEITOR, "Origin": ORIGEM_G5, "X-Request-Id": "req-500"})
        assert resposta.status_code == 500
        assert resposta.headers["X-Request-Id"] == "req-500"
        assert resposta.headers["access-control-allow-origin"] == ORIGEM_G5
        assert "x-request-id" in resposta.headers["access-control-expose-headers"].lower()


@pytest.mark.parametrize("geometria", [
    {"type": "Point"},
    {"type": "Point", "coordinates": []},
    {"type": "Point", "coordinates": [float("nan"), 7394900.0]},
    {"type": "Polygon", "coordinates": [[[0, 0], [1, 1]]]},
    None,
])
@pytest.mark.parametrize("consulta", ["bbox=-47,-24,-46,-23", "centro=-46.65,-23.54&raio=100"])
def test_geometria_malformada_com_filtro_espacial_e_503(geometria, consulta):
    quebrado = ponto("urn:upm:campus-hig:poi:quebrado", -46.65, -23.54)
    quebrado["geometria"] = geometria
    with criar_cliente(repositorio_com(quebrado)) as api:
        resposta = api.get(f"{BUSCA}?{consulta}", headers=LEITOR)
        assert verificar_resposta(resposta, BUSCA, 503)["codigo"] == "DADOS_INVALIDOS"


def _sem_nome(objeto):
    del objeto["nome"]


def _como_linha(objeto):
    x, y = objeto["geometria"]["coordinates"]
    objeto["geometria"] = {"type": "LineString", "coordinates": [[x, y], [x + 10, y + 10]]}


def _categoria_fora(objeto):
    objeto["categoria"] = "estacionamento"


def _atributo_extra(objeto):
    objeto["apelido"] = "não previsto"


@pytest.mark.parametrize("alterar", [_sem_nome, _como_linha, _categoria_fora, _atributo_extra])
def test_feature_fora_do_contrato_nao_sai_com_200(alterar):
    objeto = ponto("urn:upm:campus-hig:poi:fora", -46.65, -23.54)
    alterar(objeto)
    with criar_cliente(repositorio_com(objeto)) as api:
        assert verificar_resposta(api.get(BUSCA, headers=LEITOR), BUSCA, 503)["codigo"] == "DADOS_INVALIDOS"
        resposta = api.get("/v1/objetos/urn:upm:campus-hig:poi:fora", headers=LEITOR)
        assert verificar_resposta(resposta, OBJETO, 503)["codigo"] == "DADOS_INVALIDOS"


# CT-16
@pytest.mark.parametrize("cabecalhos", [{}, {"Authorization": "Bearer errado"}, {"Authorization": "token-leitor"},
                                        {"Authorization": "Basic token-leitor"}, {"Authorization": "Bearer token-leitor extra"}])
def test_credencial_ausente_ou_invalida_e_401(api, cabecalhos):
    resposta = api.get(BUSCA, headers=cabecalhos)
    assert verificar_resposta(resposta, BUSCA, 401)["codigo"] == "NAO_AUTENTICADO"
    assert resposta.headers["WWW-Authenticate"] == "Bearer"


def test_autenticacao_vem_antes_da_validacao_dos_parametros(api):
    assert api.get(f"{BUSCA}?bbox=x", headers={}).status_code == 401
    assert api.get("/v1/objetos/invalido", headers={}).status_code == 401


def test_identidade_sem_permissao_e_403_e_perfil_autorizado_consulta(api):
    assert verificar_resposta(api.get(BUSCA, headers=VISITANTE), BUSCA, 403)["codigo"] == "SEM_PERMISSAO"
    assert api.get(BUSCA, headers={"Authorization": "bearer token-revisor"}).status_code == 200


def test_perfis_de_consulta_sao_configuraveis():
    with criar_cliente(perfis_consulta=["visitante"]) as api:
        assert api.get(BUSCA, headers=VISITANTE).status_code == 200
        assert api.get(BUSCA, headers=LEITOR).status_code == 403


def test_sem_tokens_configurados_tudo_e_recusado():
    with criar_cliente(identidades={}) as api:
        assert api.get(BUSCA, headers=LEITOR).status_code == 401


@pytest.mark.parametrize("identidades", [
    {"t": {"usuario": "x", "perfil": "autor"}}, {"t": "autor"}, {"": {"usuario": "ab", "perfil": "autor"}},
])
def test_configuracao_de_tokens_invalida_falha_na_criacao(identidades):
    with pytest.raises(ValueError):
        criar_cliente(identidades=identidades)


# RNF-04, RNF-06 e respostas fora das rotas
def test_cors_restrito_as_origens_do_g5(api):
    permitido = api.options(BUSCA, headers={"Origin": ORIGEM_G5, "Access-Control-Request-Method": "GET",
                                            "Access-Control-Request-Headers": "Authorization"})
    assert permitido.headers["access-control-allow-origin"] == ORIGEM_G5
    resposta = api.get(BUSCA, headers={**LEITOR, "Origin": ORIGEM_G5})
    assert resposta.headers["access-control-allow-origin"] == ORIGEM_G5
    assert "x-request-id" in resposta.headers["access-control-expose-headers"].lower()
    outro = api.get(BUSCA, headers={**LEITOR, "Origin": "http://intruso.example"})
    assert "access-control-allow-origin" not in outro.headers


def test_x_request_id_invalido_e_substituido(api):
    resposta = api.get(BUSCA, headers={**LEITOR, "X-Request-Id": "linha\tquebrada" + "x" * 80})
    assert len(resposta.headers["X-Request-Id"]) == 36


def test_rota_e_metodo_desconhecidos_usam_o_formato_de_erro(api):
    assert api.get("/v2/objetos", headers=LEITOR).json()["codigo"] == "ROTA_NAO_ENCONTRADA"
    resposta = api.post(BUSCA, headers=LEITOR)
    assert resposta.status_code == 405 and resposta.json()["codigo"] == "METODO_NAO_PERMITIDO"


def test_contrato_servido_e_o_yaml(api):
    from apoio import CONTRATO
    servido = api.get("/openapi.json").json()
    assert servido["paths"] == CONTRATO["paths"]
    assert servido["components"] == CONTRATO["components"]
