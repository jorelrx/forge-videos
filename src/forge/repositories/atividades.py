"""Leitura do diário de atividades (a escrita é só de `services/atividades.registrar`)."""
from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime, timedelta

from forge.domain.atividade import instante, ler_instante


def _item(row) -> dict:
    d = dict(row)
    d["detalhe"] = json.loads(d.pop("detalhe_json"))
    return d


class AtividadesRepository:
    def __init__(self, db) -> None:
        self.db = db

    def listar(
        self,
        canal: str,
        *,
        antes: int | None = None,
        depois: int | None = None,
        limite: int = 50,
        categorias: Sequence[str] = (),
        ator: str | None = None,
        de: datetime | None = None,
        ate: datetime | None = None,
    ) -> list[dict]:
        """Do mais novo ao mais antigo, por `(ocorrido_em, id)`: marco retroativo tem id alto
        e data antiga, então paginar só por id embaralharia a ordem."""
        sql = "SELECT * FROM atividades WHERE canal_id = ?"
        args: list = [canal]
        with self.db.connection() as conn:
            if antes is not None:
                ancora = conn.execute(
                    "SELECT ocorrido_em FROM atividades WHERE id = ? AND canal_id = ?", (antes, canal)
                ).fetchone()
                if ancora is None:
                    return []
                sql += " AND (ocorrido_em, id) < (?, ?)"
                args += [ancora["ocorrido_em"], antes]
            if depois is not None:
                sql += " AND id > ?"
                args.append(depois)
            if categorias:
                sql += f" AND categoria IN ({', '.join('?' * len(categorias))})"
                args += list(categorias)
            if ator is not None:
                sql += " AND ator = ?"
                args.append(ator)
            if de is not None:
                sql += " AND ocorrido_em >= ?"
                args.append(instante(de))
            if ate is not None:
                sql += " AND ocorrido_em < ?"
                args.append(instante(ate))
            if depois is not None:
                # os `limite` mais antigos desde `depois`: quem sondou pega o resto na próxima volta
                sql += " ORDER BY id ASC LIMIT ?"
            else:
                sql += " ORDER BY ocorrido_em DESC, id DESC LIMIT ?"
            args.append(limite)
            rows = conn.execute(sql, args).fetchall()
        itens = [_item(r) for r in rows]
        if depois is not None:
            itens.reverse()
        return itens

    def contagem_por_tipo(self, canal: str, de: datetime, ate: datetime) -> list[tuple[str, str]]:
        """`(ocorrido_em, tipo)` do período; quem agrupa por dia local é o chamador."""
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT ocorrido_em, tipo FROM atividades "
                "WHERE canal_id = ? AND ocorrido_em >= ? AND ocorrido_em < ?",
                (canal, instante(de), instante(ate)),
            ).fetchall()
        return [(r["ocorrido_em"], r["tipo"]) for r in rows]

    def execucoes_do_periodo(
        self, canal: str, de: datetime, ate: datetime
    ) -> list[tuple[datetime, str]]:
        """`(created_at, status)` das execuções do Studio que terminaram, sem as importadas.

        `runs.created_at` não tem microssegundos fixos: a faixa de texto é alargada em um dia
        para cada lado e o filtro exato é feito sobre a data lida."""
        folga = timedelta(days=1)
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT created_at, status FROM runs "
                "WHERE canal_id = ? AND is_read_only = 0 AND status IN ('completed', 'failed') "
                "AND created_at >= ? AND created_at < ?",
                (canal, instante(de - folga), instante(ate + folga)),
            ).fetchall()
        lidas = ((ler_instante(r["created_at"]), r["status"]) for r in rows)
        return sorted((q, s) for q, s in lidas if de <= q < ate)
