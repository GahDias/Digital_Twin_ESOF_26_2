"""G4-RN-01 a G4-RN-10: parâmetros de consulta (CT-04, CT-07) e busca textual (CT-02)."""

import pytest

from campus_catalog.filtros import ErroConsulta, Filtros, interpretar_busca, interpretar_paginacao, interpretar_sem_parametros
from campus_catalog.texto import corresponde, normalizar, termos


def locais(pares):
    with pytest.raises(ErroConsulta) as exc:
        interpretar_busca(pares)
    return [e["local"] for e in exc.value.erros]


def test_sem_parametros_usa_padroes():
    consulta = interpretar_busca([])
    assert consulta.filtros == Filtros()
    assert (consulta.paginacao.limite, consulta.paginacao.deslocamento) == (20, 0)


def test_filtros_validos_sao_normalizados():
    consulta = interpretar_busca([
        ("q", "  Computação  FCI "), ("tipo", "Edificacao"), ("categoriaUso", "ensino"), ("numeroMapa", "31"),
        ("localizacao", "interna"), ("situacao", "ativo"), ("centro", "-46.652,-23.547"), ("raio", "250.5"),
        ("limite", "100"), ("deslocamento", "40"),
    ])
    f = consulta.filtros
    assert f.termos == ("computacao", "fci")
    assert f.tipo == "Edificacao"
    assert dict(f.atributos) == {"categoriaUso": "ensino", "numeroMapa": 31, "localizacao": "interna", "situacao": "ativo"}
    assert (f.centro, f.raio, f.bbox) == ((-46.652, -23.547), 250.5, None)
    assert (consulta.paginacao.limite, consulta.paginacao.deslocamento) == (100, 40)


@pytest.mark.parametrize("tipo, filtro, valor", [
    ("Via", "classe", "publica"), ("Via", "revestimento", "asfalto"),
    ("PontoDeInteresse", "categoria", "portaria"), ("AreaVerde", "cobertura", "arborea"),
])
def test_cada_classificacao_aceita_seu_tipo(tipo, filtro, valor):
    assert dict(interpretar_busca([("tipo", tipo), (filtro, valor)]).filtros.atributos) == {filtro: valor}


def test_bbox_valida():
    assert interpretar_busca([("bbox", "-46.653,-23.549,-46.650,-23.546")]).filtros.bbox == (-46.653, -23.549, -46.650, -23.546)


@pytest.mark.parametrize("pares, local", [
    # CT-04: classificação incompatível, código desconhecido, parâmetro repetido ou desconhecido
    ([("categoriaUso", "ensino")], "categoriaUso"),
    ([("tipo", "Via"), ("categoriaUso", "ensino")], "categoriaUso"),
    ([("tipo", "Via"), ("situacao", "ativo")], "situacao"),
    ([("tipo", "Edificacao"), ("categoriaUso", "Ensino")], "categoriaUso"),
    ([("tipo", "Edificacao"), ("categoriaUso", "Pesquisa e inovação")], "categoriaUso"),
    ([("tipo", "PontoDeInteresse"), ("categoria", "estacionamento")], "categoria"),
    ([("tipo", "Via"), ("classe", "interna"), ("cobertura", "gramado")], "cobertura"),
    ([("tipo", "Pavimento")], "tipo"),
    ([("tipo", "")], "tipo"),
    ([("tipo", "Edificacao"), ("tipo", "Edificacao")], "tipo"),
    ([("ordem", "nome")], "ordem"),
    ([("tipo", "Edificacao"), ("numeroMapa", "0")], "numeroMapa"),
    ([("tipo", "Edificacao"), ("numeroMapa", "1000")], "numeroMapa"),
    ([("tipo", "Edificacao"), ("numeroMapa", "4a")], "numeroMapa"),
    ([("tipo", "Edificacao"), ("localizacao", "vizinha")], "localizacao"),
    # q
    ([("q", "a")], "q"),
    ([("q", "")], "q"),
    ([("q", " a ")], "q"),
    ([("q", "x" * 201)], "q"),
    # CT-07: bbox, centro e raio
    ([("bbox", "-46.65,-23.54,-46.64")], "bbox"),
    ([("bbox", "-46.65,-23.54,-46.64,-23.53,0")], "bbox"),
    ([("bbox", "-46.650,-23.546,-46.653,-23.549")], "bbox"),
    ([("bbox", "-46.65,-23.54,-46.65,-23.53")], "bbox"),
    ([("bbox", "-181,-23.54,-46.64,-23.53")], "bbox"),
    ([("bbox", "-46.65,-91,-46.64,-23.53")], "bbox"),
    ([("bbox", "nan,-23.54,-46.64,-23.53")], "bbox"),
    ([("bbox", "1e400,-23.54,-46.64,-23.53")], "bbox"),
    ([("bbox", "a,b,c,d")], "bbox"),
    ([("bbox", " -46.65,-23.54,-46.64,-23.53")], "bbox"),
    ([("centro", "-46.65,-23.54"), ("raio", "0")], "raio"),
    ([("centro", "-46.65,-23.54"), ("raio", "-10")], "raio"),
    ([("centro", "-46.65,-23.54"), ("raio", "5000.01")], "raio"),
    ([("centro", "-46.65,-23.54"), ("raio", "inf")], "raio"),
    ([("centro", "-46.65,-23.54"), ("raio", "nan")], "raio"),
    ([("centro", "-46.65"), ("raio", "10")], "centro"),
    ([("centro", "200,-23.54"), ("raio", "10")], "centro"),
    ([("centro", "-46.65,-23.54")], "raio"),
    ([("raio", "100")], "centro"),
    ([("bbox", "-46.65,-23.54,-46.64,-23.53"), ("centro", "-46.65,-23.54"), ("raio", "10")], "bbox"),
    ([("bbox", "-46.65,-23.54,-46.64,-23.53"), ("raio", "10")], "bbox"),
    # paginação
    ([("limite", "0")], "limite"),
    ([("limite", "101")], "limite"),
    ([("limite", "dez")], "limite"),
    ([("deslocamento", "-1")], "deslocamento"),
    ([("deslocamento", "1.5")], "deslocamento"),
    # inteiros acima do limite de dígitos de int() (Python 3.11+)
    ([("limite", "9" * 5000)], "limite"),
    ([("deslocamento", "9" * 5000)], "deslocamento"),
    ([("tipo", "Edificacao"), ("numeroMapa", "9" * 5000)], "numeroMapa"),
    ([("bbox", ",".join(["9" * 5000] * 4))], "bbox"),
])
def test_parametros_invalidos_sao_recusados(pares, local):
    assert local in locais(pares)


def test_erros_sao_acumulados_e_nao_ignorados():
    erros = locais([("x", "1"), ("q", "ab"), ("q", "cd"), ("categoriaUso", "ensino"), ("bbox", "1,2,0,0")])
    assert set(erros) == {"x", "q", "categoriaUso", "bbox"}


def test_combinacao_minima_de_raio_valida():
    f = interpretar_busca([("centro", "-46.65,-23.54"), ("raio", "5000")]).filtros
    assert f.raio == 5000


def test_paginacao_das_versoes_aceita_apenas_limite_e_deslocamento():
    assert interpretar_paginacao([("limite", "1"), ("deslocamento", "2")]).deslocamento == 2
    with pytest.raises(ErroConsulta):
        interpretar_paginacao([("tipo", "Edificacao")])
    with pytest.raises(ErroConsulta):
        interpretar_paginacao([("limite", "1"), ("limite", "2")])


def test_consulta_individual_nao_aceita_parametros():
    interpretar_sem_parametros([])
    with pytest.raises(ErroConsulta):
        interpretar_sem_parametros([("formato", "geojson")])


# G4-RN-03 e CT-02
def test_normalizacao_ignora_acentos_caixa_e_espacos():
    assert normalizar("  Faculdade   de COMPUTAÇÃO e Informática ") == "faculdade de computacao e informatica"
    assert termos("Pró-Reitorias  João") == ("pro-reitorias", "joao")


def test_todos_os_termos_devem_ocorrer_em_algum_campo():
    objeto = {"nome": "Edifício João Calvino", "unidadesOcupantes": ["Reitoria e Pró-Reitorias"],
              "endereco": {"logradouro": "Rua da Consolação", "numero": "896"}}
    assert corresponde(termos("calvino reitoria"), objeto)
    assert corresponde(termos("CONSOLACAO joão"), objeto)
    assert corresponde(termos("calv reit"), objeto)
    assert not corresponde(termos("calvino biblioteca"), objeto)


def test_busca_textual_nao_pesquisa_codigos_nem_pavimentos():
    objeto = {"nome": "FCI", "categoriaUso": "ensino",
              "pavimentos": [{"nome": "Térreo", "unidadesOcupantes": ["Biblioteca"]}]}
    assert not corresponde(termos("ensino"), objeto)
    assert not corresponde(termos("biblioteca"), objeto)
