from __future__ import annotations

import secrets
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel

from forge.domain.edicao import (
    CHAVE_BEATS,
    CHAVE_CAUDA,
    CHAVE_PALAVRAS,
    EdicaoRun,
    sortear_semente,
)
from forge.domain.pauta import ConflitoPauta, DecisaoConflitoPauta
from forge.domain.editorial import DecisaoAbertura, EscolhaEditorial, PropostasEditoriais
from forge.domain.operacao import (
    Artifact,
    Command,
    CommandStatus,
    CommandType,
    Event,
    Run,
    RunStatus,
    StageName,
    StageRun,
    StageStatus,
    Video,
    ETAPAS,
    dependentes_de,
)
from forge.repositories.comandos import ComandosRepository
from forge.repositories.connection import Database
from forge.repositories.eventos import EventosRepository
from forge.repositories.operacao import OperacaoRepository
from forge.domain.atividade import (
    marco_etapa_refeita,
    marco_video_cancelado,
    marco_video_criado,
    marco_video_editado,
)
from forge.infrastructure.logging import get_logger
from forge.services.atividades import dados_da_execucao, registrar_marco
from forge.services.maquina_estados import TransicaoInvalida, mudar_etapa, mudar_run

logger = get_logger(__name__)

_ETAPAS_PARADAS = frozenset(
    {StageStatus.PAUSED, StageStatus.FAILED, StageStatus.INTERRUPTED}
)


def _resetar_etapa_parada(stage: StageRun) -> StageRun:
    """Devolve a etapa parada (pausada, falha ou interrompida) a `pending` zerada."""
    return stage.model_copy(
        update={
            "status": mudar_etapa(stage.status, StageStatus.PENDING),
            "current_items": 0,
            "total_items": 0,
            "progress": 0,
            "gate_status": None,
            "started_at": None,
            "finished_at": None,
            "failure_code": None,
            "failure_message": None,
        }
    )


def _reabrir_etapa_parada(operacao: OperacaoRepository, stage: StageRun) -> None:
    """Volta a etapa parada a `pending` e solta os itens que ela deixou `running`."""
    operacao.save_stage(_resetar_etapa_parada(stage))
    operacao.liberar_itens_em_execucao(stage.id)


def _reiniciar_a_partir_de(
    conn: sqlite3.Connection,
    operacao: OperacaoRepository,
    run: Run,
    stage: StageName,
    snapshot: dict[str, Any],
    *,
    command_id: str,
) -> None:
    """Refaz a run a partir de `stage` e a devolve à fila, na transação aberta.

    `snapshot` é a cópia mutável do `config_snapshot` da run, já com o que o
    chamador quer gravar; aqui saem as chaves que o fecho de `stage` refaz.
    Quem chama já registrou o comando: uma recusa daqui desfaz a transação
    inteira, comando incluído.
    """
    run_id = run.id
    if run.status not in {
        RunStatus.PAUSED,
        RunStatus.FAILED,
        RunStatus.COMPLETED,
    }:
        raise TransicaoInvalida(f"run: {run.status.value} -> queued")
    queued_status = mudar_run(run.status, RunStatus.QUEUED, motivo="retry_stage")
    dependent_stages = dependentes_de(stage)
    if snapshot.get("aguardando_editorial") == "propostas_editoriais" and StageName.PESQUISA not in dependent_stages:
        raise TransicaoInvalida("Escolha uma proposta ou refaça a pesquisa")
    if snapshot.get("aguardando_editorial") == "conflito_pauta" and StageName.PESQUISA not in dependent_stages:
        raise TransicaoInvalida("Decida o conflito da pauta ou refaça a pesquisa")
    if snapshot.get("aguardando_editorial") == "previa_abertura" and StageName.PLANO_MIDIA not in dependent_stages:
        raise TransicaoInvalida("Aprove ou refaça a prévia antes das etapas de mídia")
    if StageName.PLANO_MIDIA in dependent_stages:
        for key in ("aguardando_editorial", "ajustes_abertura", "reusar_plano_abertura",
                    "previa_aprovada", "previa_aprovada_sha256"):
            snapshot.pop(key, None)
        # Plano novo, beats novos: a edição de imagem apontava para os ids do
        # plano anterior. Legenda e cauda não dependem do plano e ficam.
        snapshot.pop(CHAVE_BEATS, None)
    if StageName.PESQUISA in dependent_stages:
        snapshot.pop("proposta_editorial", None)
        # Refazer a pesquisa volta a conferir a pauta aprovada com as fontes.
        for key in ("pauta_decidida", "decisao_pauta"):
            snapshot.pop(key, None)
        if snapshot.get("aguardando_editorial") == "conflito_pauta":
            snapshot.pop("aguardando_editorial", None)
    operacao.invalidate_from_stage(run_id, stage)
    operacao.invalidate_artifacts(run_id, dependent_stages)
    # Etapa parada fora do fecho (irmã em paralelo, ex.: Imagens falhou
    # e o usuário refaz o Áudio) não é invalidada, mas ficaria parada
    # com a run em fila: volta a pending como na retomada.
    irmas = [
        item
        for item in operacao.current_stages(run_id)
        if item.stage not in dependent_stages and item.status in _ETAPAS_PARADAS
    ]
    for irma in irmas:
        _reabrir_etapa_parada(operacao, irma)
    reiniciadas = set(dependent_stages) | {item.stage for item in irmas}
    operacao.save_run(
        run.model_copy(
            update={
                "status": queued_status,
                "config_snapshot": snapshot,
                "lease_owner": None,
                "lease_expires_at": None,
                "pause_requested_at": None,
                "finished_at": None,
                "failure_code": None,
                "failure_message": None,
            }
        )
    )
    etapas = [item.value for item in ETAPAS if item in reiniciadas]
    eventos = EventosRepository(conn)
    eventos.append(
        kind="stages.invalidated",
        level="info",
        message="Etapas invalidadas para nova tentativa",
        payload={"stages": etapas},
        run_id=run_id,
    )
    eventos.append(
        kind="run.queued",
        level="info",
        message="Run reenfileirada para nova tentativa",
        payload={},
        run_id=run_id,
    )
    logger.info(
        "run_reiniciada",
        run_id=run_id, etapa=stage.value, etapas=etapas, comando_id=command_id,
    )


class HistoricoSomenteLeitura(Exception):
    pass


class EdicaoInvalida(ValueError):
    """Pedido de edição recusado antes de qualquer escrita (`codigo` diz o porquê)."""

    def __init__(self, codigo: str, mensagem: str | None = None) -> None:
        super().__init__(mensagem or codigo)
        self.codigo = codigo


class RunDetail(BaseModel):
    run: Run
    stages: list[StageRun]
    artifacts: list[Artifact]


class ControlPlaneService:
    def __init__(
        self, db: Database, *, now: Callable[[], datetime] | None = None
    ) -> None:
        self.db = db
        self.now = now or (lambda: datetime.now(UTC))

    def enqueue_video(
        self,
        *,
        tema: str,
        tese: str | None,
        priority: int,
        config_snapshot: dict,
        workflow_version: int,
        git_commit: str,
        canal_id: str | None = None,
        conta_id: str | None = None,
    ) -> tuple[Video, Run]:
        with self.db.transaction(immediate=True) as conn:
            return self.enfileirar(
                conn, tema=tema, tese=tese, priority=priority, config_snapshot=config_snapshot,
                workflow_version=workflow_version, git_commit=git_commit, canal_id=canal_id,
                conta_id=conta_id,
            )

    @staticmethod
    def enfileirar(
        conn, *, tema: str, tese: str | None, priority: int, config_snapshot: dict,
        workflow_version: int, git_commit: str, canal_id: str | None = None,
        conta_id: str | None = None,
    ) -> tuple[Video, Run]:
        """Cria vídeo e execução na transação do chamador (a aprovação do Board usa a dela)."""
        video, run = OperacaoRepository(conn).create_video_and_run(
            tema=tema,
            tese=tese,
            priority=priority,
            config_snapshot=config_snapshot,
            workflow_version=workflow_version,
            git_commit=git_commit,
            canal_id=canal_id,
        )
        EventosRepository(conn).append(
            kind="run.queued",
            level="info",
            message="Run enfileirada",
            payload={},
            run_id=run.id,
        )
        if canal_id is not None:
            registrar_marco(conn, lambda: marco_video_criado(
                run.id, canal_id, tema, config_snapshot, run.created_at, conta_id,
            ))
        return video, run

    def get_run(self, run_id: str) -> RunDetail:
        with self.db.transaction() as conn:
            operacao = OperacaoRepository(conn)
            run = operacao.get_run(run_id)
            if run is None:
                raise KeyError(run_id)
            return RunDetail(
                run=run,
                stages=operacao.current_stages(run_id),
                artifacts=operacao.list_artifacts(run_id, current_only=True),
            )

    def list_queue(self) -> list[Run]:
        with self.db.connection() as conn:
            return OperacaoRepository(conn).list_queue()

    def list_runs(self, *, limit: int = 50, offset: int = 0) -> list[Run]:
        with self.db.connection() as conn:
            return OperacaoRepository(conn).list_runs(limit=limit, offset=offset)

    def events_after(
        self, cursor: int, *, run_id: str | None = None, limit: int = 200
    ) -> list[Event]:
        with self.db.connection() as conn:
            return EventosRepository(conn).after(cursor, run_id=run_id, limit=limit)

    def claim_next(self, worker_id: str, *, lease_seconds: int) -> Run | None:
        with self.db.transaction(immediate=True) as conn:
            operacao = OperacaoRepository(conn)
            run = operacao.claim_next(worker_id, lease_seconds=lease_seconds)
            if run is None:
                return None
            EventosRepository(conn).append(
                kind="run.claimed",
                level="info",
                message="Run atribuída a worker",
                payload={"worker_id": worker_id, "lease_seconds": lease_seconds},
                run_id=run.id,
            )
            return run

    def renew_lease(
        self, run_id: str, worker_id: str, *, lease_seconds: int
    ) -> Run | None:
        with self.db.transaction(immediate=True) as conn:
            operacao = OperacaoRepository(conn)
            run = operacao.renew_lease(
                run_id, worker_id, lease_seconds=lease_seconds
            )
            if run is None:
                return None
            EventosRepository(conn).append(
                kind="run.lease_renewed",
                level="info",
                message="Lease da run renovado",
                payload={"worker_id": worker_id, "lease_seconds": lease_seconds},
                run_id=run.id,
            )
            return run

    def interrupt_expired(self) -> list[Run]:
        with self.db.transaction(immediate=True) as conn:
            runs = OperacaoRepository(conn).interrupt_expired(self.now())
            eventos = EventosRepository(conn)
            for run in runs:
                eventos.append(
                    kind="run.interrupted",
                    level="warning",
                    message="Lease da run expirou",
                    payload={"reason": "lease_expired"},
                    run_id=run.id,
                )
            return runs

    def interrupt_orphan_stages(
        self, run_id: str, stage_ids: list[str]
    ) -> Run | None:
        """Interrompe a run cujas etapas correntes ficaram RUNNING sem dono.

        O lease ainda é válido (o dono morreu com ele, ou outro processo assumiu
        a run), então `interrupt_expired` não vê nada. Sem esta transição as
        etapas ficariam RUNNING para sempre e o `resume` do painel não as
        resetaria — `request_resume` só reinicia PAUSED/FAILED/INTERRUPTED —, o
        que deixava a run travada. Com etapas paralelas pode haver mais de uma.
        """
        with self.db.transaction(immediate=True) as conn:
            operacao = OperacaoRepository(conn)
            run = operacao.get_run(run_id)
            if run is None:
                return None
            pedidas = set(stage_ids)
            running = [
                item
                for item in operacao.current_stages(run_id)
                if item.id in pedidas and item.status is StageStatus.RUNNING
            ]
            if not running:
                return None
            now = self.now()
            for stage in running:
                operacao.save_stage(
                    stage.model_copy(
                        update={"status": mudar_etapa(stage.status, StageStatus.INTERRUPTED),
                                "finished_at": now}
                    )
                )
            interrupted = operacao.save_run(
                run.model_copy(
                    update={
                        "status": mudar_run(run.status, RunStatus.INTERRUPTED),
                        "lease_owner": None,
                        "lease_expires_at": None,
                    }
                )
            )
            EventosRepository(conn).append(
                kind="run.interrupted",
                level="warning",
                message="Etapas correntes sem dono; run interrompida",
                payload={
                    "reason": "owner_lost",
                    "stages": [item.stage.value for item in running],
                },
                run_id=run_id,
                stage_run_id=running[0].id,
            )
            return interrupted

    def request_pause(self, run_id: str, *, idempotency_key: str) -> Command:
        with self.db.transaction(immediate=True) as conn:
            operacao = OperacaoRepository(conn)
            self._require_mutable_run(operacao, run_id)
            comandos = ComandosRepository(conn)
            command, created = comandos.create_idempotent(
                run_id=run_id,
                type=CommandType.PAUSE,
                stage=None,
                idempotency_key=idempotency_key,
                status=CommandStatus.ACCEPTED,
            )
            if not created:
                return command

            run = operacao.get_run(run_id)
            paused = run.model_copy(
                update={
                    "status": mudar_run(run.status, RunStatus.PAUSING),
                    "pause_requested_at": self.now(),
                }
            )
            operacao.save_run(paused)
            EventosRepository(conn).append(
                kind="command.pause_requested",
                level="info",
                message="Pausa solicitada",
                payload={},
                run_id=run_id,
            )
            return command

    def request_resume(self, run_id: str, *, idempotency_key: str) -> Command:
        with self.db.transaction(immediate=True) as conn:
            operacao = OperacaoRepository(conn)
            self._require_mutable_run(operacao, run_id)
            comandos = ComandosRepository(conn)
            command, created = comandos.create_idempotent(
                run_id=run_id,
                type=CommandType.RESUME,
                stage=None,
                idempotency_key=idempotency_key,
                status=CommandStatus.APPLIED,
            )
            if not created:
                return command

            run = operacao.get_run(run_id)
            if run.config_snapshot.get("aguardando_editorial"):
                raise TransicaoInvalida("Conclua a revisão editorial para continuar")
            resumable_stages = [
                stage
                for stage in operacao.current_stages(run_id)
                if stage.status in _ETAPAS_PARADAS
            ]
            queued = run.model_copy(
                update={
                    "status": mudar_run(run.status, RunStatus.QUEUED),
                    "lease_owner": None,
                    "lease_expires_at": None,
                    "pause_requested_at": None,
                    "finished_at": None,
                    "failure_code": None,
                    "failure_message": None,
                }
            )
            for resumable_stage in resumable_stages:
                _reabrir_etapa_parada(operacao, resumable_stage)
            operacao.save_run(queued)
            # Uma pausa aceita antes da queda do worker deixa de valer quando
            # o usuário retoma a run. Sem revogá-la, o próximo término de etapa
            # tenta aplicar uma pausa antiga sobre uma run já RUNNING.
            for row in conn.execute(
                "SELECT id FROM commands WHERE run_id = ? AND type = ? AND status = ?",
                (run_id, CommandType.PAUSE.value, CommandStatus.ACCEPTED.value),
            ).fetchall():
                comandos.set_status(
                    row["id"], CommandStatus.REJECTED,
                    result={"reason": "superseded_by_resume", "resume_command_id": command.id},
                )
            EventosRepository(conn).append(
                kind="run.queued",
                level="info",
                message="Run retomada e enfileirada",
                payload={},
                run_id=run_id,
            )
            return command

    def request_retry_stage(
        self, run_id: str, stage: StageName, *, idempotency_key: str,
        conta_id: str | None = None,
    ) -> Command:
        with self.db.transaction(immediate=True) as conn:
            operacao = OperacaoRepository(conn)
            self._require_mutable_run(operacao, run_id)
            comandos = ComandosRepository(conn)
            command, created = comandos.create_idempotent(
                run_id=run_id,
                type=CommandType.RETRY_STAGE,
                stage=stage,
                idempotency_key=idempotency_key,
                status=CommandStatus.APPLIED,
            )
            if not created:
                return command

            run = operacao.get_run(run_id)
            _reiniciar_a_partir_de(
                conn, operacao, run, stage, dict(run.config_snapshot),
                command_id=command.id,
            )
            dados = dados_da_execucao(conn, run_id)
            if dados is not None:
                registrar_marco(conn, lambda: marco_etapa_refeita(
                    command.id, run_id, dados.canal_id, dados.tema, dados.snapshot,
                    stage.value, self.now(), conta_id,
                ))
            return command

    def editar_run(
        self,
        run_id: str,
        edicao: EdicaoRun,
        *,
        beats_validos: frozenset[str],
        semente_padrao: int,
        idempotency_key: str,
        sortear: Callable[[], int] = lambda: secrets.randbelow(2**31),
        conta_id: str | None = None,
    ) -> Command:
        """Grava a edição no snapshot e refaz só as etapas que ela afeta.

        Beat refeito começa em Imagens; legenda e cauda só em Montagem. Tudo
        numa transação: o comando, as chaves, a invalidação e os eventos.
        """
        # Conferências puras antes da trava de escrita.
        if edicao.vazia:
            raise EdicaoInvalida("edicao_vazia", "A edição não muda nada")
        desconhecidos = [b.id for b in edicao.beats if b.id not in beats_validos]
        if desconhecidos:
            raise EdicaoInvalida(
                "beat_desconhecido",
                f"Beats fora do plano de mídia: {', '.join(desconhecidos)}",
            )
        etapa = StageName.IMAGENS if edicao.beats else StageName.MONTAGEM
        with self.db.transaction(immediate=True) as conn:
            operacao = OperacaoRepository(conn)
            self._require_mutable_run(operacao, run_id)
            command, created = ComandosRepository(conn).create_idempotent(
                run_id=run_id,
                type=CommandType.EDITAR,
                stage=etapa,
                idempotency_key=idempotency_key,
                status=CommandStatus.APPLIED,
            )
            if not created:
                return command

            run = operacao.get_run(run_id)
            snapshot = dict(run.config_snapshot)
            if snapshot.get("aguardando_editorial") is not None:
                raise TransicaoInvalida("Resolva a etapa editorial antes de editar a run")
            if run.status not in {RunStatus.PAUSED, RunStatus.FAILED, RunStatus.COMPLETED}:
                raise TransicaoInvalida(f"run: {run.status.value} -> queued")
            if edicao.beats:
                # Os ids do beat valem para o plano concluído. Com o plano por
                # refazer, a edição sobreviveria ao plano novo e cairia em
                # outro beat.
                plano = next(
                    item for item in operacao.current_stages(run_id)
                    if item.stage is StageName.PLANO_MIDIA
                )
                if plano.status is not StageStatus.SUCCEEDED:
                    raise TransicaoInvalida(
                        "Conclua o plano de mídia antes de refazer imagens"
                    )

            mudou: dict[str, Any] = {}
            if edicao.palavras_legenda is not None:
                snapshot[CHAVE_PALAVRAS] = edicao.palavras_legenda
                mudou[CHAVE_PALAVRAS] = edicao.palavras_legenda
            if edicao.cauda_final_segundos is not None:
                snapshot[CHAVE_CAUDA] = edicao.cauda_final_segundos
                mudou[CHAVE_CAUDA] = edicao.cauda_final_segundos
            if edicao.beats:
                editados = {
                    beat_id: dict(valor)
                    for beat_id, valor in (snapshot.get(CHAVE_BEATS) or {}).items()
                }
                semente_run = snapshot.get("image_seed")
                if semente_run is None:
                    semente_run = semente_padrao
                for beat in edicao.beats:
                    anterior = editados.get(beat.id) or {}
                    atual = anterior.get("semente")
                    if atual is None:
                        atual = semente_run
                    # "Refazer" sem prompt quer o prompt de agora: um prompt já
                    # editado fica; voltar ao do plano é editar o texto.
                    prompt = beat.prompt
                    if prompt is None:
                        prompt = anterior.get("prompt")
                    editados[beat.id] = {
                        "semente": sortear_semente(atual, sortear),
                        "prompt": prompt,
                    }
                snapshot[CHAVE_BEATS] = editados
            mudou["beats"] = [beat.id for beat in edicao.beats]

            EventosRepository(conn).append(
                kind="run.editada",
                level="info",
                message="Edição da run gravada",
                payload=mudou,
                run_id=run_id,
            )
            _reiniciar_a_partir_de(
                conn, operacao, run, etapa, snapshot, command_id=command.id,
            )
            dados = dados_da_execucao(conn, run_id)
            if dados is not None:
                registrar_marco(conn, lambda: marco_video_editado(
                    command.id, run_id, dados.canal_id, dados.tema, dados.snapshot,
                    mudou, self.now(), conta_id,
                ))
            return command

    def escolher_proposta(self, run_id: str, escolha: EscolhaEditorial) -> Run:
        with self.db.transaction(immediate=True) as conn:
            repo = OperacaoRepository(conn)
            run, artifact = self._checkpoint(repo, run_id, escolha.artefato_id, "propostas_editoriais")
            recortes = PropostasEditoriais.model_validate(artifact.metadata).propostas
            if escolha.indice >= len(recortes):
                raise TransicaoInvalida("A proposta selecionada não existe")
            snapshot = dict(run.config_snapshot)
            snapshot["proposta_editorial"] = recortes[escolha.indice].model_dump(mode="json")
            return self._continuar_editorial(conn, repo, run, snapshot)

    def decidir_abertura(self, run_id: str, decisao: DecisaoAbertura) -> Run:
        with self.db.transaction(immediate=True) as conn:
            repo = OperacaoRepository(conn)
            run, artifact = self._checkpoint(repo, run_id, decisao.artefato_id, "previa_abertura")
            snapshot = dict(run.config_snapshot)
            if decisao.acao == "aprovar":
                snapshot["previa_aprovada"] = True
                snapshot["previa_aprovada_sha256"] = artifact.sha256
                snapshot.pop("reusar_plano_abertura", None)
            else:
                alvos = artifact.metadata.get(f"itens_{decisao.acao}", [])
                if not any(isinstance(alvo, dict) and alvo.get("id") == decisao.item for alvo in alvos):
                    raise TransicaoInvalida("O item não pertence à prévia atual")
                ajustes = dict(snapshot.get("ajustes_abertura") or {})
                anteriores = dict(ajustes.get(decisao.acao) or {})
                anterior = anteriores.get(decisao.item, {})
                anteriores[decisao.item] = {
                    "revisao": anterior.get("revisao", 0) + 1,
                    "orientacao": decisao.orientacao or anterior.get("orientacao"),
                }
                ajustes[decisao.acao] = anteriores
                snapshot["ajustes_abertura"] = ajustes
                snapshot["reusar_plano_abertura"] = True
                repo.invalidate_from_stage(run_id, StageName.PLANO_MIDIA)
                repo.invalidate_artifacts(run_id, dependentes_de(StageName.PLANO_MIDIA))
            return self._continuar_editorial(conn, repo, run, snapshot)

    def decidir_conflito_pauta(
        self, run_id: str, decisao: DecisaoConflitoPauta, conta_id: str | None = None,
    ) -> Run:
        """Registra a decisão na execução; a pauta aprovada no snapshot nunca muda."""
        with self.db.transaction(immediate=True) as conn:
            repo = OperacaoRepository(conn)
            run, artifact = self._checkpoint(repo, run_id, decisao.artefato_id, "conflito_pauta")
            conflito = ConflitoPauta.model_validate(artifact.metadata)
            snapshot = dict(run.config_snapshot)
            aprovada = snapshot["pauta_aprovada"]
            registro = {"acao": decisao.acao, "artefato_id": artifact.id, "em": self.now().isoformat(),
                        "explicacao": conflito.explicacao}
            if decisao.acao == "cancelar":
                snapshot.pop("aguardando_editorial", None)
                snapshot["decisao_pauta"] = registro
                cancelada = repo.save_run(run.model_copy(update={
                    "status": mudar_run(run.status, RunStatus.CANCELLED),
                    "config_snapshot": snapshot,
                    "pause_requested_at": None,
                    "finished_at": self.now(),
                }))
                EventosRepository(conn).append(
                    kind="run.cancelled", level="info", message="Encaminhamento da pauta cancelado",
                    payload={}, run_id=run.id,
                )
                dados = dados_da_execucao(conn, run.id)
                if dados is not None:
                    registrar_marco(conn, lambda: marco_video_cancelado(
                        run.id, dados.canal_id, dados.tema, dados.snapshot,
                        cancelada.finished_at, conta_id,
                    ))
                return cancelada
            if decisao.acao == "aceitar":
                ajuste = {"recorte": conflito.recorte_proposto, "promessa": conflito.promessa_proposta}
            else:
                ajuste = {campo: valor for campo, valor in
                          (("recorte", decisao.recorte), ("promessa", decisao.promessa)) if valor}
            snapshot["pauta_decidida"] = {**aprovada, **ajuste}
            snapshot["decisao_pauta"] = {**registro, **ajuste}
            return self._continuar_editorial(conn, repo, run, snapshot)

    def _checkpoint(
        self, repo: OperacaoRepository, run_id: str, artifact_id: str, checkpoint: str,
    ) -> tuple[Run, Artifact]:
        run = self._require_mutable_run(repo, run_id)
        if run.status is not RunStatus.PAUSED or run.config_snapshot.get("aguardando_editorial") != checkpoint:
            raise TransicaoInvalida("A revisão editorial não está disponível neste momento")
        artifact = repo.get_artifact(artifact_id)
        if artifact is None or artifact.run_id != run_id or not artifact.is_current or artifact.kind != checkpoint:
            raise TransicaoInvalida("A revisão mudou. Atualize o painel e escolha novamente.")
        return run, artifact

    def _continuar_editorial(self, conn, repo, run, snapshot) -> Run:
        snapshot.pop("aguardando_editorial", None)
        queued = repo.save_run(run.model_copy(update={
            "status": mudar_run(run.status, RunStatus.QUEUED),
            "config_snapshot": snapshot,
            "pause_requested_at": None,
        }))
        EventosRepository(conn).append(
            kind="run.queued", level="info", message="Decisão editorial registrada",
            payload={}, run_id=run.id,
        )
        return queued

    @staticmethod
    def _require_run(operacao: OperacaoRepository, run_id: str) -> Run:
        run = operacao.get_run(run_id)
        if run is None:
            raise KeyError(run_id)
        return run

    def _require_mutable_run(self, operacao: OperacaoRepository, run_id: str) -> Run:
        run = self._require_run(operacao, run_id)
        if run.is_read_only:
            raise HistoricoSomenteLeitura(
                "run importada é histórico somente-leitura e não aceita comandos"
            )
        return run


__all__ = [
    "ControlPlaneService",
    "EdicaoInvalida",
    "HistoricoSomenteLeitura",
    "RunDetail",
    "TransicaoInvalida",
]
