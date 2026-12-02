"""Edição de uma run concluída: imagens refeitas, legenda e cauda.

O que o criador muda depois do vídeo pronto mora no `config_snapshot` da run,
em chaves próprias; este módulo é só o contrato e as leituras puras dessas
chaves, sem I/O.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from forge.domain.midia import Beat

PALAVRAS_LEGENDA_MIN = 1
PALAVRAS_LEGENDA_MAX = 8
CAUDA_MAX_SEGUNDOS = 20

CHAVE_BEATS = "beats_editados"
CHAVE_PALAVRAS = "palavras_legenda"
CHAVE_CAUDA = "cauda_final_segundos"


class BeatEditado(BaseModel):
    """Pedido de refazer um beat; `prompt` nulo mantém o prompt atual.

    Atual é o já editado em `beats_editados`, se houver; senão o do plano.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=64)
    prompt: str | None = None

    @field_validator("prompt")
    @classmethod
    def _aparar(cls, valor: str | None) -> str | None:
        if valor is None:
            return None
        valor = valor.strip()
        if not valor:
            raise ValueError("prompt em branco")
        return valor


class EdicaoRun(BaseModel):
    """O que o criador pediu para mudar numa run; campo ausente = não mexe."""

    model_config = ConfigDict(extra="forbid")

    palavras_legenda: int | None = Field(
        None, ge=PALAVRAS_LEGENDA_MIN, le=PALAVRAS_LEGENDA_MAX,
    )
    cauda_final_segundos: float | None = Field(None, ge=0, le=CAUDA_MAX_SEGUNDOS)
    beats: list[BeatEditado] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def _ids_distintos(self) -> EdicaoRun:
        ids = [b.id for b in self.beats]
        if len(ids) != len(set(ids)):
            raise ValueError("ids de beat repetidos")
        return self

    @property
    def vazia(self) -> bool:
        return (
            self.palavras_legenda is None
            and self.cauda_final_segundos is None
            and not self.beats
        )


def beat_efetivo(
    beat: Beat, snapshot: Mapping[str, Any], semente_run: int,
) -> tuple[str, int]:
    """Prompt e semente do beat, com a edição do snapshot por cima do plano."""
    edicao = (snapshot.get(CHAVE_BEATS) or {}).get(beat.id)
    if not edicao:
        return beat.prompt, semente_run
    prompt = edicao.get("prompt")
    semente = edicao.get("semente")
    return (
        beat.prompt if prompt is None else prompt,
        semente_run if semente is None else semente,
    )


def palavras_legenda(snapshot: Mapping[str, Any], padrao: int) -> int:
    """Palavras por legenda queimada: a do snapshot, ou `padrao` se ausente."""
    valor = snapshot.get(CHAVE_PALAVRAS)
    return padrao if valor is None else int(valor)


def sortear_semente(atual: int, sortear: Callable[[], int]) -> int:
    """Sorteia até obter uma semente diferente da atual (refazer tem de mudar)."""
    while True:
        nova = sortear()
        if nova != atual:
            return nova


__all__ = [
    "CAUDA_MAX_SEGUNDOS",
    "CHAVE_BEATS",
    "CHAVE_CAUDA",
    "CHAVE_PALAVRAS",
    "PALAVRAS_LEGENDA_MAX",
    "PALAVRAS_LEGENDA_MIN",
    "BeatEditado",
    "EdicaoRun",
    "beat_efetivo",
    "palavras_legenda",
    "sortear_semente",
]
