from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from forge.domain.board_criativo import Pauta, RascunhoBoard
from forge.domain.mente_canal_plano import DecisaoInvalida
from forge.repositories import migrations
from forge.repositories.board_criativo import BoardRepository, aprovacoes_do_canal, aprovar_pela_mente
from forge.repositories.connection import Database
from forge.repositories.mente_canal_plano import PlanoRepository
from forge.repositories.migrations import LATEST_SCHEMA_VERSION
from forge.repositories.schema import init_db

C = "UC1"
CONTA = "conta1"
AGORA = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "p.db")
    init_db(db)
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO contas (id, nome) VALUES (?, 'n')", (CONTA,))
        conn.execute("INSERT INTO acesso_canais (conta_id, canal_id, titulo) VALUES (?, ?, 't')", (CONTA, C))
    return db


@pytest.fixture
def repo(db):
    return PlanoRepository(db)


def _run(conn, run_id):
    conn.execute(
        "INSERT INTO videos (id, tema, created_at, updated_at) VALUES (?, 't', 'x', 'x')", ("v-" + run_id,)
    )
    pos = conn.execute("SELECT COALESCE(MAX(queue_position), 0) + 1 FROM runs").fetchone()[0]
    conn.execute(
        "INSERT INTO runs (id, video_id, status, priority, queue_position, config_snapshot_json, "
        "workflow_version, git_commit, created_at, canal_id) VALUES (?, ?, 'completed', 50, ?, '{}', 1, 't', 'x', ?)",
        (run_id, "v-" + run_id, pos, C),
    )


def _pauta():
    return Pauta(tema="T", promessa="P", blocos=["b"])


def test_migracao_v14_preserva_aprovacoes(tmp_path):
    db = Database(tmp_path / "v13.db")
    migrations.migrate(db)
    with db.transaction(immediate=True) as conn:
        for t in ("mente_canal_heatmaps", "mente_canal_comentarios", "demanda_termos"):
            conn.execute(f"DROP TABLE {t}")
        conn.execute("ALTER TABLE mente_canal_transcricoes DROP COLUMN segmentos_json")
        conn.execute("DROP TABLE mente_canal_decisoes")
        conn.execute("DROP TABLE mente_canal_publicacoes")
        conn.execute("DROP TABLE aprovacoes_pauta")
        conn.execute("""CREATE TABLE aprovacoes_pauta (
            id TEXT PRIMARY KEY, conta_id TEXT NOT NULL REFERENCES contas(id), canal_id TEXT NOT NULL,
            revisao INTEGER NOT NULL, pauta TEXT NOT NULL, fluxo_id TEXT NOT NULL,
            run_id TEXT NOT NULL REFERENCES runs(id), criada_em TEXT NOT NULL,
            UNIQUE(conta_id, canal_id, revisao))""")
        conn.execute("CREATE INDEX idx_aprovacoes_pauta_run ON aprovacoes_pauta(run_id)")
        conn.execute("INSERT INTO contas (id, nome) VALUES (?, 'n')", (CONTA,))
        _run(conn, "r1")
        conn.execute("INSERT INTO aprovacoes_pauta VALUES ('a1', ?, ?, 3, '{}', 'padrao', 'r1', 'x')", (CONTA, C))
        for _t in ("atividades", "atividades_retroativas", "producao_runs", "metricas_video_dia", "retencao_video", "trafego_video", "videos_coleta", "reporting_jobs", "configuracao_modelos", "mente_canal_agenda_tentativas", "mente_canal_indicacoes", "mente_canal_familias"):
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
        conn.execute("UPDATE schema_version SET version = 13")
    assert migrations.migrate(db) == LATEST_SCHEMA_VERSION
    with db.connection() as conn:
        linha = conn.execute("SELECT * FROM aprovacoes_pauta WHERE id='a1'").fetchone()
        tabelas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert conn.execute("SELECT version FROM schema_version").fetchone()[0] == LATEST_SCHEMA_VERSION
    assert linha["origem"] == "criador" and linha["mente_sessao_id"] is None and linha["revisao"] == 3
    assert {"mente_canal_decisoes", "mente_canal_publicacoes"} <= tabelas


def test_aprovar_pela_mente_nao_toca_rascunho(db):
    board = RascunhoBoard(revisao=5, pauta=Pauta(tema="do dono", blocos=["x"]))
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO boards_criativos (conta_id, canal_id, dados) VALUES (?, ?, ?)",
                     (CONTA, C, board.model_dump_json()))
        antes = conn.execute("SELECT dados FROM boards_criativos").fetchone()[0]
    vistas = []

    def criar_run(conn, aprovacao_id):
        vistas.append((conn, aprovacao_id))
        _run(conn, "r-mente")
        return "r-mente"

    ap = aprovar_pela_mente(db, CONTA, C, _pauta(), "padrao", None, criar_run)
    assert vistas[0][0] is not None and vistas[0][1] == ap["id"]
    assert ap["origem"] == "mente" and ap["revisao"] == 0 and ap["run_id"] == "r-mente"
    with db.connection() as conn:
        assert conn.execute("SELECT dados FROM boards_criativos").fetchone()[0] == antes
    assert [a["id"] for a in aprovacoes_do_canal(db, CONTA, C)] == [ap["id"]]


def test_aprovacao_do_criador_na_revisao_0_nao_colide(db):
    def run_mente(conn, _):
        _run(conn, "rm")
        return "rm"

    mente = aprovar_pela_mente(db, CONTA, C, _pauta(), "padrao", None, run_mente)
    board = RascunhoBoard(revisao=0, pauta=_pauta(), fluxo_id="padrao")
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO boards_criativos (conta_id, canal_id, dados) VALUES (?, ?, ?)",
                     (CONTA, C, board.model_dump_json()))

    def run_criador(conn, _board, _id):
        _run(conn, "rc")
        return "rc"

    repo = BoardRepository(db, CONTA, C)
    ap, criada = repo.aprovar(0, lambda b: None, run_criador)
    assert criada and ap["id"] != mente["id"] and ap["run_id"] == "rc"
    ap2, criada2 = repo.aprovar(0, lambda b: None, run_criador)
    assert not criada2 and ap2["id"] == ap["id"]


def test_aprovar_pela_mente_sem_acesso(db):
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO contas (id, nome) VALUES ('outra', 'n')")

    def criar_run(conn, _):
        raise AssertionError("não deve chamar")

    with pytest.raises(KeyError):
        aprovar_pela_mente(db, "outra", C, _pauta(), "padrao", None, criar_run)
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM aprovacoes_pauta").fetchone()[0] == 0


def test_criar_decisao_idempotente(db, repo):
    with db.transaction(immediate=True) as conn:
        _run(conn, "r1")
    a, nova = repo.criar_decisao(C, "video", titulo="t", detalhe={"k": 1}, quando=AGORA, run_id="r1")
    b, nova2 = repo.criar_decisao(C, "video", titulo="t", detalhe={}, quando=AGORA, run_id="r1")
    assert nova and not nova2 and a["id"] == b["id"] and a["detalhe"] == {"k": 1}
    p1, n1 = repo.criar_decisao(C, "promocao", titulo="p", detalhe={}, quando=AGORA, fluxo_id="f", versao="a" * 12)
    p2, n2 = repo.criar_decisao(C, "promocao", titulo="p", detalhe={}, quando=AGORA, fluxo_id="f", versao="a" * 12)
    assert n1 and not n2 and p1["id"] == p2["id"]
    assert repo.promocao_pendente(C, "f", "a" * 12)["id"] == p1["id"]
    repo.resolver(C, p1["id"], "recusar", conta=CONTA, motivo="não", quando=AGORA)
    assert repo.promocao_pendente(C, "f", "a" * 12) is None
    p3, n3 = repo.criar_decisao(C, "promocao", titulo="p", detalhe={}, quando=AGORA, fluxo_id="f", versao="a" * 12)
    assert n3 and p3["id"] != p1["id"]


def test_resolver_grava_evento_e_conta(db, repo):
    with db.transaction(immediate=True) as conn:
        _run(conn, "r1")
    d, _ = repo.criar_decisao(C, "video", titulo="t", detalhe={}, quando=AGORA, run_id="r1")
    r = repo.resolver(C, d["id"], "recusar", conta=CONTA, motivo="fraco", quando=AGORA)
    assert r["estado"] == "recusada" and r["decidido_por"] == CONTA and r["motivo"] == "fraco"
    with pytest.raises(DecisaoInvalida):
        repo.resolver(C, d["id"], "recusar", conta=CONTA, motivo=None, quando=AGORA)
    with db.connection() as conn:
        eventos = conn.execute("SELECT * FROM mente_canal_eventos WHERE acao='decisao_recusada'").fetchall()
    assert len(eventos) == 1 and eventos[0]["conta_id"] == CONTA
    det = json.loads(eventos[0]["detalhe"])
    assert det == {"decisao_id": d["id"], "tipo": "video", "run_id": "r1", "fluxo_id": None,
                   "versao": None, "motivo": "fraco"}
    with pytest.raises(KeyError):
        repo.resolver("UC2", d["id"], "recusar", conta=CONTA, motivo=None, quando=AGORA)


def test_recusas_recentes_e_pendentes(db, repo):
    ids = []
    for i in range(3):
        with db.transaction(immediate=True) as conn:
            _run(conn, f"r{i}")
        d, _ = repo.criar_decisao(C, "video", titulo=f"t{i}", detalhe={}, quando=AGORA + timedelta(minutes=i),
                                  run_id=f"r{i}")
        ids.append(d["id"])
    assert repo.pendentes(C) == 3 and repo.pendentes("UC2") == 0
    repo.resolver(C, ids[0], "recusar", conta=CONTA, motivo="a", quando=AGORA)
    repo.resolver(C, ids[1], "aprovar", conta=CONTA, motivo=None, quando=AGORA)
    assert repo.pendentes(C) == 1
    assert [d["id"] for d in repo.recusas_recentes(C, 5)] == [ids[0]]
    assert [d["id"] for d in repo.decisoes(C)] == ids[::-1]
    assert [d["id"] for d in repo.decisoes(C, "pendente")] == [ids[2]]
    assert repo.decisao_da_run(C, "r2", "video")["id"] == ids[2]
    assert repo.decisao(C, "nada") is None


def test_publicacoes(db, repo):
    with db.transaction(immediate=True) as conn:
        _run(conn, "r1")
    repo.registrar_publicacao(C, "r1", sessao_id=None, publicar_em=AGORA, titulo="T", quando=AGORA)
    [p] = repo.publicacoes(C)
    assert p["run_id"] == "r1" and p["titulo"] == "T"
