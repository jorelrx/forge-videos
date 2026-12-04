"""Marcos de pauta e de Shorts no diário, gravados na transação da própria ação."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest

from forge.domain.board_criativo import Pauta, RascunhoBoard
from forge.domain.shorts import PropostaShort, TrechoBase
from forge.repositories.board_criativo import BoardRepository, aprovar_pela_mente
from forge.repositories.connection import Database
from forge.repositories.schema import init_db
from forge.repositories.shorts import ShortsRepository, liberar_lotes_orfaos
from forge.services.control_plane import ControlPlaneService

C = "UC1"
CONTA = "conta1"


def _agora() -> str:
    return datetime.now(UTC).isoformat()


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "a.db")
    init_db(db)
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO contas (id, nome) VALUES (?, 'n')", (CONTA,))
        conn.execute("INSERT INTO acesso_canais (conta_id, canal_id, titulo) VALUES (?, ?, 't')", (CONTA, C))
        conn.execute(
            "INSERT INTO mente_canal_sessoes (id, canal_id, tipo, estado, modelo, iniciada_em) "
            "VALUES ('sessao-9', ?, 'ciclo_diario', 'em_andamento', 'm', 'x')", (C,))
        conn.execute("INSERT INTO videos (id, tema, created_at, updated_at) VALUES ('v','Tema longo','x','x')")
        for rid in ("r1", "r2"):
            _run(conn, rid)
    return db


def _run(conn, rid, canal=C):
    conn.execute(
        "INSERT INTO runs (id, video_id, status, priority, queue_position, config_snapshot_json, "
        "workflow_version, git_commit, created_at, canal_id) VALUES (?, 'v', 'completed', 50, 1, '{}', 1, 'g', ?, ?)",
        (rid, _agora(), canal),
    )


def _proposta(n: int) -> PropostaShort:
    return PropostaShort(gancho=f"gancho {n}", ideia=f"ideia {n}",
                         trecho_base=TrechoBase(secao="Gancho", trecho=f"trecho {n}"), fontes=["l/c1"])


def _marcos(db, tipo=None):
    with db.connection() as conn:
        sql, args = "SELECT * FROM atividades", ()
        if tipo:
            sql, args = sql + " WHERE tipo=?", (tipo,)
        return conn.execute(sql + " ORDER BY id", args).fetchall()


def _pauta() -> Pauta:
    return Pauta(tema="Pauta do dono", promessa="P", blocos=["b"])


def _board(db):
    board = RascunhoBoard(revisao=0, pauta=_pauta(), fluxo_id="padrao")
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO boards_criativos (conta_id, canal_id, dados) VALUES (?, ?, ?)",
                     (CONTA, C, board.model_dump_json()))


def _criar_run_board(conn, board, aprovacao_id):
    _, run = ControlPlaneService.enfileirar(
        conn, tema=board.pauta.tema, tese=None, priority=50, config_snapshot={},
        workflow_version=1, git_commit="g", canal_id=C, conta_id=CONTA,
    )
    return run.id


# --- pauta -------------------------------------------------------------------

def test_aprovar_pauta_grava_pauta_e_video_criado_na_mesma_transacao(db):
    _board(db)
    ap, criada = BoardRepository(db, CONTA, C).aprovar(0, lambda b: None, _criar_run_board)
    assert criada
    [pauta] = _marcos(db, "pauta.aprovada")
    assert pauta["chave"] == f"pauta.aprovada:{ap['id']}"
    assert (pauta["ator"], pauta["conta_id"], pauta["run_id"], pauta["canal_id"]) == (
        "criador", CONTA, ap["run_id"], C)
    [video] = _marcos(db, "video.criado")
    assert video["run_id"] == ap["run_id"] and video["conta_id"] == CONTA


def test_aprovar_pauta_repetida_nao_duplica(db):
    _board(db)
    repo = BoardRepository(db, CONTA, C)
    repo.aprovar(0, lambda b: None, _criar_run_board)
    _, criada = repo.aprovar(0, lambda b: None, _criar_run_board)
    assert not criada
    assert len(_marcos(db, "pauta.aprovada")) == 1 and len(_marcos(db, "video.criado")) == 1


def test_tabela_ausente_nao_impede_aprovar_a_pauta(db):
    _board(db)
    with db.transaction(immediate=True) as conn:
        conn.execute("DROP TABLE atividades")
    ap, criada = BoardRepository(db, CONTA, C).aprovar(0, lambda b: None, _criar_run_board)
    assert criada and ap["run_id"]


def test_aprovar_pela_mente_grava_marco_da_mente(db):
    def criar_run(conn, aprovacao_id):
        _run(conn, "rm")
        return "rm"

    ap = aprovar_pela_mente(db, CONTA, C, _pauta(), "padrao", "sessao-9", criar_run)
    [marco] = _marcos(db, "pauta.aprovada")
    assert marco["chave"] == f"pauta.aprovada:{ap['id']}"
    assert (marco["ator"], marco["sessao_id"], marco["run_id"], marco["fluxo_id"]) == (
        "mente", "sessao-9", "rm", "padrao")


# --- lotes -------------------------------------------------------------------

def test_concluir_lote_grava_lote_gerado_so_uma_vez(db):
    repo = ShortsRepository(db)
    lote = repo.reservar_lote("r1", "sha")
    repo.concluir_lote(lote, [_proposta(0), _proposta(1)], [])
    repo.concluir_lote(lote, [_proposta(2)], [])  # lote já resolvido: nada muda
    [marco] = _marcos(db, "shorts.lote_gerado")
    assert marco["chave"] == f"shorts.lote_gerado:{lote}"
    assert marco["run_id"] == "r1" and marco["canal_id"] == C and marco["estado"] == "ok"
    assert '"propostas": 2' in marco["detalhe_json"]


def test_falhar_lote_grava_lote_falhou_e_ignora_lote_ja_pronto(db):
    repo = ShortsRepository(db)
    lote = repo.reservar_lote("r1", "sha")
    repo.falhar_lote(lote, "modelo caiu")
    [marco] = _marcos(db, "shorts.lote_falhou")
    assert marco["chave"] == f"shorts.lote_falhou:{lote}" and marco["estado"] == "falha"
    assert "modelo caiu" in marco["detalhe_json"]

    pronto = repo.reservar_lote("r2", "sha")
    repo.concluir_lote(pronto, [_proposta(0)], [])
    repo.falhar_lote(pronto, "tarde demais")
    assert len(_marcos(db, "shorts.lote_falhou")) == 1


def test_liberar_lotes_orfaos_grava_um_marco_por_lote(db):
    repo = ShortsRepository(db)
    a = repo.reservar_lote("r1", "sha")
    b = repo.reservar_lote("r2", "sha")
    assert liberar_lotes_orfaos(db) == 2
    marcos = _marcos(db, "shorts.lote_falhou")
    assert {m["chave"] for m in marcos} == {f"shorts.lote_falhou:{a}", f"shorts.lote_falhou:{b}"}
    assert {m["run_id"] for m in marcos} == {"r1", "r2"}
    assert all("interrompido" in m["detalhe_json"] for m in marcos)
    assert liberar_lotes_orfaos(db) == 0 and len(_marcos(db, "shorts.lote_falhou")) == 2


def test_lote_de_run_sem_canal_nao_grava(db):
    with db.transaction(immediate=True) as conn:
        _run(conn, "r3", canal=None)
    repo = ShortsRepository(db)
    repo.concluir_lote(repo.reservar_lote("r3", "sha"), [_proposta(0)], [])
    assert _marcos(db) == []


# --- propostas ---------------------------------------------------------------

def _lote_pronto(db, run_id="r1", n=2):
    repo = ShortsRepository(db)
    repo.concluir_lote(repo.reservar_lote(run_id, "sha"), [_proposta(i) for i in range(n)], [])
    return [p.id for p in repo.listar(run_id)[0].propostas]


def _criar_short(conn, proposta):
    rid = f"s-{proposta.gancho.split()[-1]}"
    _run(conn, rid)
    return rid


def test_aprovar_proposta_grava_marco_do_criador_e_nao_repete(db):
    ids = _lote_pronto(db)
    repo = ShortsRepository(db)
    with db.transaction(immediate=True) as conn:
        repo.aprovar(conn, ids[:1], lambda p: _criar_short(conn, p), conta_id=CONTA)
    [marco] = _marcos(db, "shorts.proposta_aprovada")
    assert marco["chave"] == f"shorts.proposta_aprovada:{ids[0]}"
    assert (marco["ator"], marco["conta_id"], marco["run_id"], marco["canal_id"]) == ("criador", CONTA, "r1", C)
    assert "gancho 0" in marco["detalhe_json"]
    with db.transaction(immediate=True) as conn:  # já aprovada: o continue não grava
        repo.aprovar(conn, ids[:1], lambda p: pytest.fail("não deve criar run"), conta_id=CONTA)
    assert len(_marcos(db, "shorts.proposta_aprovada")) == 1


def test_aprovar_proposta_com_marca_da_mente_tem_ator_mente(db):
    ids = _lote_pronto(db)
    repo = ShortsRepository(db)
    with db.transaction(immediate=True) as conn:
        repo.aprovar(conn, ids[1:], lambda p: _criar_short(conn, p), ator="mente")
    [marco] = _marcos(db, "shorts.proposta_aprovada")
    assert marco["ator"] == "mente" and marco["conta_id"] is None


def test_descartar_grava_so_quando_mudou_a_linha(db):
    ids = _lote_pronto(db)
    repo = ShortsRepository(db)
    with db.transaction(immediate=True) as conn:
        repo.aprovar(conn, ids[:1], lambda p: _criar_short(conn, p))
    repo.descartar(ids, conta_id=CONTA)  # a primeira já está aprovada
    [marco] = _marcos(db, "shorts.proposta_descartada")
    assert marco["chave"] == f"shorts.proposta_descartada:{ids[1]}"
    assert (marco["ator"], marco["conta_id"], marco["run_id"]) == ("criador", CONTA, "r1")
    repo.descartar(ids, conta_id=CONTA)
    assert len(_marcos(db, "shorts.proposta_descartada")) == 1


def test_descartar_proposta_ilegivel_descarta_sem_erro(db):
    ids = _lote_pronto(db)
    with db.transaction(immediate=True) as conn:
        conn.execute("UPDATE shorts_propostas SET proposta_json='{nao e json' WHERE id=?", (ids[0],))
    ShortsRepository(db).descartar(ids[:1], conta_id=CONTA)
    with db.connection() as conn:
        assert conn.execute("SELECT status FROM shorts_propostas WHERE id=?", (ids[0],)).fetchone()[0] == "descartada"
    [marco] = _marcos(db, "shorts.proposta_descartada")
    assert marco["chave"] == f"shorts.proposta_descartada:{ids[0]}"
