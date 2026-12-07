"""Agentes da Mente do canal: ordem do dia, prioridade e tetos. Puro, sem I/O."""

from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

Agente = Literal["produtor", "shorts", "estudos", "experimentos", "analista"]
# A ordem é a ordem do dia.
AGENTES: tuple[Agente, ...] = ("produtor", "shorts", "estudos", "experimentos", "analista")
ROTULO_AGENTE: dict[Agente, str] = {
    "produtor": "Produtor",
    "shorts": "Shorts",
    "estudos": "Estudos",
    "experimentos": "Experimentos",
    "analista": "Analista",
}
TIPOS_LEGADOS = frozenset({"ciclo_diario", "ciclo_semanal", "ciclo_manual"})


def agente_da_sessao(tipo: str) -> Agente | None:
    if tipo == "pedido_video":
        return "produtor"
    if tipo in AGENTES:
        return tipo  # type: ignore[return-value]
    return None


def prioridade_da_sessao(tipo: str) -> int:
    return 0 if tipo in ("conversa", "pedido_video") else 1


def agentes_do_dia(dia: date, *, dia_experimentos: int) -> tuple[Agente, ...]:
    return tuple(a for a in AGENTES if a != "experimentos" or dia.weekday() == dia_experimentos)


@dataclass(frozen=True)
class TetosAgente:
    max_ferramentas: int
    max_tokens: int
    max_custo_usd: float


TETOS_PADRAO: dict[Agente, TetosAgente] = {
    "produtor": TetosAgente(25, 200_000, 0.80),
    "shorts": TetosAgente(10, 60_000, 0.25),
    "estudos": TetosAgente(25, 150_000, 0.60),
    "experimentos": TetosAgente(15, 120_000, 0.50),
    "analista": TetosAgente(15, 120_000, 0.60),
}


class TetosParciais(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_ferramentas: int | None = None
    max_tokens: int | None = None
    max_custo_usd: float | None = None


def tetos_da_sessao(tipo: str, settings) -> TetosAgente:
    agente = agente_da_sessao(tipo)
    if agente is None:
        return TetosAgente(
            settings.mente_canal_max_ferramentas,
            settings.mente_canal_max_tokens,
            settings.mente_canal_max_custo_ciclo_usd,
        )
    base = TETOS_PADRAO[agente]
    parcial = settings.mente_canal_tetos_agentes.get(agente)
    if parcial is None:
        return base
    return TetosAgente(
        parcial.max_ferramentas if parcial.max_ferramentas is not None else base.max_ferramentas,
        parcial.max_tokens if parcial.max_tokens is not None else base.max_tokens,
        parcial.max_custo_usd if parcial.max_custo_usd is not None else base.max_custo_usd,
    )
