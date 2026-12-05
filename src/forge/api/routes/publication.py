"""Publicação de uma run no YouTube: estado e disparo.

O upload roda em segundo plano (`Publicador`); o painel acompanha pelo GET.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from forge.api.acesso import autorizar_producao, canal_da_run
from fastapi import Depends, APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from forge.api.routes.sessao import conta_atual
from forge.api.errors import not_found, transition_error, validation_error
from forge.domain.operacao import RunStatus
from forge.services.desempenho import Medicao, ler_desempenho, salvar_medicao
from forge.repositories.shorts import ShortsRepository
from forge.services.agenda_shorts import sugerir_data
from forge.services.origem_short import extrair_video_id, gravar_longo_manual, ler_origem, resolver_longo
from forge.services.publicacao import OrdemDoShortRecusada, Publicador, ler_estado
from forge.infrastructure.logging import get_logger
from forge.services.youtube import YouTubeAuthError, YouTubeError

log = get_logger(__name__)

publication_router = APIRouter(dependencies=[Depends(autorizar_producao)])

# Id de run vira caminho em disco: só o alfabeto dos ids, nunca ".." ou "/".
_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


class PublishRequest(BaseModel):
    titulo: str | None = None
    publicar_em: datetime | None = None
    canal_id: str | None = None


def _publicador(request: Request) -> Publicador:
    services = request.app.state.services
    if services.publicador is not None:
        return services.publicador
    publicador = getattr(request.app.state, "publicador_padrao", None)
    if publicador is None:
        # Sem canais próprios: cada pedido leva os da conta (`_canais`).
        publicador = Publicador(services.settings)
        request.app.state.publicador_padrao = publicador
    return publicador


def _run_dir(request: Request, run_id: str) -> Path:
    raiz = Path(request.app.state.services.settings.studio_runs_dir)
    if not _RUN_ID.match(run_id) or run_id.strip(".") == "":
        not_found("run", run_id)
    run_dir = raiz / run_id
    if not run_dir.is_dir():
        not_found("run", run_id)
    return run_dir


def _canais(request: Request):
    if request.app.state.services.publicador is not None:
        return request.app.state.services.publicador.canais
    from forge.api.routes.youtube import canais_da_conta
    return canais_da_conta(request)


def _irmaos(request: Request, run_dir: Path, origem_run_id: str) -> list[str]:
    """`publicar_em` já gravado dos outros Shorts aprovados da mesma origem."""
    raiz = run_dir.parent
    repo = ShortsRepository(request.app.state.services.commands.db)
    datas: list[str] = []
    for lote in repo.listar(origem_run_id):
        for proposta in lote.propostas:
            if proposta.status != "aprovada" or not proposta.short_run_id:
                continue
            if proposta.short_run_id == run_dir.name:
                continue
            irmao = ler_estado(raiz / proposta.short_run_id)
            if irmao is not None and irmao.video_id and irmao.publicar_em:
                datas.append(irmao.publicar_em)
    return datas


def _bloco_short(request: Request, run_dir: Path, estado) -> dict | None:
    origem = ler_origem(run_dir)
    if origem is None:
        return None
    longo = resolver_longo(run_dir, run_dir.parent)
    sugestao = None
    if longo is not None:
        irmaos = _irmaos(request, run_dir, origem.origem_run_id)
        sugestao = sugerir_data(longo, irmaos, datetime.now(timezone.utc))
    video_id = estado.video_id if estado is not None else None
    return {
        "origem_run_id": origem.origem_run_id,
        "origem_tema": origem.origem_tema,
        "longo": longo.model_dump() if longo is not None else None,
        "sugestao_publicar_em": sugestao,
        "checklist": [{
            "id": "video_relacionado",
            "texto": "Vincular vídeo relacionado no YouTube Studio",
            "titulo_longo": longo.titulo if longo is not None else None,
            "url_studio": f"https://studio.youtube.com/video/{video_id}/edit" if video_id else None,
        }],
    }


def _visao(request: Request, publicador: Publicador, run_dir: Path) -> dict:
    estado = ler_estado(run_dir)
    canal = canal_da_run(request, run_dir.name)
    if estado and estado.canal_id and estado.canal_id != canal:
        not_found("run", run_dir.name)
    canais = _canais(request)
    return {
        "estado": estado.para_api() if estado is not None else None,
        "em_andamento": publicador.em_andamento(run_dir),
        "conectado": any(getattr(item, "id", item) == canal for item in canais.listar()),
        "short": _bloco_short(request, run_dir, estado),
    }


@publication_router.get("/runs/{run_id}/publication")
async def get_publication(run_id: str, request: Request) -> dict:
    return _visao(request, _publicador(request), _run_dir(request, run_id))


class LongoManual(BaseModel):
    link: str


@publication_router.put("/runs/{run_id}/shorts/longo")
def vincular_longo(run_id: str, payload: LongoManual, request: Request) -> dict:
    run_dir = _run_dir(request, run_id)
    if ler_origem(run_dir) is None:
        transition_error("Só um Short derivado de um vídeo longo aceita o vínculo")
    try:
        extrair_video_id(payload.link)
    except ValueError as erro:
        validation_error(str(erro))
    gravar_longo_manual(run_dir, payload.link)
    return _visao(request, _publicador(request), run_dir)["short"]


# `def`, não `async def`: `iniciar` confere o longo no YouTube (bloqueante) e
# roda no pool de threads, sem travar o laço de eventos da API.
@publication_router.post("/runs/{run_id}/publication", status_code=202)
def publish(run_id: str, payload: PublishRequest, request: Request):
    run_dir = _run_dir(request, run_id)
    canal = canal_da_run(request, run_id)
    estado = ler_estado(run_dir)
    if (payload.canal_id and payload.canal_id != canal) or (estado and estado.canal_id and estado.canal_id != canal):
        not_found("canal", payload.canal_id or canal)
    try:
        run = request.app.state.services.commands.get_run(run_id).run
    except KeyError:
        run = None
    if run and run.config_snapshot.get("revisao_editorial") and run.status is not RunStatus.COMPLETED:
        transition_error("Conclua a revisão editorial e a validação antes de publicar")
    publicador = _publicador(request)
    try:
        publicador.iniciar(run_dir, titulo=payload.titulo, publicar_em=payload.publicar_em,
                           canal_id=canal, canais=_canais(request),
                           ator="criador", conta_id=conta_atual(request))
    except OrdemDoShortRecusada as erro:
        return JSONResponse(status_code=422, content={
            "error": {"code": erro.codigo, "message": str(erro)}})
    except YouTubeError as erro:
        # Envelope no topo, como os handlers de app.py; o painel decide pelo código.
        codigo = "youtube_auth_missing" if isinstance(erro, YouTubeAuthError) else erro.codigo
        return JSONResponse(status_code=409, content={
            "error": {"code": codigo, "message": str(erro)}})
    return JSONResponse(status_code=202, content=_visao(request, publicador, run_dir))


def _publicacao_concluida(run_dir):
    estado = ler_estado(run_dir)
    if estado is None or estado.etapa != "concluida" or not estado.video_id:
        transition_error("A execução ainda não tem um vídeo enviado ao YouTube")
    return estado


@publication_router.get("/runs/{run_id}/desempenho")
def get_performance(run_id: str, request: Request) -> dict:
    run_dir = _run_dir(request, run_id)
    return ler_desempenho(run_dir, _publicacao_concluida(run_dir)).para_api()


def _marco_do_desempenho(request: Request, run_dir: Path, estado, desempenho, payload: Medicao) -> None:
    """Marco da medição manual: o instante é o `registrado_em` que `salvar_medicao` gravou."""
    from forge.domain.atividade import ler_instante, marco_desempenho_registrado
    from forge.services.atividades import dados_da_execucao, registrar_marco

    try:
        banco = request.app.state.services.commands.db
        with banco.connection() as conn:
            dados = dados_da_execucao(conn, run_dir.name)
        if dados is None:
            return
        registrada = next(m for m in desempenho.medicoes if m.janela == payload.janela)
        registrar_marco(banco, lambda: marco_desempenho_registrado(
            run_dir.name, estado.canal_id or dados.canal_id, estado.video_id, estado.titulo,
            payload.janela, payload.visualizacoes, ler_instante(registrada.registrado_em),
            conta_atual(request)))
    except Exception as erro:  # noqa: BLE001 — o diário nunca derruba a medição já salva
        log.warning("atividade_nao_registrada", run=run_dir.name, erro=str(erro))


@publication_router.put("/runs/{run_id}/desempenho")
def save_performance(run_id: str, payload: Medicao, request: Request) -> dict:
    run_dir = _run_dir(request, run_id)
    estado = _publicacao_concluida(run_dir)
    desempenho = salvar_medicao(run_dir, estado, payload)
    _marco_do_desempenho(request, run_dir, estado, desempenho, payload)
    return desempenho.para_api()
