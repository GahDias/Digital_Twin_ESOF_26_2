"""Harness do G4: cliente da API, tokens de teste, validação contra o contrato e objetos sintéticos."""

import json
import pathlib

import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from campus_catalog.api import criar_app
from campus_catalog.espacial import para_canonico
from campus_catalog.repositorio import RepositorioEmMemoria, carregar_padrao

RAIZ = pathlib.Path(__file__).resolve().parents[1]
CONTRATO = yaml.safe_load((RAIZ / "openapi" / "catalogo.openapi.yaml").read_text("utf-8"))
EXEMPLOS = CONTRATO["components"]["examples"]
_URI = "urn:g4:catalogo"
_REGISTRO = Registry().with_resource(_URI, Resource(contents=CONTRATO, specification=DRAFT202012))

TOKENS = {
    "token-leitor": {"usuario": "leitor.g5", "perfil": "autor"},
    "token-revisor": {"usuario": "revisor.g3", "perfil": "revisor"},
    "token-visitante": {"usuario": "visitante.demo", "perfil": "visitante"},
}
LEITOR = {"Authorization": "Bearer token-leitor"}
VISITANTE = {"Authorization": "Bearer token-visitante"}
ORIGEM_G5 = "http://localhost:5173"

ACHADOS = "urn:upm:campus-hig:poi:achados-e-perdidos"
ED41 = "urn:upm:campus-hig:edificacao:41"


def carregar(rel: str):
    return json.loads((RAIZ / rel).read_text("utf-8"))


def criar_cliente(repositorio=None, **kwargs) -> TestClient:
    kwargs.setdefault("identidades", TOKENS)
    kwargs.setdefault("origens", [ORIGEM_G5])
    app = criar_app(repositorio=repositorio if repositorio is not None else carregar_padrao(), **kwargs)
    return TestClient(app, raise_server_exceptions=False)


def validador(ponteiro: str) -> Draft202012Validator:
    return Draft202012Validator({"$ref": f"{_URI}#{ponteiro}"}, registry=_REGISTRO, format_checker=FormatChecker())


def resolver(no: dict) -> dict:
    """Segue $ref locais do contrato até chegar ao nó definido."""
    while "$ref" in no:
        alvo = CONTRATO
        for parte in no["$ref"].removeprefix("#/").split("/"):
            alvo = alvo[parte.replace("~1", "/").replace("~0", "~")]
        no = alvo
    return no


def resposta_do_contrato(rota: str, status: int, metodo: str = "get") -> dict:
    return resolver(CONTRATO["paths"][rota][metodo]["responses"][str(status)])


def verificar_resposta(resposta, rota: str, status: int, metodo: str = "get"):
    """Confere status, Content-Type e corpo contra o schema declarado no contrato para a rota."""
    assert resposta.status_code == status, resposta.text
    declarada = resposta_do_contrato(rota, status, metodo)
    (tipo_midia,) = declarada["content"]
    assert resposta.headers["content-type"].split(";")[0] == tipo_midia
    for cabecalho, definicao in declarada.get("headers", {}).items():
        if definicao.get("required"):
            assert cabecalho in resposta.headers
    corpo = resposta.json()
    ponteiro = declarada["content"][tipo_midia]["schema"]["$ref"].removeprefix("#")
    erros = [e.message for e in validador(ponteiro).iter_errors(corpo)]
    assert not erros, erros
    return corpo


def ponto(objeto_id: str, lon: float, lat: float, **props) -> dict:
    """Ponto de Interesse canônico (EPSG:31983) a partir de uma posição WGS 84."""
    x, y = para_canonico(lon, lat)
    return {"tipo": "PontoDeInteresse", "id": objeto_id, "crs": "EPSG:31983", "nome": props.pop("nome", "Ponto sintético"),
            "categoria": props.pop("categoria", "servico"), "geometria": {"type": "Point", "coordinates": [x, y]}, **props}


def ponto_utm(objeto_id: str, x: float, y: float) -> dict:
    return {"tipo": "PontoDeInteresse", "id": objeto_id, "crs": "EPSG:31983", "nome": "Ponto sintético",
            "categoria": "servico", "geometria": {"type": "Point", "coordinates": [x, y]}}


def area_verde_utm(objeto_id: str, x0: float, y0: float, x1: float, y1: float) -> dict:
    anel = [[x0, y1], [x1, y1], [x1, y0], [x0, y0], [x0, y1]]  # sentido horário, como nas fixtures do G1
    return {"tipo": "AreaVerde", "id": objeto_id, "crs": "EPSG:31983", "nome": "Área sintética",
            "cobertura": "gramado", "geometria": {"type": "Polygon", "coordinates": [anel]}}


def repositorio_com(*objetos, historicos=()) -> RepositorioEmMemoria:
    return RepositorioEmMemoria(objetos, historicos)


class RepositorioTrocavel:
    """Simula a leitura direta do G2: o conteúdo muda sem evento e sem reiniciar o catálogo."""

    def __init__(self, interno):
        self.interno = interno

    def __getattr__(self, nome):
        return getattr(self.interno, nome)


class RepositorioFalho:
    def __init__(self, excecao):
        self.excecao = excecao

    def _falhar(self, *args):
        raise self.excecao

    buscar = obter = listar_versoes = obter_versao = _falhar
