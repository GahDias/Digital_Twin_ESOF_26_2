"""G4-RF-10 e CT-17: contrato dirigido pelo consumidor entre o G5 (Leaflet) e o G4 (Catálogo).

O lado consumidor descreve o que o cliente do G5 usa: coleção filtrada,
detalhe, versões, erro de parâmetro, 401 e 503. Ele gera o pacto contra o
servidor simulado do Pact. Em seguida, o mesmo pacto é verificado contra o
provedor G4 real (uvicorn com a API), com estados preparados por funções
Python.
"""

import json
import socket
import threading
import time
import urllib.error
import urllib.request

import pytest
import uvicorn
from apoio import ACHADOS, ED41, TOKENS, RepositorioFalho, RepositorioTrocavel

from campus_catalog.api import criar_app
from campus_catalog.repositorio import DependenciaIndisponivel, carregar_padrao

pact = pytest.importorskip("pact")
from pact import Pact, Verifier, match  # noqa: E402

CONSUMIDOR, PROVEDOR = "G5-Leaflet", "G4-Catalogo"
TOKEN = "token-leitor"
AUTORIZACAO = f"Bearer {TOKEN}"
PUBLICADOS = "objetos do campus publicados"
INDISPONIVEL = "repositório de leitura indisponível"
IRI = r"^urn:upm:campus-hig:(edificacao|via|poi|area-verde):[a-z0-9-]+$"
DATA_HORA = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?([+-]\d{2}:\d{2}|Z)$"


def requisitar(base: str, caminho: str, autenticar: bool = True):
    """O mínimo que o cliente do G5 faz: GET com Bearer, lendo status, cabeçalhos e JSON."""
    cabecalhos = {"Accept": "application/geo+json, application/json"}
    if autenticar:
        cabecalhos["Authorization"] = AUTORIZACAO
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{base}{caminho}", headers=cabecalhos)) as r:
            return r.status, r.headers, json.loads(r.read())
    except urllib.error.HTTPError as erro:
        return erro.code, erro.headers, json.loads(erro.read())


def erro(codigo: str, local: str | None = None) -> dict:
    corpo = {"codigo": codigo, "mensagem": match.str("Mensagem em português.")}
    if local:
        corpo["erros"] = match.each_like({"local": local, "mensagem": match.str("Confira este parâmetro.")})
    return corpo


def descrever_interacoes(pacto: Pact) -> None:
    (
        pacto.upon_receiving("uma busca de pontos de interesse por categoria")
        .given(PUBLICADOS)
        .with_request("GET", "/v1/objetos")
        .with_query_parameter("tipo", "PontoDeInteresse")
        .with_query_parameter("categoria", "achados-e-perdidos")
        .with_header("Authorization", AUTORIZACAO)
        .will_respond_with(200)
        .with_header("Content-Type", "application/geo+json")
        .with_body({
            "type": "FeatureCollection",
            "features": match.each_like({
                "type": "Feature",
                "id": match.regex(ACHADOS, regex=IRI),
                "geometry": {"type": "Point", "coordinates": match.each_like(-46.65, min=2)},
                "properties": {
                    "tipo": "PontoDeInteresse",
                    "nome": match.str("Achados e Perdidos"),
                    "categoria": "achados-e-perdidos",
                },
            }),
            "paginacao": {"limite": match.int(20), "deslocamento": match.int(0), "total": match.int(1)},
        }, content_type="application/geo+json")
    )
    (
        pacto.upon_receiving("a consulta de uma edificação pelo IRI")
        .given(PUBLICADOS)
        .with_request("GET", f"/v1/objetos/{ED41}")
        .with_header("Authorization", AUTORIZACAO)
        .will_respond_with(200)
        .with_header("Content-Type", "application/geo+json")
        .with_body({
            "type": "Feature",
            "id": ED41,
            "geometry": {"type": "Polygon", "coordinates": match.each_like(match.each_like(match.each_like(-46.65, min=2), min=4))},
            "properties": {
                "tipo": "Edificacao",
                "nome": match.str("Edifício João Calvino"),
                "numeroMapa": match.int(41),
                "categoriaUso": match.str("administrativo"),
                "situacao": match.str("ativo"),
                "pavimentos": match.each_like({"numero": match.int(0), "nome": match.str("Térreo")}),
                "metadados": {"versao": match.int(2)},
            },
        }, content_type="application/geo+json")
    )
    (
        pacto.upon_receiving("a lista de versões de uma edificação")
        .given(PUBLICADOS)
        .with_request("GET", f"/v1/objetos/{ED41}/versoes")
        .with_header("Authorization", AUTORIZACAO)
        .will_respond_with(200)
        .with_body({
            "objetoId": ED41,
            "versoes": match.each_like({
                "versao": match.int(2),
                "validoDe": match.regex("2026-11-25T10:00:00-03:00", regex=DATA_HORA),
                "alteradoPor": match.str("gestor.suinf"),
                "motivo": match.str("Registro do 8º pavimento"),
            }),
            "paginacao": {"limite": match.int(20), "deslocamento": match.int(0), "total": match.int(2)},
        }, content_type="application/json")
    )
    (
        pacto.upon_receiving("uma busca com bbox invertida")
        .given(PUBLICADOS)
        .with_request("GET", "/v1/objetos")
        .with_query_parameter("bbox", "-46.650,-23.546,-46.653,-23.549")
        .with_header("Authorization", AUTORIZACAO)
        .will_respond_with(400)
        .with_body(erro("PARAMETRO_INVALIDO", "bbox"), content_type="application/json")
    )
    (
        pacto.upon_receiving("uma busca sem credencial")
        .given(PUBLICADOS)
        .with_request("GET", "/v1/objetos")
        .will_respond_with(401)
        .with_header("WWW-Authenticate", "Bearer")
        .with_body(erro("NAO_AUTENTICADO"), content_type="application/json")
    )
    (
        pacto.upon_receiving("uma busca com o repositório fora do ar")
        .given(INDISPONIVEL)
        .with_request("GET", "/v1/objetos")
        .with_query_parameter("q", "fci")
        .with_header("Authorization", AUTORIZACAO)
        .will_respond_with(503)
        .with_body(erro("DEPENDENCIA_INDISPONIVEL"), content_type="application/json")
    )


def exercitar_consumidor(base: str) -> None:
    status, cabecalhos, colecao = requisitar(base, "/v1/objetos?tipo=PontoDeInteresse&categoria=achados-e-perdidos")
    assert status == 200 and [f["properties"]["nome"] for f in colecao["features"]] == ["Achados e Perdidos"]
    status, _, feature = requisitar(base, f"/v1/objetos/{ED41}")
    assert status == 200 and feature["properties"]["pavimentos"][0]["numero"] == 0
    status, _, versoes = requisitar(base, f"/v1/objetos/{ED41}/versoes")
    assert status == 200 and versoes["versoes"][0]["versao"] == 2
    status, _, corpo = requisitar(base, "/v1/objetos?bbox=-46.650,-23.546,-46.653,-23.549")
    assert status == 400 and corpo["erros"][0]["local"] == "bbox"
    status, cabecalhos, corpo = requisitar(base, "/v1/objetos", autenticar=False)
    assert status == 401 and cabecalhos["WWW-Authenticate"] == "Bearer"
    status, _, corpo = requisitar(base, "/v1/objetos?q=fci")
    assert status == 503 and corpo["codigo"] == "DEPENDENCIA_INDISPONIVEL"


@pytest.fixture(scope="module")
def diretorio_pactos(tmp_path_factory):
    """Lado consumidor (G5): gera o pacto a partir das interações exercitadas."""
    destino = tmp_path_factory.mktemp("pactos")
    pacto = Pact(CONSUMIDOR, PROVEDOR).with_specification("V4")
    descrever_interacoes(pacto)
    with pacto.serve() as servidor:
        exercitar_consumidor(str(servidor.url).rstrip("/"))
    pacto.write_file(destino)
    return destino


def test_consumidor_g5_gera_o_pacto(diretorio_pactos):
    (arquivo,) = diretorio_pactos.glob("*.json")
    conteudo = json.loads(arquivo.read_text("utf-8"))
    assert (conteudo["consumer"]["name"], conteudo["provider"]["name"]) == (CONSUMIDOR, PROVEDOR)
    assert len(conteudo["interactions"]) == 6


def _porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def provedor():
    """Provedor G4 real servido por uvicorn, com o repositório trocado pelos estados do pacto."""
    repositorio = RepositorioTrocavel(carregar_padrao())
    app = criar_app(repositorio=repositorio, identidades=TOKENS, origens=[])
    porta = _porta_livre()
    servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=porta, log_level="warning"))
    thread = threading.Thread(target=servidor.run, daemon=True)
    thread.start()
    for _ in range(100):
        if servidor.started:
            break
        time.sleep(0.05)
    assert servidor.started
    yield f"http://127.0.0.1:{porta}", repositorio
    servidor.should_exit = True
    thread.join(timeout=5)


def test_provedor_g4_cumpre_o_pacto_do_g5(diretorio_pactos, provedor):
    url, repositorio = provedor

    def publicados():
        repositorio.interno = carregar_padrao()

    def indisponivel():
        repositorio.interno = RepositorioFalho(DependenciaIndisponivel("G2 fora do ar"))

    verificador = (
        Verifier(PROVEDOR, host="127.0.0.1")
        .add_transport(url=url)
        .add_source(diretorio_pactos)
        .state_handler({PUBLICADOS: publicados, INDISPONIVEL: indisponivel})
    )
    verificador.verify()
    resultados = verificador.results
    assert resultados["result"] is True, json.dumps(resultados, ensure_ascii=False)[:2000]
