from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from structlog.testing import capture_logs

from forge.repositories.connection import Database
from forge.repositories.mente_canal_variedade import FamiliasRepository
from forge.repositories.schema import init_db
from forge.services.control_plane import ControlPlaneService
from forge.services.mente_canal_variedade import historico_longos

C = "UC" + "c" * 22
AGORA = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "p.db")
    init_db(db)
    return db


@pytest.fixture
def runs(tmp_path):
    return tmp_path / "runs"


def _run(db, *, tema="tema", snapshot=None, status="completed", criada_em=None, finished_em=None, canal=C):
    with db.transaction(immediate=True) as conn:
        _, run = ControlPlaneService.enfileirar(
            conn, tema=tema, tese=None, priority=50, config_snapshot=snapshot or {},
            workflow_version=1, git_commit="x", canal_id=canal)
        conn.execute("UPDATE runs SET status=?, finished_at=? WHERE id=?",
                     (status, finished_em.isoformat() if finished_em else None, run.id))
        conn.execute("UPDATE runs SET created_at=? WHERE id=?",
                     ((criada_em or AGORA - timedelta(hours=1)).isoformat(), run.id))
    return run.id


def _hist(db, runs, **kw):
    kw.setdefault("dias_tema_falho", 7)
    return historico_longos(db, runs, C, agora=AGORA, **kw)


def _catalogo(db, video_id, titulo, *, formato="longo", publicado=None, run_id=None):
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT INTO catalogo_canal (canal_id, video_id, titulo, publicado_em, run_id) VALUES (?,?,?,?,?)",
            (C, video_id, titulo, (publicado or AGORA - timedelta(days=30)).isoformat(), run_id))
        if formato:
            conn.execute(
                "INSERT INTO mente_canal_formatos_video (canal_id, video_id, duracao_s, formato, lido_em) "
                "VALUES (?,?,?,?,'x')", (C, video_id, 600, formato))


def test_historico_vazio(db, runs):
    assert _hist(db, runs) == []


def test_run_concluida_usa_plano_e_citacoes(db, runs):
    rid = _run(db, tema="Estoicos", snapshot={"pauta_aprovada": {"titulo": "Título"}})
    d = runs / rid
    (d / "video").mkdir(parents=True)
    (d / "02-plan-r1.md").write_text("---\nagente: plan\neixo: estoicismo\n---\n\n## Tese\n\nA tese.\n",
                                     encoding="utf-8")
    (d / "video" / "citacoes.json").write_text(json.dumps([
        {"autores": ["Epictetus"], "path": "a"},
        {"autores": ["Epictetus", "Marcus Aurelius"], "path": "b"},
        {"autor": "Sozinho", "autores": [], "path": "c"},
    ]), encoding="utf-8")
    FamiliasRepository(db).gravar(C, {rid: "Estoicismo Prático"})
    [item] = _hist(db, runs)
    assert item.eixo == "estoicismo" and item.tema == "Estoicos" and item.titulo == "Título"
    assert item.autores == {"Epictetus": 2, "Marcus Aurelius": 1, "Sozinho": 1}
    assert item.familia == "estoicismo prático" and item.conta_no_rodizio and item.run_id == rid


def test_plano_sem_eixo_vira_sem_eixo(db, runs):
    rid = _run(db)
    (runs / rid).mkdir(parents=True)
    (runs / rid / "02-plan-r1.md").write_text("---\nagente: plan\n---\n\n## Tese\n\nX\n", encoding="utf-8")
    assert _hist(db, runs)[0].eixo == "sem_eixo"


def test_run_em_producao_usa_snapshot_variedade(db, runs):
    _run(db, status="running", snapshot={"variedade": {"eixo": "mitologia", "autores": {"Homer": 3}}})
    [item] = _hist(db, runs)
    assert item.eixo == "mitologia" and item.autores == {"Homer": 3} and item.conta_no_rodizio
    assert item.titulo == item.tema == "tema"


def test_run_antiga_sem_artefatos_entra_so_com_tema(db, runs):
    _run(db, tema="Velho")
    [item] = _hist(db, runs)
    assert item.tema == "Velho" and item.eixo is None and item.autores == {}


def test_run_falha_recente_nao_conta_e_antiga_some(db, runs):
    recente = _run(db, status="failed", finished_em=AGORA - timedelta(days=2))
    _run(db, status="failed", finished_em=AGORA - timedelta(days=8))
    sem_fim = _run(db, status="failed", criada_em=AGORA - timedelta(days=1))
    itens = {i.chave: i for i in _hist(db, runs)}
    assert set(itens) == {recente, sem_fim}
    assert not itens[recente].conta_no_rodizio


def test_short_e_cancelada_ficam_de_fora(db, runs):
    _run(db, snapshot={"formato": "short"})
    _run(db, status="cancelled")
    longo = _run(db, snapshot={"formato": "longo"})
    assert [i.chave for i in _hist(db, runs)] == [longo]


def test_video_do_catalogo_sem_run_entra_com_titulo(db, runs):
    _catalogo(db, "abc", "Vídeo antigo")
    _catalogo(db, "def", "Short", formato="short")
    _catalogo(db, "ghi", "Sem formato", formato=None)
    _catalogo(db, "jkl", "Com run", run_id=_run(db))
    chaves = {i.chave: i for i in _hist(db, runs)}
    assert set(chaves) - {i.chave for i in chaves.values() if i.run_id} == {"yt:abc"}
    yt = chaves["yt:abc"]
    assert yt.tema == yt.titulo == "Vídeo antigo" and yt.run_id is None
    assert yt.eixo is None and yt.autores == {} and yt.quando == AGORA - timedelta(days=30)


def test_citacoes_ilegivel_nao_quebra(db, runs):
    rid = _run(db, status="running", snapshot={"variedade": {"eixo": "x", "autores": {"A": 1}}})
    (runs / rid / "video").mkdir(parents=True)
    (runs / rid / "video" / "citacoes.json").write_text("{nao é json", encoding="utf-8")
    with capture_logs() as logs:
        [item] = _hist(db, runs)
    assert item.autores == {"A": 1}
    ev = [l for l in logs if l["event"] == "mente_canal_historico_ilegivel"]
    assert ev and ev[0]["chave"] == rid and "motivo" in ev[0]


def test_snapshot_ilegivel_nao_quebra(db, runs):
    rid = _run(db)
    with db.transaction(immediate=True) as conn:
        conn.execute("UPDATE runs SET config_snapshot_json='{ruim' WHERE id=?", (rid,))
    with capture_logs() as logs:
        [item] = _hist(db, runs)
    assert item.chave == rid
    assert any(l["event"] == "mente_canal_historico_ilegivel" for l in logs)


def test_ordem_do_mais_novo_e_teto_de_60(db, runs):
    ids = [_run(db, criada_em=AGORA - timedelta(hours=i + 1)) for i in range(65)]
    itens = _hist(db, runs)
    assert len(itens) == 60 and [i.chave for i in itens] == ids[:60]
    assert [i.quando for i in itens] == sorted((i.quando for i in itens), reverse=True)


def test_funciona_dentro_de_transacao_imediata(db, runs):
    rid = _run(db)
    FamiliasRepository(db).gravar(C, {rid: "fam"})
    with db.transaction(immediate=True) as conn:
        [item] = _hist(db, runs, conn=conn)
    assert item.familia == "fam"
