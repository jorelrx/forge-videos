from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

import pytest

from forge.domain.operacao import (
    ETAPAS,
    Artifact,
    CommandStatus,
    ItemStatus,
    RunStatus,
    StageName,
    StageStatus,
    dependentes_de,
)
from forge.repositories.comandos import ComandosRepository, IdempotencyConflict
from forge.repositories.connection import Database
from forge.repositories.eventos import EventosRepository
from forge.repositories.operacao import OperacaoRepository
from forge.repositories.schema import init_db
from forge.domain.edicao import CHAVE_BEATS, CHAVE_CAUDA, CHAVE_PALAVRAS, BeatEditado, EdicaoRun
from forge.services.control_plane import ControlPlaneService, EdicaoInvalida, HistoricoSomenteLeitura
from forge.services.maquina_estados import TransicaoInvalida

FIXED_NOW = datetime(2026, 9, 12, 15, 30, tzinfo=UTC)


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "forge.db")
    init_db(database)
    return database


@pytest.fixture
def control_plane(db):
    return ControlPlaneService(db, now=lambda: FIXED_NOW)


def enqueue(control_plane: ControlPlaneService, *, tema: str = "Tema", priority: int = 50):
    return control_plane.enqueue_video(
        tema=tema,
        tese="Tese",
        priority=priority,
        config_snapshot={"locale": "pt-BR", "render": {"quality": "alta"}},
        workflow_version=2,
        git_commit="abc123",
    )


def save_run_status(
    db: Database,
    run_id: str,
    status: RunStatus,
    **updates: object,
):
    with db.transaction(immediate=True) as conn:
        repo = OperacaoRepository(conn)
        run = repo.get_run(run_id)
        assert run is not None
        return repo.save_run(run.model_copy(update={"status": status, **updates}))


def stage_for(db: Database, run_id: str, name: StageName):
    with db.connection() as conn:
        stages = OperacaoRepository(conn).current_stages(run_id)
    return next(stage for stage in stages if stage.stage is name)


def artifact_for(run_id: str, stage_run_id: str, *, artifact_id: str) -> Artifact:
    return Artifact(
        id=artifact_id,
        run_id=run_id,
        stage_run_id=stage_run_id,
        kind="roteiro",
        relative_path=f"artefatos/{artifact_id}.md",
        sha256="a" * 64,
        size_bytes=12,
        mime_type="text/markdown",
        metadata={"language": "pt-BR"},
        is_current=True,
        created_at=FIXED_NOW,
    )


def count_rows(db: Database, table: str, run_id: str) -> int:
    with db.connection() as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE run_id = ?", (run_id,)).fetchone()[0]


def test_enqueue_is_atomic_and_detail_has_eight_stages_and_queued_event(control_plane, db):
    video, run = enqueue(control_plane)

    detail = control_plane.get_run(run.id)
    events = control_plane.events_after(0, run_id=run.id)

    assert detail.run == run
    assert detail.run.video_id == video.id
    assert [stage.stage for stage in detail.stages] == list(ETAPAS)
    assert len(detail.stages) == 8
    assert detail.artifacts == []
    assert [(event.kind, event.run_id) for event in events] == [("run.queued", run.id)]


def test_getters_delegate_read_projections_and_unknown_run_is_key_error(control_plane, db):
    _, low = enqueue(control_plane, tema="low", priority=10)
    _, high = enqueue(control_plane, tema="high", priority=90)
    roteiro = stage_for(db, high.id, StageName.ROTEIRO)
    with db.transaction(immediate=True) as conn:
        OperacaoRepository(conn).register_artifact(
            artifact_for(high.id, roteiro.id, artifact_id="high-roteiro")
        )
        EventosRepository(conn).append(
            kind="stage.started",
            level="info",
            message="started",
            payload={"stage": "roteiro"},
            run_id=high.id,
            stage_run_id=roteiro.id,
        )

    assert [run.id for run in control_plane.list_queue()] == [high.id, low.id]
    assert [run.id for run in control_plane.list_runs(limit=1, offset=1)] == [low.id]
    assert [artifact.id for artifact in control_plane.get_run(high.id).artifacts] == ["high-roteiro"]
    assert [event.kind for event in control_plane.events_after(0, run_id=high.id)] == [
        "run.queued",
        "stage.started",
    ]
    with pytest.raises(KeyError) as error:
        control_plane.get_run("missing-run")
    assert error.value.args == ("missing-run",)


def test_get_run_uses_one_snapshot_when_retry_commits_between_reads(control_plane, db, monkeypatch):
    _, run = enqueue(control_plane)
    save_run_status(db, run.id, RunStatus.FAILED)
    reader_selected = threading.Event()
    writer_committed = threading.Event()
    reader_errors: list[BaseException] = []
    reader_details = []
    original_get_run = OperacaoRepository.get_run

    def get_run_and_wait_after_reader_select(self, run_id: str):
        result = original_get_run(self, run_id)
        if threading.current_thread().name == "snapshot-reader":
            reader_selected.set()
            if not writer_committed.wait(timeout=5):
                raise TimeoutError("writer did not commit while reader was paused")
        return result

    monkeypatch.setattr(OperacaoRepository, "get_run", get_run_and_wait_after_reader_select)

    def reader() -> None:
        try:
            reader_details.append(control_plane.get_run(run.id))
        except BaseException as error:  # noqa: BLE001 - the test reports reader failures
            reader_errors.append(error)

    reader_thread = threading.Thread(target=reader, name="snapshot-reader")
    reader_thread.start()
    assert reader_selected.wait(timeout=5)
    control_plane.request_retry_stage(run.id, StageName.ROTEIRO, idempotency_key="retry-snapshot")
    writer_committed.set()
    reader_thread.join(timeout=5)

    assert not reader_thread.is_alive()
    assert reader_errors == []
    assert len(reader_details) == 1
    detail = reader_details[0]
    assert detail.run.status is RunStatus.FAILED
    assert next(stage for stage in detail.stages if stage.stage is StageName.ROTEIRO).attempt == 1


def test_claim_emits_exact_event_payload_and_empty_queue_has_no_event(control_plane):
    _, run = enqueue(control_plane)

    claimed = control_plane.claim_next("worker-a", lease_seconds=45)
    empty = control_plane.claim_next("worker-b", lease_seconds=45)
    events = control_plane.events_after(0, run_id=run.id)

    assert claimed is not None
    assert claimed.id == run.id
    assert claimed.status is RunStatus.PREPARING
    assert empty is None
    assert [(event.kind, event.payload) for event in events] == [
        ("run.queued", {}),
        ("run.claimed", {"worker_id": "worker-a", "lease_seconds": 45}),
    ]


@pytest.mark.parametrize(
    ("worker_id", "lease_seconds"),
    [("   ", 45), ("worker-a", 0)],
)
def test_claim_validation_errors_propagate_without_events(control_plane, worker_id, lease_seconds):
    _, run = enqueue(control_plane)

    with pytest.raises(ValueError):
        control_plane.claim_next(worker_id, lease_seconds=lease_seconds)

    assert [event.kind for event in control_plane.events_after(0, run_id=run.id)] == ["run.queued"]


def test_renew_lease_emits_event_only_for_active_owner(control_plane):
    _, run = enqueue(control_plane)
    claimed = control_plane.claim_next("worker-a", lease_seconds=45)
    assert claimed is not None

    assert control_plane.renew_lease(run.id, "worker-b", lease_seconds=45) is None
    renewed = control_plane.renew_lease(run.id, "worker-a", lease_seconds=45)

    assert renewed is not None
    assert renewed.lease_owner == "worker-a"
    assert [
        (event.kind, event.payload)
        for event in control_plane.events_after(0, run_id=run.id)
    ] == [
        ("run.queued", {}),
        ("run.claimed", {"worker_id": "worker-a", "lease_seconds": 45}),
        ("run.lease_renewed", {"worker_id": "worker-a", "lease_seconds": 45}),
    ]


def test_interrupt_expired_records_recoverable_interruption(control_plane, db):
    _, run = enqueue(control_plane)
    claimed = control_plane.claim_next("worker-a", lease_seconds=45)
    assert claimed is not None
    stage = stage_for(db, run.id, StageName.PREPARACAO)
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "UPDATE runs SET status = ?, lease_expires_at = ? WHERE id = ?",
            (
                RunStatus.RUNNING.value,
                (FIXED_NOW - timedelta(seconds=1)).isoformat(),
                run.id,
            ),
        )
        conn.execute(
            "UPDATE stage_runs SET status = ? WHERE id = ?",
            (StageStatus.RUNNING.value, stage.id),
        )

    interrupted = control_plane.interrupt_expired()

    assert [item.id for item in interrupted] == [run.id]
    assert control_plane.get_run(run.id).run.status is RunStatus.INTERRUPTED
    assert next(
        item for item in control_plane.get_run(run.id).stages if item.id == stage.id
    ).status is StageStatus.INTERRUPTED
    assert [
        (event.kind, event.payload)
        for event in control_plane.events_after(0, run_id=run.id)
    ] == [
        ("run.queued", {}),
        ("run.claimed", {"worker_id": "worker-a", "lease_seconds": 45}),
        ("run.interrupted", {"reason": "lease_expired"}),
    ]


def test_resume_revoga_pausa_pendente_antes_da_interrupcao(control_plane, db):
    _, run = enqueue(control_plane)
    save_run_status(db, run.id, RunStatus.RUNNING)
    pause = control_plane.request_pause(run.id, idempotency_key="pause-before-crash")
    save_run_status(db, run.id, RunStatus.INTERRUPTED)

    control_plane.request_resume(run.id, idempotency_key="resume-after-crash")

    with db.connection() as conn:
        obsolete = ComandosRepository(conn).get(pause.id)
    assert obsolete.status is CommandStatus.REJECTED
    assert obsolete.result["reason"] == "superseded_by_resume"
    assert control_plane.get_run(run.id).run.status is RunStatus.QUEUED


@pytest.mark.parametrize(
    "initial_status",
    [RunStatus.PREPARING, RunStatus.RUNNING, RunStatus.VALIDATING],
)
def test_pause_valid_paths_set_timestamp_and_are_idempotent(control_plane, db, initial_status):
    _, run = enqueue(control_plane)
    save_run_status(db, run.id, initial_status)

    command = control_plane.request_pause(run.id, idempotency_key="pause-1")
    duplicate = control_plane.request_pause(run.id, idempotency_key="pause-1")
    paused = control_plane.get_run(run.id).run
    events = control_plane.events_after(0, run_id=run.id)

    assert command.status is CommandStatus.ACCEPTED
    assert duplicate.id == command.id
    assert paused.status is RunStatus.PAUSING
    assert paused.pause_requested_at == FIXED_NOW
    assert [event.kind for event in events] == ["run.queued", "command.pause_requested"]


@pytest.mark.parametrize("status", [RunStatus.PAUSED, RunStatus.QUEUED])
def test_pause_invalid_transition_rolls_back_new_command_and_side_effects(control_plane, db, status):
    _, run = enqueue(control_plane)
    save_run_status(db, run.id, status)
    before_events = control_plane.events_after(0, run_id=run.id)

    with pytest.raises(TransicaoInvalida):
        control_plane.request_pause(run.id, idempotency_key=f"pause-{status.value}")

    persisted = control_plane.get_run(run.id).run
    assert persisted.status is status
    assert persisted.pause_requested_at is None
    assert count_rows(db, "commands", run.id) == 0
    assert control_plane.events_after(0, run_id=run.id) == before_events


@pytest.mark.parametrize("status", [RunStatus.PAUSED, RunStatus.FAILED, RunStatus.INTERRUPTED])
def test_resume_requeues_clears_fields_and_duplicate_wins(control_plane, db, status):
    _, run = enqueue(control_plane)
    save_run_status(
        db,
        run.id,
        status,
        lease_owner="worker-a",
        lease_expires_at=FIXED_NOW + timedelta(minutes=1),
        pause_requested_at=FIXED_NOW - timedelta(minutes=1),
        finished_at=FIXED_NOW,
        failure_code="boom",
        failure_message="failure",
    )

    command = control_plane.request_resume(run.id, idempotency_key=f"resume-{status.value}")
    duplicate = control_plane.request_resume(run.id, idempotency_key=f"resume-{status.value}")
    resumed = control_plane.get_run(run.id).run
    with db.connection() as conn:
        persisted_command = ComandosRepository(conn).get(command.id)

    assert command.status is CommandStatus.APPLIED
    assert command.applied_at is not None
    assert persisted_command is not None
    assert persisted_command.applied_at is not None
    assert duplicate.id == command.id
    assert resumed.status is RunStatus.QUEUED
    assert resumed.lease_owner is None
    assert resumed.lease_expires_at is None
    assert resumed.pause_requested_at is None
    assert resumed.finished_at is None
    assert resumed.failure_code is None
    assert resumed.failure_message is None
    assert [event.kind for event in control_plane.events_after(0, run_id=run.id)] == [
        "run.queued",
        "run.queued",
    ]


@pytest.mark.parametrize("status", [RunStatus.PAUSED, RunStatus.FAILED])
def test_resume_requeues_current_paused_or_failed_stage_without_touching_future_or_history(
    control_plane, db, status
):
    _, run = enqueue(control_plane)
    current = stage_for(db, run.id, StageName.PREPARACAO)
    future = stage_for(db, run.id, StageName.PESQUISA)
    with db.transaction(immediate=True) as conn:
        repo = OperacaoRepository(conn)
        repo.save_run(repo.get_run(run.id).model_copy(update={"status": status}))
        repo.save_stage(
            current.model_copy(
                update={
                    "status": StageStatus.PAUSED if status is RunStatus.PAUSED else StageStatus.FAILED,
                    "current_items": 2,
                    "total_items": 4,
                    "progress": 0.5,
                    "started_at": FIXED_NOW,
                    "finished_at": FIXED_NOW,
                    "failure_code": "boom" if status is RunStatus.FAILED else None,
                    "failure_message": "falhou" if status is RunStatus.FAILED else None,
                }
            )
        )

    control_plane.request_resume(run.id, idempotency_key=f"resume-current-{status.value}")

    resumed_current = stage_for(db, run.id, StageName.PREPARACAO)
    resumed_future = stage_for(db, run.id, StageName.PESQUISA)
    with db.connection() as conn:
        history_count = conn.execute(
            "SELECT COUNT(*) FROM stage_runs WHERE run_id = ? AND stage = ?",
            (run.id, StageName.PREPARACAO.value),
        ).fetchone()[0]
    assert resumed_current.status is StageStatus.PENDING
    assert resumed_current.current_items == 0
    assert resumed_current.total_items == 0
    assert resumed_current.progress == 0
    assert resumed_current.started_at is None
    assert resumed_current.finished_at is None
    assert resumed_current.failure_code is None
    assert resumed_current.failure_message is None
    assert resumed_future == future
    assert history_count == 1


def test_interrupting_expired_pausing_run_interrupts_its_running_stage_and_resume_requeues_it(
    control_plane, db
):
    _, run = enqueue(control_plane)
    claimed = control_plane.claim_next("worker-a", lease_seconds=45)
    assert claimed is not None
    control_plane.request_pause(run.id, idempotency_key="pause-in-flight")
    current = stage_for(db, run.id, StageName.PREPARACAO)
    with db.transaction(immediate=True) as conn:
        repo = OperacaoRepository(conn)
        repo.save_stage(current.model_copy(update={"status": StageStatus.RUNNING}))
        conn.execute(
            "UPDATE runs SET lease_expires_at = ? WHERE id = ?",
            ((FIXED_NOW - timedelta(seconds=1)).isoformat(), run.id),
        )

    control_plane.interrupt_expired()

    interrupted = control_plane.get_run(run.id)
    assert interrupted.run.status is RunStatus.INTERRUPTED
    assert stage_for(db, run.id, StageName.PREPARACAO).status is StageStatus.INTERRUPTED
    control_plane.request_resume(run.id, idempotency_key="resume-in-flight")
    assert stage_for(db, run.id, StageName.PREPARACAO).status is StageStatus.PENDING


def test_resume_invalid_transition_rolls_back_command_and_side_effects(control_plane, db):
    _, run = enqueue(control_plane)
    save_run_status(db, run.id, RunStatus.RUNNING, lease_owner="worker-a")
    before_events = control_plane.events_after(0, run_id=run.id)

    with pytest.raises(TransicaoInvalida):
        control_plane.request_resume(run.id, idempotency_key="resume-invalid")

    persisted = control_plane.get_run(run.id).run
    assert persisted.status is RunStatus.RUNNING
    assert persisted.lease_owner == "worker-a"
    assert count_rows(db, "commands", run.id) == 0
    assert control_plane.events_after(0, run_id=run.id) == before_events


@pytest.mark.parametrize(
    "initial_status", [RunStatus.PAUSED, RunStatus.FAILED, RunStatus.COMPLETED]
)
def test_retry_invalidates_exact_downstream_artifacts_and_preserves_history(
    control_plane, db, initial_status
):
    _, run = enqueue(control_plane)
    save_run_status(
        db,
        run.id,
        initial_status,
        lease_owner="worker-a",
        lease_expires_at=FIXED_NOW + timedelta(minutes=1),
        pause_requested_at=FIXED_NOW - timedelta(minutes=1),
        finished_at=FIXED_NOW,
        failure_code="boom",
        failure_message="failure",
    )
    roteiro = stage_for(db, run.id, StageName.ROTEIRO)
    pesquisa = stage_for(db, run.id, StageName.PESQUISA)
    with db.transaction(immediate=True) as conn:
        repo = OperacaoRepository(conn)
        repo.register_artifact(artifact_for(run.id, roteiro.id, artifact_id="roteiro-old"))
        repo.register_artifact(artifact_for(run.id, pesquisa.id, artifact_id="pesquisa-current"))

    command = control_plane.request_retry_stage(
        run.id, StageName.ROTEIRO, idempotency_key=f"retry-{initial_status.value}"
    )
    duplicate = control_plane.request_retry_stage(
        run.id, StageName.ROTEIRO, idempotency_key=f"retry-{initial_status.value}"
    )
    detail = control_plane.get_run(run.id)
    all_artifacts = []
    with db.connection() as conn:
        repo = OperacaoRepository(conn)
        all_artifacts = repo.list_artifacts(run.id, current_only=False)
        history = conn.execute(
            "SELECT stage, attempt, status FROM stage_runs WHERE run_id = ? ORDER BY stage, attempt",
            (run.id,),
        ).fetchall()
        persisted_command = ComandosRepository(conn).get(command.id)

    dependent = dependentes_de(StageName.ROTEIRO)
    current_by_stage = {stage.stage: stage for stage in detail.stages}
    attempts_by_stage = {
        row["stage"]: [item[1:] for item in history if item[0] == row["stage"]]
        for row in history
    }

    assert command.status is CommandStatus.APPLIED
    assert command.applied_at is not None
    assert persisted_command is not None
    assert persisted_command.applied_at is not None
    assert duplicate.id == command.id
    assert detail.run.status is RunStatus.QUEUED
    assert detail.run.lease_owner is None
    assert detail.run.lease_expires_at is None
    assert detail.run.pause_requested_at is None
    assert detail.run.finished_at is None
    assert detail.run.failure_code is None
    assert detail.run.failure_message is None
    assert [current_by_stage[stage].attempt for stage in dependent] == [2] * len(dependent)
    assert [current_by_stage[stage].attempt for stage in ETAPAS[:2]] == [1, 1]
    assert all(attempts_by_stage[stage.value][0] == (1, StageStatus.INVALIDATED.value) for stage in dependent)
    assert {(artifact.id, artifact.is_current) for artifact in all_artifacts} == {
        ("roteiro-old", False),
        ("pesquisa-current", True),
    }
    events = control_plane.events_after(0, run_id=run.id)
    assert [event.kind for event in events[-2:]] == ["stages.invalidated", "run.queued"]
    assert events[-2].payload == {"stages": [stage.value for stage in dependent]}
    assert count_rows(db, "stage_runs", run.id) == 8 + len(dependent)


@pytest.mark.parametrize("status", [RunStatus.RUNNING, RunStatus.INTERRUPTED])
def test_retry_invalid_transition_keeps_commands_attempts_artifacts_and_events_unchanged(
    control_plane, db, status
):
    _, run = enqueue(control_plane)
    save_run_status(db, run.id, status)
    roteiro = stage_for(db, run.id, StageName.ROTEIRO)
    with db.transaction(immediate=True) as conn:
        OperacaoRepository(conn).register_artifact(
            artifact_for(run.id, roteiro.id, artifact_id="roteiro-current")
        )
    before_events = control_plane.events_after(0, run_id=run.id)
    before_stages = control_plane.get_run(run.id).stages
    before_run = control_plane.get_run(run.id).run

    with pytest.raises(TransicaoInvalida):
        control_plane.request_retry_stage(
            run.id, StageName.ROTEIRO, idempotency_key=f"retry-invalid-{status.value}"
        )

    assert count_rows(db, "commands", run.id) == 0
    assert control_plane.get_run(run.id).run == before_run
    assert control_plane.get_run(run.id).stages == before_stages
    assert [artifact.id for artifact in control_plane.get_run(run.id).artifacts] == ["roteiro-current"]
    assert control_plane.events_after(0, run_id=run.id) == before_events


def test_retry_rolls_back_every_partial_write_when_event_append_fails(control_plane, db, monkeypatch):
    _, run = enqueue(control_plane)
    save_run_status(db, run.id, RunStatus.FAILED)
    roteiro = stage_for(db, run.id, StageName.ROTEIRO)
    with db.transaction(immediate=True) as conn:
        OperacaoRepository(conn).register_artifact(
            artifact_for(run.id, roteiro.id, artifact_id="roteiro-current")
        )
    before_events = control_plane.events_after(0, run_id=run.id)

    def fail_append(self, **kwargs):
        raise RuntimeError("event store unavailable")

    monkeypatch.setattr(EventosRepository, "append", fail_append)
    with pytest.raises(RuntimeError, match="event store unavailable"):
        control_plane.request_retry_stage(run.id, StageName.ROTEIRO, idempotency_key="retry-fails")

    detail = control_plane.get_run(run.id)
    assert detail.run.status is RunStatus.FAILED
    assert [(stage.stage, stage.attempt) for stage in detail.stages] == [
        (stage, 1) for stage in ETAPAS
    ]
    assert [artifact.id for artifact in detail.artifacts] == ["roteiro-current"]
    assert count_rows(db, "commands", run.id) == 0
    assert control_plane.events_after(0, run_id=run.id) == before_events


def test_cross_payload_idempotency_conflict_propagates_without_side_effects(control_plane, db):
    _, run = enqueue(control_plane)
    save_run_status(db, run.id, RunStatus.RUNNING)
    control_plane.request_pause(run.id, idempotency_key="same-key")
    before_events = control_plane.events_after(0, run_id=run.id)

    with pytest.raises(IdempotencyConflict):
        control_plane.request_retry_stage(run.id, StageName.ROTEIRO, idempotency_key="same-key")

    assert control_plane.get_run(run.id).run.status is RunStatus.PAUSING
    assert count_rows(db, "commands", run.id) == 1
    assert control_plane.events_after(0, run_id=run.id) == before_events


def _preparar_paralelas(db, run_id, status_run, **por_etapa):
    """Run com as etapas até plano_midia concluídas e o resto como pedido."""
    base = {
        StageName.PREPARACAO: StageStatus.SUCCEEDED,
        StageName.PESQUISA: StageStatus.SUCCEEDED,
        StageName.ROTEIRO: StageStatus.SUCCEEDED,
        StageName.PLANO_MIDIA: StageStatus.SUCCEEDED,
    }
    base.update({StageName(nome): status for nome, status in por_etapa.items()})
    save_run_status(db, run_id, status_run)
    with db.transaction(immediate=True) as conn:
        repo = OperacaoRepository(conn)
        for nome, status in base.items():
            atual = stage_for(db, run_id, nome)
            repo.save_stage(atual.model_copy(update={
                "status": status,
                "current_items": 3, "total_items": 5, "progress": 0.6,
                "started_at": FIXED_NOW,
                "finished_at": FIXED_NOW if status is not StageStatus.RUNNING else None,
            }))


def _artefato_corrente(db, run_id, nome, artifact_id):
    etapa = stage_for(db, run_id, nome)
    with db.transaction(immediate=True) as conn:
        OperacaoRepository(conn).register_artifact(
            artifact_for(run_id, etapa.id, artifact_id=artifact_id)
        )


@pytest.mark.parametrize(
    ("refeita", "mantida", "invalidadas"),
    [
        (StageName.AUDIO, StageName.IMAGENS, ["audio", "montagem", "validacao"]),
        (StageName.IMAGENS, StageName.AUDIO, ["imagens", "montagem", "validacao"]),
    ],
)
def test_retry_de_uma_paralela_mantem_a_outra(control_plane, db, refeita, mantida, invalidadas):
    # Grafo: Áudio e Imagens são irmãs; refazer uma não invalida a outra.
    _, run = enqueue(control_plane)
    _preparar_paralelas(
        db, run.id, RunStatus.COMPLETED,
        audio=StageStatus.SUCCEEDED, imagens=StageStatus.SUCCEEDED,
        montagem=StageStatus.SUCCEEDED, validacao=StageStatus.SUCCEEDED,
    )
    _artefato_corrente(db, run.id, mantida, "mantido")

    control_plane.request_retry_stage(run.id, refeita, idempotency_key="k")

    assert stage_for(db, run.id, mantida).status is StageStatus.SUCCEEDED
    assert stage_for(db, run.id, refeita).status is StageStatus.PENDING
    with db.connection() as conn:
        artefatos = {
            a.id: a.is_current
            for a in OperacaoRepository(conn).list_artifacts(run.id, current_only=False)
        }
    assert artefatos["mantido"] is True
    evento = [
        e for e in control_plane.events_after(0, run_id=run.id) if e.kind == "stages.invalidated"
    ][-1]
    assert evento.payload == {"stages": invalidadas}


def test_retry_reseta_irma_parada(control_plane, db):
    _, run = enqueue(control_plane)
    _preparar_paralelas(
        db, run.id, RunStatus.FAILED,
        audio=StageStatus.SUCCEEDED, imagens=StageStatus.FAILED,
    )
    with db.transaction(immediate=True) as conn:
        repo = OperacaoRepository(conn)
        repo.save_stage(stage_for(db, run.id, StageName.IMAGENS).model_copy(
            update={"failure_code": "boom", "failure_message": "falhou"}))

    control_plane.request_retry_stage(run.id, StageName.AUDIO, idempotency_key="k")

    imagens = stage_for(db, run.id, StageName.IMAGENS)
    assert imagens.status is StageStatus.PENDING
    assert (imagens.progress, imagens.current_items, imagens.total_items) == (0, 0, 0)
    assert imagens.failure_code is None and imagens.started_at is None
    evento = [
        e for e in control_plane.events_after(0, run_id=run.id) if e.kind == "stages.invalidated"
    ][-1]
    assert evento.payload["stages"] == ["audio", "imagens", "montagem", "validacao"]


def test_resume_reseta_todas_as_paradas(control_plane, db):
    _, run = enqueue(control_plane)
    _preparar_paralelas(
        db, run.id, RunStatus.INTERRUPTED,
        audio=StageStatus.INTERRUPTED, imagens=StageStatus.PAUSED,
    )

    control_plane.request_resume(run.id, idempotency_key="k")

    for nome in (StageName.AUDIO, StageName.IMAGENS):
        etapa = stage_for(db, run.id, nome)
        assert etapa.status is StageStatus.PENDING
        assert etapa.progress == 0 and etapa.current_items == 0


def test_interrupt_orphan_interrompe_todas_as_running(control_plane, db):
    _, run = enqueue(control_plane)
    _preparar_paralelas(
        db, run.id, RunStatus.RUNNING,
        audio=StageStatus.RUNNING, imagens=StageStatus.RUNNING,
    )
    ids = [stage_for(db, run.id, n).id for n in (StageName.AUDIO, StageName.IMAGENS)]

    interrupted = control_plane.interrupt_orphan_stages(run.id, ids)

    assert interrupted is not None and interrupted.status is RunStatus.INTERRUPTED
    for nome in (StageName.AUDIO, StageName.IMAGENS):
        assert stage_for(db, run.id, nome).status is StageStatus.INTERRUPTED
    eventos = [
        e for e in control_plane.events_after(0, run_id=run.id) if e.kind == "run.interrupted"
    ]
    assert len(eventos) == 1
    assert eventos[0].payload == {"reason": "owner_lost", "stages": ["audio", "imagens"]}


def _itens_com_um_em_execucao(db, run_id, nome):
    """Itens da etapa como a queda os deixa: um concluído e um ainda `running`."""
    etapa = stage_for(db, run_id, nome)
    with db.transaction(immediate=True) as conn:
        repo = OperacaoRepository(conn)
        itens = repo.upsert_work_items(etapa.id, [
            {"item_key": "x001", "input": {"id": "x001"}, "input_hash": "a" * 64},
            {"item_key": "x002", "input": {"id": "x002"}, "input_hash": "b" * 64},
        ])
        for item in itens:
            repo.start_work_item(item.id)
        repo.finish_work_item(itens[0].id, ItemStatus.SUCCEEDED)
    return etapa.id


def _status_dos_itens(db, stage_run_id):
    with db.connection() as conn:
        return {
            item.item_key: item.status
            for item in OperacaoRepository(conn).list_work_items(stage_run_id)
        }


def test_resume_devolve_a_pending_o_item_que_a_queda_deixou_running(control_plane, db):
    # A queda (reboot, worker morto) pega um item no meio: ele fica `running`.
    # Sem o reset, o filho da retomada reemite `item.started` e o projetor
    # recusa `running -> started`, reprovando a etapa depois de todo o trabalho.
    _, run = enqueue(control_plane)
    _preparar_paralelas(
        db, run.id, RunStatus.INTERRUPTED,
        audio=StageStatus.INTERRUPTED, imagens=StageStatus.PENDING,
    )
    stage_run_id = _itens_com_um_em_execucao(db, run.id, StageName.AUDIO)

    control_plane.request_resume(run.id, idempotency_key="k")

    assert _status_dos_itens(db, stage_run_id) == {
        "x001": ItemStatus.SUCCEEDED,
        "x002": ItemStatus.PENDING,
    }


def test_retry_devolve_a_pending_o_item_running_da_irma_parada(control_plane, db):
    _, run = enqueue(control_plane)
    _preparar_paralelas(
        db, run.id, RunStatus.FAILED,
        audio=StageStatus.FAILED, imagens=StageStatus.INTERRUPTED,
    )
    stage_run_id = _itens_com_um_em_execucao(db, run.id, StageName.IMAGENS)

    control_plane.request_retry_stage(run.id, StageName.AUDIO, idempotency_key="k")

    assert _status_dos_itens(db, stage_run_id) == {
        "x001": ItemStatus.SUCCEEDED,
        "x002": ItemStatus.PENDING,
    }


# --- Edição da run -----------------------------------------------------------

BEATS_VALIDOS = frozenset({"b01", "b02", "b03"})


def _run_concluida(control_plane, db, **snapshot_extra):
    _, run = enqueue(control_plane)
    _preparar_paralelas(
        db, run.id, RunStatus.COMPLETED,
        audio=StageStatus.SUCCEEDED, imagens=StageStatus.SUCCEEDED,
        montagem=StageStatus.SUCCEEDED, validacao=StageStatus.SUCCEEDED,
    )
    if snapshot_extra:
        atual = control_plane.get_run(run.id).run
        save_run_status(
            db, run.id, RunStatus.COMPLETED,
            config_snapshot={**atual.config_snapshot, **snapshot_extra},
        )
    return run


def _editar(control_plane, run_id, edicao, *, sortear=None, key="ed-1", semente_padrao=42):
    kwargs = {} if sortear is None else {"sortear": sortear}
    return control_plane.editar_run(
        run_id, edicao,
        beats_validos=BEATS_VALIDOS, semente_padrao=semente_padrao,
        idempotency_key=key, **kwargs,
    )


def _status(db, run_id):
    return {nome: stage_for(db, run_id, nome).status for nome in ETAPAS}


def test_editar_so_legenda_invalida_montagem_e_validacao(control_plane, db):
    run = _run_concluida(control_plane, db)

    command = _editar(control_plane, run.id, EdicaoRun(palavras_legenda=2))

    detalhe = control_plane.get_run(run.id)
    assert command.stage is StageName.MONTAGEM
    assert detalhe.run.status is RunStatus.QUEUED
    assert detalhe.run.config_snapshot[CHAVE_PALAVRAS] == 2
    assert CHAVE_BEATS not in detalhe.run.config_snapshot
    status = _status(db, run.id)
    assert status[StageName.MONTAGEM] is StageStatus.PENDING
    assert status[StageName.VALIDACAO] is StageStatus.PENDING
    assert status[StageName.IMAGENS] is StageStatus.SUCCEEDED
    assert status[StageName.AUDIO] is StageStatus.SUCCEEDED
    eventos = control_plane.events_after(0, run_id=run.id)
    editada = [e for e in eventos if e.kind == "run.editada"]
    assert len(editada) == 1
    assert editada[0].payload == {"palavras_legenda": 2, "beats": []}
    assert [e.kind for e in eventos[-2:]] == ["stages.invalidated", "run.queued"]
    assert eventos[-2].payload == {"stages": ["montagem", "validacao"]}


def test_editar_cauda_grava_no_snapshot(control_plane, db):
    run = _run_concluida(control_plane, db)

    _editar(control_plane, run.id, EdicaoRun(cauda_final_segundos=0))

    assert control_plane.get_run(run.id).run.config_snapshot[CHAVE_CAUDA] == 0
    editada = [e for e in control_plane.events_after(0, run_id=run.id) if e.kind == "run.editada"]
    assert editada[0].payload == {"cauda_final_segundos": 0, "beats": []}


def test_editar_beat_invalida_a_partir_de_imagens_e_sorteia_semente(control_plane, db):
    run = _run_concluida(control_plane, db)

    command = _editar(
        control_plane, run.id, EdicaoRun(beats=[BeatEditado(id="b02")]),
        sortear=iter([42, 77]).__next__, semente_padrao=42,
    )

    detalhe = control_plane.get_run(run.id)
    assert command.stage is StageName.IMAGENS
    assert detalhe.run.config_snapshot[CHAVE_BEATS] == {"b02": {"semente": 77, "prompt": None}}
    status = _status(db, run.id)
    assert status[StageName.IMAGENS] is StageStatus.PENDING
    assert status[StageName.MONTAGEM] is StageStatus.PENDING
    assert status[StageName.AUDIO] is StageStatus.SUCCEEDED
    editada = [e for e in control_plane.events_after(0, run_id=run.id) if e.kind == "run.editada"]
    assert editada[0].payload == {"beats": ["b02"]}
    assert "77" not in editada[0].message


def test_editar_beat_usa_image_seed_do_snapshot_como_semente_atual(control_plane, db):
    run = _run_concluida(control_plane, db, image_seed=7)

    _editar(
        control_plane, run.id, EdicaoRun(beats=[BeatEditado(id="b01")]),
        sortear=iter([7, 42]).__next__, semente_padrao=99,
    )

    assert control_plane.get_run(run.id).run.config_snapshot[CHAVE_BEATS]["b01"]["semente"] == 42


def test_editar_beat_duas_vezes_troca_a_semente_editada(control_plane, db):
    run = _run_concluida(
        control_plane, db, **{CHAVE_BEATS: {"b02": {"semente": 77, "prompt": None}}},
    )

    _editar(
        control_plane, run.id, EdicaoRun(beats=[BeatEditado(id="b02")]),
        sortear=iter([77, 5]).__next__, semente_padrao=42,
    )

    assert control_plane.get_run(run.id).run.config_snapshot[CHAVE_BEATS]["b02"] == {
        "semente": 5, "prompt": None,
    }


def test_refazer_beat_com_prompt_editado_mantem_o_prompt(control_plane, db):
    run = _run_concluida(
        control_plane, db, **{CHAVE_BEATS: {"b02": {"semente": 77, "prompt": "editado"}}},
    )

    _editar(
        control_plane, run.id, EdicaoRun(beats=[BeatEditado(id="b02")]),
        sortear=iter([77, 5]).__next__, semente_padrao=42,
    )

    assert control_plane.get_run(run.id).run.config_snapshot[CHAVE_BEATS]["b02"] == {
        "semente": 5, "prompt": "editado",
    }


def test_editar_prompt_troca_semente_tambem(control_plane, db):
    run = _run_concluida(
        control_plane, db,
        **{CHAVE_BEATS: {"b01": {"semente": 11, "prompt": None}}},
    )

    _editar(
        control_plane, run.id,
        EdicaoRun(beats=[BeatEditado(id="b03", prompt="  nebulosa fria  ")]),
        sortear=iter([42, 9]).__next__, semente_padrao=42,
    )

    beats = control_plane.get_run(run.id).run.config_snapshot[CHAVE_BEATS]
    assert beats["b03"] == {"semente": 9, "prompt": "nebulosa fria"}
    # Beat editado antes e fora deste pedido continua como estava.
    assert beats["b01"] == {"semente": 11, "prompt": None}


@pytest.mark.parametrize(
    ("edicao", "codigo"),
    [
        (EdicaoRun(), "edicao_vazia"),
        (EdicaoRun(palavras_legenda=3, beats=[BeatEditado(id="b99")]), "beat_desconhecido"),
    ],
)
def test_editar_recusa_beat_desconhecido_e_edicao_vazia(control_plane, db, edicao, codigo):
    run = _run_concluida(control_plane, db)
    antes = control_plane.get_run(run.id)
    eventos_antes = control_plane.events_after(0, run_id=run.id)

    with pytest.raises(EdicaoInvalida) as erro:
        _editar(control_plane, run.id, edicao, sortear=lambda: pytest.fail("sorteou"))

    assert erro.value.codigo == codigo
    depois = control_plane.get_run(run.id)
    assert depois.run == antes.run
    assert depois.stages == antes.stages
    assert count_rows(db, "commands", run.id) == 0
    assert control_plane.events_after(0, run_id=run.id) == eventos_antes


@pytest.mark.parametrize("status", [RunStatus.RUNNING, RunStatus.QUEUED, RunStatus.INTERRUPTED])
def test_editar_recusa_run_rodando(control_plane, db, status):
    run = _run_concluida(control_plane, db)
    save_run_status(db, run.id, status)
    antes = control_plane.get_run(run.id).run

    with pytest.raises(TransicaoInvalida):
        _editar(control_plane, run.id, EdicaoRun(palavras_legenda=2))

    assert control_plane.get_run(run.id).run == antes
    assert count_rows(db, "commands", run.id) == 0


@pytest.mark.parametrize("status", [RunStatus.FAILED, RunStatus.PAUSED])
def test_editar_aceita_run_falha_ou_pausada(control_plane, db, status):
    run = _run_concluida(control_plane, db)
    save_run_status(db, run.id, status)

    command = _editar(control_plane, run.id, EdicaoRun(palavras_legenda=2))

    detalhe = control_plane.get_run(run.id)
    assert command.stage is StageName.MONTAGEM
    assert detalhe.run.status is RunStatus.QUEUED
    assert detalhe.run.config_snapshot[CHAVE_PALAVRAS] == 2
    assert count_rows(db, "commands", run.id) == 1


def test_editar_recusa_run_somente_leitura(control_plane, db):
    run = _run_concluida(control_plane, db)
    with db.transaction(immediate=True) as conn:
        conn.execute("UPDATE runs SET is_read_only = 1 WHERE id = ?", (run.id,))
    antes = control_plane.get_run(run.id).run

    with pytest.raises(HistoricoSomenteLeitura):
        _editar(control_plane, run.id, EdicaoRun(palavras_legenda=2))

    assert control_plane.get_run(run.id).run == antes
    assert count_rows(db, "commands", run.id) == 0


@pytest.mark.parametrize(
    "aguardando", ["propostas_editoriais", "conflito_pauta", "previa_abertura"],
)
@pytest.mark.parametrize(
    "edicao",
    [EdicaoRun(palavras_legenda=2), EdicaoRun(beats=[BeatEditado(id="b01")])],
)
def test_editar_recusa_aguardando_editorial(control_plane, db, aguardando, edicao):
    run = _run_concluida(control_plane, db, aguardando_editorial=aguardando)
    save_run_status(db, run.id, RunStatus.PAUSED)
    antes = control_plane.get_run(run.id).run

    with pytest.raises(TransicaoInvalida):
        _editar(control_plane, run.id, edicao, sortear=iter([1, 2]).__next__)

    assert control_plane.get_run(run.id).run == antes
    assert count_rows(db, "commands", run.id) == 0


def _run_com_plano_falho(control_plane, db):
    _, run = enqueue(control_plane)
    _preparar_paralelas(db, run.id, RunStatus.FAILED, plano_midia=StageStatus.FAILED)
    return run


def _run_com_plano_pendente_apos_retry(control_plane, db):
    run = _run_concluida(control_plane, db)
    control_plane.request_retry_stage(run.id, StageName.ROTEIRO, idempotency_key="retry")
    save_run_status(db, run.id, RunStatus.FAILED)
    return run


@pytest.mark.parametrize("preparar", [_run_com_plano_falho, _run_com_plano_pendente_apos_retry])
def test_editar_beat_exige_plano_de_midia_concluido(control_plane, db, preparar):
    run = preparar(control_plane, db)
    assert stage_for(db, run.id, StageName.PLANO_MIDIA).status is not StageStatus.SUCCEEDED
    antes = control_plane.get_run(run.id)
    comandos_antes = count_rows(db, "commands", run.id)

    with pytest.raises(TransicaoInvalida, match="plano de mídia"):
        _editar(
            control_plane, run.id, EdicaoRun(beats=[BeatEditado(id="b01")]),
            sortear=lambda: pytest.fail("sorteou"),
        )

    depois = control_plane.get_run(run.id)
    assert depois.run == antes.run
    assert depois.stages == antes.stages
    assert count_rows(db, "commands", run.id) == comandos_antes

    # Só legenda não depende do plano: a mesma run aceita.
    command = _editar(control_plane, run.id, EdicaoRun(palavras_legenda=2), key="ed-2")
    assert command.stage is StageName.MONTAGEM
    assert control_plane.get_run(run.id).run.config_snapshot[CHAVE_PALAVRAS] == 2


def test_editar_idempotente_nao_sorteia_de_novo(control_plane, db):
    run = _run_concluida(control_plane, db)
    chamadas = []

    def sortear():
        chamadas.append(1)
        return 1000 + len(chamadas)

    edicao = EdicaoRun(beats=[BeatEditado(id="b02")])
    primeiro = _editar(control_plane, run.id, edicao, sortear=sortear, key="mesma")
    snapshot = control_plane.get_run(run.id).run.config_snapshot
    eventos = control_plane.events_after(0, run_id=run.id)
    segundo = _editar(control_plane, run.id, edicao, sortear=sortear, key="mesma")

    assert segundo.id == primeiro.id
    assert len(chamadas) == 1
    assert control_plane.get_run(run.id).run.config_snapshot == snapshot
    assert control_plane.events_after(0, run_id=run.id) == eventos


def test_editar_sorteio_padrao_gera_semente_de_31_bits(control_plane, db):
    run = _run_concluida(control_plane, db)

    _editar(control_plane, run.id, EdicaoRun(beats=[BeatEditado(id="b01")]))

    semente = control_plane.get_run(run.id).run.config_snapshot[CHAVE_BEATS]["b01"]["semente"]
    assert isinstance(semente, int) and 0 <= semente < 2**31 and semente != 42


@pytest.mark.parametrize("etapa", [StageName.PLANO_MIDIA, StageName.ROTEIRO, StageName.PESQUISA])
def test_retry_de_plano_midia_limpa_beats_editados_e_mantem_legenda_e_cauda(
    control_plane, db, etapa
):
    run = _run_concluida(
        control_plane, db,
        **{
            CHAVE_BEATS: {"b01": {"semente": 5, "prompt": "x"}},
            CHAVE_PALAVRAS: 2,
            CHAVE_CAUDA: 4.5,
        },
    )

    control_plane.request_retry_stage(run.id, etapa, idempotency_key="r")

    snapshot = control_plane.get_run(run.id).run.config_snapshot
    assert CHAVE_BEATS not in snapshot
    assert snapshot[CHAVE_PALAVRAS] == 2
    assert snapshot[CHAVE_CAUDA] == 4.5


def test_retry_de_montagem_mantem_as_tres_edicoes(control_plane, db):
    beats = {"b01": {"semente": 5, "prompt": "x"}}
    run = _run_concluida(
        control_plane, db, **{CHAVE_BEATS: beats, CHAVE_PALAVRAS: 2, CHAVE_CAUDA: 4.5},
    )

    control_plane.request_retry_stage(run.id, StageName.MONTAGEM, idempotency_key="r")

    snapshot = control_plane.get_run(run.id).run.config_snapshot
    assert snapshot[CHAVE_BEATS] == beats
    assert snapshot[CHAVE_PALAVRAS] == 2
    assert snapshot[CHAVE_CAUDA] == 4.5
