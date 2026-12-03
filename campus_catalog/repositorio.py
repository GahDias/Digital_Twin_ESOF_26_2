"""Porta de leitura do catálogo e o adaptador provisório em memória.

`RepositorioLeitura` reúne as capacidades da §7.1 da especificação do G4:
buscar, obter, listarVersoes e obterVersao. O G2 ainda não publicou um
contrato de leitura do CityDB (decisão A-02). Até lá, `RepositorioEmMemoria`
atende a mesma porta com a fixture e os históricos publicados pelo G1. O
adaptador real do G2 deve aplicar os mesmos predicados no banco, sem trazer
tudo para filtrar em memória.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from campus_catalog import espacial
from campus_catalog.filtros import Filtros
from campus_catalog.texto import corresponde

RAIZ = Path(__file__).resolve().parents[1]
FIXTURE = RAIZ / "examples" / "valid" / "modelo-campus-higienopolis.json"
HISTORICOS = (RAIZ / "examples" / "valid" / "historico-edificacao-41.json",)


class DependenciaIndisponivel(Exception):
    """O adaptador de leitura falhou ou não respondeu dentro do prazo."""


class HistoricoIndisponivel(Exception):
    """O adaptador não tem o histórico do objeto, por falha ou por falta de capacidade."""


@dataclass(frozen=True)
class Pagina:
    itens: list[dict]
    total: int


class RepositorioLeitura(Protocol):
    def buscar(self, filtros: Filtros, limite: int, deslocamento: int) -> Pagina:
        """Retratos correntes que atendem aos filtros, ordenados pelo IRI, com o total antes do recorte."""
        ...

    def obter(self, objeto_id: str) -> dict | None:
        """Retrato corrente, ou None quando o objeto não existe."""
        ...

    def listar_versoes(self, objeto_id: str, limite: int, deslocamento: int) -> Pagina | None:
        """Registros do histórico em ordem decrescente de versão, ou None quando o objeto não existe.

        Levanta HistoricoIndisponivel quando o objeto existe mas o histórico não pode ser lido.
        """
        ...

    def obter_versao(self, objeto_id: str, versao: int) -> dict | None:
        """Registro histórico completo, ou None quando o objeto ou a versão não existe."""
        ...


def atende(objeto: dict, filtros: Filtros) -> bool:
    if filtros.tipo is not None and objeto.get("tipo") != filtros.tipo:
        return False
    if any(objeto.get(nome) != valor for nome, valor in filtros.atributos):
        return False
    if filtros.termos and not corresponde(filtros.termos, objeto):
        return False
    if filtros.bbox is not None and not espacial.intersecta_bbox(objeto, filtros.bbox):
        return False
    if filtros.centro is not None and filtros.raio is not None:
        return espacial.dentro_do_raio(objeto, filtros.centro, filtros.raio)
    return True


class RepositorioEmMemoria:
    """Adaptador de leitura sobre retratos canônicos (EPSG:31983) mantidos em memória.

    Quando um objeto tem histórico, o retrato corrente é a última versão desse
    histórico. Um objeto sem histórico continua consultável, mas listar suas
    versões levanta HistoricoIndisponivel. Nenhuma versão é inventada.
    """

    def __init__(self, objetos: Iterable[dict], historicos: Iterable[Mapping] = ()):
        self._historicos: dict[str, list[dict]] = {}
        for historico in historicos:
            versoes = sorted(historico["versoes"], key=lambda v: v["versao"])
            self._historicos[historico["objetoId"]] = copy.deepcopy(versoes)
        self._objetos: dict[str, dict] = {o["id"]: copy.deepcopy(o) for o in objetos}
        for objeto_id, versoes in self._historicos.items():
            self._objetos[objeto_id] = copy.deepcopy(versoes[-1]["objeto"])

    def buscar(self, filtros: Filtros, limite: int, deslocamento: int) -> Pagina:
        encontrados = [o for _, o in sorted(self._objetos.items()) if atende(o, filtros)]
        return Pagina(copy.deepcopy(encontrados[deslocamento : deslocamento + limite]), len(encontrados))

    def obter(self, objeto_id: str) -> dict | None:
        objeto = self._objetos.get(objeto_id)
        return copy.deepcopy(objeto) if objeto is not None else None

    def listar_versoes(self, objeto_id: str, limite: int, deslocamento: int) -> Pagina | None:
        if objeto_id not in self._objetos:
            return None
        if objeto_id not in self._historicos:
            raise HistoricoIndisponivel(objeto_id)
        versoes = list(reversed(self._historicos[objeto_id]))
        return Pagina(copy.deepcopy(versoes[deslocamento : deslocamento + limite]), len(versoes))

    def obter_versao(self, objeto_id: str, versao: int) -> dict | None:
        if objeto_id not in self._objetos:
            return None
        if objeto_id not in self._historicos:
            raise HistoricoIndisponivel(objeto_id)
        for registro in self._historicos[objeto_id]:
            if registro["versao"] == versao:
                return copy.deepcopy(registro)
        return None


def carregar_padrao() -> RepositorioEmMemoria:
    """Fixture do Campus Higienópolis e históricos publicados pelo G1."""
    modelo = json.loads(FIXTURE.read_text("utf-8"))
    historicos = [json.loads(p.read_text("utf-8")) for p in HISTORICOS]
    return RepositorioEmMemoria(modelo["objetos"], historicos)
