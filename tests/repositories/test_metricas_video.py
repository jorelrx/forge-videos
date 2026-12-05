from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from forge.repositories.connection import Database
from forge.repositories.metricas_video import MetricasVideoRepository
from forge.repositories.migrations import LATEST_SCHEMA_VERSION
from forge.repositories.schema import init_db

AGORA = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
OUTRA = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


@pytest.fixture
def repo(tmp_path):
    db = Database(tmp_path / "m.db")
    init_db(db)
    return MetricasVideoRepository(db), db


def test_versao_19_e_tabelas_novas(repo):
    _, db = repo
    assert LATEST_SCHEMA_VERSION == 19
    with db.connection() as conn:
        tabelas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        colunas = {r[1] for r in conn.execute("PRAGMA table_info(mente_canal_janelas)")}
    assert {"metricas_video_dia", "retencao_video", "trafego_video", "videos_coleta", "reporting_jobs"} <= tabelas
    assert {"views_engajadas", "minutos", "duracao_media_s", "curtidas", "comentarios", "compartilhamentos",
            "inscritos_ganhos", "inscritos_perdidos"} <= colunas


def test_gravar_dias_e_upsert_nao_duplica(repo):
    r, db = repo
    linhas = [{"dia": "2026-11-25", "views": 88, "views_engajadas": 26, "minutos": 15, "duracao_media": 32,
               "percentual_assistido": 70.11, "curtidas": 3, "comentarios": 0, "compartilhamentos": 0,
               "inscritos_ganhos": 1, "inscritos_perdidos": 0},
              {"dia": "2026-11-26", "views": 9}]
    with db.transaction(immediate=True) as conn:
        r.gravar_dias(conn, "UC1", "v1", linhas, AGORA)
    with db.transaction(immediate=True) as conn:
        r.gravar_dias(conn, "UC1", "v1", [{"dia": "2026-11-25", "views": 90}], OUTRA)
    dias = r.dias("UC1", "v1")
    assert [d["dia"] for d in dias] == ["2026-11-25", "2026-11-26"]
    assert dias[0]["views"] == 90 and dias[0]["views_engajadas"] == 26 and dias[0]["duracao_media_s"] == 32
    assert dias[1]["views"] == 9
    assert [d["dia"] for d in r.dias("UC1", "v1", date(2026, 11, 26), date(2026, 11, 30))] == ["2026-11-26"]
    assert r.dias("UC1", "outro") == []


def test_retencao_e_trafego_sao_substituidos(repo):
    r, db = repo
    with db.transaction(immediate=True) as conn:
        r.gravar_retencao(conn, "UC1", "v1", [{"posicao": 0.01, "proporcao": 1.3, "relativa": 0.6},
                                              {"posicao": 0.02, "proporcao": 1.2, "relativa": None}], AGORA)
        r.gravar_trafego(conn, "UC1", "v1", [{"origem": "SHORTS", "views": 94, "minutos": 16},
                                             {"origem": "YT_SEARCH", "views": 2, "minutos": 0}],
                         date(2026, 11, 25), date(2026, 12, 2), AGORA)
    with db.transaction(immediate=True) as conn:
        r.gravar_retencao(conn, "UC1", "v1", [{"posicao": 0.5, "proporcao": 0.4, "relativa": 0.3}], OUTRA)
        r.gravar_trafego(conn, "UC1", "v1", [{"origem": "SHORTS", "views": 100, "minutos": 20}],
                         date(2026, 11, 25), date(2026, 12, 3), OUTRA)
    ret = r.retencao("UC1", "v1")
    assert [(p["ponto"], p["proporcao"], p["relativa"]) for p in ret] == [(50, 0.4, 0.3)]
    tr = r.trafego("UC1", "v1")
    assert len(tr) == 1 and tr[0]["origem"] == "SHORTS" and tr[0]["views"] == 100
    assert tr[0]["inicio"] == "2026-11-25" and tr[0]["fim"] == "2026-12-03"


def test_marcar_coleta_parcial_preserva_o_resto(repo):
    r, db = repo
    with db.transaction(immediate=True) as conn:
        r.marcar_coleta(conn, "UC1", "v1", dias_lidos_ate="2026-12-02", coletado_em="2026-12-05T00:00:00+00:00")
    with db.transaction(immediate=True) as conn:
        r.marcar_coleta(conn, "UC1", "v1", retencao_abertura=0.8)
    c = r.coleta("UC1")["v1"]
    assert c["dias_lidos_ate"] == "2026-12-02" and c["retencao_abertura"] == 0.8
    assert c["coletado_em"] == "2026-12-05T00:00:00+00:00" and c["trafego_lido_em"] is None
    assert r.coleta("UC2") == {}
    with pytest.raises(ValueError):
        with db.transaction(immediate=True) as conn:
            r.marcar_coleta(conn, "UC1", "v1", inexistente=1)


def test_listas_vazias_mantem_o_gravado(repo):
    r, db = repo
    with db.transaction(immediate=True) as conn:
        r.gravar_retencao(conn, "UC1", "v1", [{"posicao": 0.01, "proporcao": 1.3, "relativa": 0.6}], AGORA)
        r.gravar_trafego(conn, "UC1", "v1", [{"origem": "SHORTS", "views": 94, "minutos": 16}],
                         date(2026, 11, 25), date(2026, 12, 2), AGORA)
    with db.transaction(immediate=True) as conn:
        r.gravar_retencao(conn, "UC1", "v1", [], OUTRA)
        r.gravar_trafego(conn, "UC1", "v1", [], date(2026, 11, 25), date(2026, 12, 3), OUTRA)
    assert len(r.retencao("UC1", "v1")) == 1
    assert r.trafego("UC1", "v1")[0]["fim"] == "2026-12-02"
