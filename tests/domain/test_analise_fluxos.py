from datetime import UTC, datetime

import pytest

from forge.domain.analise_fluxos import (
    ETAPAS,
    EventoEtapa,
    ResumoExecucao,
    agregar,
    mediana_com_n,
    normalizar_dimensao,
    tempo_por_etapa,
)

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


# --- agregação por fluxo ---------------------------------------------------

def _resumo(n, *, status="completed", fluxo="padrao", versao="v1", formato="longo",
            rodadas=1, notas=None, maquina=60.0, parede=90.0, entrada=100, saida=50,
            etapas=None, falha=None, falha_etapa=None):
    dados = {
        "calculo": 1, "status": status, "falha_codigo": falha, "falha_etapa": falha_etapa,
        "rodadas_revisao": rodadas, "reescritas": rodadas, "notas": notas, "palavras": 1800,
        "achados": {}, "avisos": {}, "reinicios": {}, "minutos_por_etapa": etapas or {},
        "minutos_maquina": maquina, "minutos_parede": parede,
        "tokens_entrada": entrada, "tokens_saida": saida, "chamadas": 3,
    }
    quando = datetime(2026, 12, n, tzinfo=UTC)
    return ResumoExecucao(f"r{n}", "UC1", fluxo, versao, formato, "criador", f"tema {n}",
                          quando, quando, dados)


def test_mediana_com_n_ignora_none():
    assert mediana_com_n([1, None, 3, 5]) == {"mediana": 3, "n": 3}
    assert mediana_com_n([None]) == {"mediana": None, "n": 0}
    assert mediana_com_n([]) == {"mediana": None, "n": 0}


def test_agregar_vazio():
    assert agregar([]) == []


def test_amostra_abaixo_de_3_traz_mediana_com_n():
    g = agregar([_resumo(1, maquina=10.0), _resumo(2, maquina=20.0)])[0]
    assert g["concluidos"] == 2
    assert g["minutos_maquina"] == {"mediana": 15.0, "n": 2}


def test_falha_fica_fora_das_medianas_e_dentro_de_falhas():
    g = agregar([
        _resumo(1, maquina=10.0), _resumo(2, maquina=30.0),
        _resumo(3, status="failed", maquina=999.0, falha="llm_output_truncated", falha_etapa="roteiro"),
        _resumo(4, status="failed", maquina=999.0, falha="llm_output_truncated", falha_etapa="roteiro"),
        _resumo(5, status="failed", maquina=999.0, falha=None),
    ])[0]
    assert (g["gerados"], g["concluidos"]) == (5, 2)
    assert g["falhas"] == {"llm_output_truncated": 2, "desconhecido": 1}
    assert g["minutos_maquina"] == {"mediana": 20.0, "n": 2}


def test_roteiro_soma_roteiro_e_plano_de_midia():
    g = agregar([
        _resumo(1, etapas={"roteiro": 10.0, "plano_midia": 5.0, "audio": 7.0, "preparacao": 1.0}),
        _resumo(2, etapas={"roteiro": 20.0}),
        _resumo(3, etapas={"audio": 9.0}),
    ])[0]
    assert g["etapas"]["roteiro"] == {"mediana": 17.5, "n": 2}
    assert g["etapas"]["audio"] == {"mediana": 8.0, "n": 2}
    assert g["etapas"]["imagens"] == {"mediana": None, "n": 0}
    assert g["etapas_tabela"]["plano_midia"] == {"mediana": 5.0, "n": 1}
    assert g["etapas_tabela"]["preparacao"] == {"mediana": 1.0, "n": 1}
    assert set(g["etapas_tabela"]) == set(ETAPAS)


def test_notas_por_dimensao_com_por_video():
    g = agregar([
        _resumo(1, rodadas=2, notas=[{"dimensoes": ["story", "retention"], "secao": None},
                                    {"dimensoes": ["story"], "secao": "Gancho"}]),
        _resumo(2, rodadas=1, notas=[{"dimensoes": ["story"], "secao": None}]),
        _resumo(3, rodadas=0, notas=[]),
        _resumo(4, rodadas=None, notas=None),
    ])[0]
    assert g["notas"]["story"] == {"total": 3, "por_video": 1.5}
    assert g["notas"]["retention"] == {"total": 1, "por_video": 0.5}
    assert g["notas"]["canal"] == {"total": 0, "por_video": 0.0}


def test_tokens_e_rodadas_ignoram_none():
    g = agregar([_resumo(1, entrada=None, saida=None, rodadas=None), _resumo(2, entrada=10, saida=5, rodadas=3)])[0]
    assert g["tokens"] == {"mediana": 15, "n": 1}
    assert g["rodadas"] == {"mediana": 3, "n": 1}


def test_grupos_por_fluxo_versao_formato_e_ordem_por_gerados():
    gs = agregar([
        _resumo(1, fluxo="a"), _resumo(2, fluxo="b"), _resumo(3, fluxo="b"),
        _resumo(4, fluxo="b", formato="short"),
    ])
    assert [(g["fluxo_id"], g["formato"], g["gerados"]) for g in gs] == [
        ("b", "longo", 2), ("a", "longo", 1), ("b", "short", 1)]


def test_pontos_do_mais_antigo_ao_mais_novo():
    g = agregar([_resumo(3), _resumo(1, status="failed", falha="x", falha_etapa="audio"), _resumo(2)])[0]
    assert [p["run_id"] for p in g["pontos"]] == ["r1", "r2", "r3"]
    p = g["pontos"][0]
    assert p["status"] == "failed" and p["falha_codigo"] == "x" and p["falha_etapa"] == "audio"
    assert p["tokens"] == 150 and p["tema"] == "tema 1" and p["minutos_maquina"] == 60.0
