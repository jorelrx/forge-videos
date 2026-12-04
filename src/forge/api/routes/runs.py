from __future__ import annotations

from pathlib import Path

from forge.repositories.mente_canal_experimentos import ExperimentosRepository
from forge.api.acesso import autorizar_producao, canal_da_consulta
from forge.api.routes.sessao import conta_atual
from fastapi import Depends, APIRouter, HTTPException, Request, Header
from pydantic import ValidationError

from forge.api.contracts import (
    CreateVideoRequest,
    CreateVideoResponse,
    PublicacaoResumo,
    RunPage,
    RunSummary,
    RunView,
    CommandResponse,
)
from forge.api.errors import transition_error, not_found, validation_error, read_only_error
from forge.api.sse import ServerSentEvent, iter_sse_events
from forge.api.ranges import parse_range, RangeNotSatisfiable, iter_file_range
from forge.domain.fluxo_geracao import FluxoGeracao, NovoFluxoGeracao
from forge.domain.operacao import Run, StageName
from forge.domain.editorial import DecisaoAbertura, EscolhaEditorial
from forge.domain.pauta import DecisaoConflitoPauta
from forge.domain.edicao import EdicaoRun
from forge.domain.midia import PlanoMidia
from forge.services.persistencia import carregar_modelo
from forge.services.control_plane import (
    ControlPlaneService, EdicaoInvalida, TransicaoInvalida, HistoricoSomenteLeitura,
)
from forge.services.studio_query import StudioQueryService
from forge.services.publicacao import ler_estado
from forge.repositories.connection import Database
from forge.repositories.fluxos_geracao import FluxosGeracaoRepository

runs_router = APIRouter(dependencies=[Depends(autorizar_producao)])

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _queries(request: Request) -> StudioQueryService:
    return request.app.state.services.queries


def _publicacao(request: Request, run_id: str) -> PublicacaoResumo | None:
    """Resumo do envio ao YouTube; arquivo ausente ou ilegível nunca derruba a lista."""
    raiz = Path(request.app.state.services.settings.studio_runs_dir)
    try:
        estado = ler_estado(raiz / run_id)
    except (OSError, ValueError):
        return None
    if estado is None or not estado.video_id:
        return None
    return PublicacaoResumo(
        video_id=estado.video_id,
        publicar_em=estado.publicar_em,
        enviado_em=estado.atualizado_em or None,
    )


def _resumo(request: Request, item) -> RunSummary:
    return RunSummary(**item.model_dump(), publicacao=_publicacao(request, item.run.id))


def _control(request: Request) -> ControlPlaneService:
    return request.app.state.services.commands


def _settings(request: Request):
    return request.app.state.services.settings


# ---------------------------------------------------------------------------
# Fluxos de geração e criação de vídeos
# ---------------------------------------------------------------------------


@runs_router.get("/fluxos-geracao")
def list_generation_flows(request: Request) -> list[dict]:
    db = _control(request).db
    canal = canal_da_consulta(request)
    experimentos = ExperimentosRepository(db)
    resposta = []
    for fluxo in FluxosGeracaoRepository(db).listar(canal_id=canal):
        if not canal:
            # Sem canal não há placar a consultar: omitir é mais honesto que rotular tudo "experimental".
            resposta.append(fluxo.model_dump(mode="json"))
            continue
        linha = experimentos.versao(canal, fluxo.id, fluxo.versao)
        resposta.append({**fluxo.model_dump(mode="json"), "estado": linha["estado"] if linha else "experimental"})
    return resposta


@runs_router.post("/fluxos-geracao", status_code=201)
def create_generation_flow(payload: NovoFluxoGeracao, request: Request) -> FluxoGeracao:
    return FluxosGeracaoRepository(_control(request).db).criar(
        payload, canal_id=canal_da_consulta(request), conta_id=conta_atual(request)
    )


@runs_router.post("/videos", status_code=201)
def create_video(payload: CreateVideoRequest, request: Request) -> CreateVideoResponse:
    commands = _control(request)
    snapshot = {"preset": payload.preset}
    if payload.formato == "short":
        snapshot["formato"] = "short"
    if payload.revisao_editorial:
        snapshot["revisao_editorial"] = True
        if payload.referencias_editoriais and payload.referencias_editoriais.strip():
            snapshot["referencias_editoriais"] = payload.referencias_editoriais.strip()
    if payload.fluxo_geracao is not None:
        fluxo = FluxosGeracaoRepository(commands.db).obter(payload.fluxo_geracao, canal_id=canal_da_consulta(request))
        if fluxo is None:
            validation_error(f"Fluxo de geração desconhecido: {payload.fluxo_geracao}")
        snapshot["fluxo_geracao"] = fluxo.model_dump(mode="json")
    video, run = commands.enqueue_video(
        tema=payload.tema,
        canal_id=canal_da_consulta(request),
        tese=payload.tese,
        priority=payload.priority,
        config_snapshot=snapshot,
        workflow_version=request.app.state.services.workflow_version,
        git_commit=request.app.state.services.git_commit,
        conta_id=conta_atual(request),
    )
    return CreateVideoResponse(
        video=video,
        run=run,
    )


@runs_router.post("/runs/{run_id}/proposta-editorial")
def select_editorial_proposal(run_id: str, payload: EscolhaEditorial, request: Request) -> Run:
    try:
        return _control(request).escolher_proposta(run_id, payload)
    except KeyError:
        not_found("run", run_id)
    except HistoricoSomenteLeitura as exc:
        read_only_error(str(exc))
    except TransicaoInvalida as exc:
        transition_error(str(exc))


@runs_router.post("/runs/{run_id}/previa-abertura")
def review_opening(run_id: str, payload: DecisaoAbertura, request: Request) -> Run:
    try:
        return _control(request).decidir_abertura(run_id, payload)
    except KeyError:
        not_found("run", run_id)
    except HistoricoSomenteLeitura as exc:
        read_only_error(str(exc))
    except TransicaoInvalida as exc:
        transition_error(str(exc))


@runs_router.post("/runs/{run_id}/conflito-pauta")
def decide_brief_conflict(run_id: str, payload: DecisaoConflitoPauta, request: Request) -> Run:
    try:
        return _control(request).decidir_conflito_pauta(run_id, payload, conta_atual(request))
    except KeyError:
        not_found("run", run_id)
    except HistoricoSomenteLeitura as exc:
        read_only_error(str(exc))
    except TransicaoInvalida as exc:
        transition_error(str(exc))


# ---------------------------------------------------------------------------
# GET /api/queue
# ---------------------------------------------------------------------------


@runs_router.get("/queue")
async def get_queue(request: Request) -> list[RunSummary]:
    return [
        _resumo(request, item)
        for item in _queries(request).list_queue(canal_id=canal_da_consulta(request))
    ]


# ---------------------------------------------------------------------------
# GET /api/runs
# ---------------------------------------------------------------------------


@runs_router.get("/runs")
async def list_runs(
    request: Request,
    limit: int = 50,
    offset: int = 0,
) -> RunPage:
    if limit < 1:
        limit = 1
    if limit > 100:
        limit = 100
    page = _queries(request).list_runs(limit=limit, offset=offset, canal_id=canal_da_consulta(request))
    return RunPage(
        items=[_resumo(request, item) for item in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


# ---------------------------------------------------------------------------
# GET /api/runs/{run_id}
# ---------------------------------------------------------------------------


@runs_router.get("/runs/{run_id}")
async def get_run(run_id: str, request: Request) -> RunView:
    try:
        view = _queries(request).get_run(run_id)
    except KeyError:
        not_found("run", run_id)
    return RunView(**view.model_dump(), publicacao=_publicacao(request, run_id))


# ---------------------------------------------------------------------------
# POST /api/runs/{run_id}/pause
# ---------------------------------------------------------------------------


@runs_router.post("/runs/{run_id}/pause")
async def pause_run(
    run_id: str,
    request: Request,
    idempotency_key: str = Header(default=None, alias="Idempotency-Key"),
) -> CommandResponse:
    if not idempotency_key:
        validation_error("Idempotency-Key header is required")
    try:
        command = _control(request).request_pause(run_id, idempotency_key=idempotency_key)
    except KeyError:
        not_found("run", run_id)
    except HistoricoSomenteLeitura as exc:
        read_only_error(str(exc))
    except TransicaoInvalida as exc:
        transition_error(str(exc))
    return CommandResponse(**command.model_dump())


# ---------------------------------------------------------------------------
# POST /api/runs/{run_id}/resume
# ---------------------------------------------------------------------------


@runs_router.post("/runs/{run_id}/resume")
async def resume_run(
    run_id: str,
    request: Request,
    idempotency_key: str = Header(default=None, alias="Idempotency-Key"),
) -> CommandResponse:
    if not idempotency_key:
        validation_error("Idempotency-Key header is required")
    try:
        command = _control(request).request_resume(run_id, idempotency_key=idempotency_key)
    except KeyError:
        not_found("run", run_id)
    except HistoricoSomenteLeitura as exc:
        read_only_error(str(exc))
    except TransicaoInvalida as exc:
        transition_error(str(exc))
    return CommandResponse(**command.model_dump())


# ---------------------------------------------------------------------------
# POST /api/runs/{run_id}/stages/{stage}/retry
# ---------------------------------------------------------------------------


@runs_router.post("/runs/{run_id}/stages/{stage}/retry")
async def retry_stage(
    run_id: str,
    stage: str,
    request: Request,
    idempotency_key: str = Header(default=None, alias="Idempotency-Key"),
) -> CommandResponse:
    if not idempotency_key:
        validation_error("Idempotency-Key header is required")
    try:
        stage_name = StageName(stage)
    except ValueError:
        validation_error(f"invalid stage name: {stage!r}")
    try:
        command = _control(request).request_retry_stage(
            run_id, stage_name, idempotency_key=idempotency_key,
            conta_id=conta_atual(request),
        )
    except KeyError:
        not_found("run", run_id)
    except HistoricoSomenteLeitura as exc:
        read_only_error(str(exc))
    except TransicaoInvalida as exc:
        transition_error(str(exc))
    return CommandResponse(**command.model_dump())


# ---------------------------------------------------------------------------
# POST /api/runs/{run_id}/edicao
# ---------------------------------------------------------------------------


def _erro_com_codigo(status: int, codigo: str, mensagem: str) -> HTTPException:
    return HTTPException(
        status_code=status,
        detail={"error": {"code": codigo, "message": mensagem}},
    )


@runs_router.post("/runs/{run_id}/edicao")
async def editar_run(
    run_id: str,
    payload: EdicaoRun,
    request: Request,
    idempotency_key: str = Header(default=None, alias="Idempotency-Key"),
) -> CommandResponse:
    if not idempotency_key:
        validation_error("Idempotency-Key header is required")
    control = _control(request)
    settings = _settings(request)
    try:
        # Run desconhecida é 404 antes de olhar o disco; e só um id que existe
        # no banco chega a virar caminho.
        control.get_run(run_id)
        try:
            plano = carregar_modelo(
                Path(settings.studio_runs_dir) / run_id / "video" / "midia.json", PlanoMidia
            )
        except (OSError, ValueError, TypeError):
            raise _erro_com_codigo(
                409, "sem_plano_midia", "A run não tem plano de mídia legível para editar"
            )
        command = control.editar_run(
            run_id,
            payload,
            beats_validos=frozenset(beat.id for beat in plano.beats),
            semente_padrao=settings.image_seed,
            idempotency_key=idempotency_key,
            conta_id=conta_atual(request),
        )
    except KeyError:
        not_found("run", run_id)
    except HistoricoSomenteLeitura as exc:
        read_only_error(str(exc))
    except TransicaoInvalida as exc:
        transition_error(str(exc))
    except EdicaoInvalida as exc:
        raise _erro_com_codigo(422, exc.codigo, str(exc))
    return CommandResponse(**command.model_dump())
