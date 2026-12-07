"""Famílias de assunto dos vídeos longos, rotuladas por modelo e guardadas por canal."""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from forge.domain.mente_canal_variedade import normalizar_familia
from forge.repositories.mente_canal import _instante

LIMITE_FAMILIA = 80


class FamiliasRepository:
    def __init__(self, db) -> None:
        self.db = db

    def familias(self, canal: str, *, conn: sqlite3.Connection | None = None) -> dict[str, str]:
        """Chave do vídeo para família. Com `conn`, lê pela conexão de quem chama."""
        sql = "SELECT chave, familia FROM mente_canal_familias WHERE canal_id=?"
        if conn is not None:
            rows = conn.execute(sql, (canal,)).fetchall()
        else:
            with self.db.connection() as c:
                rows = c.execute(sql, (canal,)).fetchall()
        return {r["chave"]: r["familia"] for r in rows}

    def gravar(self, canal: str, rotulos: dict[str, str], *, conn: sqlite3.Connection | None = None) -> None:
        """UPSERT. Com `conn`, usa a transação de quem chama."""
        linhas = []
        agora = _instante(datetime.now(UTC))
        for chave, rotulo in rotulos.items():
            familia = normalizar_familia(rotulo)[:LIMITE_FAMILIA].strip()
            if familia:
                linhas.append((canal, chave, familia, agora))
        if not linhas:
            return
        sql = (
            "INSERT INTO mente_canal_familias (canal_id, chave, familia, rotulada_em) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(canal_id, chave) DO UPDATE SET familia=excluded.familia, rotulada_em=excluded.rotulada_em"
        )
        if conn is not None:
            conn.executemany(sql, linhas)
            return
        with self.db.transaction(immediate=True) as c:
            c.executemany(sql, linhas)
