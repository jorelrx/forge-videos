from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from forge.domain.edicao import EdicaoRun
from forge.domain.operacao import Artifact, RunStatus, StageName, StageResult, StageStatus
from forge.domain.pauta import DecisaoConflitoPauta
from forge.repositories.operacao import OperacaoRepository
from forge.services.control_plane import ControlPlaneService
from forge.services.worker import StudioWorker

from .test_control_plane import _preparar_paralelas, save_run_status, stage_for

T0 = datetime(2026, 9, 12, 15, 30, tzinfo=UTC)
T1 = T0 + timedelta(hours=1)
T2 = T0 + timedelta(hours=2)


def _enfileirar(control_plane, *, canal="UC1", conta="c1", snapshot=None, tema="Tema"):
    return control_plane.enqueue_video(
        tema=tema, tese=None, priority=50, config_snapshot=snapshot or {"locale": "pt-BR"},
        workflow_version=1, git_commit="x", canal_id=canal, conta_id=conta,
    )[1]


def _linhas(db, tipo=None):
    with db.connection() as conn:
        if tipo:
            return conn.execute("SELECT * FROM atividades WHERE tipo=? ORDER BY id", (tipo,)).fetchall()
        return conn.execute("SELECT * FROM atividades ORDER BY id").fetchall()


class _Executor:
    def __init__(self, result):
        self.result = result

    def execute(self, context, emit):
        return self.result


def _worker(db, executors, now):
    return StudioWorker(db, worker_id="w", lease_seconds=45, executors=executors, now=lambda: now)


def test_enfileirar_grava_video_criado_na_mesma_transacao(db):
    with db.transaction(immediate=True) as conn:
        _, run = ControlPlaneService.enfileirar(
            conn, tema="Tema", tese=None, priority=50, config_snapshot={},
            workflow_version=1, git_commit="x", canal_id="UC1", conta_id="c1",
        )
        linha = conn.execute(
            "SELECT * FROM atividades WHERE chave=?", (f"video.criado:{run.id}",)
        ).fetchone()
        assert linha["ator"] == "criador" and linha["conta_id"] == "c1" and linha["run_id"] == run.id
        assert linha["canal_id"] == "UC1"
        assert json.loads(linha["detalhe_json"])["texto"] == "Tema"


def test_enfileirar_sem_canal_nao_grava(db):
    control_plane = ControlPlaneService(db, now=lambda: T0)
    control_plane.enqueue_video(
        tema="Tema", tese=None, priority=50, config_snapshot={}, workflow_version=1, git_commit="x",
    )
    assert _linhas(db) == []


def test_execucao_da_mente_sai_com_ator_mente(db):
    control_plane = ControlPlaneService(db, now=lambda: T0)
    run = _enfileirar(control_plane, conta=None, snapshot={"mente_canal": {"sessao_id": "s1"}})
    (linha,) = _linhas(db, "video.criado")
    assert linha["ator"] == "mente" and linha["sessao_id"] == "s1" and linha["run_id"] == run.id
    assert linha["conta_id"] is None


def test_worker_grava_concluido_com_finished_at_na_chave(db):
    control_plane = ControlPlaneService(db, now=lambda: T0)
    run = _enfileirar(control_plane)
    with db.transaction(immediate=True) as conn:
        repo = OperacaoRepository(conn)
        for etapa in repo.current_stages(run.id):
            if etapa.stage is not StageName.VALIDACAO:
                repo.save_stage(etapa.model_copy(update={"status": StageStatus.SUCCEEDED}))
    _worker(db, {StageName.VALIDACAO: _Executor(StageResult(gate_status="approved"))}, T1).run_once()

    (linha,) = _linhas(db, "video.concluido")
    assert linha["chave"] == f"video.concluido:{run.id}:2026-09-12T16:30:00.000000+00:00"
    assert linha["estado"] == "ok" and linha["ator"] == "criador"
    assert linha["run_id"] == run.id and linha["conta_id"] is None
    with db.connection() as conn:
        finished = conn.execute("SELECT finished_at FROM runs WHERE id=?", (run.id,)).fetchone()[0]
    assert datetime.fromisoformat(finished) == T1


def test_worker_grava_falha_com_etapa_e_codigo(db):
    control_plane = ControlPlaneService(db, now=lambda: T0)
    run = _enfileirar(control_plane)
    falha = StageResult(failure_code="gate_rejected", failure_message="Não passou no gate")
    _worker(db, {StageName.PREPARACAO: _Executor(falha)}, T1).run_once()

    (linha,) = _linhas(db, "video.falhou")
    assert linha["chave"] == f"video.falhou:{run.id}:2026-09-12T16:30:00.000000+00:00"
    assert linha["estado"] == "falha" and linha["run_id"] == run.id
    detalhe = json.loads(linha["detalhe_json"])
    assert detalhe["etapa"] == "preparacao" and detalhe["codigo"] == "gate_rejected"
    assert "Não passou no gate" in json.dumps(detalhe, ensure_ascii=False)


def test_falha_refeita_e_falha_de_novo_gera_dois_marcos(db):
    control_plane = ControlPlaneService(db, now=lambda: T0)
    run = _enfileirar(control_plane)
    falha = StageResult(failure_code="gate_rejected", failure_message="x")
    executores = {StageName.PREPARACAO: _Executor(falha)}
    _worker(db, executores, T1).run_once()
    control_plane.request_retry_stage(run.id, StageName.PREPARACAO, idempotency_key="k", conta_id="c1")
    _worker(db, executores, T2).run_once()

    falhas = _linhas(db, "video.falhou")
    assert len(falhas) == 2 and falhas[0]["chave"] != falhas[1]["chave"]
    assert len(_linhas(db, "etapa.refeita")) == 1


def test_cancelar_por_conflito_de_pauta_grava_cancelado(db):
    control_plane = ControlPlaneService(db, now=lambda: T0)
    run = _enfileirar(control_plane, snapshot={
        "pauta_aprovada": {"aprovacao_id": "a1"}, "aguardando_editorial": "conflito_pauta",
    })
    save_run_status(db, run.id, RunStatus.PAUSED)
    etapa = stage_for(db, run.id, StageName.PESQUISA)
    with db.transaction(immediate=True) as conn:
        OperacaoRepository(conn).register_artifact(Artifact(
            id="art1", run_id=run.id, stage_run_id=etapa.id, kind="conflito_pauta",
            relative_path="video/conflito-pauta.json", sha256="a" * 64, size_bytes=1,
            mime_type="application/json", is_current=True, created_at=T0,
            metadata={"promessa": "p", "recorte": "r", "explicacao": "e", "evidencias": [],
                      "recorte_proposto": "rp", "promessa_proposta": "pp"},
        ))
    control_plane.decidir_conflito_pauta(
        run.id, DecisaoConflitoPauta(artefato_id="art1", acao="cancelar"), conta_id="c1"
    )

    (linha,) = _linhas(db, "video.cancelado")
    assert linha["chave"] == f"video.cancelado:{run.id}"
    assert linha["ator"] == "criador" and linha["conta_id"] == "c1" and linha["estado"] == "atencao"
    assert linha["run_id"] == run.id and linha["canal_id"] == "UC1"


def _concluida(control_plane, db):
    run = _enfileirar(control_plane)
    _preparar_paralelas(
        db, run.id, RunStatus.COMPLETED, audio=StageStatus.SUCCEEDED, imagens=StageStatus.SUCCEEDED,
        montagem=StageStatus.SUCCEEDED, validacao=StageStatus.SUCCEEDED,
    )
    return run


def test_editar_grava_uma_vez_mesmo_com_a_chave_de_idempotencia_repetida(db):
    control_plane = ControlPlaneService(db, now=lambda: T0)
    run = _concluida(control_plane, db)
    for _ in range(2):
        comando = control_plane.editar_run(
            run.id, EdicaoRun(palavras_legenda=2), beats_validos=frozenset(), semente_padrao=1,
            idempotency_key="ed-1", conta_id="c1",
        )

    (linha,) = _linhas(db, "video.editado")
    assert linha["chave"] == f"video.editado:{comando.id}"
    assert linha["ator"] == "criador" and linha["conta_id"] == "c1" and linha["run_id"] == run.id
    assert json.loads(linha["detalhe_json"])["mudou"]["palavras_legenda"] == 2
    assert _linhas(db, "etapa.refeita") == []


def test_refazer_etapa_grava_etapa_refeita(db):
    control_plane = ControlPlaneService(db, now=lambda: T0)
    run = _concluida(control_plane, db)
    for _ in range(2):
        comando = control_plane.request_retry_stage(
            run.id, StageName.AUDIO, idempotency_key="k", conta_id="c1"
        )

    (linha,) = _linhas(db, "etapa.refeita")
    assert linha["chave"] == f"etapa.refeita:{comando.id}"
    assert linha["ator"] == "criador" and linha["conta_id"] == "c1" and linha["run_id"] == run.id
    assert json.loads(linha["detalhe_json"])["etapa"] == "audio"
    assert _linhas(db, "video.editado") == []


def test_tabela_ausente_nao_derruba_o_enfileiramento(db):
    with db.connection() as conn:
        conn.execute("DROP TABLE atividades")
    control_plane = ControlPlaneService(db, now=lambda: T0)
    run = _enfileirar(control_plane)
    assert control_plane.get_run(run.id).run.status is RunStatus.QUEUED

