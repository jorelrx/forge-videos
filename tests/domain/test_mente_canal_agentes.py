from datetime import date

import pytest
from pydantic import ValidationError

from forge.domain.mente_canal_agentes import (
    AGENTES,
    TETOS_PADRAO,
    TetosAgente,
    agente_da_sessao,
    agentes_do_dia,
    prioridade_da_sessao,
    tetos_da_sessao,
)
from forge.infrastructure.config import Settings


def test_ordem_do_dia_e_experimentos_so_no_dia():
    domingo, segunda = date(2026, 12, 6), date(2026, 12, 7)
    assert agentes_do_dia(domingo, dia_experimentos=6) == ("produtor", "shorts", "estudos", "experimentos", "analista")
    assert agentes_do_dia(segunda, dia_experimentos=6) == ("produtor", "shorts", "estudos", "analista")


def test_pedido_e_do_produtor_e_conversa_de_ninguem():
    assert agente_da_sessao("pedido_video") == "produtor"
    assert agente_da_sessao("conversa") is None and agente_da_sessao("ciclo_diario") is None


def test_prioridade_do_criador_vem_antes():
    assert prioridade_da_sessao("conversa") == prioridade_da_sessao("pedido_video") == 0
    assert prioridade_da_sessao("analista") == 1


def test_tetos_padrao_cabem_no_teto_diario():
    s = Settings(_env_file=None)
    assert TETOS_PADRAO == {
        "produtor": TetosAgente(30, 600_000, 1.50),
        "shorts": TetosAgente(12, 250_000, 0.60),
        # Fase 3: o Estudos e o Analista indicam pautas; só o teto de ferramentas sobe (F3-R1).
        "estudos": TetosAgente(30, 400_000, 1.00),
        "experimentos": TetosAgente(15, 400_000, 0.80),
        "analista": TetosAgente(25, 400_000, 1.00),
    }
    soma = sum(TETOS_PADRAO[a].max_custo_usd for a in AGENTES)
    assert soma == pytest.approx(4.90) and soma < s.mente_canal_max_custo_dia_usd


def test_tetos_sobrescritos_por_agente_e_conversa_global():
    s = Settings(_env_file=None, mente_canal_tetos_agentes={"produtor": {"max_tokens": 250_000}})
    assert tetos_da_sessao("produtor", s) == TetosAgente(30, 250_000, 1.50)
    assert tetos_da_sessao("pedido_video", s).max_tokens == 250_000
    assert tetos_da_sessao("conversa", s) == TetosAgente(
        s.mente_canal_max_ferramentas, s.mente_canal_max_tokens, s.mente_canal_max_custo_ciclo_usd
    )


def test_tetos_de_agente_desconhecido_recusados():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, mente_canal_tetos_agentes={"coordenador": {"max_tokens": 1}})


@pytest.mark.parametrize("campo", ["max_ferramentas", "max_tokens", "max_custo_usd"])
@pytest.mark.parametrize("valor", [0, -1])
def test_tetos_sobrescritos_precisam_ser_positivos(campo, valor):
    # Um 0 no .env pararia o agente antes da primeira chamada.
    with pytest.raises(ValidationError):
        Settings(_env_file=None, mente_canal_tetos_agentes={"shorts": {campo: valor}})
