"""Diário de atividades: a única porta de escrita dos marcos do canal."""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from forge.domain.atividade import Marco, instante, ler_instante
from forge.infrastructure.logging import get_logger
from forge.repositories.connection import Database

log = get_logger(__name__)


def meia_noite_local(dia: date, fuso: ZoneInfo) -> datetime:
    """Início do dia local; construído com a zona, não somando offset fixo (horário de verão)."""
    return datetime.combine(dia, time.min, tzinfo=fuso)


def faixa_de_dias_locais(
    de: date | None, ate: date | None, fuso: ZoneInfo
) -> tuple[datetime | None, datetime | None]:
    """Dias locais inclusivos como faixa `[início, fim)` para `AtividadesRepository.listar`."""
    inicio = meia_noite_local(de, fuso) if de is not None else None
    fim = meia_noite_local(ate + timedelta(days=1), fuso) if ate is not None else None
    return inicio, fim

_INSERIR = (
    "INSERT OR IGNORE INTO atividades (chave, canal_id, tipo, categoria, ator, conta_id, run_id, "
    "sessao_id, fluxo_id, versao, titulo, detalhe_json, estado, ocorrido_em, origem) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)


def _valores(marco: Marco) -> tuple:
    return (
        marco.chave, marco.canal_id, marco.tipo, marco.categoria, marco.ator, marco.conta_id,
        marco.run_id, marco.sessao_id, marco.fluxo_id, marco.versao, marco.titulo,
        json.dumps(marco.detalhe, ensure_ascii=False, default=str), marco.estado,
        instante(marco.ocorrido_em), marco.origem,
    )


def _gravar(conn: sqlite3.Connection, valores: tuple) -> bool:
    """Grava sob SAVEPOINT: um erro aqui não contamina a transação da ação."""
    conn.execute("SAVEPOINT atividade")
    try:
        novo = conn.execute(_INSERIR, valores).rowcount > 0
    except sqlite3.Error:
        conn.execute("ROLLBACK TO atividade")
        conn.execute("RELEASE atividade")
        raise
    conn.execute("RELEASE atividade")
    return novo


def registrar(alvo: sqlite3.Connection | Database, marco: Marco) -> bool:
    """Grava o marco; `True` só quando inseriu linha nova. Nunca levanta por erro de banco."""
    if marco.canal_id is None:
        log.debug("atividade_sem_canal", chave=marco.chave)
        return False
    try:
        valores = _valores(marco)  # antes do SAVEPOINT: nunca fica um aberto se a serialização falhar
    except (TypeError, ValueError) as erro:
        log.warning("atividade_nao_registrada", chave=marco.chave, erro=str(erro))
        return False
    try:
        if isinstance(alvo, Database):
            with alvo.connection() as conn:
                return _gravar(conn, valores)
        return _gravar(alvo, valores)
    except sqlite3.Error as erro:
        log.warning("atividade_nao_registrada", chave=marco.chave, erro=str(erro))
        return False


def registrar_marco(
    alvo: sqlite3.Connection | Database, construir: Callable[[], Marco | None]
) -> bool:
    """Monta e grava o marco sob uma só proteção: nem o construtor nem a gravação levantam.

    `construir` devolvendo `None` é "nada a registrar" (sem log). Exceção do construtor vira
    o log `atividade_nao_registrada`; a transação da ação segue intacta.
    """
    try:
        marco = construir()
    except Exception as erro:  # noqa: BLE001 - registro nunca derruba a ação
        log.warning(
            "atividade_nao_registrada",
            erro=str(erro),
            construtor=getattr(construir, "__qualname__", repr(construir)),
        )
        return False
    if marco is None:
        return False
    return registrar(alvo, marco)


@dataclass(frozen=True)
class DadosExecucao:
    canal_id: str | None
    tema: str
    snapshot: dict[str, Any]
    somente_leitura: bool
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


def _data(texto: str | None) -> datetime | None:
    return ler_instante(texto) if texto else None


def dados_da_execucao(conn: sqlite3.Connection, run_id: str) -> DadosExecucao | None:
    """Canal, tema e datas de uma execução, para quem monta marcos dela."""
    row = conn.execute(
        "SELECT r.canal_id, v.tema, r.config_snapshot_json, r.is_read_only, "
        "r.created_at, r.started_at, r.finished_at "
        "FROM runs r JOIN videos v ON v.id = r.video_id WHERE r.id = ?",
        (run_id,),
    ).fetchone()
    if row is None:
        return None
    try:
        return DadosExecucao(
            canal_id=row["canal_id"],
            tema=row["tema"],
            snapshot=json.loads(row["config_snapshot_json"]),
            somente_leitura=bool(row["is_read_only"]),
            created_at=ler_instante(row["created_at"]),
            started_at=_data(row["started_at"]),
            finished_at=_data(row["finished_at"]),
        )
    except (ValueError, TypeError) as erro:  # dado gravado ilegível: o marco não derruba a ação
        log.warning("atividade_execucao_ilegivel", run_id=run_id, erro=str(erro))
        return None
