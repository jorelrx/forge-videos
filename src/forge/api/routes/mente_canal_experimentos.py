"""Mente do canal, experimentos: placar por versão de fluxo, atualização de janelas e decisões.

Toda rota passa primeiro por `exigir_canal`. Só `atualizar` fala com o YouTube, com a
credencial de quem pede; `GET` lê o que já foi gravado.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from forge.api.routes.insights import coleta
from forge.api.routes.mente_canal import _erro, _settings
from forge.api.routes.sessao import conta_atual, exigir_canal
from forge.domain.fluxo_geracao import FluxoId
from forge.domain.mente_canal_experimentos import MetricaAlvo, TransicaoInvalida
from forge.services.catalogo_canal import ANALYTICS, LEITURA, ContextoCanal
from forge.services.mente_canal_experimentos import ExperimentosMente, fonte_real
from forge.services.youtube import YouTubeAuthError, YouTubeQuotaError, YouTubeSessaoExpirada

mente_canal_experimentos_router = APIRouter(prefix="/canais/{canal_id}/mente")

Versao = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{12}$")]
_RECONECTAR = "Reconecte o canal ao YouTube (leitura e Analytics) para atualizar os experimentos."


class Aprovacao(BaseModel):
    model_config = ConfigDict(extra="forbid")
    motivo: str | None = Field(default=None, max_length=500)


class Rebaixamento(BaseModel):
    model_config = ConfigDict(extra="forbid")
    motivo: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class AlvoFluxo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    metrica_alvo: MetricaAlvo | None


def _erro_http(status: int, codigo: str, mensagem: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": codigo, "message": mensagem}})


def _experimentos(request: Request, canal_id: str) -> ExperimentosMente:
    return ExperimentosMente(request.app.state.services.commands.db, _settings(request), canal_id)


@mente_canal_experimentos_router.get("/experimentos")
def listar_experimentos(request: Request, canal_id: str) -> dict:
    exigir_canal(request, canal_id)
    versoes = _experimentos(request, canal_id).placar()
    datas = [v["atualizado_em"] for v in versoes if v.get("atualizado_em")]
    return {"versoes": versoes, "atualizado_em": max(datas) if datas else None}


@mente_canal_experimentos_router.post("/experimentos/atualizar")
def atualizar_experimentos(request: Request, canal_id: str, tarefas: BackgroundTasks):
    exigir_canal(request, canal_id)
    ctx = ContextoCanal(
        request.app.state.services.commands.db, _settings(request), conta_atual(request),
        canal_id, agendar=lambda f, *a, **k: f(*a, **k),
    )
    if not ctx.conectado or not {LEITURA, ANALYTICS} <= ctx.escopos:
        return _erro("reconectar", _RECONECTAR)
    try:
        resultado = _experimentos(request, canal_id).atualizar_janelas(
            fonte_real(ctx), prazo_s=_settings(request).mente_canal_prazo_atualizacao_s)
    except (YouTubeAuthError, YouTubeSessaoExpirada):
        return _erro("reconectar", _RECONECTAR)
    except YouTubeQuotaError:
        return _erro_http(429, "cota_youtube",
                          "Cota diária da YouTube Data API esgotada; tente de novo amanhã.")
    # As janelas são síncronas (prazo próprio); a coleta por vídeo vai para o fundo.
    ctx.agendar = tarefas.add_task
    return {**resultado, "coleta_metricas": coleta(ctx)}


def _decidir(request: Request, canal_id: str, fluxo_id: str, versao: str, acao, motivo):
    exigir_canal(request, canal_id)
    try:
        return _experimentos(request, canal_id).decidir(
            fluxo_id, versao, acao, conta=conta_atual(request), motivo=motivo)
    except KeyError:
        return _erro_http(404, "versao_nao_encontrada", "Versão de fluxo não encontrada.")
    except TransicaoInvalida as exc:
        return _erro_http(409, "transicao_invalida", str(exc))
    except ValueError as exc:
        return _erro_http(422, "motivo_invalido", str(exc))


@mente_canal_experimentos_router.post("/experimentos/{fluxo_id}/{versao}/aprovar")
def aprovar(request: Request, canal_id: str, fluxo_id: FluxoId, versao: Versao,
            corpo: Aprovacao | None = None):
    return _decidir(request, canal_id, fluxo_id, versao, "aprovar", ((corpo.motivo or "").strip() or None) if corpo else None)


@mente_canal_experimentos_router.post("/experimentos/{fluxo_id}/{versao}/rebaixar")
def rebaixar(request: Request, canal_id: str, fluxo_id: FluxoId, versao: Versao, corpo: Rebaixamento):
    return _decidir(request, canal_id, fluxo_id, versao, "rebaixar", corpo.motivo)


@mente_canal_experimentos_router.put("/experimentos/{fluxo_id}/{versao}/alvo")
def definir_alvo(request: Request, canal_id: str, fluxo_id: FluxoId, versao: Versao, corpo: AlvoFluxo):
    exigir_canal(request, canal_id)
    try:
        return _experimentos(request, canal_id).definir_alvo(
            fluxo_id, versao, corpo.metrica_alvo, conta=conta_atual(request))
    except KeyError:
        return _erro_http(404, "versao_nao_encontrada", "Versão de fluxo não encontrada.")
