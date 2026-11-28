from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

from forge.domain.operacao import RunStatus, StageName, StageStatus, StageResult
from forge.infrastructure.config import Settings
from forge.services.studio import build_worker


def _enqueue(worker, *, tema: str):
    return worker.control_plane.enqueue_video(
        tema=tema,
        tese=None,
        priority=50,
        config_snapshot={"environment": "test"},
        workflow_version=1,
        git_commit="test-git",
    )[1]


class SuccessExecutor:
    def __init__(self) -> None:
        self.calls = 0

    def execute(self, context, emit):
        self.calls += 1
        return StageResult(gate_status="approved", current_items=1, total_items=1)


def test_worker_recovery_interrupts_expired_run_and_allows_only_one_followup_claim(
    tmp_path,
):
    settings = Settings(
        _env_file=None,
        studio_db_path=tmp_path / "forge.db",
        worker_lease_seconds=15,
        worker_heartbeat_seconds=5,
    )
    first_worker = build_worker(settings, executors={}, worker_id="worker-dead")
    first = _enqueue(first_worker, tema="Primeira")
    second = _enqueue(first_worker, tema="Segunda")

    claimed_first = first_worker.control_plane.claim_next(
        "worker-dead", lease_seconds=settings.worker_lease_seconds
    )
    assert claimed_first is not None
    with first_worker.db.transaction(immediate=True) as conn:
        conn.execute(
            "UPDATE runs SET lease_expires_at = ? WHERE id = ?",
            ((datetime.now(UTC) - timedelta(seconds=1)).isoformat(), first.id),
        )

    restarted = build_worker(settings, executors={}, worker_id="worker-restarted")
    interrupted = restarted.control_plane.interrupt_expired()

    assert [run.id for run in interrupted] == [first.id]
    assert restarted.control_plane.get_run(first.id).run.status is RunStatus.INTERRUPTED
    assert restarted.control_plane.get_run(second.id).run.status is RunStatus.QUEUED
    interrupted_stage = next(
        stage
        for stage in restarted.control_plane.get_run(first.id).stages
        if stage.stage is StageName.PREPARACAO
    )
    assert interrupted_stage.status is StageStatus.INTERRUPTED

    executor = SuccessExecutor()
    resumed = build_worker(
        settings,
        executors={StageName.PREPARACAO: executor},
        worker_id="worker-restarted",
    )
    resumed.control_plane.request_resume(first.id, idempotency_key="resume-first")
    claimed_after_resume = resumed.run_once()
    competing_claim = build_worker(
        settings, executors={}, worker_id="worker-competing"
    ).run_once()

    assert claimed_after_resume is not None
    assert claimed_after_resume.id == first.id
    assert executor.calls == 1
    resumed_stage = next(
        stage
        for stage in resumed.control_plane.get_run(first.id).stages
        if stage.stage is StageName.PREPARACAO
    )
    assert resumed_stage.status is StageStatus.SUCCEEDED
    future_stage = next(
        stage
        for stage in resumed.control_plane.get_run(first.id).stages
        if stage.stage is StageName.PESQUISA
    )
    assert future_stage.status is StageStatus.PENDING
    assert competing_claim is None
    with restarted.db.connection() as conn:
        claimed_events = conn.execute(
            "SELECT COUNT(*) FROM events WHERE run_id = ? AND kind = ?",
            (first.id, "run.claimed"),
        ).fetchone()[0]
    assert claimed_events == 2


# --- Aceite: Áudio e Imagens em paralelo ------------------------------------

ESPERA = 5
ORDEM = [
    StageName.PREPARACAO,
    StageName.PESQUISA,
    StageName.ROTEIRO,
    StageName.PLANO_MIDIA,
    StageName.AUDIO,
    StageName.IMAGENS,
    StageName.MONTAGEM,
    StageName.VALIDACAO,
]


class _Falso:
    def __init__(self, antes=None) -> None:
        self.antes = antes

    def execute(self, context, emit):
        if self.antes is not None:
            self.antes()
        return StageResult(gate_status="approved", current_items=1, total_items=1)


def _rodar_ate_completar(tmp_path, *, paralelo: bool, barreira):
    settings = Settings(
        _env_file=None,
        studio_db_path=tmp_path / "forge.db",
        studio_runs_dir=tmp_path / "runs",
        image_provider="codex",
        etapas_paralelas=paralelo,
    )
    sincronia = barreira.wait if barreira is not None else None
    executors = {
        stage: _Falso(sincronia if stage in {StageName.AUDIO, StageName.IMAGENS} else None)
        for stage in ORDEM
    }
    worker = build_worker(settings, executors=executors, worker_id="worker-aceite")
    run = _enqueue(worker, tema="Paralelo")
    for _ in range(20):
        worker.run_once()
        if worker.control_plane.get_run(run.id).run.status is RunStatus.COMPLETED:
            break
    assert worker.control_plane.get_run(run.id).run.status is RunStatus.COMPLETED
    return _marcos(worker.control_plane.events_after(0, run_id=run.id))


def _marcos(events) -> dict[tuple[str, str], int]:
    """(tipo, etapa) -> posição do evento; a conclusão herda a etapa do início."""
    etapa_de: dict[str, str] = {}
    marcos: dict[tuple[str, str], int] = {}
    for posicao, event in enumerate(events):
        if event.kind == "stage.started":
            etapa_de[event.stage_run_id] = event.payload["stage"]
            marcos[("started", event.payload["stage"])] = posicao
        elif event.kind == "stage.succeeded":
            marcos[("succeeded", etapa_de[event.stage_run_id])] = posicao
    return marcos


def test_run_longa_audio_e_imagens_em_paralelo(tmp_path):
    barreira = threading.Barrier(2, timeout=ESPERA)

    marcos = _rodar_ate_completar(tmp_path, paralelo=True, barreira=barreira)

    audio, imagens, montagem = (StageName.AUDIO.value, StageName.IMAGENS.value, StageName.MONTAGEM.value)
    assert marcos[("started", imagens)] < marcos[("succeeded", audio)]
    assert marcos[("started", audio)] < marcos[("succeeded", imagens)]
    assert marcos[("started", montagem)] > marcos[("succeeded", audio)]
    assert marcos[("started", montagem)] > marcos[("succeeded", imagens)]


def test_run_longa_sequencial_sem_paralelismo(tmp_path):
    marcos = _rodar_ate_completar(tmp_path, paralelo=False, barreira=None)

    audio, imagens, montagem = (StageName.AUDIO.value, StageName.IMAGENS.value, StageName.MONTAGEM.value)
    assert marcos[("succeeded", audio)] < marcos[("started", imagens)]
    assert marcos[("succeeded", imagens)] < marcos[("started", montagem)]
