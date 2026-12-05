from datetime import date

import pytest

from forge.domain.metricas_video import (
    ABERTURA_SEGUNDOS,
    PISO_VIEWS_TAXA,
    intervalo_de_leitura,
    linhas_diarias,
    retencao_abertura,
    rotulo_origem,
    taxa_por_mil,
)

# Primeiros pontos da curva real de um Short (posicao, proporcao); a proporcao passa de 1.
CURVA_REAL = [(0.01, 1.3571), (0.02, 1.3929), (0.03, 1.3929), (0.04, 1.3929)]
CURVA_LINEAR = [(round(i / 100, 2), 1.0 - i / 100) for i in range(1, 101)]


def test_constantes():
    assert ABERTURA_SEGUNDOS == {"longo": 30, "short": 3}
    assert PISO_VIEWS_TAXA == 100


def test_retencao_longo_interpola_em_0_05():
    assert retencao_abertura(CURVA_LINEAR, 600, "longo") == pytest.approx(0.95)


def test_retencao_short_em_0_10():
    assert retencao_abertura(CURVA_LINEAR, 30, "short") == pytest.approx(0.90)


def test_retencao_interpola_entre_pontos():
    curva = [(0.04, 1.0), (0.06, 0.5)]
    assert retencao_abertura(curva, 600, "longo") == pytest.approx(0.75)


def test_retencao_antes_do_primeiro_ponto_usa_o_primeiro():
    assert retencao_abertura([(0.5, 0.7), (1.0, 0.2)], 600, "longo") == 0.7


def test_retencao_depois_do_ultimo_ponto_usa_o_ultimo():
    assert retencao_abertura(CURVA_REAL, 30, "short") == 1.3929


def test_retencao_guarda_proporcao_acima_de_1():
    assert retencao_abertura(CURVA_REAL, 150, "short") == pytest.approx(1.3929)
    assert retencao_abertura(CURVA_REAL, 150, "short") > 1


def test_retencao_nula():
    assert retencao_abertura([], 600, "longo") is None
    assert retencao_abertura(CURVA_LINEAR, None, "longo") is None
    assert retencao_abertura(CURVA_LINEAR, 0, "longo") is None
    assert retencao_abertura(CURVA_LINEAR, 600, "outro") is None
    assert retencao_abertura(CURVA_LINEAR, 20, "longo") is None  # abertura maior que o vídeo


def test_taxa_por_mil():
    assert taxa_por_mil(5, 99) is None
    assert taxa_por_mil(3, 1000) == 3.0
    assert taxa_por_mil(3, None) is None
    assert taxa_por_mil(None, 1000) is None
    assert taxa_por_mil(0, 100) == 0.0


def test_linhas_diarias_dias_ausentes():
    linhas = [
        {"dia": "2026-11-25", "views": 90, "views_engajadas": 80, "minutos": 12, "duracao_media": 20,
         "percentual_assistido": 55.5, "curtidas": 3, "comentarios": 1, "compartilhamentos": 0,
         "inscritos_ganhos": 1, "inscritos_perdidos": 0},
        {"dia": date(2026, 11, 27), "views": 7},
    ]
    r = linhas_diarias(linhas, date(2026, 11, 25), date(2026, 12, 2))
    assert len(r) == 8
    assert [x["dia"] for x in r][:3] == ["2026-11-25", "2026-11-26", "2026-11-27"]
    assert r[0]["views"] == 90 and r[0]["percentual_assistido"] == 55.5
    assert r[2]["views"] == 7 and r[2]["curtidas"] == 0 and r[2]["duracao_media"] is None
    vazios = [x for x in r if x["views"] == 0]
    assert len(vazios) == 6
    for x in vazios:
        assert x["minutos"] == 0 and x["inscritos_perdidos"] == 0
        assert x["duracao_media"] is None and x["percentual_assistido"] is None


def test_intervalo_primeira_coleta():
    assert intervalo_de_leitura(date(2026, 11, 25), None, date(2026, 12, 5)) == (date(2026, 11, 25), date(2026, 12, 2))


def test_intervalo_coleta_seguinte_rele_3_dias():
    r = intervalo_de_leitura(date(2026, 11, 25), date(2026, 12, 1), date(2026, 12, 5))
    assert r == (date(2026, 11, 28), date(2026, 12, 2))


def test_intervalo_nao_antes_de_publicado():
    r = intervalo_de_leitura(date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 5))
    assert r == (date(2026, 11, 30), date(2026, 12, 2))


def test_intervalo_vazio():
    assert intervalo_de_leitura(date(2026, 12, 3), None, date(2026, 12, 5)) is None


def test_rotulos():
    assert rotulo_origem("YT_SEARCH") == "Busca do YouTube"
    assert rotulo_origem("SHORTS") == "Feed de Shorts"
    assert rotulo_origem("NO_LINK_OTHER") == "Direto ou desconhecido"
    assert rotulo_origem("YT_OTHER_PAGE") == "Outras páginas do YouTube"
    assert rotulo_origem("NOVA_ORIGEM") == "NOVA_ORIGEM"
