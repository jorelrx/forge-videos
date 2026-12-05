"""Análise por fluxo, parte pura: dimensões das notas do revisor e tempo por etapa."""
from __future__ import annotations

import re
import statistics
from collections.abc import Iterable, Sequence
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


GRUPOS_ETAPA: dict[str, tuple[str, ...]] = {
    "pesquisa": ("pesquisa",), "roteiro": ("roteiro", "plano_midia"),
    "audio": ("audio",), "imagens": ("imagens",), "montagem": ("montagem",),
}


def mediana_com_n(valores: Iterable[float | None]) -> dict[str, Any]:
    """Mediana dos valores que existem e quantos eram (`None` é dado ausente e não entra)."""
    usados = [v for v in valores if v is not None]
    return {"mediana": statistics.median(usados) if usados else None, "n": len(usados)}


def _tokens(dados: dict[str, Any]) -> int | None:
    entrada, saida = dados.get("tokens_entrada"), dados.get("tokens_saida")
    return None if entrada is None or saida is None else entrada + saida


def _soma_grupo(minutos: dict[str, float], etapas: tuple[str, ...]) -> float | None:
    presentes = [minutos[e] for e in etapas if e in minutos]
    return sum(presentes) if presentes else None


def _agregar_grupo(chave: tuple[str, str | None, str], resumos: Sequence[ResumoExecucao]) -> dict[str, Any]:
    concluidos = [r for r in resumos if r.dados.get("status") == "completed"]
    falhas: dict[str, int] = {}
    for r in resumos:
        if r.dados.get("status") == "failed":
            codigo = r.dados.get("falha_codigo") or "desconhecido"
            falhas[codigo] = falhas.get(codigo, 0) + 1

    def por_etapa(r: ResumoExecucao) -> dict[str, float]:
        return r.dados.get("minutos_por_etapa") or {}

    com_revisao = [r for r in resumos if (r.dados.get("rodadas_revisao") or 0) > 0]
    notas = {}
    for dimensao in DIMENSOES:
        total = sum(
            1 for r in resumos for nota in (r.dados.get("notas") or ())
            if dimensao in nota["dimensoes"]
        )
        notas[dimensao] = {"total": total, "por_video": total / len(com_revisao) if com_revisao else 0.0}

    return {
        "fluxo_id": chave[0], "versao": chave[1], "formato": chave[2],
        "gerados": len(resumos), "concluidos": len(concluidos), "falhas": falhas,
        "rodadas": mediana_com_n(r.dados.get("rodadas_revisao") for r in concluidos),
        "minutos_maquina": mediana_com_n(r.dados.get("minutos_maquina") for r in concluidos),
        "minutos_parede": mediana_com_n(r.dados.get("minutos_parede") for r in concluidos),
        "tokens": mediana_com_n(_tokens(r.dados) for r in concluidos),
        "etapas": {
            grupo: mediana_com_n(_soma_grupo(por_etapa(r), etapas) for r in concluidos)
            for grupo, etapas in GRUPOS_ETAPA.items()
        },
        "etapas_tabela": {
            etapa: mediana_com_n(por_etapa(r).get(etapa) for r in concluidos) for etapa in ETAPAS
        },
        "notas": notas,
        "pontos": [
            {
                "run_id": r.run_id, "status": r.dados.get("status"), "tema": r.tema,
                "criado_em": r.criado_em, "rodadas": r.dados.get("rodadas_revisao"),
                "minutos_maquina": r.dados.get("minutos_maquina"), "tokens": _tokens(r.dados),
                "falha_codigo": r.dados.get("falha_codigo"), "falha_etapa": r.dados.get("falha_etapa"),
            }
            for r in sorted(resumos, key=lambda x: x.criado_em)
        ],
    }


def agregar(resumos: Sequence[ResumoExecucao]) -> list[dict[str, Any]]:
    """Um grupo por (fluxo, versão, formato), do que mais gerou ao que menos gerou."""
    grupos: dict[tuple[str, str | None, str], list[ResumoExecucao]] = {}
    for r in resumos:
        grupos.setdefault((r.fluxo_id, r.versao, r.formato), []).append(r)
    ordem = sorted(grupos.items(), key=lambda kv: -len(kv[1]))
    return [_agregar_grupo(chave, lista) for chave, lista in ordem]
