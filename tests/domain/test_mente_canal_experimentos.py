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
