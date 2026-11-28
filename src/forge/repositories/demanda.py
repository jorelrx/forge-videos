"""Demanda por termo: sinais relativos de autocomplete e busca, sem volume de busca."""
from __future__ import annotations

import json
from datetime import datetime

from forge.repositories.mente_canal import _instante, _json


def _decodificar(bruto: str | None):
    return None if bruto is None else json.loads(bruto)


class DemandaRepository:
    def __init__(self, db) -> None:
        self.db = db

    def salvar(
        self, termo: str, idioma: str, regiao: str, *, sugestoes, busca, palavras_chave,
        quando: datetime,
    ) -> None:
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT INTO demanda_termos (termo, idioma, regiao, sugestoes_json, busca_json, "
                "palavras_chave_json, coletado_em) VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(termo, idioma, regiao) DO UPDATE SET "
                "sugestoes_json=excluded.sugestoes_json, busca_json=excluded.busca_json, "
                "palavras_chave_json=excluded.palavras_chave_json, coletado_em=excluded.coletado_em",
                (termo, idioma, regiao, _json(sugestoes), _json(busca), _json(palavras_chave),
                 _instante(quando)),
            )

    @staticmethod
    def _linha(row) -> dict:
        return {
            "termo": row["termo"], "idioma": row["idioma"], "regiao": row["regiao"],
            "sugestoes": _decodificar(row["sugestoes_json"]),
            "busca": _decodificar(row["busca_json"]),
            "palavras_chave": _decodificar(row["palavras_chave_json"]),
            "coletado_em": row["coletado_em"],
        }

    def ler(self, termo: str, idioma: str, regiao: str) -> dict | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM demanda_termos WHERE termo=? AND idioma=? AND regiao=?",
                (termo, idioma, regiao),
            ).fetchone()
        return self._linha(row) if row else None

    def recentes(self, limite: int = 50) -> list[dict]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM demanda_termos ORDER BY coletado_em DESC, termo LIMIT ?", (limite,)
            ).fetchall()
        return [self._linha(r) for r in rows]
