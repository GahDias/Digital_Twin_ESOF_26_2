"""Projeção de consulta: retrato canônico (EPSG:31983) para Feature GeoJSON em WGS 84.

Usa a exportação do G1 (`campus_domain.para_geojson`), que remove `crs` e
converte também as geometrias dos Pavimentos. Em seguida orienta os anéis
como pede a RFC 7946: exterior anti-horário, interiores horários. Os anéis das
fixtures do G1 estão em sentido horário. O retrato canônico recebido não é
modificado.
"""

from __future__ import annotations

import copy
import math

from campus_domain import para_geojson

TIPOS = ("Edificacao", "Via", "PontoDeInteresse", "AreaVerde")


class DadosInvalidos(Exception):
    """O adaptador devolveu um objeto que não pode ser representado corretamente."""


def _area_assinada(anel: list) -> float:
    return sum(x1 * y2 - x2 * y1 for (x1, y1, *_), (x2, y2, *_) in zip(anel, anel[1:]))


def _orientar_anel(anel: list, anti_horario: bool) -> list:
    if (_area_assinada(anel) > 0) != anti_horario:
        return list(reversed(anel))
    return anel


def orientar(geometria: dict) -> dict:
    """Devolve uma cópia da geometria com os anéis na orientação da RFC 7946."""
    if geometria.get("type") != "Polygon":
        return geometria
    aneis = geometria["coordinates"]
    orientados = [_orientar_anel(aneis[0], True)] + [_orientar_anel(a, False) for a in aneis[1:]]
    return {**geometria, "coordinates": orientados}


def _coordenadas_finitas(coordenadas) -> bool:
    if isinstance(coordenadas, (int, float)):
        return math.isfinite(coordenadas)
    return isinstance(coordenadas, list) and bool(coordenadas) and all(_coordenadas_finitas(c) for c in coordenadas)


def _verificar(feature: dict) -> None:
    geometrias = [feature.get("geometry")]
    geometrias += [p.get("geometria") for p in feature["properties"].get("pavimentos") or []]
    for g in geometrias:
        if not isinstance(g, dict) or not _coordenadas_finitas(g.get("coordinates")):
            raise DadosInvalidos(f"geometria não representável em {feature.get('id')}")


def para_feature(objeto: dict) -> dict:
    if not isinstance(objeto, dict) or objeto.get("tipo") not in TIPOS or not isinstance(objeto.get("id"), str):
        raise DadosInvalidos("objeto sem tipo consultável ou sem identificador")
    try:
        (feature,) = para_geojson(copy.deepcopy(objeto))["features"]
        feature["geometry"] = orientar(feature["geometry"])
        for pavimento in feature["properties"].get("pavimentos") or []:
            pavimento["geometria"] = orientar(pavimento["geometria"])
    except DadosInvalidos:
        raise
    except Exception as exc:  # a exportação do G1 falhou com este objeto
        raise DadosInvalidos(f"falha ao projetar {objeto.get('id')}") from exc
    _verificar(feature)
    return feature
