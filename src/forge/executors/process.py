"""Parent adapter that runs one typed stage in an isolated child process."""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from forge.domain.configuracao_modelos import ModeloProducao, modelo_producao_de
from forge.domain.execucao import RunSnapshot
from forge.domain.operacao import StageName, StageResult
from forge.executors.preparacao import PreparationExecutor
from forge.infrastructure.logging import get_logger
from forge.repositories.configuracao_modelos import ConfiguracaoModelosRepository
from forge.services.subprocesso import SubprocessExecutor
from forge.services.worker import EventSink, StageContext

logger = get_logger(__name__)

_PROTOCOL_FAILURES = frozenset(
    {
        "subprocess_timeout",
        "subprocess_cancelled",
        "subprocess_failed",
        "invalid_event",
        "missing_stage_result",
        "duplicate_stage_result",
    }
)


class StageProcessExecutor:
    def __init__(
        self,
        stage: StageName,
        output_root: Path,
        timeout_seconds: float,
    ) -> None:
        self.stage = StageName(stage)
        self.output_root = Path(output_root).resolve()
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.timeout_seconds = timeout_seconds

    def execute(self, context: StageContext, emit: EventSink) -> StageResult:
        snapshot = self._snapshot(context)
        if self.stage is StageName.PREPARACAO:
            # Validate the strict StudioPreset before creating the child
            # context file. Invalid/credential-bearing snapshots must not
            # touch the canonical run directory at all.
            PreparationExecutor().prepare(snapshot)
        context_path = self._write_context(snapshot)
        argv = [
            sys.executable,
            "-m",
            "forge.executors.entrypoint",
            "--context",
            str(context_path),
            "--stage",
            self.stage.value,
        ]
        try:
            timeout = self.timeout_seconds
            if self.stage is StageName.PLANO_MIDIA and snapshot.config_snapshot.get("revisao_editorial"):
                from forge.infrastructure.config import get_settings

                settings = get_settings()
                timeout += settings.stage_timeout(StageName.AUDIO) + settings.stage_timeout(StageName.IMAGENS)
            result = SubprocessExecutor(
                argv,
                timeout_seconds=timeout,
            ).execute(context, emit)
            if result.failure_code not in _PROTOCOL_FAILURES:
                context_path.unlink(missing_ok=True)
            return result
        except Exception:
            # Keep the snapshot for post-mortem and a possible operator retry.
            raise

    def _snapshot(self, context: StageContext) -> RunSnapshot:
        if context.stage_run.stage is not self.stage:
            raise ValueError("context stage does not match executor stage")
        if context.video is None:
            raise ValueError("stage context is missing video")
        run_dir = (
            context.run_dir
            if context.run_dir is not None
            else self.output_root / context.run.id
        ).resolve()
        snapshot = RunSnapshot(
            run_id=context.run.id,
            video_id=context.run.video_id,
            tema=context.video.tema,
            tese=context.video.tese,
            stage=self.stage,
            attempt=context.stage_run.attempt,
            output_root=self.output_root,
            run_dir=run_dir,
            config_snapshot=context.run.config_snapshot,
            artifacts=context.artifacts,
            work_items=context.work_items,
            modelo_producao=self._modelo_producao(context),
        )
        if self.stage is StageName.AUDIO and context.db is not None:
            # Only the parent reads operational history. The child receives
            # already verified, run-relative candidates and remains DB-free.
            from forge.executors.audio import AudioExecutor
            from forge.services.catalogo import CatalogoArtefatos

            plan = AudioExecutor().prepare(snapshot)
            reusable_outputs = CatalogoArtefatos(
                context.db, run_dir
            ).reusable_outputs(
                run_id=context.run.id,
                stage=self.stage,
                current_stage_run_id=context.stage_run.id,
                items=plan.items,
            )
            snapshot = snapshot.model_copy(
                update={"reusable_outputs": reusable_outputs}
            )
        return snapshot

    @staticmethod
    def _modelo_producao(context: StageContext) -> ModeloProducao | None:
        # Lido na hora de lançar a etapa: etapa em andamento nunca troca de modelo.
        if context.db is None:
            return None
        try:
            linha = ConfiguracaoModelosRepository(context.db).ler().get("producao")
            return modelo_producao_de(linha) if linha is not None else None
        except (sqlite3.Error, KeyError, ValueError) as erro:
            logger.warning("configuracao_modelos_ilegivel", erro=repr(erro))
            return None

    @staticmethod
    def _write_context(snapshot: RunSnapshot) -> Path:
        target_dir = snapshot.run_dir / "video"
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / (
            f".stage-{snapshot.stage.value}-r{snapshot.attempt}.json"
        )
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target_dir,
            prefix=f"{target.name}.tmp-",
            suffix="",
            delete=False,
        ) as temporary:
            temporary.write(snapshot.model_dump_json())
            temporary.flush()
            os.fsync(temporary.fileno())
            temporary_path = Path(temporary.name)
        os.replace(temporary_path, target)
        return target


__all__ = ["StageProcessExecutor"]
