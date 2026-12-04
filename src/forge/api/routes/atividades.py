"""Linha do tempo do canal: lista paginada de marcos e resumo por dia local.

Toda rota passa por `exigir_canal` (sem acesso: 404). `de` e `ate` são dias locais no
fuso `mente_canal_fuso`, ambos inclusivos.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, Request

from forge.api.errors import validation_error
from forge.api.routes.sessao import exigir_canal
from forge.domain.atividade import Ator, Categoria, ler_instante
from forge.repositories.atividades import AtividadesRepository

atividades_router = APIRouter(prefix="/canais/{canal_id}/atividades")

MAX_DIAS_RESUMO = 92


def _fuso(request: Request) -> ZoneInfo:
    return ZoneInfo(request.app.state.services.settings.mente_canal_fuso)


def _repo(request: Request) -> AtividadesRepository:
    return AtividadesRepository(request.app.state.services.commands.db)


def _meia_noite(dia: date, fuso: ZoneInfo) -> datetime:
    """Início do dia local; construído com a zona, não somando offset fixo (horário de verão)."""
    return datetime.combine(dia, time.min, tzinfo=fuso)


def _faixa(de: date | None, ate: date | None, fuso: ZoneInfo) -> tuple[datetime | None, datetime | None]:
    inicio = _meia_noite(de, fuso) if de is not None else None
    fim = _meia_noite(ate + timedelta(days=1), fuso) if ate is not None else None
    return inicio, fim


def _periodo_invalido(mensagem: str) -> HTTPException:
    return HTTPException(
        status_code=422,
        detail={"error": {"code": "periodo_invalido", "message": mensagem}},
    )


@atividades_router.get("")
def listar_atividades(
    request: Request,
    canal_id: str,
    antes: int | None = None,
    depois: int | None = None,
    limite: int = Query(50, ge=1, le=200),
    categoria: list[Categoria] | None = Query(None),
    ator: Ator | None = None,
    de: date | None = None,
    ate: date | None = None,
) -> dict:
    exigir_canal(request, canal_id)
    if antes is not None and depois is not None:
        validation_error("Use antes ou depois, não os dois")
    inicio, fim = _faixa(de, ate, _fuso(request))
    itens = _repo(request).listar(
        canal_id, antes=antes, depois=depois, limite=limite,
        categorias=categoria or (), ator=ator, de=inicio, ate=fim,
    )
    proximo = itens[-1]["id"] if depois is None and len(itens) == limite else None
    return {"itens": itens, "proximo": proximo}


@atividades_router.get("/resumo")
def resumo_atividades(request: Request, canal_id: str, de: date, ate: date) -> dict:
    exigir_canal(request, canal_id)
    if ate < de:
        raise _periodo_invalido("O fim do período vem antes do início")
    if (ate - de).days + 1 > MAX_DIAS_RESUMO:
        raise _periodo_invalido(f"O período passa de {MAX_DIAS_RESUMO} dias")
    fuso = _fuso(request)
    inicio, fim = _faixa(de, ate, fuso)
    repo = _repo(request)

    dias: dict[date, dict] = {}
    cursor = de
    while cursor <= ate:
        dias[cursor] = {"dia": cursor.isoformat(), "tipos": {}, "videos": {"concluidos": 0, "falhas": 0}}
        cursor += timedelta(days=1)

    for ocorrido_em, tipo in repo.contagem_por_tipo(canal_id, inicio, fim):
        dia = ler_instante(ocorrido_em).astimezone(fuso).date()
        if dia in dias:
            tipos = dias[dia]["tipos"]
            tipos[tipo] = tipos.get(tipo, 0) + 1
    for criada_em, status in repo.execucoes_do_periodo(canal_id, inicio, fim):
        dia = criada_em.astimezone(fuso).date()
        if dia in dias:
            dias[dia]["videos"]["concluidos" if status == "completed" else "falhas"] += 1

    return {"fuso": str(fuso), "dias": list(dias.values())}
