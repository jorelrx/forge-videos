from __future__ import annotations

import json
import time
from datetime import UTC, datetime

import pytest
from structlog.testing import capture_logs

from forge.domain.atividade import Marco
from forge.services.atividades import dados_da_execucao, registrar, registrar_marco
from forge.services.control_plane import ControlPlaneService


def _marco(**k):
    return Marco(
        "video.criado", k.pop("id", "r1"), k.pop("canal", "UC1"), "Vídeo longo entrou na fila",
        datetime(2026, 12, 4, 12, tzinfo=UTC), **k,
    )


def test_registrar_grava_e_nao_duplica(db):
    assert registrar(db, _marco(ator="mente", run_id="r1", detalhe={"texto": "Tema"})) is True
    assert registrar(db, _marco(ator="criador")) is False
    with db.connection() as conn:
        linhas = conn.execute("SELECT * FROM atividades").fetchall()
    assert len(linhas) == 1 and linhas[0]["ator"] == "mente" and linhas[0]["categoria"] == "producao"
    assert linhas[0]["ocorrido_em"] == "2026-12-04T12:00:00.000000+00:00"
    assert json.loads(linhas[0]["detalhe_json"]) == {"texto": "Tema"}


def test_registrar_na_transacao_da_acao_nao_abre_outra_conexao(db):
    inicio = time.monotonic()
    with db.transaction(immediate=True) as conn:
        assert registrar(conn, _marco()) is True
        assert conn.execute("SELECT COUNT(*) FROM atividades").fetchone()[0] == 1
    assert time.monotonic() - inicio < 1


def test_rollback_da_acao_leva_o_marco_junto(db):
    with pytest.raises(RuntimeError):
        with db.transaction(immediate=True) as conn:
            registrar(conn, _marco())
            raise RuntimeError("acao falhou")
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM atividades").fetchone()[0] == 0


def test_erro_de_insercao_nao_derruba_nem_envenena_a_transacao(db):
    with db.transaction(immediate=True) as conn:
        conn.execute("DROP TABLE atividades")
        with capture_logs() as logs:
            assert registrar(conn, _marco()) is False
        conn.execute("CREATE TABLE prova (x)")  # a transação segue utilizável
        conn.execute("INSERT INTO prova VALUES (1)")
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM prova").fetchone()[0] == 1
    eventos = [e for e in logs if e["event"] == "atividade_nao_registrada"]
    assert len(eventos) == 1 and eventos[0]["chave"] == "video.criado:r1"


def test_erro_de_insercao_com_database_loga_e_devolve_false(db):
    with db.connection() as conn:
        conn.execute("DROP TABLE atividades")
    with capture_logs() as logs:
        assert registrar(db, _marco()) is False
    assert any(e["event"] == "atividade_nao_registrada" for e in logs)


def test_sem_canal_nao_grava(db):
    with capture_logs() as logs:
        assert registrar(db, _marco(canal=None)) is False
    assert any(e["event"] == "atividade_sem_canal" and e["log_level"] == "debug" for e in logs)
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM atividades").fetchone()[0] == 0


def _enfileirar(db, *, canal, snapshot=None):
    with db.transaction(immediate=True) as conn:
        _, run = ControlPlaneService.enfileirar(
            conn, tema="Tema", tese=None, priority=50, config_snapshot=snapshot or {},
            workflow_version=1, git_commit="x", canal_id=canal,
        )
    return run.id


def test_dados_da_execucao(db):
    run_id = _enfileirar(db, canal="UC1", snapshot={"formato": "short"})
    with db.connection() as conn:
        dados = dados_da_execucao(conn, run_id)
    assert dados.canal_id == "UC1" and dados.tema == "Tema" and dados.snapshot == {"formato": "short"}
    assert dados.somente_leitura is False and dados.created_at.tzinfo is not None
    assert dados.started_at is None and dados.finished_at is None

    sem_canal = _enfileirar(db, canal=None)
    with db.connection() as conn:
        assert dados_da_execucao(conn, sem_canal).canal_id is None

        conn.execute("UPDATE runs SET is_read_only = 1 WHERE id = ?", (run_id,))
        assert dados_da_execucao(conn, run_id).somente_leitura is True

        conn.execute(
            "UPDATE runs SET created_at = '2026-12-04T03:00:00+00:00', finished_at = NULL WHERE id = ?",
            (run_id,),
        )
        assert dados_da_execucao(conn, run_id).created_at == datetime(2026, 12, 4, 3, tzinfo=UTC)

        conn.execute("UPDATE runs SET finished_at = '2026-12-04T04:00:00Z' WHERE id = ?", (run_id,))
        assert dados_da_execucao(conn, run_id).finished_at == datetime(2026, 12, 4, 4, tzinfo=UTC)

        assert dados_da_execucao(conn, "inexistente") is None


def test_detalhe_com_tipo_nao_serializavel_vira_texto(db):
    quando = datetime(2026, 12, 4, 12, tzinfo=UTC)
    with db.transaction(immediate=True) as conn:
        assert registrar(conn, _marco(detalhe={"quando": quando})) is True
    with db.connection() as conn:
        linha = conn.execute("SELECT detalhe_json FROM atividades").fetchone()
    assert json.loads(linha["detalhe_json"]) == {"quando": str(quando)}


def test_detalhe_circular_nao_derruba_nem_deixa_savepoint_aberto(db):
    circular: dict = {}
    circular["si"] = circular
    with db.transaction(immediate=True) as conn:
        with capture_logs() as logs:
            assert registrar(conn, _marco(detalhe=circular)) is False
        conn.execute("CREATE TABLE prova (x)")
        conn.execute("INSERT INTO prova VALUES (1)")
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM prova").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM atividades").fetchone()[0] == 0
    eventos = [e for e in logs if e["event"] == "atividade_nao_registrada"]
    assert len(eventos) == 1 and eventos[0]["chave"] == "video.criado:r1"


def _run_com(db, rid, created_at="2026-12-04T12:00:00+00:00", snapshot="{}"):
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT OR IGNORE INTO videos (id, tema, created_at, updated_at) VALUES ('vi','T','x','x')")
        conn.execute(
            "INSERT INTO runs (id, video_id, status, priority, queue_position, config_snapshot_json, "
            "workflow_version, git_commit, created_at) VALUES (?, 'vi', 'completed', 50, 1, ?, 1, 'g', ?)",
            (rid, snapshot, created_at),
        )


@pytest.mark.parametrize("campos", [{"created_at": "x"}, {"snapshot": "{ilegivel"}])
def test_dados_da_execucao_ilegivel_devolve_none_e_loga(db, campos):
    _run_com(db, "ruim", **campos)
    with db.connection() as conn, capture_logs() as logs:
        assert dados_da_execucao(conn, "ruim") is None
    [aviso] = [e for e in logs if e["event"] == "atividade_execucao_ilegivel"]
    assert aviso["run_id"] == "ruim" and aviso["log_level"] == "warning" and aviso["erro"]


def _construtor_que_levanta():
    raise ValueError("titulo vazio")


def test_registrar_marco_construtor_que_levanta_loga_e_a_transacao_segue(db):
    with db.transaction(immediate=True) as conn:
        with capture_logs() as logs:
            assert registrar_marco(conn, _construtor_que_levanta) is False
        conn.execute("CREATE TABLE prova (x)")
        conn.execute("INSERT INTO prova VALUES (1)")
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM prova").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM atividades").fetchone()[0] == 0
    eventos = [e for e in logs if e["event"] == "atividade_nao_registrada"]
    assert len(eventos) == 1
    assert "titulo vazio" in eventos[0]["erro"]
    assert eventos[0]["construtor"].endswith("_construtor_que_levanta")


def test_registrar_marco_construtor_none_nao_grava_nem_loga(db):
    with capture_logs() as logs:
        assert registrar_marco(db, lambda: None) is False
    assert not [e for e in logs if e["event"] == "atividade_nao_registrada"]
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM atividades").fetchone()[0] == 0


def test_registrar_marco_normal_igual_a_registrar(db):
    assert registrar_marco(db, lambda: _marco(ator="mente")) is True
    assert registrar_marco(db, lambda: _marco(ator="criador")) is False
    with db.transaction(immediate=True) as conn:
        assert registrar_marco(conn, lambda: _marco(id="r2")) is True
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM atividades").fetchone()[0] == 2
