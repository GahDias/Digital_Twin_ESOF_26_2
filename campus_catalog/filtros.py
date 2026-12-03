"""Validação e normalização dos parâmetros de consulta (G4-RN-01 a G4-RN-10).

Não depende do framework HTTP: recebe os pares (nome, valor) da query string
na ordem em que chegaram e devolve uma `Consulta` imutável. Quando há algum
problema, levanta `ErroConsulta` com todos os erros encontrados.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from campus_catalog.texto import termos as termos_de

RAIZ = Path(__file__).resolve().parents[1]
VOCAB = RAIZ / "schemas" / "vocab"

TIPOS = ("Edificacao", "Via", "PontoDeInteresse", "AreaVerde")

NUMERO = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
PADRAO_BBOX = rf"^{NUMERO},{NUMERO},{NUMERO},{NUMERO}$"
PADRAO_CENTRO = rf"^{NUMERO},{NUMERO}$"
PADRAO_INTEIRO = r"^[+-]?[0-9]+$"

Q_MIN, Q_MAX = 2, 200
RAIO_MAX = 5000.0
LIMITE_MAX, LIMITE_PADRAO = 100, 20
NUMERO_MAPA_MIN, NUMERO_MAPA_MAX = 1, 999

# Filtro de classificação -> (tipo exigido, vocabulário do G1 ou lista fechada do schema).
FILTROS_DE_TIPO: dict[str, tuple[str, str | tuple[str, ...]]] = {
    "categoriaUso": ("Edificacao", "categoriaUso"),
    "situacao": ("Edificacao", "situacao"),
    "localizacao": ("Edificacao", ("interna", "externa")),
    "numeroMapa": ("Edificacao", ()),
    "categoria": ("PontoDeInteresse", "categoriaPontoDeInteresse"),
    "classe": ("Via", "classeVia"),
    "revestimento": ("Via", "revestimento"),
    "cobertura": ("AreaVerde", "coberturaVegetal"),
}
PARAMETROS_BUSCA = frozenset({"q", "tipo", "bbox", "centro", "raio", "limite", "deslocamento", *FILTROS_DE_TIPO})
PARAMETROS_PAGINACAO = frozenset({"limite", "deslocamento"})


def codigos_do_vocabulario(nome: str) -> tuple[str, ...]:
    dados = json.loads((VOCAB / f"{nome}.json").read_text("utf-8"))
    return tuple(t["codigo"] for t in dados["termos"])


CODIGOS: dict[str, tuple[str, ...]] = {
    parametro: (fonte if isinstance(fonte, tuple) else codigos_do_vocabulario(fonte))
    for parametro, (_, fonte) in FILTROS_DE_TIPO.items()
    if fonte
}


class ErroConsulta(Exception):
    def __init__(self, erros: list[dict]):
        super().__init__("consulta inválida")
        self.erros = erros


@dataclass(frozen=True)
class Filtros:
    termos: tuple[str, ...] = ()
    tipo: str | None = None
    atributos: tuple[tuple[str, str | int], ...] = ()
    bbox: tuple[float, float, float, float] | None = None
    centro: tuple[float, float] | None = None
    raio: float | None = None


@dataclass(frozen=True)
class Paginacao:
    limite: int = LIMITE_PADRAO
    deslocamento: int = 0


@dataclass(frozen=True)
class Consulta:
    filtros: Filtros = field(default_factory=Filtros)
    paginacao: Paginacao = field(default_factory=Paginacao)


class _Coletor:
    def __init__(self) -> None:
        self.erros: list[dict] = []

    def erro(self, local: str, mensagem: str) -> None:
        self.erros.append({"local": local, "mensagem": mensagem})


def _valores_unicos(pares: Iterable[tuple[str, str]], aceitos: frozenset[str], c: _Coletor) -> dict[str, str]:
    """Aplica G4-RN-01 (parâmetro desconhecido) e G4-RN-02 (parâmetro repetido)."""
    valores: dict[str, str] = {}
    repetidos: set[str] = set()
    for nome, valor in pares:
        if nome not in aceitos:
            c.erro(nome, "Parâmetro desconhecido.")
        elif nome in valores:
            repetidos.add(nome)
        else:
            valores[nome] = valor
    for nome in sorted(repetidos):
        c.erro(nome, "Informe o parâmetro uma única vez.")
        del valores[nome]
    return valores


def _inteiro(valor: str, local: str, minimo: int, maximo: int | None, c: _Coletor) -> int | None:
    if not re.fullmatch(PADRAO_INTEIRO, valor):
        c.erro(local, "Informe um número inteiro.")
        return None
    try:
        numero = int(valor)
    except ValueError:  # acima do limite de dígitos de int() no Python 3.11+
        c.erro(local, "Informe um número inteiro dentro dos limites do parâmetro.")
        return None
    if numero < minimo or (maximo is not None and numero > maximo):
        faixa = f"entre {minimo} e {maximo}" if maximo is not None else f"maior ou igual a {minimo}"
        c.erro(local, f"Informe um valor {faixa}.")
        return None
    return numero


def _numeros(valor: str, padrao: str, local: str, mensagem: str, c: _Coletor) -> tuple[float, ...] | None:
    if not re.fullmatch(padrao, valor):
        c.erro(local, mensagem)
        return None
    numeros = tuple(float(v) for v in valor.split(","))
    if not all(math.isfinite(n) for n in numeros):
        c.erro(local, "Informe apenas números finitos.")
        return None
    return numeros


def _coordenada_valida(longitude: float, latitude: float) -> bool:
    return -180 <= longitude <= 180 and -90 <= latitude <= 90


def _paginacao(valores: dict[str, str], c: _Coletor) -> Paginacao:
    limite = LIMITE_PADRAO
    deslocamento = 0
    if "limite" in valores:
        limite = _inteiro(valores["limite"], "limite", 1, LIMITE_MAX, c) or LIMITE_PADRAO
    if "deslocamento" in valores:
        deslocamento = _inteiro(valores["deslocamento"], "deslocamento", 0, None, c) or 0
    return Paginacao(limite, deslocamento)


def interpretar_paginacao(pares: Iterable[tuple[str, str]]) -> Paginacao:
    """Para rotas que só aceitam `limite` e `deslocamento`, como a de versões."""
    c = _Coletor()
    valores = _valores_unicos(pares, PARAMETROS_PAGINACAO, c)
    paginacao = _paginacao(valores, c)
    if c.erros:
        raise ErroConsulta(c.erros)
    return paginacao


def interpretar_sem_parametros(pares: Iterable[tuple[str, str]]) -> None:
    c = _Coletor()
    _valores_unicos(pares, frozenset(), c)
    if c.erros:
        raise ErroConsulta(c.erros)


def interpretar_busca(pares: Iterable[tuple[str, str]]) -> Consulta:
    c = _Coletor()
    valores = _valores_unicos(pares, PARAMETROS_BUSCA, c)

    termos: tuple[str, ...] = ()
    if "q" in valores:
        q = valores["q"]
        if not Q_MIN <= len(q) <= Q_MAX or len(q.strip()) < Q_MIN:
            c.erro("q", f"Informe um texto com {Q_MIN} a {Q_MAX} caracteres.")
        else:
            termos = termos_de(q)

    tipo = valores.get("tipo")
    if tipo is not None and tipo not in TIPOS:
        c.erro("tipo", f"Use um destes tipos: {', '.join(TIPOS)}.")
        tipo = None
    tipo_valido = "tipo" not in valores or tipo is not None

    atributos: list[tuple[str, str | int]] = []
    for nome, (tipo_exigido, _) in FILTROS_DE_TIPO.items():
        if nome not in valores:
            continue
        valor = valores[nome]
        if tipo_valido and tipo != tipo_exigido:
            c.erro(nome, f"Este filtro exige tipo={tipo_exigido}.")
            continue
        if nome == "numeroMapa":
            numero = _inteiro(valor, nome, NUMERO_MAPA_MIN, NUMERO_MAPA_MAX, c)
            if numero is not None:
                atributos.append((nome, numero))
        elif valor not in CODIGOS[nome]:
            c.erro(nome, "Código fora do vocabulário do Campus Domain.")
        else:
            atributos.append((nome, valor))

    bbox = None
    if "bbox" in valores:
        numeros = _numeros(
            valores["bbox"], PADRAO_BBOX, "bbox", "Informe minLongitude,minLatitude,maxLongitude,maxLatitude.", c
        )
        if numeros is not None:
            min_lon, min_lat, max_lon, max_lat = numeros
            if not (_coordenada_valida(min_lon, min_lat) and _coordenada_valida(max_lon, max_lat)):
                c.erro("bbox", "Longitude deve estar entre -180 e 180 e latitude entre -90 e 90.")
            elif not (min_lon < max_lon and min_lat < max_lat):
                c.erro("bbox", "Os mínimos devem ser menores que os máximos.")
            else:
                bbox = (min_lon, min_lat, max_lon, max_lat)

    centro = None
    if "centro" in valores:
        numeros = _numeros(valores["centro"], PADRAO_CENTRO, "centro", "Informe longitude,latitude.", c)
        if numeros is not None:
            if not _coordenada_valida(*numeros):
                c.erro("centro", "Longitude deve estar entre -180 e 180 e latitude entre -90 e 90.")
            else:
                centro = (numeros[0], numeros[1])

    raio = None
    if "raio" in valores:
        numeros = _numeros(valores["raio"], rf"^{NUMERO}$", "raio", "Informe o raio em metros.", c)
        if numeros is not None:
            if not 0 < numeros[0] <= RAIO_MAX:
                c.erro("raio", f"Informe um raio maior que 0 e até {RAIO_MAX:.0f} metros.")
            else:
                raio = numeros[0]

    if "bbox" in valores and ("centro" in valores or "raio" in valores):
        c.erro("bbox", "Não combine bbox com centro e raio.")
    elif ("centro" in valores) != ("raio" in valores):
        c.erro("centro" if "raio" in valores else "raio", "Informe centro e raio juntos.")

    paginacao = _paginacao(valores, c)
    if c.erros:
        raise ErroConsulta(c.erros)
    return Consulta(Filtros(termos, tipo, tuple(atributos), bbox, centro, raio), paginacao)
