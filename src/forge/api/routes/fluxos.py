"""Análise por fluxo: produção das execuções e público dos vídeos, só do que já está gravado.

Toda rota passa por `exigir_canal` (sem acesso: 404). `de` e `ate` são dias locais no fuso
`mente_canal_fuso`, ambos inclusivos; um sem o outro é aceito. Nada aqui fala com o YouTube.
"""
from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException, Request

from forge.api.routes.sessao import exigir_canal
from forge.services.analise_fluxos import analise_do_canal

fluxos_router = APIRouter(prefix="/canais/{canal_id}/fluxos")


@fluxos_router.get("/analise")
def analisar_fluxos(
    request: Request,
    canal_id: str,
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
    return analise_do_canal(
        servicos.commands.db, servicos.settings, canal_id,
        formato=formato, de=de, ate=ate, autor=autor,
    )
