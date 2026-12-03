"""API de consulta do Catálogo do Campus (G4), conforme openapi/catalogo.openapi.yaml.

Execução local:
    CATALOGO_TOKENS='{"token-leitura":{"usuario":"leitor.demo","perfil":"autor"}}' \
    python -m uvicorn campus_catalog.api:criar_app --factory --port 8004
"""

# Sem `from __future__ import annotations`: o FastAPI precisa resolver a
# dependência `Autenticado`, que é definida dentro de `criar_app`.
import json
import logging
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import yaml
from fastapi import Depends, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware

from campus_catalog.erros import DadosInvalidos, DependenciaIndisponivel, HistoricoIndisponivel
from campus_catalog.filtros import ErroConsulta, interpretar_busca, interpretar_paginacao, interpretar_sem_parametros
from campus_catalog.projecao import para_feature
from campus_catalog.repositorio import RepositorioLeitura, carregar_padrao

RAIZ = Path(__file__).resolve().parents[1]
CONTRATO = RAIZ / "openapi" / "catalogo.openapi.yaml"
PADRAO_OBJETO_ID = re.compile(r"^urn:upm:campus-hig:(edificacao|via|poi|area-verde):[a-z0-9-]+$")
PADRAO_VERSAO = re.compile(r"^[1-9][0-9]{0,8}$")
PADRAO_REQUISICAO = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
# Perfis do G3 aceitos para consulta até o acordo de identidade (decisão A-03).
PERFIS_CONSULTA_PADRAO = ("autor", "revisor")
GEOJSON = "application/geo+json"

log = logging.getLogger("campus_catalog")


@dataclass(frozen=True)
class Identidade:
    usuario: str
    perfil: str


class ErroCatalogo(Exception):
    def __init__(self, status: int, codigo: str, mensagem: str, erros: list[dict] | None = None):
        super().__init__(codigo)
        self.status = status
        self.corpo: dict = {"codigo": codigo, "mensagem": mensagem}
        if erros:
            self.corpo["erros"] = erros


def _identidades(dados: dict) -> dict[str, Identidade]:
    contas = {}
    for token, conta in dados.items():
        if not token or not isinstance(conta, dict):
            raise ValueError("CATALOGO_TOKENS deve mapear token para {usuario, perfil}")
        usuario, perfil = conta.get("usuario"), conta.get("perfil")
        if not isinstance(usuario, str) or len(usuario) < 2 or not isinstance(perfil, str) or not perfil:
            raise ValueError("CATALOGO_TOKENS deve mapear token para {usuario, perfil}")
        contas[token] = Identidade(usuario, perfil)
    return contas


def _lista_env(nome: str) -> list[str]:
    return [v.strip() for v in os.getenv(nome, "").split(",") if v.strip()]


def _registrar(evento: str, request: Request, **campos) -> None:
    log.warning(json.dumps({"evento": evento, "requisicao": request.state.requisicao, "rota": request.url.path, **campos}))


def _resumo(registro: dict) -> dict:
    resumo = {"versao": registro["versao"], "validoDe": registro["validoDe"]}
    if registro.get("validoAte") is not None:
        resumo["validoAte"] = registro["validoAte"]
    resumo["alteradoPor"] = registro["alteradoPor"]
    resumo["motivo"] = registro["motivo"]
    return resumo


def _versao_completa(registro: dict) -> dict:
    metadados = registro["objeto"].get("metadados")
    if metadados is not None and metadados.get("versao") != registro["versao"]:
        raise DadosInvalidos("versão do histórico diverge de metadados.versao")
    return {**_resumo(registro), "feature": para_feature(registro["objeto"])}


def criar_app(
    *,
    repositorio: RepositorioLeitura | None = None,
    identidades: dict | None = None,
    origens: list[str] | None = None,
    perfis_consulta: list[str] | None = None,
) -> FastAPI:
    repo = repositorio if repositorio is not None else carregar_padrao()
    contas = _identidades(identidades if identidades is not None else json.loads(os.getenv("CATALOGO_TOKENS", "{}")))
    origens = origens if origens is not None else _lista_env("CATALOGO_ORIGENS")
    perfis = frozenset(perfis_consulta or _lista_env("CATALOGO_PERFIS_CONSULTA") or PERFIS_CONSULTA_PADRAO)

    contrato = yaml.safe_load(CONTRATO.read_text("utf-8"))
    contrato["servers"] = [{"url": "/"}, *contrato.get("servers", [])]

    app = FastAPI(title=contrato["info"]["title"], version=contrato["info"]["version"])
    app.openapi = lambda: contrato  # type: ignore[method-assign]

    async def correlacionar(request: Request, call_next):
        """Correlaciona a requisição e converte falhas inesperadas em 500 aqui dentro da pilha.

        O tratador global de exceções do Starlette fica fora dos middlewares. Um 500
        produzido ali sairia sem X-Request-Id e sem CORS, e o G5 não conseguiria ler o erro.
        """
        recebido = request.headers.get("x-request-id", "")
        request.state.requisicao = recebido if PADRAO_REQUISICAO.fullmatch(recebido) else str(uuid.uuid4())
        try:
            resposta = await call_next(request)
        except Exception as exc:
            _registrar("erro_interno", request, erro=type(exc).__name__)
            resposta = JSONResponse({"codigo": "ERRO_INTERNO", "mensagem": "Falha interna não prevista."}, 500)
        resposta.headers["X-Request-Id"] = request.state.requisicao
        return resposta

    # O último middleware adicionado é o mais externo: o CORS envolve também os erros 500.
    app.add_middleware(BaseHTTPMiddleware, dispatch=correlacionar)
    if origens:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origens,
            allow_methods=["GET"],
            allow_headers=["Authorization", "X-Request-Id"],
            expose_headers=["X-Request-Id"],
        )

    @app.exception_handler(ErroCatalogo)
    async def tratar_erro(request: Request, exc: ErroCatalogo):
        cabecalhos = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        return JSONResponse(exc.corpo, exc.status, headers=cabecalhos)

    @app.exception_handler(RequestValidationError)
    async def tratar_validacao(request: Request, exc: RequestValidationError):
        return JSONResponse({"codigo": "PARAMETRO_INVALIDO", "mensagem": "Confira os parâmetros da consulta."}, 400)

    @app.exception_handler(StarletteHTTPException)
    async def tratar_http(request: Request, exc: StarletteHTTPException):
        if exc.status_code == 405:
            return JSONResponse({"codigo": "METODO_NAO_PERMITIDO", "mensagem": "Use GET."}, 405, headers={"Allow": "GET"})
        return JSONResponse({"codigo": "ROTA_NAO_ENCONTRADA", "mensagem": "Rota não encontrada."}, exc.status_code)

    def autenticar(authorization: Annotated[str | None, Header()] = None) -> Identidade:
        partes = (authorization or "").split()
        if len(partes) != 2 or partes[0].lower() != "bearer" or partes[1] not in contas:
            raise ErroCatalogo(401, "NAO_AUTENTICADO", "Informe uma credencial válida.")
        identidade = contas[partes[1]]
        if identidade.perfil not in perfis:
            raise ErroCatalogo(403, "SEM_PERMISSAO", "O usuário não tem permissão de consulta.")
        return identidade

    Autenticado = Annotated[Identidade, Depends(autenticar)]

    def dados_invalidos(request: Request, exc: DadosInvalidos) -> ErroCatalogo:
        _registrar("dados_invalidos", request, erro=str(exc))
        return ErroCatalogo(503, "DADOS_INVALIDOS", "O repositório devolveu dados que não podem ser representados.")

    def consultar(request: Request, operacao, *args):
        """Chama o adaptador e traduz falhas em 503, sem nunca devolver sucesso vazio."""
        try:
            return operacao(*args)
        except DadosInvalidos as exc:
            raise dados_invalidos(request, exc) from None
        except HistoricoIndisponivel:
            _registrar("historico_indisponivel", request)
            raise ErroCatalogo(503, "HISTORICO_INDISPONIVEL", "O histórico deste objeto não está disponível.") from None
        except (DependenciaIndisponivel, TimeoutError, ConnectionError) as exc:
            _registrar("dependencia_indisponivel", request, erro=type(exc).__name__)
            raise ErroCatalogo(503, "DEPENDENCIA_INDISPONIVEL", "O repositório de leitura não está disponível.") from None

    def projetar(request: Request, funcao, *args):
        try:
            return funcao(*args)
        except DadosInvalidos as exc:
            raise dados_invalidos(request, exc) from None

    def ler_parametros(funcao, request: Request):
        try:
            return funcao(request.query_params.multi_items())
        except ErroConsulta as exc:
            raise ErroCatalogo(400, "PARAMETRO_INVALIDO", "Confira os parâmetros da consulta.", exc.erros) from None

    def validar_objeto_id(objeto_id: str) -> None:
        if not PADRAO_OBJETO_ID.fullmatch(objeto_id):
            raise ErroCatalogo(
                400, "IDENTIFICADOR_INVALIDO", "Informe o IRI completo de um objeto consultável.",
                [{"local": "objetoId", "mensagem": "Use urn:upm:campus-hig:<tipo>:<nome>."}],
            )

    def nao_encontrado() -> ErroCatalogo:
        return ErroCatalogo(404, "OBJETO_NAO_ENCONTRADO", "Objeto não encontrado.")

    @app.get("/v1/objetos")
    def buscar_objetos(request: Request, _: Autenticado):
        consulta = ler_parametros(interpretar_busca, request)
        p = consulta.paginacao
        pagina = consultar(request, repo.buscar, consulta.filtros, p.limite, p.deslocamento)
        features = projetar(request, lambda: [para_feature(o) for o in pagina.itens])
        corpo = {
            "type": "FeatureCollection",
            "features": features,
            "paginacao": {"limite": p.limite, "deslocamento": p.deslocamento, "total": pagina.total},
        }
        return JSONResponse(corpo, media_type=GEOJSON)

    @app.get("/v1/objetos/{objetoId}")
    def consultar_objeto(request: Request, objetoId: str, _: Autenticado):
        validar_objeto_id(objetoId)
        ler_parametros(interpretar_sem_parametros, request)
        objeto = consultar(request, repo.obter, objetoId)
        if objeto is None:
            raise nao_encontrado()
        return JSONResponse(projetar(request, para_feature, objeto), media_type=GEOJSON)

    @app.get("/v1/objetos/{objetoId}/versoes")
    def listar_versoes(request: Request, objetoId: str, _: Autenticado):
        validar_objeto_id(objetoId)
        p = ler_parametros(interpretar_paginacao, request)
        pagina = consultar(request, repo.listar_versoes, objetoId, p.limite, p.deslocamento)
        if pagina is None:
            raise nao_encontrado()
        return {
            "objetoId": objetoId,
            "versoes": [_resumo(r) for r in pagina.itens],
            "paginacao": {"limite": p.limite, "deslocamento": p.deslocamento, "total": pagina.total},
        }

    @app.get("/v1/objetos/{objetoId}/versoes/{versao}")
    def consultar_versao(request: Request, objetoId: str, versao: str, _: Autenticado):
        validar_objeto_id(objetoId)
        if not PADRAO_VERSAO.fullmatch(versao):
            raise ErroCatalogo(
                400, "PARAMETRO_INVALIDO", "Confira os parâmetros da consulta.",
                [{"local": "versao", "mensagem": "Informe um número de versão maior ou igual a 1."}],
            )
        ler_parametros(interpretar_sem_parametros, request)
        registro = consultar(request, repo.obter_versao, objetoId, int(versao))
        if registro is None:
            if consultar(request, repo.obter, objetoId) is None:
                raise nao_encontrado()
            raise ErroCatalogo(404, "VERSAO_NAO_ENCONTRADA", "Versão não encontrada.")
        return projetar(request, _versao_completa, registro)

    return app
