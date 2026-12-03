"""Projeção de consulta: retrato canônico (EPSG:31983) para Feature GeoJSON em WGS 84.

Usa a exportação do G1 (`campus_domain.para_geojson`), que remove `crs` e
converte também as geometrias dos Pavimentos. Em seguida orienta os anéis
como pede a RFC 7946: exterior anti-horário, interiores horários. Os anéis das
fixtures do G1 estão em sentido horário. O retrato canônico recebido não é
modificado. A Feature resultante é validada contra o schema `Feature` do
contrato do G4. Se não conformar, levanta DadosInvalidos e a resposta é 503,
nunca um 200 fora do contrato.
"""

from __future__ import annotations

import copy
import math
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator
from referencing import Registry
from referencing.jsonschema import DRAFT202012

from campus_catalog.erros import DadosInvalidos
from campus_domain import para_geojson

__all__ = ["DadosInvalidos", "orientar", "para_feature"]

TIPOS = ("Edificacao", "Via", "PontoDeInteresse", "AreaVerde")
CONTRATO = Path(__file__).resolve().parents[1] / "openapi" / "catalogo.openapi.yaml"


def _validador_de_feature() -> Draft202012Validator:
    uri = "urn:g4:catalogo"
    contrato = yaml.safe_load(CONTRATO.read_text("utf-8"))
    registro = Registry().with_resource(uri, DRAFT202012.create_resource(contrato))
    return Draft202012Validator({"$ref": f"{uri}#/components/schemas/Feature"}, registry=registro)


_VALIDADOR = _validador_de_feature()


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
    erro = next(_VALIDADOR.iter_errors(feature), None)
    if erro is not None:
        raise DadosInvalidos(f"feature fora do contrato em {feature.get('id')}: {erro.json_path}")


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
