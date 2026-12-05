"""Mente do canal, estudos: lista de referências, canais e vídeos estudados, lições.

Toda rota passa primeiro por `exigir_canal`. Só a adição de referência gasta cota
(1 unidade por `channels.list`); o resto lê o que já foi coletado. Credencial
ausente, sem escopo de leitura ou recusada pelo Google vira 409 `reconectar`;
cota do YouTube esgotada vira 429 `cota_youtube`.
"""
from __future__ import annotations

import importlib.util
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from forge.api.routes.mente_canal import _erro, _repo, _settings
from forge.api.routes.sessao import conta_atual, exigir_canal
from forge.domain.mente_canal_demanda import (
    ROTULO_DEMANDA, ROTULO_HEATMAP, concorrencia, demanda, perguntas, picos_heatmap, trecho_do_pico,
)
from forge.domain.atividade import marco_referencia
from forge.repositories.demanda import DemandaRepository
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.services.atividades import registrar_marco
from forge.services.catalogo_canal import ContextoCanal
from forge.services.mente_canal_coleta import coletor_real
from forge.services.mente_canal_coleta_aberta import caminho_estado, ler_estado_disjuntor
from forge.services.mente_canal_estudos import EstudosMente
from forge.services.youtube import YouTubeAuthError, YouTubeQuotaError, YouTubeSessaoExpirada

mente_canal_estudos_router = APIRouter(prefix="/canais/{canal_id}/mente")

_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_TEXTO_COMENTARIO = 300
_MAX_PERGUNTAS = 30
_MAX_MAIS_CURTIDOS = 20


class NovaReferencia(BaseModel):
    entrada: str = Field(min_length=1, max_length=200)


def _estudos_repo(request: Request) -> EstudosRepository:
    return EstudosRepository(request.app.state.services.commands.db)


def _erro_http(status: int, codigo: str, mensagem: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": codigo, "message": mensagem}})


def _coletor(request: Request, canal_id: str):
    """Coletor injetado (testes) ou o real, com a credencial da conta atual.

    None quando não há credencial ou ela não tem escopo de leitura do YouTube.
    """
    injetado = getattr(request.app.state, "coletor_mente", None)
    if injetado is not None:
        return injetado
    ctx = ContextoCanal(
        request.app.state.services.commands.db,
        _settings(request),
        conta_atual(request),
        canal_id,
        agendar=lambda f, *a, **k: f(*a, **k),
    )
    if not ctx.pode_ler():
        return None
    return coletor_real(ctx.youtube)


@mente_canal_estudos_router.get("/referencias")
def listar_referencias(request: Request, canal_id: str) -> dict:
    exigir_canal(request, canal_id)
    return {"referencias": _estudos_repo(request).referencias(canal_id)}


@mente_canal_estudos_router.post("/referencias", status_code=201)
def adicionar_referencia(request: Request, canal_id: str, corpo: NovaReferencia):
    exigir_canal(request, canal_id)
    conta = conta_atual(request)
    reconectar = "Reconecte o canal ao YouTube para estudar referências."
    coletor = _coletor(request, canal_id)
    if coletor is None:
        return _erro("reconectar", reconectar)
    estudos = EstudosMente(
        _estudos_repo(request), coletor, canal_id, sessao_id=None, orcamento=None,
        settings=_settings(request), agora=lambda: datetime.now(UTC),
    )
    try:
        ref = estudos.resolver_referencia(corpo.entrada, conta)
    except ValueError:
        return _erro_http(422, "referencia_invalida", "Informe um @handle, id de canal ou URL do YouTube.")
    except KeyError:
        return _erro_http(404, "canal_nao_encontrado", "Canal não encontrado no YouTube.")
    except (YouTubeAuthError, YouTubeSessaoExpirada):
        return _erro("reconectar", reconectar)
    except YouTubeQuotaError:
        return _erro_http(429, "cota_youtube",
                          "Cota diária da YouTube Data API esgotada; tente de novo amanhã.")
    evento_id = _repo(request).registrar_evento(canal_id, conta, "referencia_adicionada", ref["ref_canal_id"])
    _marcar_referencia(request, evento_id, "adicionada", canal_id, ref["ref_canal_id"], ref.get("titulo"), conta)
    return JSONResponse(status_code=201, content=ref)


def _marcar_referencia(
    request: Request, evento_id: int, acao: str, canal_id: str, ref: str, titulo: str | None, conta: str,
) -> None:
    """Marco do diário depois de a ação fechar a transação dela; só ações do criador chegam aqui."""
    registrar_marco(request.app.state.services.commands.db, lambda: marco_referencia(
        str(evento_id), acao, canal_id, ref, titulo, conta, datetime.now(UTC),
    ))


def _mudar(request: Request, canal_id: str, ref: str, estado: str, acao, marco: str) -> dict:
    exigir_canal(request, canal_id)
    resultado = _estudos_repo(request).mudar_estado_referencia(canal_id, ref, estado)  # KeyError -> 404
    conta = conta_atual(request)
    evento_id = _repo(request).registrar_evento(canal_id, conta, acao, ref)
    _marcar_referencia(request, evento_id, marco, canal_id, ref, resultado.get("titulo"), conta)
    return resultado


@mente_canal_estudos_router.post("/referencias/{ref}/aceitar")
def aceitar_referencia(request: Request, canal_id: str, ref: str) -> dict:
    return _mudar(request, canal_id, ref, "lista", "referencia_aceita", "aceita")


@mente_canal_estudos_router.post("/referencias/{ref}/descartar")
def descartar_referencia(request: Request, canal_id: str, ref: str) -> dict:
    return _mudar(request, canal_id, ref, "descartado", "referencia_descartada", "descartada")


@mente_canal_estudos_router.delete("/referencias/{ref}", status_code=204)
def remover_referencia(request: Request, canal_id: str, ref: str) -> Response:
    exigir_canal(request, canal_id)
    atual = _estudos_repo(request).referencia(canal_id, ref)  # o título some com a linha
    _estudos_repo(request).remover_referencia(canal_id, ref)  # KeyError -> 404, sem evento
    conta = conta_atual(request)
    evento_id = _repo(request).registrar_evento(canal_id, conta, "referencia_removida", ref)
    _marcar_referencia(request, evento_id, "removida", canal_id, ref, (atual or {}).get("titulo"), conta)
    return Response(status_code=204)


@mente_canal_estudos_router.get("/estudos/canais")
def canais_estudados(request: Request, canal_id: str) -> dict:
    exigir_canal(request, canal_id)
    return {"canais": _estudos_repo(request).canais_estudados(canal_id)}


@mente_canal_estudos_router.get("/estudos/videos")
def listar_videos(
    request: Request,
    canal_id: str,
    ref: str | None = None,
    formato: Literal["longo", "short"] | None = None,
    outlier_min: float | None = None,
    com_licao: bool | None = None,
    desde: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ordem: Literal["outlier", "data"] = "outlier",
    limite: int = Query(default=50, ge=1, le=100),
) -> dict:
    exigir_canal(request, canal_id)
    videos = _estudos_repo(request).videos(
        canal_id, ref=ref, formato=formato, outlier_min=outlier_min, com_licao=com_licao,
        desde=desde, limite=limite, ordem=ordem,
    )
    return {"videos": videos}


def _bloco_heatmap(repo: EstudosRepository, canal_id: str, video_id: str) -> dict | None:
    h = repo.heatmap(canal_id, video_id)
    if h is None:
        return None
    pontos = h["pontos"]
    picos = picos_heatmap(pontos) if pontos else []
    if picos:
        guardada = repo.transcricao(canal_id, video_id)
        segmentos = (guardada or {}).get("segmentos") or []
        picos = [{**p, "trecho": trecho_do_pico(p, segmentos) if segmentos else None} for p in picos]
    return {
        "estado": h["estado"], "rotulo": ROTULO_HEATMAP, "pontos": pontos, "picos": picos,
        "capitulos": h["capitulos"], "coletado_em": h["coletado_em"],
    }


def _bloco_comentarios(repo: EstudosRepository, canal_id: str, video_id: str) -> dict | None:
    coletado_em = repo.comentarios_coletados_em(canal_id, video_id)
    if coletado_em is None:
        return None
    comentarios = repo.comentarios(canal_id, video_id)  # já por curtidas, sem autor
    return {
        "perguntas": perguntas(comentarios, limite=_MAX_PERGUNTAS, corte=_TEXTO_COMENTARIO),
        "mais_curtidos": [
            {"texto": c["texto"][:_TEXTO_COMENTARIO], "curtidas": c["curtidas"], "resposta": c["resposta"]}
            for c in comentarios[:_MAX_MAIS_CURTIDOS]
        ],
        "coletado_em": coletado_em,
    }


@mente_canal_estudos_router.get("/estudos/videos/{video_id}")
def detalhe_video(request: Request, canal_id: str, video_id: str) -> dict:
    exigir_canal(request, canal_id)
    repo = _estudos_repo(request)
    video = repo.video(canal_id, video_id)
    if video is None:
        raise KeyError(video_id)
    texto = repo.transcricao(canal_id, video_id)
    return {
        "video": video,
        "retratos": repo.retratos(canal_id, video_id),
        "analise": repo.ultima_analise(canal_id, video_id),
        "licoes": repo.licoes(canal_id, 50, video_id),
        "transcricao": {
            "estado": video.get("transcricao_estado"),
            "idioma": texto["idioma"] if texto else None,
            "texto": texto["texto"] if texto else None,
            "motivo": video.get("transcricao_motivo"),
        },
        "heatmap": _bloco_heatmap(repo, canal_id, video_id),
        "comentarios": _bloco_comentarios(repo, canal_id, video_id),
    }


@mente_canal_estudos_router.get("/estudos/videos/{video_id}/thumbnail")
def thumbnail(request: Request, canal_id: str, video_id: str):
    exigir_canal(request, canal_id)
    if not _VIDEO_ID.match(video_id):
        raise KeyError(video_id)
    # Caminho montado do id validado; a coluna `thumbnail_arquivo` pode ser relativa a outro cwd.
    raiz = Path(_settings(request).mente_canal_estudos_dir).resolve()
    arquivo = raiz / canal_id / "thumbs" / f"{video_id}.jpg"
    if not arquivo.is_file():
        raise KeyError(video_id)
    return FileResponse(arquivo, media_type="image/jpeg")


@mente_canal_estudos_router.get("/estudos/licoes")
def licoes(
    request: Request, canal_id: str, video_id: str | None = Query(default=None, max_length=64)
) -> dict:
    exigir_canal(request, canal_id)
    return {"licoes": _estudos_repo(request).licoes(canal_id, 50, video_id)}


@mente_canal_estudos_router.get("/demanda")
def demanda_recente(request: Request, canal_id: str, limite: int = Query(default=50, ge=1, le=200)) -> dict:
    exigir_canal(request, canal_id)
    repo = DemandaRepository(request.app.state.services.commands.db)
    agora = datetime.now(UTC)
    termos = []
    for t in repo.recentes(limite):
        sugestoes = [x for x in (t["sugestoes"] or []) if isinstance(x, str)]
        busca = [x for x in (t["busca"] or []) if isinstance(x, dict)]
        # Mesma forma da resposta da ferramenta `pesquisar_demanda`, calculada do que está gravado.
        termos.append({
            **t, "sugestoes": sugestoes, "busca": busca, "palavras_chave": t["palavras_chave"] or [],
            "demanda": demanda(t["termo"], sugestoes), "concorrencia": concorrencia(busca, agora),
        })
    return {"termos": termos, "rotulo": ROTULO_DEMANDA}


@mente_canal_estudos_router.get("/coleta-aberta")
def estado_coleta_aberta(request: Request, canal_id: str) -> dict:
    exigir_canal(request, canal_id)
    settings = _settings(request)
    return {
        "ligada": settings.mente_canal_coleta_aberta,
        "bloqueado_ate": ler_estado_disjuntor(caminho_estado(settings)),
        "yt_dlp": importlib.util.find_spec("yt_dlp") is not None,
    }
