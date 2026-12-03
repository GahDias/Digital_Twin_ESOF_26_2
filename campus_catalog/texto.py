"""Busca textual do catálogo (G4-RN-03).

Ignora maiúsculas, minúsculas e acentos. Todos os termos da consulta devem
aparecer, como substrings, em pelo menos um campo pesquisável. Termos
diferentes podem aparecer em campos diferentes.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable

CAMPOS_PESQUISAVEIS = ("nome", "homenageado", "unidadesOcupantes", "endereco.logradouro")


def normalizar(texto: str) -> str:
    """Remove diacríticos, aplica casefold e reduz espaços consecutivos a um."""
    decomposto = unicodedata.normalize("NFKD", texto)
    sem_acentos = "".join(c for c in decomposto if not unicodedata.combining(c))
    return " ".join(sem_acentos.casefold().split())


def termos(consulta: str) -> tuple[str, ...]:
    return tuple(normalizar(consulta).split())


def textos_pesquisaveis(objeto: dict) -> list[str]:
    textos: list[str] = []
    for chave in ("nome", "homenageado"):
        if isinstance(objeto.get(chave), str):
            textos.append(objeto[chave])
    textos.extend(u for u in objeto.get("unidadesOcupantes") or [] if isinstance(u, str))
    endereco = objeto.get("endereco")
    if isinstance(endereco, dict) and isinstance(endereco.get("logradouro"), str):
        textos.append(endereco["logradouro"])
    return textos


def corresponde(termos_consulta: Iterable[str], objeto: dict) -> bool:
    campos = [normalizar(t) for t in textos_pesquisaveis(objeto)]
    return all(any(termo in campo for campo in campos) for termo in termos_consulta)
