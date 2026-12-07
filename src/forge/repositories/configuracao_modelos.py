"""Escolha de provider e modelo feita no painel (uma linha por escopo)."""
from __future__ import annotations

from forge.domain.configuracao_modelos import EscopoModelo, LinhaModelo
from forge.repositories.connection import Database

_COLUNAS = ("escopo, provider, modelo, preco_entrada_usd_mtok, preco_saida_usd_mtok, "
            "atualizado_por, atualizado_em")


class ConfiguracaoModelosRepository:
    def __init__(self, db: Database):
        self.db = db

    def ler(self) -> dict[str, LinhaModelo]:
        with self.db.connection() as conn:
            rows = conn.execute(f"SELECT {_COLUNAS} FROM configuracao_modelos").fetchall()
        return {r["escopo"]: LinhaModelo(*tuple(r)) for r in rows}

    def gravar(self, linha: LinhaModelo) -> None:
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                f"""INSERT INTO configuracao_modelos ({_COLUNAS}) VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT(escopo) DO UPDATE SET
                        provider=excluded.provider, modelo=excluded.modelo,
                        preco_entrada_usd_mtok=excluded.preco_entrada_usd_mtok,
                        preco_saida_usd_mtok=excluded.preco_saida_usd_mtok,
                        atualizado_por=excluded.atualizado_por, atualizado_em=excluded.atualizado_em""",
                (linha.escopo, linha.provider, linha.modelo, linha.preco_entrada_usd_mtok,
                 linha.preco_saida_usd_mtok, linha.atualizado_por, linha.atualizado_em),
            )

    def apagar(self, escopo: EscopoModelo) -> bool:
        with self.db.transaction(immediate=True) as conn:
            return conn.execute("DELETE FROM configuracao_modelos WHERE escopo=?", (escopo,)).rowcount > 0
