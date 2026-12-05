from datetime import UTC, datetime

import pytest

from forge.domain.analise_fluxos import EventoEtapa, normalizar_dimensao, tempo_por_etapa

ROTULOS_REAIS = {
    "fact_check": ("fact_check",), "story": ("story",), "retention": ("retention",),
    "story / retention": ("story", "retention"), "canal": ("canal",), "pauta": ("pauta",),
    "story — coerência da tese": ("story",),
    "retention e canal — duração e progressão": ("retention", "canal"),
    "fluxo de geração": ("fluxo",), "Fluxo de geração": ("fluxo",),
    "fact_check / retention": ("fact_check", "retention"),
    "canal — aderência à pauta": ("canal",), "canal / duração": ("canal",),
    "canal / aderência à pauta": ("canal", "pauta"),
}


@pytest.mark.parametrize(("rotulo", "esperado"), list(ROTULOS_REAIS.items()))
def test_os_14_rotulos_reais(rotulo, esperado):
    assert normalizar_dimensao(rotulo) == esperado


def test_rotulo_desconhecido_vira_outras():
    assert normalizar_dimensao("ritmo") == ("outras",)
    assert normalizar_dimensao("") == ("outras",)


def test_travessao_en_dash_igual_ao_em_dash():
    assert normalizar_dimensao("story – coerência") == ("story",)


def test_e_dentro_de_palavra_nao_separa():
    assert normalizar_dimensao("retention") == ("retention",)
    assert normalizar_dimensao("retencao") == ("outras",)
    assert normalizar_dimensao("story e pauta e story") == ("story", "pauta")


def _t(h, m):
    return datetime(2026, 12, 1, h, m, tzinfo=UTC)


def _ev(kind, em, sr=None, etapa=None):
    return EventoEtapa(kind=kind, stage_run_id=sr, etapa=etapa, em=em)


def test_pausa_e_retomada_somam_os_dois_intervalos():
    minutos, reinicios = tempo_por_etapa([
        _ev("stage.started", _t(10, 0), "a", "audio"),
        _ev("run.paused", _t(10, 20)),
        _ev("stage.started", _t(11, 0), "a", "audio"),
        _ev("stage.succeeded", _t(11, 15), "a", "audio"),
    ])
    assert minutos == {"audio": 35.0}
    assert reinicios == {"audio": 1}


def test_interrompida_fecha_no_ultimo_evento_da_etapa():
    minutos, _ = tempo_por_etapa([
        _ev("stage.started", _t(10, 0), "a", "audio"),
        _ev("outro", _t(10, 30), "a"),
        _ev("run.interrupted", _t(15, 0)),
    ])
    assert minutos == {"audio": 30.0}


def test_interrompida_so_com_o_started_fecha_em_zero():
    minutos, _ = tempo_por_etapa([
        _ev("stage.started", _t(10, 0), "a", "audio"),
        _ev("run.interrupted", _t(15, 0)),
    ])
    assert minutos == {"audio": 0.0}


def test_started_repetido_fecha_o_anterior_pelo_ultimo_evento():
    minutos, reinicios = tempo_por_etapa([
        _ev("stage.started", _t(10, 0), "a", "audio"),
        _ev("outro", _t(10, 10), "a"),
        _ev("stage.started", _t(12, 0), "a", "audio"),
        _ev("stage.succeeded", _t(12, 5), "a", "audio"),
    ])
    assert minutos == {"audio": 15.0}
    assert reinicios == {"audio": 1}


def test_intervalo_sem_fecho_e_descartado():
    minutos, reinicios = tempo_por_etapa([_ev("stage.started", _t(10, 0), "a", "audio")])
    assert minutos == {}
    assert reinicios == {"audio": 0}


def test_fecho_de_intervalo_nao_aberto_e_ignorado():
    minutos, reinicios = tempo_por_etapa([_ev("stage.succeeded", _t(10, 0), "x", "audio")])
    assert (minutos, reinicios) == ({}, {})


def test_etapas_em_paralelo_somam_cada_uma():
    minutos, _ = tempo_por_etapa([
        _ev("stage.started", _t(10, 0), "a", "audio"),
        _ev("stage.started", _t(10, 0), "i", "imagens"),
        _ev("stage.succeeded", _t(10, 40), "a", "audio"),
        _ev("stage.succeeded", _t(10, 40), "i", "imagens"),
    ])
    assert minutos == {"audio": 40.0, "imagens": 40.0}


def test_nova_tentativa_conta_reinicio():
    minutos, reinicios = tempo_por_etapa([
        _ev("stage.started", _t(10, 0), "a1", "roteiro"),
        _ev("stage.failed", _t(10, 10), "a1", "roteiro"),
        _ev("stage.started", _t(10, 20), "a2", "roteiro"),
        _ev("stage.succeeded", _t(10, 50), "a2", "roteiro"),
    ])
    assert minutos == {"roteiro": 40.0}
    assert reinicios == {"roteiro": 1}


def test_fecho_antes_do_inicio_vale_zero():
    minutos, _ = tempo_por_etapa([
        _ev("stage.started", _t(10, 30), "a", "audio"),
        _ev("stage.succeeded", _t(10, 0), "a", "audio"),
    ])
    assert minutos == {"audio": 0.0}


def test_ordem_das_dimensoes_vence_a_do_rotulo():
    assert normalizar_dimensao("pauta / story") == ("story", "pauta")


def test_pausa_fecha_dois_abertos():
    minutos, _ = tempo_por_etapa([
        _ev("stage.started", _t(10, 0), "a", "audio"),
        _ev("stage.started", _t(10, 5), "i", "imagens"),
        _ev("run.paused", _t(10, 20)),
    ])
    assert minutos == {"audio": 20.0, "imagens": 15.0}


def test_interrupcao_fecha_dois_abertos_cada_um_no_seu_ultimo_evento():
    minutos, _ = tempo_por_etapa([
        _ev("stage.started", _t(10, 0), "a", "audio"),
        _ev("stage.started", _t(10, 5), "i", "imagens"),
        _ev("outro", _t(10, 40), "a"),
        _ev("run.interrupted", _t(15, 0)),
    ])
    assert minutos == {"audio": 40.0, "imagens": 0.0}


def test_retomada_apos_interrupcao_soma_as_duas_partes():
    minutos, reinicios = tempo_por_etapa([
        _ev("stage.started", _t(10, 0), "a", "audio"),
        _ev("outro", _t(10, 30), "a"),
        _ev("run.interrupted", _t(12, 0)),
        _ev("stage.started", _t(13, 0), "a", "audio"),
        _ev("stage.succeeded", _t(13, 10), "a", "audio"),
    ])
    assert minutos == {"audio": 40.0}
    assert reinicios == {"audio": 1}


def test_falha_fecha_o_intervalo():
    minutos, _ = tempo_por_etapa([
        _ev("stage.started", _t(10, 0), "a", "audio"),
        _ev("stage.failed", _t(10, 7), "a", "audio"),
    ])
    assert minutos == {"audio": 7.0}


def test_started_sem_stage_run_id_nao_conta():
    minutos, reinicios = tempo_por_etapa([_ev("stage.started", _t(10, 0), None, "audio")])
    assert (minutos, reinicios) == ({}, {})


def test_eventos_fora_de_ordem_de_tempo_nao_sao_reordenados():
    minutos, _ = tempo_por_etapa([
        _ev("stage.succeeded", _t(10, 40), "a", "audio"),
        _ev("stage.started", _t(10, 0), "a", "audio"),
        _ev("stage.succeeded", _t(10, 10), "a", "audio"),
    ])
    assert minutos == {"audio": 10.0}
