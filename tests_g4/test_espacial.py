"""Regras espaciais (CT-05, CT-06) e projeção GeoJSON (CT-03, RFC 7946)."""

import copy
import json

import pytest
from apoio import ED41, area_verde_utm, carregar, ponto_utm
from shapely.geometry import shape

from campus_catalog.espacial import dentro_do_raio, distancia_metros, intersecta_bbox, para_canonico, para_wgs84
from campus_catalog.projecao import DadosInvalidos, _area_assinada, orientar, para_feature

CENTRO = (-46.6515, -23.5478)


# CT-05
def test_bbox_inclui_geometria_que_toca_a_borda_com_centroide_fora():
    area = area_verde_utm("urn:upm:campus-hig:area-verde:sintetica", 331300, 7394900, 331400, 7395000)
    minx, miny, maxx, maxy = para_wgs84(shape(area["geometria"])).bounds
    bbox = (maxx, miny, maxx + 0.001, maxy)  # encosta no lado leste; o centroide fica a oeste da bbox
    assert intersecta_bbox(area, bbox)
    assert not intersecta_bbox(area, (maxx + 1e-7, miny, maxx + 0.001, maxy))


def test_bbox_inclui_geometria_que_cruza_sem_conter_vertices():
    area = area_verde_utm("urn:upm:campus-hig:area-verde:sintetica", 331300, 7394900, 331400, 7395000)
    minx, miny, maxx, maxy = para_wgs84(shape(area["geometria"])).bounds
    meio_x, meio_y = (minx + maxx) / 2, (miny + maxy) / 2
    assert intersecta_bbox(area, (meio_x - 1e-6, meio_y - 1e-6, meio_x + 1e-6, meio_y + 1e-6))


# CT-06
def test_raio_inclui_objeto_no_limite_e_exclui_o_imediatamente_alem():
    x, y = para_canonico(*CENTRO)
    no_limite = ponto_utm("urn:upm:campus-hig:poi:limite", x + 100, y)
    alem = ponto_utm("urn:upm:campus-hig:poi:alem", x + 100.01, y)
    assert distancia_metros(no_limite, CENTRO) == pytest.approx(100, abs=1e-6)
    assert dentro_do_raio(no_limite, CENTRO, 100)
    assert not dentro_do_raio(alem, CENTRO, 100)


def test_raio_mede_ate_a_geometria_completa_e_nao_ao_centroide():
    x, y = para_canonico(*CENTRO)
    area = area_verde_utm("urn:upm:campus-hig:area-verde:sintetica", x + 50, y - 400, x + 450, y + 400)
    assert distancia_metros(area, CENTRO) == pytest.approx(50, abs=1e-6)
    assert dentro_do_raio(area, CENTRO, 60)


def test_ponto_dentro_do_poligono_tem_distancia_zero():
    x, y = para_canonico(*CENTRO)
    area = area_verde_utm("urn:upm:campus-hig:area-verde:sintetica", x - 10, y - 10, x + 10, y + 10)
    assert distancia_metros(area, CENTRO) == 0
    assert dentro_do_raio(area, CENTRO, 0.001)


def test_raio_nao_trata_graus_como_metros():
    x, y = para_canonico(*CENTRO)
    a_50_metros = ponto_utm("urn:upm:campus-hig:poi:perto", x, y + 50)
    assert not dentro_do_raio(a_50_metros, CENTRO, 1)  # 50 m ≈ 0,00045 grau; em graus caberia num raio de 1


# Projeção (CT-03)
def test_projecao_orienta_aneis_pela_rfc_7946_sem_alterar_o_canonico():
    modelo = carregar("examples/valid/modelo-campus-higienopolis.json")
    edificacao = next(o for o in modelo["objetos"] if o["id"] == ED41)
    original = copy.deepcopy(edificacao)
    assert _area_assinada(edificacao["geometria"]["coordinates"][0]) < 0  # fixture do G1 em sentido horário
    feature = para_feature(edificacao)
    assert edificacao == original
    assert _area_assinada(feature["geometry"]["coordinates"][0]) > 0
    for pavimento in feature["properties"]["pavimentos"]:
        anel = pavimento["geometria"]["coordinates"][0]
        assert _area_assinada(anel) > 0 and anel[0] == anel[-1]
        assert -47 < anel[0][0] < -46 and -24 < anel[0][1] < -23  # WGS 84
    assert "crs" not in feature and "crs" not in feature["properties"]
    assert feature["id"] == ED41 and "id" not in feature["properties"] and "geometria" not in feature["properties"]


def test_orientacao_de_aneis_interiores_e_horaria():
    exterior = [[0, 0], [0, 10], [10, 10], [10, 0], [0, 0]]
    furo = [[2, 2], [4, 2], [4, 4], [2, 4], [2, 2]]
    orientado = orientar({"type": "Polygon", "coordinates": [exterior, furo]})
    assert _area_assinada(orientado["coordinates"][0]) > 0
    assert _area_assinada(orientado["coordinates"][1]) < 0
    assert orientar({"type": "Point", "coordinates": [1, 2]}) == {"type": "Point", "coordinates": [1, 2]}


@pytest.mark.parametrize("objeto", [
    {"tipo": "Pavimento", "id": "urn:upm:campus-hig:pavimento:41-8", "geometria": {"type": "Point", "coordinates": [0, 0]}},
    {"tipo": "Via", "geometria": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}},
    {"tipo": "Via", "id": "urn:upm:campus-hig:via:x", "nome": "x", "classe": "publica", "geometria": {"type": "LineString"}},
    {"tipo": "PontoDeInteresse", "id": "urn:upm:campus-hig:poi:x", "geometria": {"type": "Point", "coordinates": [float("inf"), 0]}},
    "não é objeto",
])
def test_dados_que_nao_podem_ser_representados(objeto):
    with pytest.raises(DadosInvalidos):
        para_feature(objeto)


def test_projecao_preserva_ausencia_de_metadados():
    objeto = ponto_utm("urn:upm:campus-hig:poi:sem-metadados", 331400, 7394900)
    assert "metadados" not in para_feature(objeto)["properties"]
    assert json.dumps(para_feature(objeto))  # serializável


@pytest.mark.parametrize("geometria", [
    {"type": "Point"}, {"type": "Point", "coordinates": []}, {"type": "Ponto", "coordinates": [0, 0]},
    {"type": "Point", "coordinates": [float("inf"), 0]}, None,
])
def test_predicados_espaciais_sinalizam_geometria_malformada(geometria):
    objeto = {"id": "urn:upm:campus-hig:poi:x", "geometria": geometria}
    with pytest.raises(DadosInvalidos):
        intersecta_bbox(objeto, (-47, -24, -46, -23))
    with pytest.raises(DadosInvalidos):
        dentro_do_raio(objeto, CENTRO, 100)
