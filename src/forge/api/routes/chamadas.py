from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request

from forge.api.acesso import autorizar_producao, canal_da_run
from forge.api.errors import not_found, validation_error
from forge.services.chamadas_modelo import ChamadaIlegivel, ler_chamada, listar_chamadas

chamadas_router = APIRouter(dependencies=[Depends(autorizar_producao)])


def _run_dir(request: Request, run_id: str) -> Path:
    canal_da_run(request, run_id)
    return Path(request.app.state.services.settings.studio_runs_dir) / run_id


@chamadas_router.get("/runs/{run_id}/chamadas")
async def listar(run_id: str, request: Request) -> list[dict]:
    run_dir = _run_dir(request, run_id)
    return await asyncio.to_thread(listar_chamadas, run_dir)


@chamadas_router.get("/runs/{run_id}/chamadas/{chamada_id}")
async def detalhe(run_id: str, chamada_id: str, request: Request) -> dict:
    run_dir = _run_dir(request, run_id)
    try:
        return await asyncio.to_thread(ler_chamada, run_dir, chamada_id)
    except ChamadaIlegivel:
        raise HTTPException(status_code=409, detail="chamada_ilegivel")
    except ValueError:
        validation_error("chamada_id")
    except FileNotFoundError:
        not_found("chamada", chamada_id)
