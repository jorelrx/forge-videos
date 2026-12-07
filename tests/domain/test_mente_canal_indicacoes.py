from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import get_args

import pytest
from pydantic import ValidationError

from forge.domain.mente_canal import AcaoEvento
from forge.domain.mente_canal_indicacoes import (
    DadoCanal,
    IndicarPauta,
    chave_do_tema,
    contar_autores,
    dentro_do_prazo,
    evidencia_faltante,
    origens_da_sessao,
    origens_implicitas,
    sem_autores_travados,
)
from forge.infrastructure.config import Settings


def test_origens_por_sessao():
    assert origens_da_sessao("estudos") == {"estudo"} and origens_da_sessao("analista") == {"analise"}
    assert origens_da_sessao("produtor") == origens_da_sessao("pedido_video") == {"reserva_acervo", "criador"}
    assert origens_da_sessao("conversa") == origens_da_sessao(None) == {"estudo", "analise", "reserva_acervo", "criador"}
    assert origens_implicitas("produtor") == {"reserva_acervo"}
    assert origens_implicitas("conversa") == {"reserva_acervo", "criador"}


def test_evidencia_por_origem():
    base = dict(tema="Tema", origem="estudo")
    assert evidencia_faltante(IndicarPauta(**base), tipo_sessao="estudos")
    assert not evidencia_faltante(IndicarPauta(**base, licoes=[1]), tipo_sessao="estudos")
    assert not evidencia_faltante(IndicarPauta(**base, videos=["abcdefghijk"]), tipo_sessao="estudos")
    assert evidencia_faltante(IndicarPauta(tema="T", origem="analise"), tipo_sessao="analista")
    dado = DadoCanal(medida="views D+7", periodo="28 dias", amostra=12)
    assert not evidencia_faltante(IndicarPauta(tema="T", origem="analise", dado_canal=dado), tipo_sessao="analista")
    assert evidencia_faltante(IndicarPauta(tema="T", origem="criador"), tipo_sessao="produtor")
    assert not evidencia_faltante(IndicarPauta(tema="T", origem="criador"), tipo_sessao="conversa")
    assert not evidencia_faltante(IndicarPauta(tema="T", origem="reserva_acervo"), tipo_sessao="produtor")


def test_sem_autores_travados_mantem_sem_autor_e_coautoria():
    p = [SimpleNamespace(authors=["A"]), SimpleNamespace(authors=[]), SimpleNamespace(authors=["A", "B"])]
    ficam, sairam = sem_autores_travados(p, {"A"})
    assert ficam == p[1:] and sairam == 1
    assert contar_autores(ficam) == {"A": 1, "B": 1}


def test_dentro_do_prazo():
    agora = datetime(2026, 12, 7, tzinfo=UTC)
    assert dentro_do_prazo(agora - timedelta(days=6, hours=23), agora, 7)
    assert not dentro_do_prazo(agora - timedelta(days=7), agora, 7)
    assert not dentro_do_prazo(None, agora, 7)


def test_entrada_de_indicacao_valida():
    with pytest.raises(ValidationError):
        IndicarPauta(tema="x" * 201, origem="estudo")
    with pytest.raises(ValidationError):
        IndicarPauta(tema="T", origem="estudo", videos=["curto"])
    with pytest.raises(ValidationError):
        IndicarPauta(tema="T", origem="palpite")


def test_settings_padroes_das_indicacoes():
    s = Settings(_env_file=None)
    assert (s.mente_canal_validade_verificacao_dias, s.mente_canal_validade_indicacao_dias,
            s.mente_canal_max_indicacoes_rodada, s.mente_canal_max_indicacoes_abertas) == (7, 30, 3, 20)


def test_chave_do_tema():
    assert chave_do_tema("  Recusar Convite ") == "recusar convite"
    assert "indicacao_descartada" in get_args(AcaoEvento)
