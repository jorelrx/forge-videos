from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

import pytest

from forge.domain.operacao import RunStatus
from forge.repositories.connection import Database
from forge.repositories.operacao import OperacaoRepository
from forge.repositories.migrations import migrate, LATEST_SCHEMA_VERSION
from forge.domain.operacao import StageName
from forge.services.control_plane import ControlPlaneService, HistoricoSomenteLeitura


SCHEMA_V1_SQL = """
    CREATE TABLE IF NOT EXISTS schema_version (
        id INTEGER PRIMARY KEY CHECK(id = 1),
        version INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS videos (
        id TEXT PRIMARY KEY,
        tema TEXT NOT NULL CHECK(length(trim(tema)) > 0),
        tese TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS runs (
        id TEXT PRIMARY KEY,
        video_id TEXT NOT NULL REFERENCES videos(id),
        status TEXT NOT NULL,
        priority INTEGER NOT NULL CHECK(priority BETWEEN 0 AND 100),
        queue_position INTEGER NOT NULL CHECK(queue_position >= 1),
        config_snapshot_json TEXT NOT NULL,
        workflow_version INTEGER NOT NULL CHECK(workflow_version >= 1),
        git_commit TEXT NOT NULL,
        lease_owner TEXT,
        lease_expires_at TEXT,
        pause_requested_at TEXT,
        created_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT,
        failure_code TEXT,
        failure_message TEXT
    );
    CREATE TABLE IF NOT EXISTS stage_runs (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL REFERENCES runs(id),
        stage TEXT NOT NULL,
        attempt INTEGER NOT NULL CHECK(attempt >= 1),
        status TEXT NOT NULL,
        current_items INTEGER NOT NULL DEFAULT 0 CHECK(current_items >= 0),
        total_items INTEGER NOT NULL DEFAULT 0 CHECK(total_items >= 0),
        progress REAL NOT NULL DEFAULT 0 CHECK(progress BETWEEN 0 AND 1),
        gate_status TEXT,
        input_hash TEXT,
        created_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT,
        failure_code TEXT,
        failure_message TEXT,
        UNIQUE(run_id, id),
        UNIQUE(run_id, stage, attempt)
    );
    CREATE TABLE IF NOT EXISTS work_items (
        id TEXT PRIMARY KEY,
        stage_run_id TEXT NOT NULL REFERENCES stage_runs(id),
        item_key TEXT NOT NULL,
        status TEXT NOT NULL,
        input_json TEXT NOT NULL,
        input_hash TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts >= 0),
        duration_ms INTEGER CHECK(duration_ms >= 0),
        failure_code TEXT,
        failure_message TEXT,
        UNIQUE(stage_run_id, id),
        UNIQUE(stage_run_id, item_key)
    );
    CREATE TABLE IF NOT EXISTS artifacts (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL REFERENCES runs(id),
        stage_run_id TEXT REFERENCES stage_runs(id),
        work_item_id TEXT REFERENCES work_items(id),
        kind TEXT NOT NULL,
        relative_path TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        size_bytes INTEGER NOT NULL CHECK(size_bytes >= 0),
        mime_type TEXT NOT NULL,
        metadata_json TEXT NOT NULL,
        is_current INTEGER NOT NULL DEFAULT 1 CHECK(is_current IN (0, 1)),
        created_at TEXT NOT NULL,
        FOREIGN KEY (run_id, stage_run_id) REFERENCES stage_runs(run_id, id),
        FOREIGN KEY (stage_run_id, work_item_id) REFERENCES work_items(stage_run_id, id)
    );
    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT REFERENCES runs(id),
        stage_run_id TEXT REFERENCES stage_runs(id),
        work_item_id TEXT REFERENCES work_items(id),
        kind TEXT NOT NULL,
        level TEXT NOT NULL,
        message TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        CHECK(stage_run_id IS NULL OR run_id IS NOT NULL),
        CHECK(work_item_id IS NULL OR (stage_run_id IS NOT NULL AND run_id IS NOT NULL)),
        FOREIGN KEY (run_id, stage_run_id) REFERENCES stage_runs(run_id, id),
        FOREIGN KEY (stage_run_id, work_item_id) REFERENCES work_items(stage_run_id, id)
    );
    CREATE TABLE IF NOT EXISTS commands (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL REFERENCES runs(id),
        type TEXT NOT NULL,
        stage TEXT,
        idempotency_key TEXT NOT NULL,
        status TEXT NOT NULL,
        result_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        applied_at TEXT,
        UNIQUE(run_id, idempotency_key)
    );
"""


@pytest.fixture
def v1_db(tmp_path):
    db = Database(tmp_path / "forge.db")
    with db.transaction(immediate=True) as conn:
        for stmt in SCHEMA_V1_SQL.split(";"):
            stmt = stmt.strip()
            if stmt:
                conn.execute(stmt)
        conn.execute("INSERT INTO schema_version (id, version) VALUES (1, 1)")
        conn.execute(
            "INSERT INTO videos (id, tema, created_at, updated_at) VALUES (?, ?, ?, ?)",
            ("video-1", "Tema", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"),
        )
        conn.execute(
            "INSERT INTO runs (id, video_id, status, priority, queue_position, "
            "config_snapshot_json, workflow_version, git_commit, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "run-1",
                "video-1",
                "queued",
                50,
                1,
                "{}",
                1,
                "abc123",
                "2026-01-01T00:00:00+00:00",
            ),
        )
    return db


def test_migrate_preserves_existing_run_and_adds_read_only(v1_db):
    assert migrate(v1_db) == LATEST_SCHEMA_VERSION
    assert migrate(v1_db) == LATEST_SCHEMA_VERSION

    with v1_db.connection() as conn:
        row = conn.execute("SELECT id, is_read_only FROM runs WHERE id = ?", ("run-1",)).fetchone()
    assert dict(row) == {"id": "run-1", "is_read_only": 0}


def test_read_only_run_cannot_pause_resume_or_retry(v1_db):
    migrate(v1_db)

    db = v1_db
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "UPDATE runs SET status = ?, is_read_only = 1 WHERE id = ?",
            (RunStatus.COMPLETED.value, "run-1"),
        )

    service = ControlPlaneService(db)
    with pytest.raises(HistoricoSomenteLeitura):
        service.request_pause("run-1", idempotency_key="pause-legacy")
    with pytest.raises(HistoricoSomenteLeitura):
        service.request_resume("run-1", idempotency_key="resume-legacy")
    with pytest.raises(HistoricoSomenteLeitura):
        service.request_retry_stage("run-1", StageName.ROTEIRO, idempotency_key="retry-legacy")

def test_migrate_v3_preserva_artefato_e_fluxo_sem_atribuir_canal(v1_db):
    from forge.repositories.migrations import MIGRATIONS

    with v1_db.transaction(immediate=True) as conn:
        MIGRATIONS[1](conn)
        MIGRATIONS[2](conn)
        conn.execute("UPDATE schema_version SET version=3")
        conn.execute("INSERT INTO fluxos_geracao VALUES ('f','Nome','Descrição','Instruções')")
        conn.execute("""INSERT INTO artifacts(id,run_id,kind,relative_path,sha256,size_bytes,
                        mime_type,metadata_json,created_at) VALUES
                        ('a','run-1','video','final.mp4','abc',1,'video/mp4','{}','2026-01-01')""")
    assert migrate(v1_db) == LATEST_SCHEMA_VERSION
    with v1_db.connection() as conn:
        assert conn.execute("SELECT relative_path FROM artifacts WHERE id='a'").fetchone()[0] == "final.mp4"
        assert conn.execute("SELECT nome FROM fluxos_geracao WHERE id='f'").fetchone()[0] == "Nome"
        assert conn.execute("SELECT id FROM runs").fetchone()[0] == "run-1"
        assert conn.execute("SELECT count(*) FROM acesso_canais").fetchone()[0] == 0


def test_v21_cria_tabela_e_colunas_da_sessao(v1_db):
    migrate(v1_db)
    with v1_db.connection() as conn:
        tabelas = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        colunas = {r["name"] for r in conn.execute("PRAGMA table_info(mente_canal_sessoes)")}
        cfg = {r["name"] for r in conn.execute("PRAGMA table_info(configuracao_modelos)")}
    assert "configuracao_modelos" in tabelas
    assert {"provider", "preco_entrada_usd_mtok", "preco_saida_usd_mtok"} <= colunas
    assert {"escopo", "provider", "modelo", "atualizado_por", "atualizado_em"} <= cfg


def _desfazer_v25(conn) -> None:
    conn.execute("DROP TABLE mente_canal_agenda_tentativas")
    conn.execute("ALTER TABLE mentes_canal DROP COLUMN agenda_ligada")


def _desfazer_v24(conn) -> None:
    _desfazer_v25(conn)
    conn.execute("DROP TABLE mente_canal_indicacoes")


def _desfazer_v23(conn) -> None:
    _desfazer_v24(conn)
    conn.execute("DROP INDEX idx_mente_canal_agente_unico")
    conn.execute("DROP INDEX idx_mente_canal_sessoes_fila")
    conn.execute("DROP TABLE mente_canal_agentes")
    for coluna in ("enfileirada_em", "prioridade", "ordem_fila", "resultado"):
        conn.execute(f"ALTER TABLE mente_canal_sessoes DROP COLUMN {coluna}")


def test_migracao_v23_cria_fila_e_semeia_marcas(tmp_path):
    db = Database(tmp_path / "v22.db")
    migrate(db)
    with db.transaction(immediate=True) as conn:
        _desfazer_v23(conn)
        conn.execute("UPDATE schema_version SET version = 22")
        conn.execute(
            "INSERT INTO mentes_canal (canal_id, dono, ativa, pausada, ultimo_ciclo_diario, criada_em) "
            "VALUES ('UC1', 'p', 1, 0, '2026-12-07', '2026-12-01T00:00:00+00:00'), "
            "('UC2', 'p', 0, 0, NULL, '2026-12-01T00:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO mente_canal_sessoes (id, canal_id, tipo, estado, modelo, iniciada_em) "
            "VALUES ('s1', 'UC1', 'conversa', 'concluida', 'm', '2026-12-06T10:00:00+00:00'), "
            "('s2', 'UC1', 'ciclo_diario', 'concluida', 'm', '2026-12-07T10:00:00+00:00')"
        )
    assert migrate(db) == LATEST_SCHEMA_VERSION
    with db.connection() as conn:
        marcas = {
            (r["canal_id"], r["agente"]): (r["ligado"], r["ultimo_dia"])
            for r in conn.execute("SELECT * FROM mente_canal_agentes")
        }
        colunas = {r["name"] for r in conn.execute("PRAGMA table_info(mente_canal_sessoes)")}
        indices = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        prioridades = dict(conn.execute("SELECT id, prioridade FROM mente_canal_sessoes").fetchall())
    agentes = ("produtor", "shorts", "estudos", "experimentos", "analista")
    assert marcas == {
        **{("UC1", a): (1, "2026-12-07") for a in agentes},
        **{("UC2", a): (1, None) for a in agentes},
    }
    assert {"enfileirada_em", "prioridade", "ordem_fila", "resultado"} <= colunas
    assert {"idx_mente_canal_sessoes_fila", "idx_mente_canal_agente_unico"} <= indices
    assert prioridades == {"s1": 0, "s2": 1}


def test_migracao_v25_agenda_desligada(tmp_path):
    assert LATEST_SCHEMA_VERSION == 25
    db = Database(tmp_path / "v24.db")
    migrate(db)
    with db.transaction(immediate=True) as conn:
        conn.execute("DROP TABLE mente_canal_agenda_tentativas")
        conn.execute("ALTER TABLE mentes_canal DROP COLUMN agenda_ligada")
        conn.execute("UPDATE schema_version SET version = 24")
        conn.execute(
            "INSERT INTO mentes_canal (canal_id, dono, ativa, pausada, criada_em) "
            "VALUES ('UC1', 'p', 1, 0, '2026-12-01T00:00:00+00:00')"
        )
    assert migrate(db) == LATEST_SCHEMA_VERSION
    with db.connection() as conn:
        assert conn.execute("SELECT agenda_ligada FROM mentes_canal").fetchone()[0] == 0
        tabelas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        indices = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert "mente_canal_agenda_tentativas" in tabelas
    assert "idx_mente_canal_agenda_tentativas_canal" in indices
