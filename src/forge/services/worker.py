from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Thread
from typing import Protocol

from forge.domain.operacao import (
    ETAPAS,
    JSON_OBJECT,
    Artifact,
    Command,
    CommandStatus,
    CommandType,
    Run,
    RunStatus,
    StageName,
    StageResult,
    StageRun,
    StageStatus,
    Video,
    WorkItem,
)
from forge.domain.atividade import marco_video_concluido, marco_video_falhou
from forge.domain.paralelismo import Seletor, etapas_prontas
from forge.repositories.comandos import ComandosRepository
from forge.repositories.connection import Database
from forge.repositories.eventos import EventosRepository
from forge.repositories.operacao import OperacaoRepository
from forge.infrastructure.logging import get_logger
from forge.services.atividades import dados_da_execucao, registrar_marco
from forge.services.control_plane import ControlPlaneService
from forge.services.maquina_estados import mudar_etapa, mudar_run
from forge.services.redacao import Redactor

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class StageContext:
    run: Run
    stage_run: StageRun
    cancel_event: Event | None = None
    video: Video | None = None
    run_dir: Path | None = None
    artifacts: list[Artifact] = field(default_factory=list)
    work_items: list[WorkItem] = field(default_factory=list)
    db: Database | None = None


class EventSink(Protocol):
    def __call__(
        self,
        *,
        kind: str,
        level: str,
        message: str,
        payload: JSON_OBJECT,
    ) -> None: ...


class StageExecutor(Protocol):
    def execute(self, context: StageContext, emit: EventSink) -> StageResult: ...


class LeaseHeartbeat:
    def __init__(
        self,
        db: Database,
        *,
        run_id: str,
        worker_id: str,
        lease_seconds: int,
    ) -> None:
        self.db = db
        self.run_id = run_id
        self.worker_id = worker_id
        self.lease_seconds = lease_seconds
        self.ownership_lost = Event()

    def tick(self) -> bool:
        with self.db.transaction(immediate=True) as conn:
            renewed = OperacaoRepository(conn).renew_lease(
                self.run_id,
                self.worker_id,
                lease_seconds=self.lease_seconds,
            )
        if renewed is None:
            self.ownership_lost.set()
            return False
        return True

    @contextmanager
    def daemon(self, *, interval_seconds: float) -> Iterator[LeaseHeartbeat]:
        daemon = LeaseHeartbeatDaemon(self, interval_seconds=interval_seconds)
        daemon.start()
        try:
            yield self
        finally:
            daemon.stop()


class LeaseHeartbeatDaemon:
    def __init__(self, heartbeat: LeaseHeartbeat, *, interval_seconds: float) -> None:
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")
        self.heartbeat = heartbeat
        self.interval_seconds = interval_seconds
        self._stopped = Event()
        self._thread = Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stopped.set()
        self._thread.join()

    def _run(self) -> None:
        while not self._stopped.wait(self.interval_seconds):
            if not self.heartbeat.tick():
                return


class StudioWorker:
    def __init__(
        self,
        db: Database,
        *,
        worker_id: str,
        lease_seconds: int,
        executors: Mapping[StageName, StageExecutor],
        now: Callable[[], datetime] | None = None,
        heartbeat_seconds: float = 5,
        redactor: Redactor | None = None,
        runs_root: Path | None = None,
        seletor: Seletor | None = None,
    ) -> None:
        self.db = db
        # Quais etapas prontas rodam juntas. Sem seletor, uma por vez, na
        # ordem ETAPAS — o comportamento de antes do paralelismo.
        self.seletor: Seletor = (
            seletor if seletor is not None else (lambda prontas: list(prontas[:1]))
        )
        self.worker_id = worker_id
        self.lease_seconds = lease_seconds
        self.executors = executors
        self.now = now or (lambda: datetime.now(UTC))
        self.heartbeat_seconds = heartbeat_seconds
        # Raiz dos artefatos: sem ela o projetor de eventos resolve caminhos
        # relativos contra o CWD e recusa todo `artifact.created` como
        # "path outside run_dir".
        self.runs_root = Path(runs_root) if runs_root is not None else None
        # Production construction injects Settings.secret_values(). Direct
        # test/legacy callers remain compatible, with key-name masking only.
        self.redactor = redactor if redactor is not None else Redactor(secrets=[])
        self.control_plane = ControlPlaneService(db, now=self.now)

    def run_once(self) -> Run | None:
        self.control_plane.interrupt_expired()
        run = self._active_run_owned_by_worker()
        if run is not None:
            orfas = self._orphan_running_stages(run.id)
            if orfas:
                # `run_once` é síncrono: nenhuma etapa DESTE worker pode estar
                # em execução no começo de uma iteração. Etapas RUNNING aqui
                # são órfãs de um dono que morreu com o lease ainda válido.
                logger.warning(
                    "Etapas órfãs em execução; interrompendo a run",
                    run_id=run.id,
                    stages=[item.stage.value for item in orfas],
                    stage_run_ids=[item.id for item in orfas],
                )
                return self.control_plane.interrupt_orphan_stages(
                    run.id, [item.id for item in orfas]
                )
        if run is None:
            run = self.control_plane.claim_next(
                self.worker_id, lease_seconds=self.lease_seconds
            )
        if run is None:
            return None

        grupo = self._grupo_pronto(run.id)
        if not grupo:
            return run
        paused_run = self._pause_before_stage(run, grupo[0])
        if paused_run is not None:
            return paused_run
        ausentes = [stage for stage in grupo if stage.stage not in self.executors]
        if ausentes:
            # Nenhuma etapa do grupo inicia: começar só parte dele deixaria a
            # irmã sem executor parada em PENDING atrás de uma RUNNING.
            for stage in ausentes:
                self._append_event(
                    run_id=run.id,
                    stage_run_id=stage.id,
                    kind="executor_missing",
                    level="error",
                    message="Executor ausente para etapa",
                    payload={"stage": stage.stage.value},
                )
            return run

        contexts: list[StageContext] = []
        try:
            for index, stage in enumerate(grupo):
                # Só a primeira aplica a pausa aceita: depois dela a run já tem
                # etapa iniciada, e uma pausa pedida nesse intervalo é aplicada
                # no fim do grupo, nunca numa run com etapa em execução.
                started = self._start_stage(run, stage, aplicar_pausa=index == 0)
                if isinstance(started, Run):
                    return started
                contexts.append(started)
        except BaseException:
            if contexts:
                self._interromper_iniciadas(run.id, contexts)
            raise
        heartbeat = LeaseHeartbeat(
            self.db,
            run_id=run.id,
            worker_id=self.worker_id,
            lease_seconds=self.lease_seconds,
        )
        contexts = [
            replace(context, cancel_event=heartbeat.ownership_lost) for context in contexts
        ]
        if not heartbeat.tick():
            return self._run_after_ownership_loss(run.id)
        if len(contexts) == 1:
            return self._executar_sozinha(contexts[0], heartbeat)
        return self._executar_grupo(contexts, heartbeat)

    def _interromper_iniciadas(self, run_id: str, contexts: list[StageContext]) -> None:
        """Etapas já RUNNING de um grupo que não chegou a executar.

        Sem isto, a irmã que não iniciou levava o erro para fora de `run_once`
        e a primeira ficava RUNNING sem processo filho. O erro original segue
        para quem chamou; uma falha aqui só é registrada, para não escondê-lo.
        """
        stage_ids = [context.stage_run.id for context in contexts]
        logger.error(
            "Falha ao iniciar etapa do grupo; interrompendo as já iniciadas",
            run_id=run_id,
            stages=[context.stage_run.stage.value for context in contexts],
            stage_run_ids=stage_ids,
        )
        try:
            self.control_plane.interrupt_orphan_stages(run_id, stage_ids)
        except Exception as error:  # noqa: BLE001 - não esconder o erro original
            logger.error(
                "Não foi possível interromper as etapas iniciadas",
                run_id=run_id,
                error=str(error) or type(error).__name__,
            )

    def _executar_sozinha(self, context: StageContext, heartbeat: LeaseHeartbeat) -> Run | None:
        """Grupo de uma etapa: roda na thread atual e fecha etapa e run juntas.

        Uma transação só para as duas, como antes do paralelismo: uma pausa
        pedida entre fechar a etapa e fechar a run não tem onde cair.
        """
        with heartbeat.daemon(interval_seconds=self.heartbeat_seconds):
            result = self._executar(context)
        if heartbeat.ownership_lost.is_set() or not heartbeat.tick():
            return self._run_after_ownership_loss(context.run.id)
        with self.db.transaction(immediate=True) as conn:
            fechada = self._fechar_etapa(conn, context, result)
            if fechada is None:
                return OperacaoRepository(conn).get_run(context.run.id)
            return self._fechar_run(conn, context.run.id, [(context, result)])

    def _executar_grupo(
        self, contexts: list[StageContext], heartbeat: LeaseHeartbeat
    ) -> Run | None:
        """Etapas irmãs em threads; cada uma fecha ao terminar, a run no fim.

        A thread só chama o executor (o trabalho pesado está no processo
        filho). Fechar etapa e run ficam nesta thread, e a run só muda depois
        de todas as threads voltarem.
        """
        run_id = contexts[0].run.id
        fechadas: list[tuple[StageContext, StageResult]] = []
        perdeu_lease = False
        with heartbeat.daemon(interval_seconds=self.heartbeat_seconds):
            with ThreadPoolExecutor(
                max_workers=len(contexts), thread_name_prefix="forge-etapa"
            ) as pool:
                futuros = {pool.submit(self._executar, context): context for context in contexts}
                try:
                    for futuro in as_completed(futuros):
                        context = futuros[futuro]
                        try:
                            result = futuro.result()
                        except BaseException as error:  # noqa: BLE001 - _executar já captura Exception
                            result = StageResult(
                                failure_code="executor_error",
                                failure_message=str(error) or type(error).__name__,
                            )
                        if perdeu_lease or heartbeat.ownership_lost.is_set() or not heartbeat.tick():
                            perdeu_lease = True
                            continue
                        if self._finalizar_etapa(context, result) is None:
                            # Outro dono: cancela as irmãs e não fecha mais nada.
                            perdeu_lease = True
                            heartbeat.ownership_lost.set()
                            continue
                        fechadas.append((context, result))
                except BaseException:
                    # Erro ao fechar uma etapa: as irmãs não devem seguir sem
                    # quem as feche. O pool espera todas antes de propagar.
                    heartbeat.ownership_lost.set()
                    raise
        if perdeu_lease or heartbeat.ownership_lost.is_set() or not heartbeat.tick():
            logger.warning(
                "Lease perdido durante o grupo de etapas",
                run_id=run_id,
                stages=[context.stage_run.stage.value for context in contexts],
            )
            return self._run_after_ownership_loss(run_id)
        return self._finalizar_run(run_id, fechadas)

    def _executar(self, context: StageContext) -> StageResult:
        executor = self.executors[context.stage_run.stage]
        try:
            return executor.execute(context, self._event_sink(context))
        except Exception as error:  # noqa: BLE001 - executor boundary persists failures
            return StageResult(
                failure_code="executor_error",
                failure_message=str(error) or type(error).__name__,
            )

    def _active_run_owned_by_worker(self) -> Run | None:
        with self.db.connection() as conn:
            return OperacaoRepository(conn).active_owned_by(self.worker_id)

    def _grupo_pronto(self, run_id: str) -> list[StageRun]:
        """Etapas que este `run_once` inicia: as prontas, filtradas pelo seletor.

        Prontas não é "as PENDING": com uma etapa RUNNING órfã à frente, a
        PENDING seguinte rodava sem o insumo da anterior e falhava a run
        apontando a etapa errada no painel. `etapas_prontas` devolve vazio
        com qualquer etapa parada, falha ou rodando, deixando o estado visível
        em vez de iniciar uma etapa por engano.
        """
        with self.db.connection() as conn:
            correntes = OperacaoRepository(conn).current_stages(run_id)
        return self.seletor(etapas_prontas(correntes))

    def _orphan_running_stages(self, run_id: str) -> list[StageRun]:
        """Etapas RUNNING registradas quando este worker assume a run."""
        with self.db.connection() as conn:
            stages = OperacaoRepository(conn).current_stages(run_id)
        return [item for item in stages if item.status is StageStatus.RUNNING]

    def _start_stage(
        self, run: Run, stage: StageRun, *, aplicar_pausa: bool = True
    ) -> StageContext | Run:
        now = self.now()
        with self.db.transaction(immediate=True) as conn:
            operacao = OperacaoRepository(conn)
            current_run = operacao.get_run(run.id)
            current_stage = next(
                item
                for item in operacao.current_stages(run.id)
                if item.id == stage.id
            )
            if (
                aplicar_pausa
                and current_run is not None
                and current_run.lease_owner == self.worker_id
                and current_run.status is RunStatus.PAUSING
            ):
                paused_run = self._apply_accepted_pause(
                    operacao, conn, current_run, current_stage
                )
                if paused_run is not None:
                    return paused_run
            assert current_run is not None
            if current_run.status is RunStatus.RUNNING or (
                not aplicar_pausa and current_run.status is RunStatus.PAUSING
            ):
                # Irmã de um grupo já iniciado: a pausa pedida no intervalo
                # fica em PAUSING até o grupo inteiro fechar.
                novo_status = current_run.status
            else:
                novo_status = mudar_run(current_run.status, RunStatus.RUNNING)
            started_run = operacao.save_run(
                current_run.model_copy(update={"status": novo_status})
            )
            started_stage = operacao.save_stage(
                current_stage.model_copy(
                    update={
                        "status": mudar_etapa(
                            current_stage.status, StageStatus.RUNNING
                        ),
                        "started_at": now,
                    }
                )
            )
            EventosRepository(conn).append(
                kind="stage.started",
                level="info",
                message="Etapa iniciada",
                payload={"stage": stage.stage.value, "attempt": stage.attempt},
                run_id=run.id,
                stage_run_id=stage.id,
            )
            video = operacao.get_video(started_run.video_id)
            artifacts = operacao.list_artifacts(started_run.id)
            work_items = operacao.list_work_items(started_stage.id)
        return StageContext(
            run=started_run,
            stage_run=started_stage,
            video=video,
            run_dir=self._run_dir(started_run.id),
            artifacts=artifacts,
            work_items=work_items,
            db=self.db,
        )

    def _run_dir(self, run_id: str) -> Path | None:
        """Diretório canônico dos artefatos da run, quando a raiz é conhecida."""
        return self.runs_root / run_id if self.runs_root is not None else None

    def _pause_before_stage(self, run: Run, stage: StageRun) -> Run | None:
        with self.db.transaction(immediate=True) as conn:
            operacao = OperacaoRepository(conn)
            current_run = operacao.get_run(run.id)
            if (
                current_run is None
                or current_run.lease_owner != self.worker_id
                or current_run.status is not RunStatus.PAUSING
            ):
                return None
            return self._apply_accepted_pause(operacao, conn, current_run, stage)

    def _apply_accepted_pause(
        self,
        operacao: OperacaoRepository,
        conn,
        run: Run,
        stage: StageRun,
    ) -> Run | None:
        pause_command = self._accepted_pause(ComandosRepository(conn), run.id)
        if pause_command is None:
            return None
        paused_run = operacao.save_run(
            run.model_copy(
                update={
                    "status": mudar_run(run.status, RunStatus.PAUSED),
                    "lease_owner": None,
                    "lease_expires_at": None,
                }
            )
        )
        ComandosRepository(conn).set_status(
            pause_command.id, CommandStatus.APPLIED, result=pause_command.result
        )
        EventosRepository(conn).append(
            kind="run.paused",
            level="info",
            message="Run pausada entre etapas",
            payload={"stage": stage.stage.value},
            run_id=run.id,
            stage_run_id=stage.id,
        )
        return paused_run

    def _finalizar_etapa(
        self, context: StageContext, result: StageResult
    ) -> StageRun | None:
        """Fecha só a etapa e grava o evento dela. `None`: o lease não é mais nosso."""
        with self.db.transaction(immediate=True) as conn:
            return self._fechar_etapa(conn, context, result)

    def _finalizar_run(
        self, run_id: str, fechadas: list[tuple[StageContext, StageResult]]
    ) -> Run:
        """Muda a run depois de o grupo inteiro fechar: pausa, falha ou conclusão."""
        with self.db.transaction(immediate=True) as conn:
            return self._fechar_run(conn, run_id, fechadas)

    def _fechar_etapa(
        self, conn, context: StageContext, result: StageResult
    ) -> StageRun | None:
        # Nunca mexe na run, no lease nem no comando: com etapas irmãs ainda
        # rodando, isso é de `_fechar_run`. Aqui só se lê se há pausa aceita.
        now = self.now()
        progress = (
            result.current_items / result.total_items if result.total_items else 1.0
        )
        operacao = OperacaoRepository(conn)
        run = operacao.get_run(context.run.id)
        stage = next(
            item
            for item in operacao.current_stages(context.run.id)
            if item.id == context.stage_run.id
        )
        if run is None or run.lease_owner != self.worker_id:
            return None
        if self._accepted_pause(ComandosRepository(conn), run.id) is not None:
            # A pausa vence o resultado: a retomada refaz a etapa
            # reaproveitando os itens prontos. Uma falha no mesmo fechamento
            # fica gravada na etapa e no `stage.failed`, para não sumir atrás
            # da pausa; a retomada a zera junto com o resto.
            update: dict[str, object] = {
                "status": mudar_etapa(
                    mudar_etapa(stage.status, StageStatus.PAUSING),
                    StageStatus.PAUSED,
                ),
                "current_items": result.current_items,
                "total_items": result.total_items,
                "progress": progress,
                "gate_status": result.gate_status,
            }
            if result.failed:
                update["failure_code"] = result.failure_code
                update["failure_message"] = result.failure_message
            paused_stage = operacao.save_stage(stage.model_copy(update=update))
            if result.failed:
                EventosRepository(conn).append(
                    kind="stage.failed",
                    level="error",
                    message="Etapa falhou; pausa aplicada",
                    payload={**self._payload_de_falha(result), "pausada": True},
                    run_id=context.run.id,
                    stage_run_id=context.stage_run.id,
                )
            return paused_stage
        if result.failed:
            assert result.failure_code is not None
            assert result.failure_message is not None
            finished_stage = stage.model_copy(
                update={
                    "status": mudar_etapa(stage.status, StageStatus.FAILED),
                    "current_items": result.current_items,
                    "total_items": result.total_items,
                    "progress": progress,
                    "gate_status": result.gate_status,
                    "finished_at": now,
                    "failure_code": result.failure_code,
                    "failure_message": result.failure_message,
                }
            )
            event_kind = "stage.failed"
            event_level = "error"
            event_message = "Etapa falhou"
            event_payload: JSON_OBJECT = self._payload_de_falha(result)
        else:
            finished_stage = stage.model_copy(
                update={
                    "status": mudar_etapa(stage.status, StageStatus.SUCCEEDED),
                    "current_items": result.current_items,
                    "total_items": result.total_items,
                    "progress": progress,
                    "gate_status": result.gate_status,
                    "finished_at": now,
                }
            )
            event_kind = "stage.succeeded"
            event_level = "info"
            event_message = "Etapa concluída"
            event_payload = {"gate_status": result.gate_status}
        saved = operacao.save_stage(finished_stage)
        EventosRepository(conn).append(
            kind=event_kind,
            level=event_level,
            message=event_message,
            payload=event_payload,
            run_id=context.run.id,
            stage_run_id=context.stage_run.id,
        )
        return saved

    def _payload_de_falha(self, result: StageResult) -> JSON_OBJECT:
        payload: JSON_OBJECT = {"failure_code": result.failure_code}
        failure_evidence = result.outputs.get("failure")
        if failure_evidence is not None:
            payload["failure"] = self.redactor.clean(failure_evidence)
        return payload

    def _fechar_run(
        self, conn, run_id: str, fechadas: list[tuple[StageContext, StageResult]]
    ) -> Run:
        now = self.now()
        operacao = OperacaoRepository(conn)
        run = operacao.get_run(run_id)
        assert run is not None
        if run.lease_owner != self.worker_id or not fechadas:
            return run
        ordem = {stage: index for index, stage in enumerate(ETAPAS)}
        fechadas = sorted(fechadas, key=lambda item: ordem[item[0].stage_run.stage])
        primeira = fechadas[0][0].stage_run
        pause_command = self._accepted_pause(ComandosRepository(conn), run.id)
        if pause_command is not None:
            # Também cobre a pausa que chegou depois de a última etapa fechar
            # (só possível num grupo de 2+): a run não fica presa em PAUSING.
            paused_run = operacao.save_run(
                run.model_copy(
                    update={
                        "status": mudar_run(run.status, RunStatus.PAUSED),
                        "lease_owner": None,
                        "lease_expires_at": None,
                    }
                )
            )
            ComandosRepository(conn).set_status(
                pause_command.id, CommandStatus.APPLIED, result=pause_command.result
            )
            # Só as que fecharam PAUSED: uma irmã que terminou antes de a
            # pausa ser aceita ficou SUCCEEDED e não é refeita na retomada.
            status_atual = {
                item.id: item.status for item in operacao.current_stages(run.id)
            }
            pausadas = [
                context.stage_run
                for context, _ in fechadas
                if status_atual.get(context.stage_run.id) is StageStatus.PAUSED
            ]
            referencia = pausadas[0] if pausadas else primeira
            EventosRepository(conn).append(
                kind="run.paused",
                level="info",
                message="Run pausada no limite seguro da etapa",
                payload={
                    "stage": referencia.stage.value,
                    "stages": [stage.stage.value for stage in pausadas],
                },
                run_id=run.id,
                stage_run_id=referencia.id,
            )
            return paused_run
        falha = next(
            ((context, result) for context, result in fechadas if result.failed), None
        )
        if falha is not None:
            # A primeira na ordem ETAPAS, não a primeira a terminar: a falha
            # da run fica determinística. As outras estão no `stage.failed`.
            result = falha[1]
            falhada = operacao.save_run(
                run.model_copy(
                    update={
                        "status": mudar_run(run.status, RunStatus.FAILED),
                        "failure_code": result.failure_code,
                        "failure_message": result.failure_message,
                        "finished_at": now,
                        "lease_owner": None,
                        "lease_expires_at": None,
                    }
                )
            )
            dados = dados_da_execucao(conn, run.id)
            if dados is not None:
                registrar_marco(conn, lambda: marco_video_falhou(
                    run.id, dados.canal_id, dados.tema, dados.snapshot,
                    falha[0].stage_run.stage.value, result.failure_code,
                    result.failure_message, now,
                ))
            return falhada
        finished_run = run
        # Checkpoints editoriais e a validação final nunca estão num grupo
        # paralelo; a regra é a de uma etapa só.
        for context, result in fechadas:
            stage = context.stage_run
            if run.config_snapshot.get("revisao_editorial") or run.config_snapshot.get("pauta_aprovada"):
                # Uma pauta do Board pausa na pesquisa só quando as fontes a contrariam.
                candidatos = {
                    StageName.PESQUISA: ("conflito_pauta", "propostas_editoriais"),
                    StageName.PLANO_MIDIA: ("previa_abertura",),
                }.get(stage.stage, ())
                produzidos = {artifact.get("kind") for artifact in result.outputs.get("artifacts", [])}
                checkpoint = next((kind for kind in candidatos if kind in produzidos), None)
                if checkpoint:
                    finished_run = operacao.save_run(run.model_copy(update={
                        "status": mudar_run(mudar_run(run.status, RunStatus.PAUSING), RunStatus.PAUSED),
                        "lease_owner": None,
                        "lease_expires_at": None,
                        "config_snapshot": {**run.config_snapshot, "aguardando_editorial": checkpoint},
                    }))
                    EventosRepository(conn).append(
                        kind="run.paused", level="info", message="Revisão editorial disponível",
                        payload={"checkpoint": checkpoint}, run_id=run.id, stage_run_id=stage.id,
                    )
                    return finished_run
            if stage.stage is StageName.VALIDACAO:
                validating_run = operacao.save_run(
                    run.model_copy(
                        update={
                            "status": mudar_run(run.status, RunStatus.VALIDATING),
                        }
                    )
                )
                EventosRepository(conn).append(
                    kind="run.validating",
                    level="info",
                    message="Run em validação final",
                    payload={},
                    run_id=run.id,
                    stage_run_id=stage.id,
                )
                finished_run = operacao.save_run(
                    validating_run.model_copy(
                        update={
                            "status": mudar_run(
                                validating_run.status, RunStatus.COMPLETED
                            ),
                            "finished_at": now,
                            "lease_owner": None,
                            "lease_expires_at": None,
                        }
                    )
                )
                EventosRepository(conn).append(
                    kind="run.completed",
                    level="info",
                    message="Run concluída",
                    payload={},
                    run_id=run.id,
                    stage_run_id=stage.id,
                )
                dados = dados_da_execucao(conn, run.id)
                if dados is not None:
                    registrar_marco(conn, lambda: marco_video_concluido(
                        run.id, dados.canal_id, dados.tema, dados.snapshot, now,
                    ))
                return finished_run
        return finished_run

    def _run_after_ownership_loss(self, run_id: str) -> Run | None:
        self.control_plane.interrupt_expired()
        with self.db.connection() as conn:
            return OperacaoRepository(conn).get_run(run_id)

    @staticmethod
    def _accepted_pause(
        comandos: ComandosRepository, run_id: str
    ) -> Command | None:
        row = comandos.conn.execute(
            """
            SELECT id FROM commands
            WHERE run_id = ? AND type = ? AND status = ?
            ORDER BY created_at ASC, id ASC
            LIMIT 1
            """,
            (run_id, CommandType.PAUSE.value, CommandStatus.ACCEPTED.value),
        ).fetchone()
        return comandos.get(row["id"]) if row is not None else None

    def _event_sink(self, context: StageContext) -> EventSink:
        from forge.services.catalogo import ChildEventProjector

        def emit(
            *, kind: str, level: str, message: str, payload: JSON_OBJECT
        ) -> None:
            cleaned_payload = self.redactor.clean(payload)
            # A child event is not public until its parent-side mutation is
            # accepted. Keeping both operations on one transaction prevents an
            # audit record from claiming an artifact/item state that SQLite
            # never committed.
            with self.db.transaction(immediate=True) as conn:
                ChildEventProjector(
                    self.db,
                    context.run_dir or Path("."),
                    context.stage_run.id,
                    conn=conn,
                ).project(kind, cleaned_payload)
                EventosRepository(conn).append(
                    kind=kind,
                    level=level,
                    message=message,
                    payload=cleaned_payload,
                    run_id=context.run.id,
                    stage_run_id=context.stage_run.id,
                )

        return emit

    def _append_event(
        self,
        *,
        run_id: str,
        stage_run_id: str,
        kind: str,
        level: str,
        message: str,
        payload: JSON_OBJECT,
    ) -> None:
        with self.db.transaction(immediate=True) as conn:
            EventosRepository(conn).append(
                kind=kind,
                level=level,
                message=message,
                payload=payload,
                run_id=run_id,
                stage_run_id=stage_run_id,
            )


__all__ = [
    "EventSink",
    "LeaseHeartbeat",
    "LeaseHeartbeatDaemon",
    "StageContext",
    "StageExecutor",
    "StageResult",
    "StudioWorker",
]
