import json
from datetime import UTC, datetime, timedelta

import pytest

from forge.repositories.connection import Database
from forge.repositories.mente_canal import MenteRepository
from forge.repositories.mente_canal_agenda import AgendaRepository
from forge.repositories.schema import init_db

C = "UC1"


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "f.db")
    init_db(db)
    return db


@pytest.fixture
def repo(db):
    MenteRepository(db).ativar(C, "dono")
    return AgendaRepository(db)


def _eventos(db, acao):
    with db.connection() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM mente_canal_eventos WHERE acao=? ORDER BY id", (acao,))]


def test_ligar_grava_evento_com_conta_e_previa(db, repo):
    assert repo.ligar(C, True, "dono", previa=["r1", "r2"]) is True
    ev = _eventos(db, "agenda_ligada")
    assert len(ev) == 1 and ev[0]["conta_id"] == "dono"
    assert json.loads(ev[0]["detalhe"]) == {"previa": ["r1", "r2"]}
    assert MenteRepository(db).estado(C).agenda_ligada is True
    assert repo.ligar(C, True, "dono") is False
    assert len(_eventos(db, "agenda_ligada")) == 1
    assert repo.ligar(C, False, "outra") is True
    ev = _eventos(db, "agenda_desligada")
    assert len(ev) == 1 and ev[0]["conta_id"] == "outra" and ev[0]["detalhe"] is None
    assert MenteRepository(db).estado(C).agenda_ligada is False


def test_ligar_sem_previa_grava_lista_vazia(db, repo):
    repo.ligar(C, True, "dono")
    assert json.loads(_eventos(db, "agenda_ligada")[0]["detalhe"]) == {"previa": []}


def test_ligar_sem_mente_keyerror(db):
    with pytest.raises(KeyError):
        AgendaRepository(db).ligar("UCX", True, "dono")


def _com_run(db, run_id):
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT INTO videos (id, tema, created_at, updated_at) VALUES (?, 't', 'x', 'x')",
            ("v-" + run_id,),
        )
        pos = conn.execute("SELECT COALESCE(MAX(queue_position), 0) + 1 FROM runs").fetchone()[0]
        conn.execute(
            "INSERT INTO runs (id, video_id, status, priority, queue_position, config_snapshot_json, "
            "workflow_version, git_commit, created_at, canal_id) "
            "VALUES (?, ?, 'completed', 50, ?, '{}', 1, 't', 'x', ?)",
            (run_id, "v-" + run_id, pos, C),
        )


T0 = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)


def test_tentativa_upsert_conta_e_limpa_codigo(db, repo):
    _com_run(db, "r1")
    repo.registrar_tentativa(C, "r1", titulo="T", publicar_em=T0 + timedelta(days=1), quando=T0,
                             codigo="reconectar", mensagem="x")
    repo.registrar_tentativa(C, "r1", titulo="T2", publicar_em=None, quando=T0 + timedelta(hours=2))
    t = repo.tentativas(C)["r1"]
    assert t["tentativas"] == 2 and t["codigo"] is None and t["mensagem"] is None
    assert t["tentada_em"] == T0 + timedelta(hours=2)
    assert t["titulo"] == "T2" and t["publicar_em"] is None


def test_marcar_falha_so_na_iniciada(db, repo):
    _com_run(db, "r1")
    _com_run(db, "r2")
    repo.registrar_tentativa(C, "r1", titulo="A", publicar_em=T0, quando=T0, codigo="reconectar")
    repo.registrar_tentativa(C, "r2", titulo="B", publicar_em=T0, quando=T0)
    repo.marcar_falha("r1", "youtube_erro", "m")
    repo.marcar_falha("r2", "youtube_erro", "m")
    t = repo.tentativas(C)
    assert t["r1"]["codigo"] == "reconectar"
    assert t["r2"]["codigo"] == "youtube_erro" and t["r2"]["mensagem"] == "m"
    assert t["r2"]["tentada_em"] == T0


def test_ultima_iniciada(db, repo):
    assert repo.ultima_iniciada(C) is None
    for rid in ("r1", "r2", "r3"):
        _com_run(db, rid)
    repo.registrar_tentativa(C, "r1", titulo="A", publicar_em=T0, quando=T0)
    repo.registrar_tentativa(C, "r2", titulo="B", publicar_em=T0, quando=T0 + timedelta(hours=1))
    repo.registrar_tentativa(C, "r3", titulo="C", publicar_em=T0, quando=T0 + timedelta(hours=2),
                             codigo="x")
    assert repo.ultima_iniciada(C)["run_id"] == "r2"
