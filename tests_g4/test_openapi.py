"""G4-RNF-01 e G4-RN-04: contrato válido, exemplos conformes e alinhados à implementação e aos vocabulários do G1."""

import json

import pytest
from apoio import CONTRATO, EXEMPLOS, LEITOR, RAIZ, criar_cliente, resolver, validador
from openapi_spec_validator import validate

from campus_catalog import filtros

OPERACOES = [(rota, metodo, op) for rota, metodos in CONTRATO["paths"].items() for metodo, op in metodos.items()]


@pytest.fixture
def api():
    with criar_cliente() as cliente:
        yield cliente


def test_contrato_e_openapi_3_1_valido():
    assert CONTRATO["openapi"] == "3.1.0"
    validate(CONTRATO)


def _exemplos_de_resposta():
    for rota, metodo, op in OPERACOES:
        for status, resposta in op["responses"].items():
            resposta = resolver(resposta)
            for tipo_midia, conteudo in resposta.get("content", {}).items():
                ponteiro = conteudo["schema"]["$ref"].removeprefix("#")
                if "example" in conteudo:
                    yield f"{op['operationId']} {status} example", ponteiro, conteudo["example"]
                for nome, exemplo in conteudo.get("examples", {}).items():
                    yield f"{op['operationId']} {status} {nome}", ponteiro, resolver(exemplo)["value"]


@pytest.mark.parametrize("nome, ponteiro, valor", list(_exemplos_de_resposta()), ids=lambda v: v if isinstance(v, str) and " " in v else "")
def test_exemplos_validam_contra_os_schemas(nome, ponteiro, valor):
    assert not [e.message for e in validador(ponteiro).iter_errors(valor)]


def test_toda_operacao_declara_os_erros_de_acesso_e_de_dependencia():
    for _, _, op in OPERACOES:
        assert {"200", "401", "403", "500", "503"} <= set(op["responses"]), op["operationId"]


def test_exemplos_derivados_sao_identicos_a_resposta_real(api):
    """Evita que o mock do G5 divirja da implementação."""
    rotas = {
        "ListaPontos": "/v1/objetos?tipo=PontoDeInteresse&categoria=achados-e-perdidos&bbox=-46.653,-23.549,-46.650,-23.546",
        "Edificacao41": "/v1/objetos/urn:upm:campus-hig:edificacao:41",
        "Versoes41": "/v1/objetos/urn:upm:campus-hig:edificacao:41/versoes",
        "Versao41v1": "/v1/objetos/urn:upm:campus-hig:edificacao:41/versoes/1",
        "BboxInvalida": "/v1/objetos?bbox=-46.650,-23.546,-46.653,-23.549",
        "FiltroIncompativel": "/v1/objetos?categoriaUso=ensino",
        "ParametroRepetido": "/v1/objetos?tipo=Via&tipo=Via",
        "IdentificadorInvalido": "/v1/objetos/40",
    }
    for exemplo, rota in rotas.items():
        assert api.get(rota, headers=LEITOR).json() == EXEMPLOS[exemplo]["value"], exemplo


@pytest.mark.parametrize("schema, vocabulario", [
    ("CategoriaUso", "categoriaUso"), ("Situacao", "situacao"), ("CategoriaPontoDeInteresse", "categoriaPontoDeInteresse"),
    ("ClasseVia", "classeVia"), ("Revestimento", "revestimento"), ("CoberturaVegetal", "coberturaVegetal"),
])
def test_enumeracoes_sao_os_vocabularios_do_g1(schema, vocabulario):
    """Uma mudança aprovada nos vocabulários do G1 quebra este teste até o contrato do G4 acompanhar."""
    publicado = json.loads((RAIZ / "schemas" / "vocab" / f"{vocabulario}.json").read_text("utf-8"))
    assert CONTRATO["components"]["schemas"][schema]["enum"] == [t["codigo"] for t in publicado["termos"]]


def test_tipos_e_identificador_seguem_o_g1():
    comum = json.loads((RAIZ / "schemas" / "json" / "comum.schema.json").read_text("utf-8"))
    assert "edificacao|pavimento|via|poi|area-verde|campus" in comum["$defs"]["Identificador"]["pattern"]
    assert CONTRATO["components"]["schemas"]["TipoObjeto"]["enum"] == list(filtros.TIPOS)


def test_limites_do_contrato_sao_os_da_implementacao():
    p = CONTRATO["components"]["parameters"]
    assert p["Bbox"]["schema"]["pattern"] == filtros.PADRAO_BBOX
    assert p["Centro"]["schema"]["pattern"] == filtros.PADRAO_CENTRO
    assert (p["Q"]["schema"]["minLength"], p["Q"]["schema"]["maxLength"]) == (filtros.Q_MIN, filtros.Q_MAX)
    assert p["Raio"]["schema"]["maximum"] == filtros.RAIO_MAX
    assert (p["Limite"]["schema"]["maximum"], p["Limite"]["schema"]["default"]) == (filtros.LIMITE_MAX, filtros.LIMITE_PADRAO)
    assert (p["NumeroMapa"]["schema"]["minimum"], p["NumeroMapa"]["schema"]["maximum"]) == (
        filtros.NUMERO_MAPA_MIN, filtros.NUMERO_MAPA_MAX)
    parametros_da_busca = {resolver(x)["name"] for x in CONTRATO["paths"]["/v1/objetos"]["get"]["parameters"]}
    assert parametros_da_busca == filtros.PARAMETROS_BUSCA


def test_codigos_de_erro_da_api_estao_no_contrato():
    codigos = set(CONTRATO["components"]["schemas"]["Erro"]["properties"]["codigo"]["enum"])
    fonte = (RAIZ / "campus_catalog" / "api.py").read_text("utf-8")
    usados = {c for c in codigos if f'"{c}"' in fonte}
    assert usados == codigos
