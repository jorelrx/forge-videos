from __future__ import annotations

import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from forge.domain.operacao import Run, RunStatus, StageName, StageResult, StageRun, StageStatus, Video
from forge.executors.process import StageProcessExecutor
from forge.services.worker import StageContext


class SeenSubprocess:
    def __init__(self, argv, **kwargs):
        self.argv = list(argv)
        self.kwargs = kwargs

    def execute(self, context, emit):
        return StageResult(gate_status="approved")


def stage_context(tmp_path: Path) -> StageContext:
    now = datetime(2026, 9, 13, tzinfo=UTC)
    run = Run(
        id="run-1",
        video_id="video-1",
        status=RunStatus.RUNNING,
        priority=50,
        queue_position=1,
        config_snapshot={},
        workflow_version=1,
        git_commit="abc",
        created_at=now,
    )
    stage = StageRun(
        id="stage-1",
        run_id=run.id,
        stage=StageName.AUDIO,
        attempt=2,
        status=StageStatus.RUNNING,
        created_at=now,
    )
    video = Video(
        id=run.video_id,
        tema="Tema",
        tese="Tese",
        created_at=now,
        updated_at=now,
    )
    output_root = tmp_path / "runs"
    return StageContext(
        run=run,
        stage_run=stage,
        video=video,
        run_dir=output_root / run.id,
    )


def test_process_executor_uses_argv_and_absolute_context_file(tmp_path, monkeypatch):
    seen: dict[str, SeenSubprocess] = {}

    def capture(argv, **kwargs):
        child = SeenSubprocess(argv, **kwargs)
        seen["child"] = child
        return child

    monkeypatch.setattr("forge.executors.process.SubprocessExecutor", capture)
    executor = StageProcessExecutor(
        StageName.AUDIO, output_root=tmp_path / "runs", timeout_seconds=90
    )

    result = executor.execute(stage_context(tmp_path), lambda **event: None)

    child = seen["child"]
    assert result.gate_status == "approved"
    assert child.argv[:3] == [sys.executable, "-m", "forge.executors.entrypoint"]
    context_path = Path(child.argv[child.argv.index("--context") + 1])
    assert context_path.is_absolute()


def test_process_executor_rejects_secret_preparation_snapshot_before_disk_touch(
    tmp_path, monkeypatch
):
    original = stage_context(tmp_path)
    preparation_stage = original.stage_run.model_copy(update={"stage": StageName.PREPARACAO})
    context = replace(
        original,
        run=original.run.model_copy(update={"config_snapshot": {"api_key": "secret"}}),
        stage_run=preparation_stage,
    )

    started = []

    class ChildMustNotStart:
        def __init__(self, *args, **kwargs):
            started.append(True)

        def execute(self, *args, **kwargs):
            return StageResult(gate_status="approved")

    monkeypatch.setattr("forge.executors.process.SubprocessExecutor", ChildMustNotStart)

    with pytest.raises(Exception, match="api_key|extra|snapshot"):
        StageProcessExecutor(
            StageName.PREPARACAO, output_root=tmp_path / "runs", timeout_seconds=90
        ).execute(context, lambda **event: None)

    assert started == []
    assert not context.run_dir.exists()


def test_exhausted_codex_overload_is_a_retriable_stage_failure(tmp_path, monkeypatch, capsys):
    import json

    from forge.domain.execucao import FailureClass, StageChildResult
    from forge.executors import entrypoint
    from forge.services.codex_native import CodexUnavailableError

    class OverloadedStage:
        def run(self, snapshot, emit):
            raise CodexUnavailableError("Our servers are currently overloaded")

    monkeypatch.setattr(entrypoint, "_implementation", lambda stage: OverloadedStage())
    executor = StageProcessExecutor(StageName.AUDIO, tmp_path / "runs", 90)
    snapshot = executor._snapshot(stage_context(tmp_path))
    path = executor._write_context(snapshot)

    assert entrypoint.main(["--context", str(path), "--stage", "audio"]) == 0
    event = json.loads(capsys.readouterr().out)
    assert event["kind"] == "stage.result"
    result = StageChildResult.model_validate(event["payload"])
    assert not result.gate.approved
    assert result.failure.code == "codex_unavailable"
    assert result.failure.failure_class is FailureClass.TRANSIENT
    assert result.failure.retriable


def _db_com_linha(tmp_path, provider=None, modelo=None):
    from forge.domain.configuracao_modelos import LinhaModelo
    from forge.repositories.configuracao_modelos import ConfiguracaoModelosRepository
    from forge.repositories.connection import Database
    from forge.repositories.schema import init_db

    db = Database(tmp_path / "f.db")
    init_db(db)
    if provider:
        ConfiguracaoModelosRepository(db).gravar(
            LinhaModelo("producao", provider, modelo, None, None, "c", "2026-12-07T00:00:00+00:00")
        )
    return db


def test_snapshot_leva_o_modelo_da_tabela(tmp_path):
    from forge.domain.configuracao_modelos import ModeloProducao

    context = replace(stage_context(tmp_path), db=_db_com_linha(tmp_path, "claude", "claude-opus-5-5"))
    snap = StageProcessExecutor(StageName.ROTEIRO, tmp_path / "runs", 90)._snapshot(
        replace(context, stage_run=context.stage_run.model_copy(update={"stage": StageName.ROTEIRO}))
    )
    assert snap.modelo_producao == ModeloProducao(provider="claude", modelo="claude-opus-5-5")


def test_sem_linha_snapshot_sem_modelo(tmp_path):
    context = replace(stage_context(tmp_path), db=_db_com_linha(tmp_path))
    context = replace(context, stage_run=context.stage_run.model_copy(update={"stage": StageName.ROTEIRO}))
    snap = StageProcessExecutor(StageName.ROTEIRO, tmp_path / "runs", 90)._snapshot(context)
    assert snap.modelo_producao is None


def test_sem_db_snapshot_sem_modelo(tmp_path):
    snap = StageProcessExecutor(StageName.AUDIO, tmp_path / "runs", 90)._snapshot(stage_context(tmp_path))
    assert snap.modelo_producao is None


def test_banco_ilegivel_snapshot_sem_modelo(tmp_path, monkeypatch):
    import sqlite3

    from forge.repositories.configuracao_modelos import ConfiguracaoModelosRepository

    def quebra(self):
        raise sqlite3.OperationalError("locked")

    monkeypatch.setattr(ConfiguracaoModelosRepository, "ler", quebra)
    context = replace(stage_context(tmp_path), db=_db_com_linha(tmp_path))
    context = replace(context, stage_run=context.stage_run.model_copy(update={"stage": StageName.ROTEIRO}))
    snap = StageProcessExecutor(StageName.ROTEIRO, tmp_path / "runs", 90)._snapshot(context)
    assert snap.modelo_producao is None


@pytest.mark.parametrize("modelo", [None, "x"])
def test_linha_corrompida_snapshot_sem_modelo(tmp_path, modelo):
    context = replace(stage_context(tmp_path), db=_db_com_linha(tmp_path, "inexistente", modelo))
    context = replace(context, stage_run=context.stage_run.model_copy(update={"stage": StageName.ROTEIRO}))
    snap = StageProcessExecutor(StageName.ROTEIRO, tmp_path / "runs", 90)._snapshot(context)
    assert snap.modelo_producao is None
