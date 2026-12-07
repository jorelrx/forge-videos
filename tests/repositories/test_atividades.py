from __future__ import annotations

from datetime import UTC, datetime

import pytest

from forge.domain.atividade import Marco
from forge.repositories import migrations
from forge.repositories.atividades import AtividadesRepository
from forge.repositories.connection import Database
from forge.repositories.migrations import LATEST_SCHEMA_VERSION
from forge.repositories.schema import init_db
from forge.services.atividades import registrar


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "a.db")
    init_db(db)
    return db


def _quando(dia=4, hora=12, minuto=0):
    return datetime(2026, 12, dia, hora, minuto, tzinfo=UTC)


def _m(tipo, ident, canal="UC1", quando=None, **k):
    return Marco(tipo, ident, canal, "Marco", quando or _quando(), **k)


def test_listar_ordena_por_tempo_e_pagina_pelo_par(db):
    # retroativo inserido DEPOIS (id maior) com data mais antiga: a ordem é a do tempo, não a do id
    for ident, hora in (("a", 12), ("b", 13), ("c", 10)):
        registrar(db, Marco("mente.ativada", ident, "UC1", "Mente ativada", datetime(2026, 12, 4, hora, tzinfo=UTC)))
    repo = AtividadesRepository(db)
    assert [i["chave"][-1] for i in repo.listar("UC1")] == ["b", "a", "c"]
    primeira = repo.listar("UC1", limite=2)
    assert [i["chave"][-1] for i in repo.listar("UC1", antes=primeira[-1]["id"])] == ["c"]
    assert [i["chave"][-1] for i in repo.listar("UC1", depois=primeira[0]["id"])] == ["c"]  # id maior que o de "b"


def test_depois_traz_os_mais_antigos_primeiro_sem_perder_os_do_meio(db):
    for n, ident in enumerate("abcdefg"):
        registrar(db, _m("mente.ativada", ident, quando=_quando(hora=8 + n)))
    repo = AtividadesRepository(db)
    base = repo.listar("UC1", limite=7)[-1]["id"]  # id de "a"
    primeira = repo.listar("UC1", depois=base, limite=2)
    assert [i["chave"][-1] for i in primeira] == ["c", "b"]  # os dois mais antigos, do mais novo ao mais antigo
    segunda = repo.listar("UC1", depois=max(i["id"] for i in primeira), limite=2)
    assert [i["chave"][-1] for i in segunda] == ["e", "d"]


def test_antes_com_mesmo_instante_desempata_por_id_sem_repetir_nem_pular(db):
    for ident in "abcde":
        registrar(db, _m("mente.ativada", ident, quando=_quando(hora=9)))
    registrar(db, _m("mente.ativada", "f", quando=_quando(hora=8)))
    repo = AtividadesRepository(db)
    vistos, cursor = [], None
    while True:
        pagina = repo.listar("UC1", limite=2, antes=cursor)
        vistos += [i["chave"][-1] for i in pagina]
        if len(pagina) < 2:
            break
        cursor = pagina[-1]["id"]
    assert vistos == ["e", "d", "c", "b", "a", "f"]


def test_listar_devolve_detalhe_lido(db):
    registrar(db, _m("mente.ativada", "a", detalhe={"x": 1}))
    item = AtividadesRepository(db).listar("UC1")[0]
    assert item["detalhe"] == {"x": 1} and "detalhe_json" not in item


def test_filtros_de_categoria_ator_periodo_e_canal(db):
    registrar(db, _m("video.criado", "a", ator="criador", quando=_quando(3, 10)))      # producao
    registrar(db, _m("video.criado", "b", ator="mente", quando=_quando(4, 10)))        # producao
    registrar(db, _m("fluxo.criado", "c", ator="mente", quando=_quando(4, 11)))        # fluxo
    registrar(db, _m("licao.registrada", "d", ator="mente", quando=_quando(4, 12)))    # estudo
    registrar(db, _m("mente.ativada", "e", ator="criador", quando=_quando(4, 13)))     # mente
    registrar(db, _m("video.criado", "x", canal="UC2", ator="mente", quando=_quando(4, 10)))
    repo = AtividadesRepository(db)

    def chaves(**k):
        return {i["chave"] for i in repo.listar("UC1", **k)}

    assert len(repo.listar("UC1")) == 5
    assert chaves(categorias=("fluxo", "estudo")) == {"fluxo.criado:c", "licao.registrada:d"}
    assert chaves(categorias=("producao",)) == {"video.criado:a", "video.criado:b"}
    assert chaves(ator="criador") == {"video.criado:a", "mente.ativada:e"}
    assert chaves(ator="mente", categorias=("producao",)) == {"video.criado:b"}
    # `de` inclusivo, `ate` exclusivo
    assert chaves(de=_quando(4, 10), ate=_quando(4, 12)) == {"video.criado:b", "fluxo.criado:c"}
    assert chaves(de=_quando(4, 0)) == {"video.criado:b", "fluxo.criado:c", "licao.registrada:d", "mente.ativada:e"}
    assert all(i["canal_id"] == "UC1" for i in repo.listar("UC1"))
    assert [i["chave"] for i in repo.listar("UC2")] == ["video.criado:x"]


def test_antes_de_outro_canal_ou_inexistente_devolve_vazio(db):
    registrar(db, _m("mente.ativada", "a"))
    registrar(db, _m("mente.ativada", "z", canal="UC2"))
    repo = AtividadesRepository(db)
    de_uc2 = repo.listar("UC2")[0]["id"]
    assert repo.listar("UC1", antes=de_uc2) == []
    assert repo.listar("UC1", antes=9999) == []


def _run(conn, run_id, status, created_at, canal="UC1", somente_leitura=0):
    conn.execute(
        "INSERT INTO videos (id, tema, created_at, updated_at) VALUES (?, 't', 'x', 'x')", ("v-" + run_id,)
    )
    pos = conn.execute("SELECT COALESCE(MAX(queue_position), 0) + 1 FROM runs").fetchone()[0]
    conn.execute(
        "INSERT INTO runs (id, video_id, status, priority, queue_position, config_snapshot_json, "
        "workflow_version, git_commit, created_at, canal_id, is_read_only) "
        "VALUES (?, ?, ?, 50, ?, '{}', 1, 't', ?, ?, ?)",
        (run_id, "v-" + run_id, status, pos, created_at, canal, somente_leitura),
    )


def test_execucoes_do_periodo_ignora_importadas_e_estados_abertos(db):
    with db.transaction(immediate=True) as conn:
        _run(conn, "r1", "completed", "2026-12-04T03:00:00+00:00")           # sem microssegundos
        _run(conn, "r2", "failed", "2026-12-04T05:00:00.123456+00:00")
        _run(conn, "r3", "queued", "2026-12-04T06:00:00+00:00")
        _run(conn, "r4", "completed", "2026-12-04T07:00:00+00:00", somente_leitura=1)
        _run(conn, "r5", "completed", "2026-12-04T08:00:00+00:00", canal="UC2")
        _run(conn, "r6", "completed", "2026-12-03T23:59:59+00:00")           # antes do período
        _run(conn, "r7", "completed", "2026-12-05T00:00:00+00:00")           # `ate` exclusivo
    repo = AtividadesRepository(db)
    achadas = repo.execucoes_do_periodo("UC1", _quando(4, 0), _quando(5, 0))
    assert achadas == [
        (datetime(2026, 12, 4, 3, tzinfo=UTC), "completed"),
        (datetime(2026, 12, 4, 5, 0, 0, 123456, tzinfo=UTC), "failed"),
    ]


def test_contagem_por_tipo(db):
    registrar(db, _m("video.criado", "a", quando=_quando(4, 10)))
    registrar(db, _m("fluxo.criado", "b", quando=_quando(4, 11)))
    registrar(db, _m("video.criado", "c", quando=_quando(5, 10)))
    registrar(db, _m("video.criado", "d", canal="UC2", quando=_quando(4, 10)))
    achadas = AtividadesRepository(db).contagem_por_tipo("UC1", _quando(4, 0), _quando(5, 0))
    assert sorted(achadas) == [
        ("2026-12-04T10:00:00.000000+00:00", "video.criado"),
        ("2026-12-04T11:00:00.000000+00:00", "fluxo.criado"),
    ]


def test_migracao_de_versao_antiga_cria_o_diario(db):
    with db.transaction(immediate=True) as conn:
        conn.execute("DROP TABLE atividades")
        conn.execute("DROP TABLE atividades_retroativas")
        conn.execute("DROP TABLE producao_runs")
        for _t in ("metricas_video_dia", "retencao_video", "trafego_video", "videos_coleta", "reporting_jobs", "configuracao_modelos", "mente_canal_agenda_tentativas", "mente_canal_indicacoes", "mente_canal_familias"):
            conn.execute(f"DROP TABLE {_t}")
        conn.execute("ALTER TABLE mentes_canal DROP COLUMN agenda_ligada")
        for _c in ("views_engajadas", "minutos", "duracao_media_s", "curtidas", "comentarios",
                   "compartilhamentos", "inscritos_ganhos", "inscritos_perdidos"):
            conn.execute(f"ALTER TABLE mente_canal_janelas DROP COLUMN {_c}")
        conn.execute("ALTER TABLE mente_canal_fluxo_versoes DROP COLUMN metrica_alvo")
        for _i in ("idx_mente_canal_agente_unico", "idx_mente_canal_sessoes_fila"):
            conn.execute(f"DROP INDEX {_i}")
        conn.execute("DROP TABLE mente_canal_agentes")
        for _c in ("provider", "preco_entrada_usd_mtok", "preco_saida_usd_mtok",
                   "enfileirada_em", "prioridade", "ordem_fila", "resultado"):
            conn.execute(f"ALTER TABLE mente_canal_sessoes DROP COLUMN {_c}")
        conn.execute("UPDATE schema_version SET version = 16")
    assert migrations.migrate(db) == LATEST_SCHEMA_VERSION
    with db.connection() as conn:
        tabelas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert conn.execute("SELECT version FROM schema_version").fetchone()[0] == LATEST_SCHEMA_VERSION
    assert {"atividades", "atividades_retroativas"} <= tabelas
