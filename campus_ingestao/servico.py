import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import uuid4

from pyproj.exceptions import ProjError
from shapely.geometry import shape

from campus_domain import chave_de_roteamento, criar_evento, de_geojson, validar, validar_modelo

from .repositorio import RepositorioSQLite, agora


class ErroIngestao(Exception):
    def __init__(self, status, codigo, mensagem, **campos):
        super().__init__(mensagem)
        self.status = status
        self.corpo = {"codigo": codigo, "mensagem": mensagem, **campos}


@dataclass(frozen=True)
class Identidade:
    usuario: str
    perfil: str

    def exigir_revisor(self):
        if self.perfil != "revisor":
            raise _sem_permissao()


def _sem_permissao():
    return ErroIngestao(403, "SEM_PERMISSAO", "O usuário não pode executar esta operação.")


def _validar_relatorio(relatorio):
    if not relatorio.valido:
        raise ErroIngestao(
            422, "OBJETO_INVALIDO", "O objeto possui erros de validação.", detalhes=relatorio.para_dict()["erros"]
        )


def converter_proposta(feature: dict, objeto_id: str) -> dict:
    try:
        (objeto,) = de_geojson({**feature, "id": objeto_id})
        json.dumps(objeto, allow_nan=False)
    except (IndexError, KeyError, OverflowError, ProjError, RecursionError, TypeError, ValueError) as exc:
        codigo = "GEOMETRIA_INVALIDA"
        raise ErroIngestao(
            422, "OBJETO_INVALIDO", "A geometria não pôde ser convertida para o CRS do campus.",
            detalhes=[{"codigo": codigo, "local": "/feature", "mensagem": "Confira geometria e coordenadas."}],
        ) from exc
    _validar_relatorio(validar(objeto))
    return objeto


def _validar_contexto(tx, objeto):
    referencia = objeto.get("edificacaoRef")
    if referencia:
        destino = tx.objeto(referencia)
        if destino is None or destino[0]["tipo"] != "Edificacao":
            codigo = "REFERENCIA_INDISPONIVEL"
            raise ErroIngestao(
                422, codigo, "A edificação referenciada não está disponível.",
                detalhes=[{"codigo": codigo, "local": "/edificacaoRef", "mensagem": "Informe uma edificação existente."}],
            )
    _validar_relatorio(validar_modelo(tx.campus_com(objeto)))


def _carregar_submissao(tx, identificador):
    registro = tx.buscar_submissao(identificador)
    if registro is None:
        raise ErroIngestao(404, "SUBMISSAO_NAO_ENCONTRADA", "A submissão não foi encontrada.")
    return registro


def _gravar_aprovacao(tx, corpo, objeto, identidade, decidida_em):
    anterior = tx.objeto(objeto["id"])
    if corpo["operacao"] == "ATUALIZACAO":
        if anterior is None:
            raise ErroIngestao(409, "OBJETO_INDISPONIVEL", "O objeto que seria atualizado não existe mais.")
        versao_atual = anterior[1]["versoes"][-1]["versao"]
        if versao_atual != corpo["versaoEsperada"]:
            raise ErroIngestao(
                409, "VERSAO_OBJETO_DESATUALIZADA", "O objeto foi atualizado após o envio desta submissão.",
                versaoEsperada=corpo["versaoEsperada"], versaoAtual=versao_atual,
            )
    elif anterior is not None:
        raise ErroIngestao(409, "IDENTIFICADOR_EM_USO", "O identificador já pertence a um objeto cadastrado.")

    _validar_contexto(tx, objeto)
    historico = anterior[1] if anterior else {"objetoId": objeto["id"], "versoes": []}
    versoes = historico["versoes"]
    versao = versoes[-1]["versao"] + 1 if versoes else 1
    metadados = anterior[0].get("metadados", {}) if anterior else {}
    if versoes:
        inicio_anterior = datetime.fromisoformat(versoes[-1]["validoDe"])
        if datetime.fromisoformat(decidida_em) <= inicio_anterior:
            decidida_em = (inicio_anterior + timedelta(microseconds=1)).isoformat(timespec="microseconds")
        versoes[-1]["validoAte"] = decidida_em
    objeto["metadados"] = {**metadados, "versao": versao, "atualizadoEm": decidida_em, "alteradoPor": identidade.usuario}
    versoes.append({
        "versao": versao, "validoDe": decidida_em, "alteradoPor": identidade.usuario,
        "motivo": f"Submissão {corpo['id']} aprovada", "objeto": objeto,
    })
    tx.gravar_objeto(objeto, historico)

    evento = None
    if anterior is None:
        evento = criar_evento("ObjetoUrbanoCadastrado", objeto["id"], {"tipoObjeto": objeto["tipo"], "versao": versao},
                             usuario=identidade.usuario)
    elif not shape(anterior[0]["geometria"]).equals(shape(objeto["geometria"])):
        evento = criar_evento("GeometriaAtualizada", objeto["id"], {"versaoAnterior": versao - 1, "versaoNova": versao},
                             usuario=identidade.usuario)
    if evento is not None:
        tx.registrar_evento(chave_de_roteamento(evento), evento)
    return {"objetoId": objeto["id"], "versao": versao}


class ServicoIngestao:
    def __init__(self, repositorio: RepositorioSQLite):
        self.repositorio = repositorio

    def criar(self, identidade, chave, pedido):
        conteudo = hashlib.sha256(json.dumps(pedido, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        with self.repositorio.transacao() as tx:
            recibo = tx.recibo(identidade.usuario, chave)
            if recibo is not None:
                if recibo[0] != conteudo:
                    raise ErroIngestao(409, "CHAVE_IDEMPOTENCIA_REUTILIZADA", "A chave já foi usada com outro conteúdo.")
                return recibo[1]

            feature = pedido["feature"]
            objeto_id = pedido.get("objetoId")
            if objeto_id is None:
                tipo = "edificacao" if feature["properties"]["tipo"] == "Edificacao" else "poi"
                objeto_id = f"urn:upm:campus-hig:{tipo}:{uuid4()}"
            elif tx.objeto(objeto_id) is None:
                raise ErroIngestao(422, "OBJETO_INDISPONIVEL", "O objeto que seria atualizado não existe.")

            objeto = converter_proposta(feature, objeto_id)
            _validar_contexto(tx, objeto)
            corpo = {
                "id": str(uuid4()), "estado": "PENDENTE", "revisao": 1, "operacao": pedido["operacao"],
                "objetoId": objeto_id, "autor": identidade.usuario, "enviadaEm": agora(), "proposta": feature,
            }
            if "versaoEsperada" in pedido:
                corpo["versaoEsperada"] = pedido["versaoEsperada"]
            tx.nova_submissao(corpo, objeto, chave, conteudo)
        return corpo

    def consultar(self, identidade, identificador):
        with self.repositorio.transacao(escrita=False) as tx:
            corpo, _ = _carregar_submissao(tx, identificador)
        if identidade.usuario != corpo["autor"] and identidade.perfil != "revisor":
            raise _sem_permissao()
        return corpo

    def listar(self, identidade, pagina, limite):
        identidade.exigir_revisor()
        with self.repositorio.transacao(escrita=False) as tx:
            return tx.listar_pendentes(pagina, limite)

    def decidir(self, identidade, identificador, revisao, justificativa=None):
        identidade.exigir_revisor()
        conflito = None
        with self.repositorio.transacao() as tx:
            corpo, objeto = _carregar_submissao(tx, identificador)
            if corpo["revisao"] != revisao:
                raise ErroIngestao(412, "REVISAO_DESATUALIZADA", "Consulte a submissão antes de decidir novamente.")
            if corpo["estado"] != "PENDENTE":
                raise ErroIngestao(409, "SUBMISSAO_ENCERRADA", "A submissão já recebeu uma decisão.")

            decisao = {"revisor": identidade.usuario, "decididaEm": agora()}
            corpo.update(decisao=decisao, revisao=revisao + 1)
            if justificativa is not None:
                decisao["justificativa"] = justificativa
                corpo["estado"] = "REJEITADA"
            else:
                try:
                    corpo["resultado"] = _gravar_aprovacao(tx, corpo, objeto, identidade, decisao["decididaEm"])
                    corpo["estado"] = "APROVADA"
                except ErroIngestao as erro:
                    dados = erro.corpo
                    if erro.status == 422 and dados["codigo"] == "OBJETO_INVALIDO":
                        dados = {**dados, "codigo": "VALIDACAO_DESATUALIZADA"}
                    conflito = ErroIngestao(409, **dados)
                    corpo.update(estado="CONFLITO", erro=dados)
            tx.salvar_submissao(corpo)
        if conflito is not None:
            raise conflito
        return corpo
