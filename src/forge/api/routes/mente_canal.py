"""Mente do canal no Studio: estado, ciclos, conversas, sessões e eventos.

Toda rota passa primeiro por `exigir_canal`. Pôr a sessão na fila
(`preparar_*`) roda na requisição, para as recusas chegarem a quem pediu; a
resposta diz o lugar dela na fila. Quem roda é o executor da fila
(`app.state.fila_mente`), que a rota só acorda; sem ele (testes, `create_app`
puro) o dreno do canal vai para uma `BackgroundTask`.
"""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, BackgroundTasks, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from forge.api.errors import not_found
from forge.api.routes.sessao import conta_atual, exigir_canal
from forge.domain.mente_canal import TipoSessao
from forge.infrastructure.logging import get_logger
from forge.repositories.mente_canal import MenteOcupada, MenteRepository
from forge.services.agenda_mente_canal import proximo_ciclo
from forge.services.mente_canal import (
    MenteInativa,
    MentePausada,
    preparar_ciclo,
    preparar_conversa,
    preparar_pedido_video,
)
from forge.services.mente_canal_fila import drenar
from forge.services.mente_canal_porque import (
    MAX_REFERENCIAS,
    porque_da_execucao,
    video_recente,
    resolver_referencias,
    videos_das_sessoes,
)

log = get_logger(__name__)

mente_canal_router = APIRouter(prefix="/canais/{canal_id}/mente")


class Pergunta(BaseModel):
    pergunta: str = Field(min_length=1, max_length=4000)


class PedidoVideo(BaseModel):
    tema: str | None = Field(default=None, max_length=500)

    @field_validator("tema")
    @classmethod
    def _aparar(cls, v: str | None) -> str | None:
        return (v or "").strip() or None


def _erro(codigo: str, mensagem: str) -> JSONResponse:
    return JSONResponse(status_code=409, content={"error": {"code": codigo, "message": mensagem}})


def _recusa(exc: Exception) -> JSONResponse:
    # `MenteOcupada` é um `ValueError`: precisa ser testada antes do caso genérico.
    if isinstance(exc, MenteInativa):
        return _erro("mente_inativa", "A Mente não está ativa neste canal.")
    if isinstance(exc, MentePausada):
        return _erro("mente_pausada", "A Mente está pausada neste canal.")
    if isinstance(exc, MenteOcupada):
        return _erro("mente_ocupada", "Esta conversa ainda está em andamento.")
    return _erro("configuracao", str(exc))


def _repo(request: Request) -> MenteRepository:
    return MenteRepository(request.app.state.services.commands.db)


def _settings(request: Request):
    """Settings efetivas: o `.env` com a escolha de modelo feita na tela."""
    return request.app.state.services.modelos.settings()


def _modelo(settings) -> str | None:
    try:
        return settings.resolved_mente_canal_model
    except ValueError:
        return None


def _corpo(request: Request, canal_id: str) -> dict:
    settings = _settings(request)
    repo = _repo(request)
    estado = repo.estado(canal_id)
    base = {
        "ativa": False,
        "pausada": False,
        "dono": None,
        "modelo": _modelo(settings),
        "proximo_ciclo": None,
        "custo_hoje_usd": 0.0,
        "limite_dia_usd": settings.mente_canal_max_custo_dia_usd,
        "sessao_em_andamento": None,
        "ultimo_relatorio": None,
        "uso_semana": None,
        "decisoes_pendentes": 0,
        "conexao_dono": None,
        "video_recente": None,
        "fila": repo.fila(canal_id),
    }
    from forge.repositories.mente_canal_plano import PlanoRepository
    from forge.services.mente_canal_plano import PlanoMente

    db = request.app.state.services.commands.db
    base["decisoes_pendentes"] = PlanoRepository(db).pendentes(canal_id)
    base["uso_semana"] = PlanoMente(db, settings, canal_id, dono=estado.dono if estado else "").uso_semana()
    try:
        base["video_recente"] = video_recente(db, settings.studio_runs_dir, canal_id, datetime.now(UTC))
    except (sqlite3.Error, OSError, ValueError):
        log.warning("mente_canal_video_recente_falhou", canal=canal_id, exc_info=True)
    if estado is None:
        return base
    fuso = ZoneInfo(settings.mente_canal_fuso)
    agora = datetime.now(UTC)
    # Agendador desligado: nenhum ciclo diário vai rodar, então nada a prometer.
    proximo = (
        proximo_ciclo(estado, agora, hora=settings.mente_canal_hora_ciclo, fuso=fuso)
        if settings.mente_canal_agendador
        else None
    )
    return {
        **base,
        "ativa": estado.ativa,
        "pausada": estado.pausada,
        "dono": estado.dono,
        "proximo_ciclo": proximo.isoformat() if proximo else None,
        "custo_hoje_usd": repo.custo_do_dia(canal_id, agora.astimezone(fuso).date(), fuso),
        "sessao_em_andamento": repo.sessao_em_andamento(canal_id),
        "ultimo_relatorio": repo.ultimo_relatorio(canal_id),
        "conexao_dono": _conexao_dono(db, settings, estado.dono, canal_id),
    }


def _conexao_dono(db, settings, dono: str | None, canal_id: str) -> str | None:
    """Estado atual do vínculo que os ciclos usam (o do dono), sem rede.

    O aviso de conexão da Mente vem do erro da última sessão; sem isto ele ficava
    na tela depois da reconexão, até o próximo ciclo rodar.
    """
    from forge.repositories.acesso_canais import conectado

    if not dono:
        return None
    with db.connection() as conn:
        row = conn.execute("SELECT credencial, escopos FROM acesso_canais WHERE conta_id=? AND canal_id=?",
                           (dono, canal_id)).fetchone()
    if row is None:
        return "sem_vinculo"
    return "ok" if conectado(row["credencial"], row["escopos"], settings) else "reconectar"


def _acionar_fila(request: Request, tarefas: BackgroundTasks, canal_id: str) -> None:
    """Acorda o executor da fila; sem ele, drena o canal numa `BackgroundTask`."""
    fila = getattr(request.app.state, "fila_mente", None)
    if fila is not None:
        fila.acordar(canal_id)
        return
    services = request.app.state.services
    tarefas.add_task(
        drenar,
        services.commands.db,
        _settings(request),
        canal_id,
        modelo=getattr(request.app.state, "modelo_mente", None),
        leitores=getattr(request.app.state, "leitores_mente", None),
        executores=getattr(request.app.state, "executores_mente", None),
        workflow_version=services.workflow_version,
        git_commit=services.git_commit,
    )


def _enfileirada(request: Request, tarefas: BackgroundTasks, canal_id: str, sessao_id: str) -> dict:
    """Resposta 202: o lugar na fila é lido antes de acionar, que pode já promover a sessão."""
    lugar = _repo(request).lugar_na_fila(canal_id, sessao_id)
    _acionar_fila(request, tarefas, canal_id)
    return {"sessao_id": sessao_id, **lugar}


@mente_canal_router.get("")
def estado(request: Request, canal_id: str) -> dict:
    exigir_canal(request, canal_id)
    return _corpo(request, canal_id)


@mente_canal_router.post("/ativar")
def ativar(request: Request, canal_id: str) -> dict:
    exigir_canal(request, canal_id)
    _repo(request).ativar(canal_id, conta_atual(request))
    return _corpo(request, canal_id)


@mente_canal_router.post("/pausar")
def pausar(request: Request, canal_id: str) -> dict:
    exigir_canal(request, canal_id)
    _repo(request).pausar(canal_id, conta_atual(request))  # sem Mente: KeyError -> 404
    return _corpo(request, canal_id)


@mente_canal_router.post("/retomar")
def retomar(request: Request, canal_id: str) -> dict:
    exigir_canal(request, canal_id)
    _repo(request).retomar(canal_id, conta_atual(request))  # sem Mente: KeyError -> 404
    return _corpo(request, canal_id)


@mente_canal_router.post("/ciclos", status_code=202)
def ciclo(request: Request, canal_id: str, tarefas: BackgroundTasks):
    exigir_canal(request, canal_id)
    try:
        sid = preparar_ciclo(
            _repo(request), _settings(request), canal_id, "ciclo_manual", conta_atual(request)
        )
    except (MenteInativa, MentePausada, ValueError) as exc:
        return _recusa(exc)
    return _enfileirada(request, tarefas, canal_id, sid)


@mente_canal_router.post("/pedidos-video", status_code=202)
def pedido_video(request: Request, canal_id: str, corpo: PedidoVideo, tarefas: BackgroundTasks):
    exigir_canal(request, canal_id)
    try:
        sid = preparar_pedido_video(
            _repo(request), _settings(request), canal_id, conta_atual(request), corpo.tema
        )
    except (MenteInativa, MentePausada, ValueError) as exc:
        return _recusa(exc)
    return _enfileirada(request, tarefas, canal_id, sid)


def _conversar(
    request: Request, canal_id: str, tarefas: BackgroundTasks, pergunta: str,
    sessao_id: str | None,
) -> dict | JSONResponse:
    repo = _repo(request)
    if sessao_id is not None:
        sessao = repo.sessao(canal_id, sessao_id)
        if sessao is None or sessao["tipo"] != "conversa":
            not_found("conversa", sessao_id)
    try:
        sid = preparar_conversa(
            repo, _settings(request), canal_id, conta_atual(request), pergunta, sessao_id
        )
    except (MenteInativa, ValueError) as exc:
        return _recusa(exc)
    return _enfileirada(request, tarefas, canal_id, sid)


@mente_canal_router.post("/conversas", status_code=202)
def nova_conversa(request: Request, canal_id: str, corpo: Pergunta,
                  tarefas: BackgroundTasks):
    exigir_canal(request, canal_id)
    return _conversar(request, canal_id, tarefas, corpo.pergunta, None)


@mente_canal_router.post("/conversas/{sessao_id}", status_code=202)
def continuar_conversa(request: Request, canal_id: str, sessao_id: str, corpo: Pergunta,
                       tarefas: BackgroundTasks):
    exigir_canal(request, canal_id)
    return _conversar(request, canal_id, tarefas, corpo.pergunta, sessao_id)


@mente_canal_router.get("/titulos")
def titulos(request: Request, canal_id: str, ids: list[str] = Query(default=[])):
    """Títulos dos ids de execução e de vídeo citados no texto da Mente."""
    exigir_canal(request, canal_id)
    if len(ids) > MAX_REFERENCIAS:
        return JSONResponse(status_code=422, content={"error": {
            "code": "muitas_referencias",
            "message": f"No máximo {MAX_REFERENCIAS} referências por pedido."}})
    services = request.app.state.services
    return {"referencias": resolver_referencias(
        services.commands.db, services.settings.studio_runs_dir, canal_id, ids)}


@mente_canal_router.get("/execucoes/{run_id}/porque")
def porque(request: Request, canal_id: str, run_id: str):
    """O que está gravado sobre por que a Mente escolheu esta execução."""
    exigir_canal(request, canal_id)
    services = request.app.state.services
    resultado = porque_da_execucao(
        services.commands.db, services.settings.studio_runs_dir, canal_id, run_id)
    if resultado is None:
        return JSONResponse(status_code=404, content={"error": {
            "code": "run_desconhecida", "message": "Execução desconhecida neste canal."}})
    return resultado


@mente_canal_router.get("/sessoes")
def sessoes(request: Request, canal_id: str,
            tipo: TipoSessao | None = None,
            limite: int = Query(default=20, ge=1, le=100), antes: str | None = None) -> dict:
    exigir_canal(request, canal_id)
    # Uma linha a mais diz se há página seguinte sem segunda consulta.
    linhas = _repo(request).sessoes(canal_id, tipo, limite + 1, antes)
    pagina = linhas[:limite]
    proximo = pagina[-1]["iniciada_em"] if len(linhas) > limite else None
    services = request.app.state.services
    videos = videos_das_sessoes(
        services.commands.db, services.settings.studio_runs_dir, canal_id, [s["id"] for s in pagina])
    return {"sessoes": [{**s, "videos": videos[s["id"]]} for s in pagina], "proximo": proximo}


@mente_canal_router.get("/sessoes/{sessao_id}")
def sessao(request: Request, canal_id: str, sessao_id: str) -> dict:
    exigir_canal(request, canal_id)
    repo = _repo(request)
    encontrada = repo.sessao(canal_id, sessao_id)
    if encontrada is None:
        not_found("sessão", sessao_id)
    fila = None
    if encontrada["estado"] == "na_fila":
        lugar = repo.lugar_na_fila(canal_id, sessao_id)
        fila = {"posicao": lugar["posicao"], "rodando": lugar["rodando"]}
    return {**encontrada, "fila": fila}


@mente_canal_router.get("/eventos")
def eventos(request: Request, canal_id: str) -> dict:
    exigir_canal(request, canal_id)
    return {"eventos": _repo(request).eventos(canal_id)}
