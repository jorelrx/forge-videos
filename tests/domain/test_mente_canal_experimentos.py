from __future__ import annotations

import pytest
from pydantic import ValidationError

from forge.domain.fluxo_geracao import FluxoGeracao, versao_fluxo
from forge.domain.mente_canal_experimentos import (
    NovoFluxoMente,
    TransicaoInvalida,
    VideoJanelas,
    alvo_efetivo,
    calcular_placar,
    proximo_estado,
)


def test_versao_e_estavel_e_ignora_bordas():
    assert versao_fluxo("a") == versao_fluxo("  a\n")
    assert len(versao_fluxo("a")) == 12
    assert versao_fluxo(None) == versao_fluxo("")
    assert versao_fluxo("a") != versao_fluxo("b")
    fluxo = FluxoGeracao(id="x", nome="N", descricao="D", instrucoes="abc")
    assert fluxo.versao == versao_fluxo("abc")
    assert "versao" not in fluxo.model_dump()


@pytest.mark.parametrize(
    ("atual", "acao", "esperado"),
    [
        ("experimental", "aprovar", "aprovado"),
        ("rebaixado", "aprovar", "aprovado"),
        ("experimental", "rebaixar", "rebaixado"),
        ("aprovado", "rebaixar", "rebaixado"),
    ],
)
def test_transicoes(atual, acao, esperado):
    assert proximo_estado(atual, acao) == esperado


@pytest.mark.parametrize(("atual", "acao"), [("aprovado", "aprovar"), ("rebaixado", "rebaixar")])
def test_transicoes_invalidas(atual, acao):
    with pytest.raises(TransicaoInvalida):
        proximo_estado(atual, acao)


def _v(i, formato, d7, d28=None, pct=None, pct28=None):
    return VideoJanelas(
        video_id=i, formato=formato, d7_views=d7, d28_views=d28, d7_pct=pct, d28_pct=pct28
    )


def test_placar_compara_dentro_do_formato():
    canal = [_v(f"l{n}", "longo", v) for n, v in enumerate([100, 200, 300, 400])]
    canal += [_v(f"s{n}", "short", v) for n, v in enumerate([1000, 2000, 3000])]
    placar = calcular_placar(canal, {("f", "v1"): ["l3", "s2"]})
    por_formato = {p["formato"]: p for p in placar}
    assert len(placar) == 2
    assert por_formato["longo"]["d7"]["mediana_canal"] == 250.0
    assert por_formato["longo"]["d7"]["razao"] == 1.6
    assert por_formato["short"]["d7"]["mediana_canal"] == 2000.0
    assert por_formato["short"]["d7"]["razao"] == 1.5
    assert all(p["confianca_maxima"] == "baixa" for p in placar)


def test_placar_sem_base_com_menos_de_3():
    canal = [_v("a", "longo", 100), _v("b", "longo", 200)]
    [p] = calcular_placar(canal, {("f", "v1"): ["a"]})
    assert p["d7"]["mediana_canal"] is None and p["d7"]["razao"] is None
    assert p["d7"]["amostra"] == 1


def test_placar_conta_amostra_por_janela():
    canal = [_v("a", "longo", 100, 500, 40.0, 55.0), _v("b", "longo", 200, None, None), _v("c", "longo", 300)]
    [p] = calcular_placar(canal, {("f", "v1"): ["a", "b"]})
    assert p["d7"]["amostra"] == 2
    assert p["d28"]["amostra"] == 1
    assert p["d7"]["pct_mediana"] == 40.0
    assert p["d28"]["pct_mediana"] == 55.0


def test_novo_fluxo_mente_valida():
    base = {"nome": "N", "descricao": "D", "instrucoes": "I", "raciocinio": "porque"}
    assert NovoFluxoMente(**base).licoes == []
    with pytest.raises(ValidationError):
        NovoFluxoMente(**{**base, "raciocinio": "   "})
    with pytest.raises(ValidationError):
        NovoFluxoMente(**base, licoes=list(range(11)))
    with pytest.raises(ValidationError):
        NovoFluxoMente(**base, extra=1)


def test_alvo_efetivo():
    assert alvo_efetivo("comentarios", None) == "comentarios_mil"
    assert alvo_efetivo("gancho-inicial", None) == "retencao_abertura"
    assert alvo_efetivo("padrao", None) is None
    assert alvo_efetivo("comentarios", "views_d7") == "views_d7"
    assert alvo_efetivo("personalizado-x", None) is None


def _w(i, formato, views, **extra):
    return VideoJanelas(video_id=i, formato=formato, d7_views=views, **extra)


def test_placar_taxas_por_mil_com_piso():
    canal = [
        _w("a", "longo", 1000, d7_comentarios=3),
        _w("b", "longo", 99, d7_comentarios=50),
    ]
    [p] = calcular_placar(canal, {("f", "v1"): ["a", "b"]})
    m = p["d7"]["metricas"]["comentarios_mil"]
    assert m["amostra"] == 1
    assert m["mediana"] == 3.0
    assert p["d7"]["amostra"] == 2


def test_placar_metricas_mediana_canal_so_com_3():
    canal = [
        _w("a", "longo", 1000, d7_comentarios=3, d7_pct=40.0, d7_curtidas=10, d7_inscritos=2),
        _w("b", "longo", 1000, d7_comentarios=5, d7_pct=50.0, d7_curtidas=20, d7_inscritos=4),
    ]
    [p] = calcular_placar(canal, {("f", "v1"): ["a"]})
    assert set(p["d7"]["metricas"]) == {
        "percentual_assistido", "comentarios_mil", "curtidas_mil", "inscritos_mil"
    }
    for m in p["d7"]["metricas"].values():
        assert m["amostra"] == 1
        assert m["mediana_canal"] is None and m["razao"] is None


def test_placar_metricas_razao_com_3_no_canal():
    canal = [_w(c, "longo", 1000, d7_comentarios=n, d7_pct=p)
             for c, n, p in (("a", 2, 30.0), ("b", 4, 40.0), ("c", 6, 50.0))]
    [p] = calcular_placar(canal, {("f", "v1"): ["c"]})
    m = p["d7"]["metricas"]["comentarios_mil"]
    assert m["mediana"] == 6.0 and m["mediana_canal"] == 4.0 and m["razao"] == 1.5
    assert p["d7"]["metricas"]["percentual_assistido"]["razao"] == 1.25


def test_placar_abertura_por_versao():
    canal = [
        _w("l1", "longo", 10, abertura=0.8), _w("l2", "longo", 10, abertura=0.6),
        _w("l3", "longo", 10, abertura=0.4), _w("l4", "longo", 10),
        _w("s1", "short", 10, abertura=1.3),
    ]
    placar = calcular_placar(canal, {("f", "v1"): ["l1", "l4", "s1"]})
    por = {e["formato"]: e for e in placar}
    assert por["longo"]["abertura"] == {
        "amostra": 1, "mediana": 0.8, "mediana_canal": 0.6, "razao": 1.33,
    }
    assert por["short"]["abertura"]["amostra"] == 1
    assert por["short"]["abertura"]["mediana_canal"] is None


def test_abertura_mantem_quatro_casas_no_placar_e_na_mediana_do_canal():
    from forge.domain.mente_canal_experimentos import medianas_do_canal

    canal = [_w("a", "longo", 10, abertura=0.6234), _w("b", "longo", 10, abertura=0.6234),
             _w("c", "longo", 10, abertura=0.6234)]
    [p] = calcular_placar(canal, {("f", "v1"): ["a"]})
    assert p["abertura"]["mediana"] == 0.6234 and p["abertura"]["mediana_canal"] == 0.6234
    assert medianas_do_canal(canal)["retencao_abertura"]["mediana"] == 0.6234


def test_placar_chaves_antigas_intactas():
    canal = [_v("a", "longo", 100, 500, 40.0, 55.0), _v("b", "longo", 200), _v("c", "longo", 300)]
    [p] = calcular_placar(canal, {("f", "v1"): ["a", "b"]})
    d7 = p["d7"]
    assert {k: d7[k] for k in ("amostra", "mediana", "mediana_canal", "razao", "pct_mediana")} == {
        "amostra": 2, "mediana": 150.0, "mediana_canal": 200.0, "razao": 0.75, "pct_mediana": 40.0,
    }
