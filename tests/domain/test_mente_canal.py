from __future__ import annotations

import pytest
from pydantic import ValidationError

from forge.domain.mente_canal import (
    Achado,
    Relatorio,
    custo_usd,
    limitar_confianca,
    relatorio_limitado,
)


@pytest.mark.parametrize(
    "pedida,amostra,esperada",
    [
        ("alta", 0, "baixa"),
        ("alta", 2, "baixa"),
        ("media", 2, "baixa"),
        ("alta", 3, "media"),
        ("alta", 5, "media"),
        ("media", 5, "media"),
        ("alta", 6, "alta"),
        ("baixa", 10, "baixa"),
    ],
)
def test_limitar_confianca(pedida, amostra, esperada):
    assert limitar_confianca(pedida, amostra) == esperada


def test_relatorio_limitado_rebaixa_achados():
    rel = Relatorio(
        resumo="r",
        achados=[
            Achado(titulo="a", evidencia="e", confianca="alta", amostra=1, videos=["v1"]),
            Achado(titulo="b", evidencia="e", confianca="alta", amostra=7),
        ],
        recomendacoes=["x"],
    )
    out = relatorio_limitado(rel)
    assert out.achados[0].confianca == "baixa"
    assert out.achados[0].titulo == "a"
    assert out.achados[0].videos == ["v1"]
    assert out.achados[1].confianca == "alta"
    assert out.resumo == "r" and out.recomendacoes == ["x"]
    assert rel.achados[0].confianca == "alta"


def test_custo_usd():
    assert custo_usd("claude-sonnet-5-5", 1_000_000, 100_000) == pytest.approx(3.0)
    assert custo_usd("modelo-desconhecido", 10, 10) is None


def test_achado_recusa_campo_extra():
    with pytest.raises(ValidationError):
        Achado(titulo="a", evidencia="e", confianca="baixa", amostra=0, x=1)


def test_achado_limites():
    with pytest.raises(ValidationError):
        Achado(titulo="a", evidencia="e", confianca="baixa", amostra=-1)
    with pytest.raises(ValidationError):
        Achado(titulo="a", evidencia="e", confianca="baixa", amostra=0, videos=["v"] * 21)


def test_preco_sobrescrito_vence_a_tabela():
    from forge.domain.mente_canal import preco_usd_por_mtok

    assert preco_usd_por_mtok("claude-sonnet-5-5") == (2.0, 10.0)
    assert preco_usd_por_mtok("gpt-x") is None
    assert preco_usd_por_mtok("gpt-x", (1.0, 4.0)) == (1.0, 4.0)
    assert preco_usd_por_mtok("claude-sonnet-5-5", (1.0, 4.0)) == (1.0, 4.0)
    assert custo_usd("gpt-x", 1_000_000, 1_000_000, (1.0, 4.0)) == pytest.approx(5.0)
