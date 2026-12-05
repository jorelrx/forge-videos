"""Análise por fluxo, parte pura: dimensões das notas do revisor e tempo por etapa."""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

DIMENSOES: tuple[str, ...] = (
    "fact_check", "story", "retention", "canal", "pauta", "fluxo", "outras",
)

# Versão do cálculo do resumo por execução: mudar a regra exige subir este número,
# e todo resumo gravado com outra versão é recalculado na próxima leitura.
CALCULO = 1

ETAPAS: tuple[str, ...] = (
    "preparacao", "pesquisa", "roteiro", "plano_midia", "audio", "imagens", "montagem", "validacao",
)

_SINONIMOS = {"fluxo de geração": "fluxo", "aderência à pauta": "pauta"}
_SEPARADOR = re.compile(r"/| e ")


def normalizar_dimensao(rotulo: str) -> tuple[str, ...]:
    """Rótulo livre da nota do revisor -> dimensões do conjunto fechado.

    Corta o que vem depois de travessão (— ou –), separa por "/" e pela palavra
    " e " (nunca um "e" dentro de palavra), mapeia sinônimos e devolve sem
    repetição na ordem de DIMENSOES. Nada reconhecido vira ("outras",).
    """
    texto = re.split(r"[—–]", rotulo.lower(), maxsplit=1)[0]
    achadas: set[str] = set()
    for parte in _SEPARADOR.split(texto):
        parte = _SINONIMOS.get(parte.strip(), parte.strip())
        if parte in DIMENSOES and parte != "outras":
            achadas.add(parte)
    if not achadas:
        return ("outras",)
    return tuple(d for d in DIMENSOES if d in achadas)


@dataclass(frozen=True)
class EventoEtapa:
    kind: str
    stage_run_id: str | None
    etapa: str | None
    em: datetime


def tempo_por_etapa(
    eventos: Sequence[EventoEtapa],
) -> tuple[dict[str, float], dict[str, int]]:
    """(minutos por etapa, reinícios por etapa) a partir dos eventos em ordem de id.

    Um intervalo abre em `stage.started` e fecha em `stage.succeeded`/`stage.failed`
    do mesmo `stage_run_id`; `run.paused` fecha todos os abertos no seu horário;
    `run.interrupted` (ou um `stage.started` sobre intervalo ainda aberto) fecha
    no horário do último evento daquele `stage_run_id` antes dele. Intervalo que
    nunca fecha é descartado.
    """
    abertos: dict[str, tuple[str, datetime]] = {}
    ultimo: dict[str, datetime] = {}
    minutos: dict[str, float] = {}
    inicios: dict[str, int] = {}

    def fechar(etapa: str, inicio: datetime, fim: datetime) -> None:
        minutos[etapa] = minutos.get(etapa, 0.0) + max(0.0, (fim - inicio).total_seconds() / 60)

    for ev in eventos:
        sr = ev.stage_run_id
        if ev.kind == "stage.started" and sr is not None and ev.etapa is not None:
            inicios[ev.etapa] = inicios.get(ev.etapa, 0) + 1
            if sr in abertos:
                etapa, inicio = abertos.pop(sr)
                fechar(etapa, inicio, ultimo[sr])
            abertos[sr] = (ev.etapa, ev.em)
        elif ev.kind in ("stage.succeeded", "stage.failed") and sr in abertos:
            etapa, inicio = abertos.pop(sr)
            fechar(etapa, inicio, ev.em)
        elif ev.kind == "run.paused":
            for etapa, inicio in abertos.values():
                fechar(etapa, inicio, ev.em)
            abertos.clear()
        elif ev.kind == "run.interrupted":
            for aberto, (etapa, inicio) in abertos.items():
                fechar(etapa, inicio, ultimo[aberto])
            abertos.clear()
        if sr is not None:
            ultimo[sr] = ev.em

    return minutos, {etapa: max(0, n - 1) for etapa, n in inicios.items()}


@dataclass(frozen=True)
class ResumoExecucao:
    """Resumo de produção de uma execução terminada (`dados` tem chaves fixas; ausência é `None`)."""

    run_id: str
    canal_id: str
    fluxo_id: str
    versao: str | None
    formato: str
    autor: str
    tema: str | None
    criado_em: datetime
    terminou_em: datetime
    dados: dict[str, Any]
