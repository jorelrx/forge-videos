from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from forge.domain.mente_canal_plano import (
    AgendarPublicacao,
    DecisaoInvalida,
    NovaPautaMente,
    cabe_no_limite_semanal,
    resolver,
)

UTC = timezone.utc


def test_resolver_tabela():
    assert resolver("video", "pendente", "aprovar") == "aprovada"
    assert resolver("video", "pendente", "recusar") == "recusada"
    assert resolver("promocao", "pendente", "aprovar") == "aprovada"
    assert resolver("run_reprovada", "pendente", "dispensar") == "dispensada"
    with pytest.raises(DecisaoInvalida):
        resolver("video", "pendente", "dispensar")
    with pytest.raises(DecisaoInvalida):
        resolver("run_reprovada", "pendente", "aprovar")
    with pytest.raises(DecisaoInvalida):
        resolver("video", "aprovada", "recusar")
    with pytest.raises(DecisaoInvalida):
        resolver("run_reprovada", "dispensada", "dispensar")


def test_limite_semanal_por_janela():
    seg = datetime(2026, 11, 30, 10, tzinfo=UTC)
    datas = [seg, seg + timedelta(days=2), seg + timedelta(days=4)]
    assert cabe_no_limite_semanal(datas, seg + timedelta(days=5), 3) is False
    assert cabe_no_limite_semanal(datas, seg + timedelta(days=7, minutes=1), 3) is True
    assert cabe_no_limite_semanal(datas, seg + timedelta(days=7, minutes=1), 0) is False
    assert cabe_no_limite_semanal([], seg, 1) is True
    assert cabe_no_limite_semanal([], seg, 0) is False


def test_limite_semanal_compara_instantes_na_troca_de_horario():
    from zoneinfo import ZoneInfo

    ny = ZoneInfo("America/New_York")  # 01/11/2026: os relógios atrasam uma hora
    antes = datetime(2026, 10, 28, 18, 30, tzinfo=ny)  # 22:30 UTC
    depois = datetime(2026, 11, 4, 18, tzinfo=ny)  # 23:00 UTC: 7 dias e meia hora depois
    assert cabe_no_limite_semanal([antes], depois, 1) is True
    assert cabe_no_limite_semanal([depois], antes, 1) is True
    assert cabe_no_limite_semanal([antes], depois - timedelta(hours=1), 1) is False


def _pauta(**kw):
    base = dict(fluxo_id="padrao", tema="Tema", promessa="Promessa", blocos=["a"], justificativa="porque",
                origem="criador")
    return {**base, **kw}


def test_nova_pauta_mente_valida():
    with pytest.raises(ValidationError):
        NovaPautaMente(**_pauta(blocos=[]))
    with pytest.raises(ValidationError):
        NovaPautaMente(**_pauta(promessa="   "))
    with pytest.raises(ValidationError):
        NovaPautaMente(**_pauta(licoes=list(range(11))))
    with pytest.raises(ValidationError):
        NovaPautaMente(**_pauta(extra=1))
    p = NovaPautaMente(**_pauta(titulo="T", pergunta="?")).pauta()
    assert (p.tema, p.promessa, p.blocos, p.titulo, p.pergunta) == ("Tema", "Promessa", ["a"], "T", "?")


def test_nova_pauta_exige_indicacao_ou_origem():
    sem = {k: v for k, v in _pauta().items() if k != "origem"}
    with pytest.raises(ValidationError):
        NovaPautaMente(**sem)
    com_indicacao = NovaPautaMente(**sem, indicacao_id="a" * 32)
    assert com_indicacao.origem is None and com_indicacao.indicacao_id == "a" * 32
    assert NovaPautaMente(**_pauta()).indicacao_id is None
    with pytest.raises(ValidationError):
        NovaPautaMente(**sem, indicacao_id="nao-e-hex")
    # a indicação não vai para a pauta, como a origem
    assert "indicacao_id" not in com_indicacao.pauta().model_dump()


def test_agendar_exige_fuso():
    with pytest.raises(ValidationError):
        AgendarPublicacao(run_id="r1", publicar_em="2026-12-01T10:00:00")
    ok = AgendarPublicacao(run_id="r1", publicar_em="2026-12-01T10:00:00-03:00")
    assert ok.titulo is None
    with pytest.raises(ValidationError):
        AgendarPublicacao(run_id="r1", publicar_em="2026-12-01T10:00:00-03:00", titulo=0)
