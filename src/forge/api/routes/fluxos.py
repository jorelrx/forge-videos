"""Análise por fluxo: produção das execuções e público dos vídeos, só do que já está gravado.

Toda rota passa por `exigir_canal` (sem acesso: 404). `de` e `ate` são dias locais no fuso
`mente_canal_fuso`, ambos inclusivos; um sem o outro é aceito. A rota só agenda, em fundo, a coleta das métricas por vídeo
(`coleta_metricas`); a análise e a ferramenta da Mente não tocam o YouTube.
"""
from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from forge.api.routes.insights import coleta, contexto
from forge.api.routes.sessao import conta_atual, exigir_canal
from forge.services.catalogo_canal import bloqueio_da_coleta
from forge.services.analise_fluxos import analise_do_canal

fluxos_router = APIRouter(prefix="/canais/{canal_id}/fluxos")


@fluxos_router.get("/analise")
def analisar_fluxos(
    request: Request,
    canal_id: str,
    tarefas: BackgroundTasks,
    formato: Literal["longo", "short"] = "longo",
    de: date | None = None,
    ate: date | None = None,
    autor: Literal["criador", "mente"] | None = None,
) -> dict:
    exigir_canal(request, canal_id)
    if de is not None and ate is not None and ate < de:
        raise HTTPException(
            status_code=422,
            detail={"error": {"code": "periodo_invalido",
                              "message": "O fim do período vem antes do início"}},
        )
    servicos = request.app.state.services
    analise = analise_do_canal(
        servicos.commands.db, servicos.settings, canal_id,
        formato=formato, de=de, ate=ate, autor=autor,
    )
    # Sem os escopos de leitura e Analytics não há o que coletar: nem monta o contexto.
    bloqueio = bloqueio_da_coleta(servicos.commands.db, conta_atual(request), canal_id)
    if bloqueio is not None:
        analise["coleta_metricas"] = {"estado": bloqueio, "lida_em": None}
    else:
        analise["coleta_metricas"] = coleta(contexto(request, canal_id, tarefas))
    return analise
