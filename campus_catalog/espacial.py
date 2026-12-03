"""Predicados espaciais do catálogo (G4-RN-06 a G4-RN-10).

Os objetos canônicos estão em EPSG:31983 (ADR-003), e a interface HTTP recebe
WGS 84 na ordem longitude, latitude.
- Bounding box: o teste é feito em WGS 84, por interseção com a geometria
  completa. Tocar a borda conta como resultado.
- Raio: o centro vai para EPSG:31983, e a distância planar 2D até a geometria
  completa é comparada em metros.
"""

from __future__ import annotations

import numpy as np
import shapely
from pyproj import Transformer
from shapely import box
from shapely.geometry import Point, shape
from shapely.geometry.base import BaseGeometry

from campus_catalog.erros import DadosInvalidos

CRS_CANONICO = "EPSG:31983"
_WGS_PARA_UTM = Transformer.from_crs("EPSG:4326", CRS_CANONICO, always_xy=True)
_UTM_PARA_WGS = Transformer.from_crs(CRS_CANONICO, "EPSG:4326", always_xy=True)

# Absorve o erro de ponto flutuante da projeção (1 µm), para que um objeto a
# exatamente `raio` metros continue incluído.
TOLERANCIA_METROS = 1e-6


def geometria_canonica(objeto: dict) -> BaseGeometry:
    """Lê a geometria canônica; ausente, malformada, vazia ou não finita vira DadosInvalidos."""
    try:
        geometria = shape(objeto["geometria"])
        coordenadas = shapely.get_coordinates(geometria)
    except Exception as exc:
        raise DadosInvalidos(f"geometria malformada em {objeto.get('id') if isinstance(objeto, dict) else None}") from exc
    if geometria.is_empty or not np.isfinite(coordenadas).all():
        raise DadosInvalidos(f"geometria vazia ou não finita em {objeto.get('id')}")
    return geometria


def para_wgs84(geometria: BaseGeometry) -> BaseGeometry:
    return shapely.transform(geometria, _UTM_PARA_WGS.transform, interleaved=False)


def para_canonico(longitude: float, latitude: float) -> tuple[float, float]:
    return _WGS_PARA_UTM.transform(longitude, latitude)


def intersecta_bbox(objeto: dict, bbox: tuple[float, float, float, float]) -> bool:
    return para_wgs84(geometria_canonica(objeto)).intersects(box(*bbox))


def distancia_metros(objeto: dict, centro: tuple[float, float]) -> float:
    x, y = para_canonico(*centro)
    return geometria_canonica(objeto).distance(Point(x, y))


def dentro_do_raio(objeto: dict, centro: tuple[float, float], raio: float) -> bool:
    return distancia_metros(objeto, centro) <= raio + TOLERANCIA_METROS
