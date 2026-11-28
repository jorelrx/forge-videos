from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta

import pytest

from forge.domain.operacao import CommandStatus, RunStatus, StageName, StageStatus
from forge.repositories.comandos import ComandosRepository
from forge.repositories.connection import Database
from forge.repositories.operacao import OperacaoRepository
from forge.repositories.schema import init_db
from forge.services.control_plane import ControlPlaneService
from forge.services.redacao import Redactor
from forge.services.worker import LeaseHeartbeat, StageResult, StudioWorker

FIXED_NOW = datetime(2026, 9, 12, 15, 30, tzinfo=UTC)


class FakeExecutor:
    def __init__(self, result: StageResult, *, event_payload: dict | None = None) -> None:
        self.result = result
        self.contexts = []
        self.event_payload = event_payload or {"current_items": 1}

    def execute(self, context, emit):
        self.contexts.append(context)
        emit(
            kind="executor.progress",
            level="info",
            message="Item processado",
            payload=self.event_payload,
        )
        return self.result


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "forge.db")
    init_db(database)
    return database


@pytest.fixture
def control_plane(db):
    return ControlPlaneService(db, now=lambda: FIXED_NOW)


def enqueue(control_plane: ControlPlaneService, *, tema: str = "Tema"):
    return control_plane.enqueue_video(
        tema=tema,
        tese="Tese",
        priority=50,
        config_snapshot={"locale": "pt-BR"},
        workflow_version=2,
        git_commit="abc123",
    )[1]


def stage_for(control_plane: ControlPlaneService, run_id: str, stage: StageName):
    return next(item for item in control_plane.get_run(run_id).stages if item.stage is stage)


def test_run_once_marks_the_current_pending_stage_succeeded_and_persists_events(
    db, control_plane
):
    run = enqueue(control_plane)
    executor = FakeExecutor(
        StageResult(gate_status="approved", current_items=2, total_items=2)
    )
    worker = StudioWorker(
        db,
        worker_id="worker-a",
        lease_seconds=45,
        executors={StageName.PREPARACAO: executor},
        now=lambda: FIXED_NOW,
    )

    processed = worker.run_once()

    stage = stage_for(control_plane, run.id, StageName.PREPARACAO)
    assert processed is not None
    assert processed.id == run.id
    assert control_plane.get_run(run.id).run.status is RunStatus.RUNNING
    assert stage.status is StageStatus.SUCCEEDED
    assert (stage.current_items, stage.total_items, stage.progress) == (2, 2, 1)
    assert stage.gate_status == "approved"
    assert executor.contexts[0].run.id == run.id
    assert executor.contexts[0].stage_run.id == stage.id
    assert [event.kind for event in control_plane.events_after(0, run_id=run.id)] == [
        "run.queued",
        "run.claimed",
        "stage.started",
        "executor.progress",
        "stage.succeeded",
    ]


def test_run_once_resumes_its_owned_run_for_the_next_pending_stage(
    db, control_plane
):
    run = enqueue(control_plane)
    preparation_executor = FakeExecutor(StageResult(current_items=1, total_items=1))
    research_executor = FakeExecutor(StageResult(current_items=1, total_items=1))
    worker = StudioWorker(
        db,
        worker_id="worker-a",
        lease_seconds=45,
        executors={
            StageName.PREPARACAO: preparation_executor,
            StageName.PESQUISA: research_executor,
        },
        now=lambda: FIXED_NOW,
    )

    worker.run_once()
    worker.run_once()

    assert stage_for(control_plane, run.id, StageName.PREPARACAO).status is StageStatus.SUCCEEDED
    assert stage_for(control_plane, run.id, StageName.PESQUISA).status is StageStatus.SUCCEEDED
    assert [context.stage_run.stage for context in research_executor.contexts] == [
        StageName.PESQUISA
    ]


def test_run_once_nao_pula_etapa_orfa_em_execucao(db, control_plane):
    """Etapa RUNNING órfã barra o avanço: a seguinte rodaria sem insumo.

    Reproduz o caso real: o dono morreu no meio de `pesquisa` e um worker novo
    (mesmo id) adotou a run antes do lease expirar. `_current_pending_stage`
    escolhia a primeira PENDING — `roteiro` — e a executava sem o artefato da
    etapa anterior, falhando a run e apontando a etapa errada no painel.
    """
    run = enqueue(control_plane)
    preparacao = FakeExecutor(StageResult(current_items=1, total_items=1))
    pesquisa = FakeExecutor(StageResult(current_items=1, total_items=1))
    roteiro = FakeExecutor(StageResult(current_items=1, total_items=1))
    worker = StudioWorker(
        db,
        worker_id="worker-a",
        lease_seconds=45,
        executors={
            StageName.PREPARACAO: preparacao,
            StageName.PESQUISA: pesquisa,
            StageName.ROTEIRO: roteiro,
        },
        now=lambda: FIXED_NOW,
    )

    worker.run_once()

    # O dono vivo no papel (lease válido) morre no meio da etapa seguinte.
    with db.transaction(immediate=True) as conn:
        operacao = OperacaoRepository(conn)
        orfa = next(
            item
            for item in operacao.current_stages(run.id)
            if item.stage is StageName.PESQUISA
        )
        operacao.save_stage(
            orfa.model_copy(update={"status": StageStatus.RUNNING, "started_at": FIXED_NOW})
        )

    processada = worker.run_once()

    assert pesquisa.contexts == [], "etapa órfã foi reexecutada sem decisão"
    assert roteiro.contexts == [], "worker pulou para a etapa seguinte"
    assert (
        stage_for(control_plane, run.id, StageName.PESQUISA).status
        is StageStatus.INTERRUPTED
    )
    detalhe = control_plane.get_run(run.id)
    assert detalhe.run.status is RunStatus.INTERRUPTED
    assert processada is not None and processada.status is RunStatus.INTERRUPTED


def test_run_once_aplica_pause_between_stages_before_starting_pending_executor(
    db, control_plane
):
    run = enqueue(control_plane)
    preparation_executor = FakeExecutor(StageResult(current_items=1, total_items=1))
    research_executor = FakeExecutor(StageResult(current_items=1, total_items=1))
    worker = StudioWorker(
        db,
        worker_id="worker-a",
        lease_seconds=45,
        executors={
            StageName.PREPARACAO: preparation_executor,
            StageName.PESQUISA: research_executor,
        },
        now=lambda: FIXED_NOW,
    )

    worker.run_once()
    command = control_plane.request_pause(run.id, idempotency_key="pause-between-stages")
    worker.run_once()

    detail = control_plane.get_run(run.id)
    pending_stage = stage_for(control_plane, run.id, StageName.PESQUISA)
    with db.connection() as conn:
        persisted_command = ComandosRepository(conn).get(command.id)

    assert detail.run.status is RunStatus.PAUSED
    assert detail.run.lease_owner is None
    assert detail.run.lease_expires_at is None
    assert pending_stage.status is StageStatus.PENDING
    assert research_executor.contexts == []
    assert persisted_command is not None
    assert persisted_command.status is CommandStatus.APPLIED
    assert persisted_command.applied_at is not None
    assert [event.kind for event in control_plane.events_after(0, run_id=run.id)] == [
        "run.queued",
        "run.claimed",
        "stage.started",
        "executor.progress",
        "stage.succeeded",
        "command.pause_requested",
        "run.paused",
    ]


def test_run_once_does_not_start_stage_when_pause_arrives_after_boundary_check(
    db, control_plane, monkeypatch
):
    run = enqueue(control_plane)
    executor = FakeExecutor(StageResult(current_items=1, total_items=1))
    worker = StudioWorker(
        db,
        worker_id="worker-a",
        lease_seconds=45,
        executors={StageName.PREPARACAO: executor},
        now=lambda: FIXED_NOW,
    )
    pause_before_stage = worker._pause_before_stage

    def request_pause_after_boundary_check(run, stage):
        paused = pause_before_stage(run, stage)
        if paused is None:
            control_plane.request_pause(
                run.id, idempotency_key="pause-after-boundary-check"
            )
        return paused

    monkeypatch.setattr(worker, "_pause_before_stage", request_pause_after_boundary_check)

    worker.run_once()

    detail = control_plane.get_run(run.id)
    stage = stage_for(control_plane, run.id, StageName.PREPARACAO)
    assert detail.run.status is RunStatus.PAUSED
    assert stage.status is StageStatus.PENDING
    assert executor.contexts == []


def test_run_once_marks_run_and_stage_failed_for_a_failed_executor_result(db, control_plane):
    run = enqueue(control_plane)
    worker = StudioWorker(
        db,
        worker_id="worker-a",
        lease_seconds=45,
        executors={
            StageName.PREPARACAO: FakeExecutor(
                StageResult(
                    failure_code="gate_rejected",
                    failure_message="A etapa não passou no gate",
                )
            )
        },
        now=lambda: FIXED_NOW,
    )

    worker.run_once()

    detail = control_plane.get_run(run.id)
    stage = stage_for(control_plane, run.id, StageName.PREPARACAO)
    assert detail.run.status is RunStatus.FAILED
    assert (detail.run.failure_code, detail.run.failure_message) == (
        "gate_rejected",
        "A etapa não passou no gate",
    )
    assert detail.run.lease_owner is None
    assert detail.run.lease_expires_at is None
    assert stage.status is StageStatus.FAILED
    assert (stage.failure_code, stage.failure_message) == (
        "gate_rejected",
        "A etapa não passou no gate",
    )
    assert [event.kind for event in control_plane.events_after(0, run_id=run.id)] == [
        "run.queued",
        "run.claimed",
        "stage.started",
        "executor.progress",
        "stage.failed",
    ]


def test_run_once_persists_sanitized_failure_evidence_on_stage_failed(
    db, control_plane
):
    run = enqueue(control_plane)
    evidence = {
        "adapter": "tts",
        "command": ["tts", "--token", "secret-token"],
        "attempt": 3,
        "item_key": "b001",
        "stack_trace": "RuntimeError: secret-token",
        "services": {"status": "down"},
        "gpu": {"memory_free_mb": 12},
        "retriable": False,
        "recommended_action": "liberar GPU e tentar novamente",
    }
    worker = StudioWorker(
        db,
        worker_id="worker-a",
        lease_seconds=45,
        executors={
            StageName.PREPARACAO: FakeExecutor(
                StageResult(
                    failure_code="tts_vulkan_oom",
                    failure_message="Memória insuficiente",
                    outputs={"failure": evidence},
                ),
                event_payload={"stack_trace": "secret-token", "argv": ["secret-token"]},
            )
        },
        redactor=Redactor(secrets=["secret-token"]),
        now=lambda: FIXED_NOW,
    )

    worker.run_once()

    failed_event = next(
        event
        for event in control_plane.events_after(0, run_id=run.id)
        if event.kind == "stage.failed"
    )
    failure = failed_event.payload["failure"]
    assert failure["adapter"] == "tts"
    assert failure["command"] == ["tts", "--token", "[REDACTED]"]
    assert failure["attempt"] == 3
    assert failure["item_key"] == "b001"
    assert failure["stack_trace"] == "RuntimeError: [REDACTED]"
    assert failure["services"] == {"status": "down"}
    assert failure["gpu"] == {"memory_free_mb": 12}
    assert failure["retriable"] is False
    assert failure["recommended_action"] == "liberar GPU e tentar novamente"
    progress_event = next(
        event
        for event in control_plane.events_after(0, run_id=run.id)
        if event.kind == "executor.progress"
    )
    assert progress_event.payload == {
        "stack_trace": "[REDACTED]",
        "argv": ["[REDACTED]"],
    }


def test_run_once_records_missing_executor_without_advancing_the_pending_stage(
    db, control_plane
):
    run = enqueue(control_plane)
    worker = StudioWorker(
        db,
        worker_id="worker-a",
        lease_seconds=45,
        executors={},
        now=lambda: FIXED_NOW,
    )

    worker.run_once()

    assert control_plane.get_run(run.id).run.status is RunStatus.PREPARING
    assert stage_for(control_plane, run.id, StageName.PREPARACAO).status is StageStatus.PENDING
    events = control_plane.events_after(0, run_id=run.id)
    assert events[-1].kind == "executor_missing"
    assert events[-1].payload == {"stage": "preparacao"}


def test_run_once_interrupts_expired_runs_before_claiming_the_next_queued_run(
    db, control_plane
):
    expired = enqueue(control_plane, tema="Expirada")
    queued = enqueue(control_plane, tema="Nova")
    claimed = control_plane.claim_next("dead-worker", lease_seconds=45)
    assert claimed is not None
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "UPDATE runs SET lease_expires_at = ? WHERE id = ?",
            ((FIXED_NOW - timedelta(seconds=1)).isoformat(), expired.id),
        )

    worker = StudioWorker(
        db,
        worker_id="worker-a",
        lease_seconds=45,
        executors={},
        now=lambda: FIXED_NOW,
    )

    processed = worker.run_once()

    assert control_plane.get_run(expired.id).run.status is RunStatus.INTERRUPTED
    assert processed is not None
    assert processed.id == queued.id


def test_lease_heartbeat_tick_renews_an_owned_active_lease(db, control_plane):
    run = enqueue(control_plane)
    claimed = control_plane.claim_next("worker-a", lease_seconds=45)
    assert claimed is not None

    heartbeat = LeaseHeartbeat(
        db,
        run_id=run.id,
        worker_id="worker-a",
        lease_seconds=45,
    )

    assert heartbeat.tick() is True
    renewed = control_plane.get_run(run.id).run
    assert renewed.lease_owner == "worker-a"
    assert renewed.lease_expires_at is not None
    assert claimed.lease_expires_at is not None
    assert renewed.lease_expires_at > claimed.lease_expires_at


class OwnershipLosingExecutor:
    def __init__(self, db) -> None:
        self.db = db

    def execute(self, context, emit):
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "UPDATE runs SET lease_owner = ? WHERE id = ?",
                ("worker-b", context.run.id),
            )
        return StageResult(current_items=1, total_items=1)


def test_run_once_does_not_finish_a_stage_after_losing_lease_ownership(
    db, control_plane
):
    run = enqueue(control_plane)
    worker = StudioWorker(
        db,
        worker_id="worker-a",
        lease_seconds=45,
        executors={StageName.PREPARACAO: OwnershipLosingExecutor(db)},
        now=lambda: FIXED_NOW,
    )

    worker.run_once()

    detail = control_plane.get_run(run.id)
    assert detail.run.lease_owner == "worker-b"
    assert detail.run.status is RunStatus.RUNNING
    assert stage_for(control_plane, run.id, StageName.PREPARACAO).status is StageStatus.RUNNING
    assert [event.kind for event in control_plane.events_after(0, run_id=run.id)] == [
        "run.queued",
        "run.claimed",
        "stage.started",
    ]


class LeaseExpiringExecutor:
    def __init__(self, db) -> None:
        self.db = db
        self.completed = False

    def execute(self, context, emit):
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "UPDATE runs SET lease_expires_at = ? WHERE id = ?",
                ((FIXED_NOW - timedelta(seconds=1)).isoformat(), context.run.id),
            )
        self.completed = True
        return StageResult(current_items=1, total_items=1)


def test_run_once_interrupts_an_expired_lease_only_after_executor_returns(
    db, control_plane
):
    run = enqueue(control_plane)
    executor = LeaseExpiringExecutor(db)
    worker = StudioWorker(
        db,
        worker_id="worker-a",
        lease_seconds=45,
        executors={StageName.PREPARACAO: executor},
        now=lambda: FIXED_NOW,
    )

    worker.run_once()

    assert executor.completed is True
    assert control_plane.get_run(run.id).run.status is RunStatus.INTERRUPTED
    assert stage_for(control_plane, run.id, StageName.PREPARACAO).status is StageStatus.INTERRUPTED
    assert [event.kind for event in control_plane.events_after(0, run_id=run.id)] == [
        "run.queued",
        "run.claimed",
        "stage.started",
        "run.interrupted",
    ]


class PauseDuringExecutionExecutor:
    def __init__(self, control_plane: ControlPlaneService) -> None:
        self.control_plane = control_plane
        self.stage_status_after_pause = None
        self.command_id = None

    def execute(self, context, emit):
        self.command_id = self.control_plane.request_pause(
            context.run.id, idempotency_key="pause-at-boundary"
        ).id
        self.stage_status_after_pause = stage_for(
            self.control_plane, context.run.id, context.stage_run.stage
        ).status
        return StageResult(current_items=1, total_items=2)


def test_run_once_applies_accepted_pause_only_after_executor_returns(db, control_plane):
    run = enqueue(control_plane)
    executor = PauseDuringExecutionExecutor(control_plane)
    worker = StudioWorker(
        db,
        worker_id="worker-a",
        lease_seconds=45,
        executors={StageName.PREPARACAO: executor},
        now=lambda: FIXED_NOW,
    )

    worker.run_once()

    detail = control_plane.get_run(run.id)
    stage = stage_for(control_plane, run.id, StageName.PREPARACAO)
    with db.connection() as conn:
        command = ComandosRepository(conn).get(executor.command_id)

    assert executor.stage_status_after_pause is StageStatus.RUNNING
    assert detail.run.status is RunStatus.PAUSED
    assert detail.run.lease_owner is None
    assert detail.run.lease_expires_at is None
    assert stage.status is StageStatus.PAUSED
    assert (stage.current_items, stage.total_items, stage.progress) == (1, 2, 0.5)
    assert command is not None
    assert command.status is CommandStatus.APPLIED
    assert command.applied_at is not None
    assert [event.kind for event in control_plane.events_after(0, run_id=run.id)] == [
        "run.queued",
        "run.claimed",
        "stage.started",
        "command.pause_requested",
        "run.paused",
    ]


class LeaseLossWaitingExecutor:
    def __init__(self, db) -> None:
        self.db = db
        self.cancel_seen = False

    def execute(self, context, emit):
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "UPDATE runs SET lease_owner = ? WHERE id = ?",
                ("worker-b", context.run.id),
            )
        self.cancel_seen = context.cancel_event.wait(timeout=1)
        return StageResult(current_items=1, total_items=1)


def test_worker_fences_executor_when_lease_ownership_is_lost(db, control_plane):
    run = enqueue(control_plane)
    executor = LeaseLossWaitingExecutor(db)
    worker = StudioWorker(
        db,
        worker_id="worker-a",
        lease_seconds=45,
        heartbeat_seconds=0.01,
        executors={StageName.PREPARACAO: executor},
        now=lambda: FIXED_NOW,
    )

    worker.run_once()

    assert executor.cancel_seen is True
    assert control_plane.get_run(run.id).run.status is RunStatus.RUNNING
    assert stage_for(control_plane, run.id, StageName.PREPARACAO).status is StageStatus.RUNNING


def test_successful_final_validation_completes_run_and_emits_terminal_events(db, control_plane):
    run = enqueue(control_plane)
    with db.transaction(immediate=True) as conn:
        repo = OperacaoRepository(conn)
        for stage in repo.current_stages(run.id):
            if stage.stage is not StageName.VALIDACAO:
                repo.save_stage(stage.model_copy(update={"status": StageStatus.SUCCEEDED}))

    worker = StudioWorker(
        db,
        worker_id="worker-a",
        lease_seconds=45,
        executors={StageName.VALIDACAO: FakeExecutor(StageResult(gate_status="approved"))},
        now=lambda: FIXED_NOW,
    )

    processed = worker.run_once()

    assert processed is not None
    assert processed.status is RunStatus.COMPLETED
    detail = control_plane.get_run(run.id)
    assert detail.run.status is RunStatus.COMPLETED
    assert detail.run.finished_at == FIXED_NOW
    assert detail.run.lease_owner is None
    assert detail.run.lease_expires_at is None
    assert stage_for(control_plane, run.id, StageName.VALIDACAO).status is StageStatus.SUCCEEDED
    assert [event.kind for event in control_plane.events_after(0, run_id=run.id)][-3:] == [
        "stage.succeeded",
        "run.validating",
        "run.completed",
    ]


def test_stage_context_carries_the_run_dir_so_artifacts_resolve_inside_it(
    db, control_plane, tmp_path
):
    """Sem `runs_root`, o projetor de artefatos resolve contra o CWD e todo
    `artifact.created` vira 'path outside run_dir' — a etapa falha inteira."""
    run = enqueue(control_plane)
    runs_root = tmp_path / "runs"
    alvo = runs_root / run.id / "video" / "roteiro.json"
    alvo.parent.mkdir(parents=True, exist_ok=True)
    alvo.write_text("{}", encoding="utf-8")

    class ArtifactExecutor:
        def __init__(self) -> None:
            self.contexts = []

        def execute(self, context, emit):
            self.contexts.append(context)
            emit(
                kind="artifact.created",
                level="info",
                message="Roteiro criado",
                payload={
                    "item_key": "",
                    "kind": "roteiro",
                    "relative_path": "video/roteiro.json",
                    "mime_type": "application/json",
                    "metadata": {},
                },
            )
            return StageResult(gate_status="approved", current_items=1, total_items=1)

    executor = ArtifactExecutor()
    worker = StudioWorker(
        db,
        worker_id="worker-a",
        lease_seconds=45,
        executors={StageName.PREPARACAO: executor},
        now=lambda: FIXED_NOW,
        runs_root=runs_root,
    )

    worker.run_once()

    assert executor.contexts[0].run_dir == runs_root / run.id
    assert stage_for(control_plane, run.id, StageName.PREPARACAO).status is StageStatus.SUCCEEDED
    with db.connection() as conn:
        artefatos = OperacaoRepository(conn).list_artifacts(run.id)
    assert [a.relative_path for a in artefatos] == ["video/roteiro.json"]


def test_run_once_interrompe_todas_as_orfas(db, control_plane):
    run = enqueue(control_plane)
    worker = StudioWorker(
        db, worker_id="worker-a", lease_seconds=45, executors={}, now=lambda: FIXED_NOW
    )
    claimed = control_plane.claim_next("worker-a", lease_seconds=45)
    assert claimed is not None
    with db.transaction(immediate=True) as conn:
        operacao = OperacaoRepository(conn)
        for item in operacao.current_stages(run.id):
            if item.stage in {StageName.AUDIO, StageName.IMAGENS}:
                operacao.save_stage(
                    item.model_copy(update={"status": StageStatus.RUNNING, "started_at": FIXED_NOW})
                )
            elif item.stage in {
                StageName.PREPARACAO, StageName.PESQUISA, StageName.ROTEIRO, StageName.PLANO_MIDIA,
            }:
                operacao.save_stage(item.model_copy(update={"status": StageStatus.SUCCEEDED}))

    processada = worker.run_once()

    assert processada is not None and processada.status is RunStatus.INTERRUPTED
    assert stage_for(control_plane, run.id, StageName.AUDIO).status is StageStatus.INTERRUPTED
    assert stage_for(control_plane, run.id, StageName.IMAGENS).status is StageStatus.INTERRUPTED


# --- Grupo paralelo (Áudio + Imagens) ---------------------------------------

ESPERA = 5


def run_pronta_para_midia(db, control_plane):
    """Run com PREPARACAO..PLANO_MIDIA concluídas: Áudio e Imagens prontas."""
    run = enqueue(control_plane)
    with db.transaction(immediate=True) as conn:
        repo = OperacaoRepository(conn)
        for stage in repo.current_stages(run.id):
            if stage.stage in {
                StageName.PREPARACAO,
                StageName.PESQUISA,
                StageName.ROTEIRO,
                StageName.PLANO_MIDIA,
            }:
                repo.save_stage(stage.model_copy(update={"status": StageStatus.SUCCEEDED}))
    return run


def status_de(db, run_id: str, stage: StageName) -> StageStatus:
    with db.connection() as conn:
        return next(
            item.status
            for item in OperacaoRepository(conn).current_stages(run_id)
            if item.stage is stage
        )


def vigiar(db, run_id: str, condicao, evento: threading.Event) -> threading.Thread:
    """Seta `evento` quando `condicao(db, run_id)` vale, lendo o banco de outra thread."""

    def laco():
        limite = time.monotonic() + ESPERA
        while time.monotonic() < limite:
            if condicao(db, run_id):
                evento.set()
                return
            time.sleep(0.01)

    thread = threading.Thread(target=laco, daemon=True)
    thread.start()
    return thread


class FuncExecutor:
    def __init__(self, func) -> None:
        self.func = func
        self.contexts = []

    def execute(self, context, emit):
        self.contexts.append(context)
        return self.func(context, emit)


def worker_paralelo(db, executors, **kwargs):
    return StudioWorker(
        db,
        worker_id="worker-a",
        lease_seconds=45,
        executors=executors,
        now=lambda: FIXED_NOW,
        seletor=lambda prontas: list(prontas),
        **kwargs,
    )


def test_grupo_roda_audio_e_imagens_ao_mesmo_tempo(db, control_plane):
    run = run_pronta_para_midia(db, control_plane)
    barreira = threading.Barrier(2, timeout=ESPERA)

    def junto(context, emit):
        barreira.wait()
        return StageResult(current_items=1, total_items=1)

    worker = worker_paralelo(
        db, {StageName.AUDIO: FuncExecutor(junto), StageName.IMAGENS: FuncExecutor(junto)}
    )

    processada = worker.run_once()

    assert processada is not None
    assert status_de(db, run.id, StageName.AUDIO) is StageStatus.SUCCEEDED
    assert status_de(db, run.id, StageName.IMAGENS) is StageStatus.SUCCEEDED
    assert control_plane.get_run(run.id).run.status is RunStatus.RUNNING
    kinds = [event.kind for event in control_plane.events_after(0, run_id=run.id)]
    primeiro_fim = kinds.index("stage.succeeded")
    assert kinds.count("stage.started") == 2
    assert all(i < primeiro_fim for i, k in enumerate(kinds) if k == "stage.started")
    assert kinds.count("stage.succeeded") == 2


def test_etapa_rapida_fecha_antes_da_lenta(db, control_plane):
    run = run_pronta_para_midia(db, control_plane)
    liberar = threading.Event()

    def rapida(context, emit):
        return StageResult(current_items=1, total_items=1)

    def lenta(context, emit):
        assert liberar.wait(ESPERA), "Áudio não fechou antes de Imagens terminar"
        return StageResult(current_items=1, total_items=1)

    vigiar(
        db,
        run.id,
        lambda db, rid: status_de(db, rid, StageName.AUDIO) is StageStatus.SUCCEEDED
        and status_de(db, rid, StageName.IMAGENS) is StageStatus.RUNNING,
        liberar,
    )
    worker = worker_paralelo(
        db, {StageName.AUDIO: FuncExecutor(rapida), StageName.IMAGENS: FuncExecutor(lenta)}
    )

    worker.run_once()

    assert liberar.is_set()
    assert status_de(db, run.id, StageName.AUDIO) is StageStatus.SUCCEEDED
    assert status_de(db, run.id, StageName.IMAGENS) is StageStatus.SUCCEEDED


def test_falha_de_uma_nao_cancela_a_irma(db, control_plane):
    run = run_pronta_para_midia(db, control_plane)
    imagens_falhou = threading.Event()
    cancelado = []

    def audio(context, emit):
        assert imagens_falhou.wait(ESPERA)
        cancelado.append(context.cancel_event.is_set())
        return StageResult(current_items=1, total_items=1)

    def imagens(context, emit):
        return StageResult(
            failure_code="codex_usage_limit", failure_message="Cota do Codex esgotada"
        )

    vigiar(
        db,
        run.id,
        lambda db, rid: status_de(db, rid, StageName.IMAGENS) is StageStatus.FAILED,
        imagens_falhou,
    )
    worker = worker_paralelo(
        db, {StageName.AUDIO: FuncExecutor(audio), StageName.IMAGENS: FuncExecutor(imagens)}
    )

    processada = worker.run_once()

    assert cancelado == [False]
    assert status_de(db, run.id, StageName.AUDIO) is StageStatus.SUCCEEDED
    assert status_de(db, run.id, StageName.IMAGENS) is StageStatus.FAILED
    detalhe = control_plane.get_run(run.id).run
    assert processada is not None and processada.status is RunStatus.FAILED
    assert detalhe.status is RunStatus.FAILED
    assert detalhe.failure_code == "codex_usage_limit"
    assert detalhe.lease_owner is None


def test_falha_dupla_usa_a_primeira_em_ordem(db, control_plane):
    run = run_pronta_para_midia(db, control_plane)
    imagens_falhou = threading.Event()

    def audio(context, emit):
        assert imagens_falhou.wait(ESPERA)
        return StageResult(failure_code="tts_vulkan_oom", failure_message="Sem VRAM")

    def imagens(context, emit):
        return StageResult(
            failure_code="codex_usage_limit", failure_message="Cota do Codex esgotada"
        )

    vigiar(
        db,
        run.id,
        lambda db, rid: status_de(db, rid, StageName.IMAGENS) is StageStatus.FAILED,
        imagens_falhou,
    )
    worker = worker_paralelo(
        db, {StageName.AUDIO: FuncExecutor(audio), StageName.IMAGENS: FuncExecutor(imagens)}
    )

    worker.run_once()

    detalhe = control_plane.get_run(run.id).run
    assert status_de(db, run.id, StageName.AUDIO) is StageStatus.FAILED
    assert status_de(db, run.id, StageName.IMAGENS) is StageStatus.FAILED
    assert detalhe.status is RunStatus.FAILED
    assert (detalhe.failure_code, detalhe.failure_message) == ("tts_vulkan_oom", "Sem VRAM")


def test_pausa_durante_grupo_so_pausa_run_no_fim(db, control_plane):
    run = run_pronta_para_midia(db, control_plane)
    audio_fechou = threading.Event()
    visto = {}

    def audio(context, emit):
        visto["comando"] = control_plane.request_pause(
            context.run.id, idempotency_key="pausa-no-grupo"
        ).id
        return StageResult(current_items=1, total_items=1)

    def imagens(context, emit):
        assert audio_fechou.wait(ESPERA)
        atual = control_plane.get_run(context.run.id).run
        visto["lease_owner"] = atual.lease_owner
        visto["status"] = atual.status
        return StageResult(current_items=1, total_items=2)

    vigiar(
        db,
        run.id,
        lambda db, rid: status_de(db, rid, StageName.AUDIO) is StageStatus.PAUSED,
        audio_fechou,
    )
    worker = worker_paralelo(
        db, {StageName.AUDIO: FuncExecutor(audio), StageName.IMAGENS: FuncExecutor(imagens)}
    )

    processada = worker.run_once()

    assert visto["lease_owner"] == "worker-a"
    assert visto["status"] is RunStatus.PAUSING
    assert status_de(db, run.id, StageName.AUDIO) is StageStatus.PAUSED
    assert status_de(db, run.id, StageName.IMAGENS) is StageStatus.PAUSED
    detalhe = control_plane.get_run(run.id).run
    assert processada is not None and processada.status is RunStatus.PAUSED
    assert detalhe.status is RunStatus.PAUSED
    assert detalhe.lease_owner is None
    with db.connection() as conn:
        comando = ComandosRepository(conn).get(visto["comando"])
    assert comando is not None and comando.status is CommandStatus.APPLIED
    eventos = control_plane.events_after(0, run_id=run.id)
    pausas = [event for event in eventos if event.kind == "run.paused"]
    assert len(pausas) == 1
    assert sorted(pausas[0].payload["stages"]) == ["audio", "imagens"]


def test_perda_de_lease_cancela_o_grupo(db, control_plane):
    run = run_pronta_para_midia(db, control_plane)
    cancelados = []
    lock = threading.Lock()

    def expira_e_espera(context, emit):
        # O lease usa o relógio real; FIXED_NOW está no passado, então a
        # próxima renovação do heartbeat falha e `interrupt_expired` (com
        # FIXED_NOW) enxerga o lease vencido.
        with db.transaction(immediate=True) as conn:
            conn.execute(
                "UPDATE runs SET lease_expires_at = ? WHERE id = ?",
                ((FIXED_NOW - timedelta(seconds=1)).isoformat(), context.run.id),
            )
        visto = context.cancel_event.wait(ESPERA)
        with lock:
            cancelados.append(visto)
        return StageResult(current_items=1, total_items=1)

    def espera(context, emit):
        visto = context.cancel_event.wait(ESPERA)
        with lock:
            cancelados.append(visto)
        return StageResult(current_items=1, total_items=1)

    worker = worker_paralelo(
        db,
        {StageName.AUDIO: FuncExecutor(expira_e_espera), StageName.IMAGENS: FuncExecutor(espera)},
        heartbeat_seconds=0.01,
    )

    processada = worker.run_once()

    assert cancelados == [True, True]
    assert processada is not None and processada.status is RunStatus.INTERRUPTED
    assert status_de(db, run.id, StageName.AUDIO) is StageStatus.INTERRUPTED
    assert status_de(db, run.id, StageName.IMAGENS) is StageStatus.INTERRUPTED


def test_seletor_padrao_e_sequencial(db, control_plane):
    run = run_pronta_para_midia(db, control_plane)
    audio = FakeExecutor(StageResult(current_items=1, total_items=1))
    imagens = FakeExecutor(StageResult(current_items=1, total_items=1))
    worker = StudioWorker(
        db,
        worker_id="worker-a",
        lease_seconds=45,
        executors={StageName.AUDIO: audio, StageName.IMAGENS: imagens},
        now=lambda: FIXED_NOW,
    )

    worker.run_once()

    assert len(audio.contexts) == 1
    assert imagens.contexts == []
    assert status_de(db, run.id, StageName.IMAGENS) is StageStatus.PENDING

    worker.run_once()

    assert len(imagens.contexts) == 1
    assert status_de(db, run.id, StageName.IMAGENS) is StageStatus.SUCCEEDED


def test_falha_com_pausa_aceita_fecha_pausada_e_registra_a_falha(db, control_plane):
    run = run_pronta_para_midia(db, control_plane)
    audio_fechou = threading.Event()

    def audio(context, emit):
        control_plane.request_pause(context.run.id, idempotency_key="pausa-com-falha")
        return StageResult(
            current_items=3, total_items=5,
            failure_code="tts_vulkan_oom", failure_message="Sem VRAM",
        )

    def imagens(context, emit):
        assert audio_fechou.wait(ESPERA)
        return StageResult(current_items=1, total_items=1)

    vigiar(
        db,
        run.id,
        lambda db, rid: status_de(db, rid, StageName.AUDIO) is StageStatus.PAUSED,
        audio_fechou,
    )
    worker = worker_paralelo(
        db, {StageName.AUDIO: FuncExecutor(audio), StageName.IMAGENS: FuncExecutor(imagens)}
    )

    processada = worker.run_once()

    # A pausa vence: a retomada refaz a etapa. A falha fica visível nela.
    assert processada is not None and processada.status is RunStatus.PAUSED
    etapa = stage_for(control_plane, run.id, StageName.AUDIO)
    assert etapa.status is StageStatus.PAUSED
    assert (etapa.failure_code, etapa.failure_message) == ("tts_vulkan_oom", "Sem VRAM")
    falhas = [
        event
        for event in control_plane.events_after(0, run_id=run.id)
        if event.kind == "stage.failed"
    ]
    assert len(falhas) == 1
    assert falhas[0].stage_run_id == etapa.id
    assert falhas[0].level == "error"
    assert falhas[0].payload["failure_code"] == "tts_vulkan_oom"
    imagens_etapa = stage_for(control_plane, run.id, StageName.IMAGENS)
    assert imagens_etapa.status is StageStatus.PAUSED
    assert imagens_etapa.failure_code is None


def test_falha_ao_iniciar_a_segunda_etapa_interrompe_a_primeira(db, control_plane, monkeypatch):
    run = run_pronta_para_midia(db, control_plane)
    audio = FakeExecutor(StageResult(current_items=1, total_items=1))
    imagens = FakeExecutor(StageResult(current_items=1, total_items=1))
    worker = worker_paralelo(db, {StageName.AUDIO: audio, StageName.IMAGENS: imagens})
    original = worker._start_stage

    def iniciar(run_, stage, *, aplicar_pausa=True):
        if stage.stage is StageName.IMAGENS:
            raise RuntimeError("banco indisponível")
        return original(run_, stage, aplicar_pausa=aplicar_pausa)

    monkeypatch.setattr(worker, "_start_stage", iniciar)

    with pytest.raises(RuntimeError, match="banco indisponível"):
        worker.run_once()

    assert audio.contexts == [] and imagens.contexts == []
    assert status_de(db, run.id, StageName.AUDIO) is StageStatus.INTERRUPTED
    assert status_de(db, run.id, StageName.IMAGENS) is StageStatus.PENDING
    detalhe = control_plane.get_run(run.id).run
    assert detalhe.status is RunStatus.INTERRUPTED
    assert detalhe.lease_owner is None


def _audio_conclui_e_imagens_pausa(db, control_plane):
    """Grupo em que o Áudio fecha antes da pausa e as Imagens fecham pausadas."""
    run = run_pronta_para_midia(db, control_plane)
    audio_fechou = threading.Event()

    def audio(context, emit):
        return StageResult(current_items=1, total_items=1)

    def imagens(context, emit):
        assert audio_fechou.wait(ESPERA)
        control_plane.request_pause(context.run.id, idempotency_key="pausa-mista")
        return StageResult(current_items=1, total_items=2)

    vigiar(
        db,
        run.id,
        lambda db, rid: status_de(db, rid, StageName.AUDIO) is StageStatus.SUCCEEDED,
        audio_fechou,
    )
    executores = {StageName.AUDIO: FuncExecutor(audio), StageName.IMAGENS: FuncExecutor(imagens)}
    worker = worker_paralelo(db, executores)
    processada = worker.run_once()
    return run, worker, executores, processada


def test_pausa_mista_lista_so_as_etapas_pausadas(db, control_plane):
    run, _, _, processada = _audio_conclui_e_imagens_pausa(db, control_plane)

    assert processada is not None and processada.status is RunStatus.PAUSED
    assert status_de(db, run.id, StageName.AUDIO) is StageStatus.SUCCEEDED
    assert status_de(db, run.id, StageName.IMAGENS) is StageStatus.PAUSED
    pausas = [
        event for event in control_plane.events_after(0, run_id=run.id) if event.kind == "run.paused"
    ]
    assert len(pausas) == 1
    assert pausas[0].payload == {"stage": "imagens", "stages": ["imagens"]}
    assert pausas[0].stage_run_id == stage_for(control_plane, run.id, StageName.IMAGENS).id


def test_retomada_de_pausa_mista_refaz_so_a_pausada(db, control_plane):
    from forge.domain.paralelismo import etapas_prontas

    run, worker, executores, _ = _audio_conclui_e_imagens_pausa(db, control_plane)
    control_plane.request_resume(run.id, idempotency_key="retomar-mista")
    assert status_de(db, run.id, StageName.AUDIO) is StageStatus.SUCCEEDED
    assert status_de(db, run.id, StageName.IMAGENS) is StageStatus.PENDING

    executores[StageName.IMAGENS].func = lambda context, emit: StageResult(
        current_items=2, total_items=2
    )
    processada = worker.run_once()

    assert processada is not None and processada.status is RunStatus.RUNNING
    assert len(executores[StageName.AUDIO].contexts) == 1
    assert len(executores[StageName.IMAGENS].contexts) == 2
    assert status_de(db, run.id, StageName.AUDIO) is StageStatus.SUCCEEDED
    assert status_de(db, run.id, StageName.IMAGENS) is StageStatus.SUCCEEDED
    with db.connection() as conn:
        prontas = etapas_prontas(OperacaoRepository(conn).current_stages(run.id))
    assert [stage.stage for stage in prontas] == [StageName.MONTAGEM]
