from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from forge.domain.board_criativo import Pauta, RascunhoBoard
from forge.domain.mente_canal_plano import NovaPautaMente
from forge.domain.shorts import PropostaShort, TrechoBase
from forge.infrastructure.config import Settings
from forge.repositories.board_criativo import BoardRepository, aprovacoes_do_canal
from forge.repositories.connection import Database
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.repositories.schema import init_db
from forge.repositories.shorts import ShortsRepository
from forge.services.control_plane import ControlPlaneService
from forge.services.mente_canal_execucao import RecusaRegra
from forge.services.mente_canal_plano import MARCA_MENTE, ExecutoresMente, PlanoMente
from forge.services.shorts import sha_roteiro

C = "UC" + "c" * 22
OUTRO = "UC" + "o" * 22
CONTA = "dono"
AGORA = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


@dataclass
class Falsos:
    lotes: list = field(default_factory=list)
    publicacoes: list = field(default_factory=list)
    cancelamentos: list = field(default_factory=list)

    def executores(self) -> ExecutoresMente:
        return ExecutoresMente(
            gerar_lote=lambda lote, run_dir, sha: self.lotes.append((lote, run_dir, sha)),
            publicar=lambda run_dir, titulo, quando: self.publicacoes.append((run_dir, titulo, quando)),
            cancelar_agendamento=lambda video_id: self.cancelamentos.append(video_id),
        )


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "p.db")
    init_db(db)
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO contas (id, nome) VALUES (?, 'n')", (CONTA,))
        conn.execute("INSERT INTO contas (id, nome) VALUES ('outra', 'n')")
        conn.execute("INSERT INTO acesso_canais (conta_id, canal_id, titulo) VALUES (?, ?, 't')", (CONTA, C))
        conn.execute("INSERT INTO acesso_canais (conta_id, canal_id, titulo) VALUES ('outra', ?, 't')", (OUTRO,))
        conn.execute(
            "INSERT INTO mente_canal_sessoes (id, canal_id, tipo, estado, modelo, iniciada_em) "
            "VALUES ('s1', ?, 'ciclo_diario', 'em_andamento', 'm', 'x')", (C,))
    return db


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, studio_runs_dir=tmp_path / "runs")


@pytest.fixture
def falsos():
    return Falsos()


def _plano(db, settings, falsos, *, dono=CONTA, canal=C, **kw):
    return PlanoMente(db, settings, canal, dono=dono, sessao_id="s1", executores=falsos.executores(),
                      agora=lambda: AGORA, **kw)


def _pauta(**kw):
    base = dict(fluxo_id="padrao", tema="Tema", promessa="Promessa", blocos=["b1"], justificativa="porque")
    return NovaPautaMente(**{**base, **kw})


def _run(db, *, canal=C, snapshot=None, status="completed", criada_em=None):
    with db.transaction(immediate=True) as conn:
        _, run = ControlPlaneService.enfileirar(
            conn, tema="t", tese=None, priority=50, config_snapshot=snapshot or {},
            workflow_version=1, git_commit="x", canal_id=canal)
        conn.execute("UPDATE runs SET status=? WHERE id=?", (status, run.id))
        if criada_em:
            conn.execute("UPDATE runs SET created_at=? WHERE id=?", (criada_em.isoformat(), run.id))
    return run.id


def test_gerar_video_enfileira_sem_tocar_board(db, settings, falsos):
    board = RascunhoBoard(revisao=2, pauta=Pauta(tema="do dono", blocos=["x"]))
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO boards_criativos (conta_id, canal_id, dados) VALUES (?, ?, ?)",
                     (CONTA, C, board.model_dump_json()))
        antes = conn.execute("SELECT dados FROM boards_criativos").fetchone()[0]
    r = _plano(db, settings, falsos).gerar_video(_pauta())
    assert r["publicacao"] == "requer_aprovacao" and r["estado_fluxo"] == "experimental"
    assert r["fluxo_id"] == "padrao"
    with db.connection() as conn:
        snap = json.loads(conn.execute("SELECT config_snapshot_json FROM runs WHERE id=?",
                                       (r["run_id"],)).fetchone()[0])
        assert conn.execute("SELECT dados FROM boards_criativos").fetchone()[0] == antes
        ap = conn.execute("SELECT * FROM aprovacoes_pauta WHERE id=?", (r["aprovacao_id"],)).fetchone()
    assert {"fluxo_geracao", "pauta_aprovada", MARCA_MENTE} <= set(snap)
    assert "revisao_editorial" not in snap
    assert snap[MARCA_MENTE] == {"sessao_id": "s1"}
    assert snap["pauta_aprovada"]["aprovacao_id"] == r["aprovacao_id"]
    assert ap["origem"] == "mente" and ap["mente_sessao_id"] == "s1"
    assert [a["id"] for a in aprovacoes_do_canal(db, CONTA, C)] == [r["aprovacao_id"]]
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO mente_canal_fluxo_versoes (canal_id, fluxo_id, versao, estado, origem, criada_em) "
            "VALUES (?, 'padrao', ?, 'aprovado', 'embutido', 'x')", (C, r["versao"]))
    r2 = _plano(db, settings, falsos).gerar_video(_pauta())
    assert r2["publicacao"] == "automatica" and r2["estado_fluxo"] == "aprovado"


def test_gerar_video_recusas(db, settings, falsos):
    with pytest.raises(RecusaRegra) as e:
        _plano(db, settings, falsos).gerar_video(_pauta(fluxo_id="inexistente"))
    assert e.value.codigo == "fluxo_desconhecido"
    with pytest.raises(RecusaRegra) as e:
        _plano(db, settings, falsos).gerar_video(_pauta(licoes=[999]))
    assert e.value.codigo == "licao_desconhecida"
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
    with pytest.raises(RecusaRegra) as e:
        _plano(db, settings, falsos, dono="outra").gerar_video(_pauta())
    assert e.value.codigo == "sem_acesso"


def test_gerar_video_marca_licao(db, settings, falsos):
    repo = EstudosRepository(db)
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT INTO mente_canal_licoes (canal_id, regra, confianca, amostra, videos_json, criada_em) "
            "VALUES (?, 'l', 'baixa', 1, '[]', 'x')", (C,))
    lid = repo.licoes(C)[0]["id"]
    r = _plano(db, settings, falsos).gerar_video(_pauta(licoes=[lid]))
    ap = repo.licoes(C)[0]["aplicacoes"]
    assert ap[0]["tipo"] == "video" and ap[0]["run_id"] == r["run_id"] and ap[0]["sessao_id"] == "s1"


def test_limite_de_geracoes(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_max_geracoes_semana": 1})
    _run(db, snapshot={MARCA_MENTE: {"sessao_id": None}}, criada_em=AGORA - timedelta(days=8))
    plano = _plano(db, settings, falsos)
    assert plano.geracoes_semana() == 0
    plano.gerar_video(_pauta())
    assert plano.geracoes_semana() == 1
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta())
    assert e.value.codigo == "limite_semanal_geracoes"


def _longo(db, settings, canal=C, formato=None):
    rid = _run(db, canal=canal, snapshot={"formato": formato} if formato else {})
    video = Path(settings.studio_runs_dir) / rid / "video"
    video.mkdir(parents=True)
    (video / "roteiro.json").write_text('{"x": 1}', encoding="utf-8")
    return rid


def test_gerar_shorts_derivados(db, settings, falsos):
    rid = _longo(db, settings)
    plano = _plano(db, settings, falsos)
    r = plano.gerar_shorts_derivados(rid)
    assert r["estado"] == "gerando"
    lote, run_dir, sha = falsos.lotes[0]
    assert lote == r["lote_id"] and run_dir == Path(settings.studio_runs_dir) / rid and len(sha) == 64
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_shorts_derivados(rid)
    assert e.value.codigo == "lote_em_andamento"
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_shorts_derivados(_longo(db, settings, canal=OUTRO))
    assert e.value.codigo == "run_desconhecida"
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_shorts_derivados(_longo(db, settings, formato="short"))
    assert e.value.codigo == "run_inelegivel_shorts"
    assert plano.propostas_short(rid)["lotes"][0]["desatualizado"] is False
    with pytest.raises(RecusaRegra) as e:
        plano.propostas_short(_longo(db, settings, canal=OUTRO))
    assert e.value.codigo == "run_desconhecida"


def _lote_pronto(db, settings, rid, n=2):
    repo = ShortsRepository(db)
    lote = repo.reservar_lote(rid, sha_roteiro(Path(settings.studio_runs_dir) / rid))
    repo.concluir_lote(lote, [
        PropostaShort(gancho=f"G{i}?", ideia="i", trecho_base=TrechoBase(secao="Gancho", trecho="t"),
                      fontes=["a/b"]) for i in range(n)], [])
    return [p.id for p in repo.listar(rid)[0].propostas]


def test_aprovar_short_marca_e_conta(db, settings, falsos):
    rid = _longo(db, settings)
    ids = _lote_pronto(db, settings, rid)
    plano = _plano(db, settings, falsos)
    r = plano.aprovar_short(ids[0])
    with db.connection() as conn:
        snap = json.loads(conn.execute("SELECT config_snapshot_json FROM runs WHERE id=?",
                                       (r["run_id"],)).fetchone()[0])
    assert snap["formato"] == "short" and snap[MARCA_MENTE]["sessao_id"] == "s1"
    assert plano.geracoes_semana() == 1
    ShortsRepository(db).descartar([ids[1]])
    with pytest.raises(RecusaRegra) as e:
        plano.aprovar_short(ids[1])
    assert e.value.codigo == "proposta_descartada"
    with pytest.raises(RecusaRegra) as e:
        plano.aprovar_short("nao-existe")
    assert e.value.codigo == "proposta_desconhecida"
    outro_ids = _lote_pronto(db, settings, _longo(db, settings, canal=OUTRO))
    with pytest.raises(RecusaRegra) as e:
        plano.aprovar_short(outro_ids[0])
    assert e.value.codigo == "proposta_desconhecida"


def test_aprovacao_do_criador_na_revisao_0_apos_a_mente(db, settings, falsos):
    mente = _plano(db, settings, falsos).gerar_video(_pauta())
    board = RascunhoBoard(revisao=0, pauta=Pauta(tema="C", promessa="P", blocos=["b"]), fluxo_id="padrao")
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO boards_criativos (conta_id, canal_id, dados) VALUES (?, ?, ?)",
                     (CONTA, C, board.model_dump_json()))
    runs = []

    def criar_run(conn, _board, _id):
        runs.append(_run_na(conn))
        return runs[-1]

    repo = BoardRepository(db, CONTA, C)
    ap, criada = repo.aprovar(0, lambda b: None, criar_run)
    assert criada and ap["id"] != mente["aprovacao_id"] and ap["run_id"] != mente["run_id"]
    ap2, criada2 = repo.aprovar(0, lambda b: None, criar_run)
    assert not criada2 and ap2["id"] == ap["id"] and len(runs) == 1


def _run_na(conn):
    _, run = ControlPlaneService.enfileirar(
        conn, tema="t", tese=None, priority=50, config_snapshot={},
        workflow_version=1, git_commit="x", canal_id=C)
    return run.id


def test_aprovar_short_repetido_no_limite_devolve_a_mesma_run(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_max_geracoes_semana": 1})
    ids = _lote_pronto(db, settings, _longo(db, settings))
    plano = _plano(db, settings, falsos)
    primeira = plano.aprovar_short(ids[0])
    assert plano.geracoes_semana() == 1
    assert plano.aprovar_short(ids[0]) == primeira
    with pytest.raises(RecusaRegra) as e:
        plano.aprovar_short(ids[1])
    assert e.value.codigo == "limite_semanal_geracoes"
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 2  # longo + 1 short


def test_limite_conferido_na_transacao_que_cria_a_run(db, settings, falsos):
    """Entre a checagem rápida e a criação outra geração chega: a checagem da transação recusa."""
    settings = settings.model_copy(update={"mente_canal_max_geracoes_semana": 1})
    plano = _plano(db, settings, falsos)
    original = plano._conferir_limite
    chamadas = []

    def rapida_cega(conn=None):
        chamadas.append(conn)
        if conn is None:
            _run(db, snapshot={MARCA_MENTE: {"sessao_id": None}})  # concorrente grava depois da checagem rápida
            return
        original(conn)

    plano._conferir_limite = rapida_cega
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta())
    assert e.value.codigo == "limite_semanal_geracoes" and chamadas[-1] is not None
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM aprovacoes_pauta").fetchone()[0] == 0
