"""Resumos de produção guardados por execução (`producao_runs`, v18)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from forge.domain.analise_fluxos import ResumoExecucao
from forge.domain.atividade import instante, ler_instante
from forge.infrastructure.logging import get_logger
from forge.repositories.connection import Database

log = get_logger(__name__)


class ProducaoRunsRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def do_canal(self, canal_id: str) -> dict[str, ResumoExecucao]:
        """Resumos guardados do canal por `run_id`; linha ilegível é pulada (será recalculada)."""
        with self.db.connection() as conn:
            linhas = conn.execute(
                "SELECT * FROM producao_runs WHERE canal_id = ?", (canal_id,)
            ).fetchall()
        achados: dict[str, ResumoExecucao] = {}
        for linha in linhas:
            try:
                dados = json.loads(linha["dados_json"])
                if not isinstance(dados, dict):
                    raise ValueError("dados_json não é um objeto")
                achados[linha["run_id"]] = ResumoExecucao(
                    run_id=linha["run_id"],
                    canal_id=linha["canal_id"],
                    fluxo_id=linha["fluxo_id"],
                    versao=linha["versao"],
                    formato=linha["formato"],
                    autor=linha["autor"],
                    tema=dados.pop("tema", None),
                    criado_em=ler_instante(linha["criado_em"]),
                    terminou_em=ler_instante(linha["terminou_em"]),
                    dados=dados,
                )
            except (ValueError, TypeError) as erro:
                log.warning("producao_run_ilegivel", run_id=linha["run_id"], erro=str(erro))
        return achados

    def gravar(self, conn: sqlite3.Connection, resumo: ResumoExecucao, calculado_em: datetime) -> None:
        # O tema não tem coluna: viaja dentro de `dados_json` e `do_canal` o devolve ao campo.
        conn.execute(
            "INSERT OR REPLACE INTO producao_runs (run_id, canal_id, fluxo_id, versao, formato, autor,"
            " criado_em, terminou_em, dados_json, calculado_em) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                resumo.run_id, resumo.canal_id, resumo.fluxo_id, resumo.versao, resumo.formato,
                resumo.autor, instante(resumo.criado_em), instante(resumo.terminou_em),
                json.dumps({**resumo.dados, "tema": resumo.tema}, ensure_ascii=False),
                instante(calculado_em),
            ),
        )
