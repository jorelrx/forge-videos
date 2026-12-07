"""Agentes da Mente do canal: ordem do dia, prioridade e tetos. Puro, sem I/O."""

from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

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


# Tipos de sessão cujas notas pertencem ao agente (o pedido é o Produtor sob demanda).
_TIPOS_DAS_NOTAS: dict[Agente, tuple[str, ...]] = {"produtor": ("produtor", "pedido_video")}


def filtro_de_notas(tipo: str) -> dict:
    """Argumentos de `MenteRepository.notas` para a sessão `tipo`.

    Cada agente lê as próprias notas e as legadas, com o autor; o Analista lê todas, com o
    autor; conversa e sessões legadas leem todas, na forma de antes dos agentes.
    """
    agente = agente_da_sessao(tipo)
    if agente is None:
        return {}
    if agente == "analista":
        return {"com_agente": True}
    return {"tipos": _TIPOS_DAS_NOTAS.get(agente, (agente,)), "com_agente": True}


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
    "produtor": TetosAgente(30, 600_000, 1.50),
    "shorts": TetosAgente(12, 250_000, 0.60),
    # O Estudos e o Analista também indicam pautas ao quadro: mais ferramentas, mesmo custo.
    "estudos": TetosAgente(30, 400_000, 1.00),
    "experimentos": TetosAgente(15, 400_000, 0.80),
    "analista": TetosAgente(25, 400_000, 1.00),
}


class TetosParciais(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Positivos: um 0 no .env pararia o agente antes da primeira chamada.
    max_ferramentas: int | None = Field(default=None, gt=0)
    max_tokens: int | None = Field(default=None, gt=0)
    max_custo_usd: float | None = Field(default=None, gt=0)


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
