"""Fila de decisões do criador e publicações agendadas pela Mente."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from uuid import uuid4

from forge.domain.atividade import marco_decisao_criada, marco_decisao_resolvida
from forge.domain.mente_canal_plano import (
    AcaoDecisao,
    EstadoDecisao,
    TipoDecisao,
    resolver as resolver_estado,
)
from forge.repositories.mente_canal import MenteRepository, _instante, _json
from forge.services.atividades import registrar_marco


def _decisao(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["detalhe"] = json.loads(d.pop("detalhe_json"))
    return d


class PlanoRepository:
    def __init__(self, db) -> None:
        self.db = db

    # --- decisões --------------------------------------------------------
    def criar_decisao(
        self,
        canal: str,
        tipo: TipoDecisao,
        *,
        titulo: str,
        detalhe: dict,
        quando: datetime,
        run_id: str | None = None,
        fluxo_id: str | None = None,
        versao: str | None = None,
        sessao_id: str | None = None,
    ) -> tuple[dict, bool]:
        """Idempotente pelos índices únicos: devolve a existente e `False`."""
        with self.db.transaction(immediate=True) as conn:
            novo_id = uuid4().hex
            cursor = conn.execute(
                "INSERT OR IGNORE INTO mente_canal_decisoes (id, canal_id, tipo, run_id, fluxo_id, versao, "
                "sessao_id, titulo, detalhe_json, criada_em) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (novo_id, canal, tipo, run_id, fluxo_id, versao, sessao_id, titulo, _json(detalhe),
                 _instante(quando)),
            )
            if cursor.rowcount:
                row = conn.execute("SELECT * FROM mente_canal_decisoes WHERE id=?", (novo_id,)).fetchone()
                registrar_marco(conn, lambda: marco_decisao_criada(
                    novo_id, canal, tipo, titulo, quando, run_id, fluxo_id, versao, sessao_id,
                ))
                return _decisao(row), True
            if run_id is not None:
                row = conn.execute(
                    "SELECT * FROM mente_canal_decisoes WHERE canal_id=? AND tipo=? AND run_id=?",
                    (canal, tipo, run_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM mente_canal_decisoes WHERE canal_id=? AND tipo='promocao' "
                    "AND fluxo_id=? AND versao=? AND estado='pendente'",
                    (canal, fluxo_id, versao),
                ).fetchone()
            return _decisao(row), False

    def decisao(self, canal: str, decisao_id: str) -> dict | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM mente_canal_decisoes WHERE canal_id=? AND id=?", (canal, decisao_id)
            ).fetchone()
        return _decisao(row) if row else None

    def decisoes(self, canal: str, estado: EstadoDecisao | None = None, limite: int = 50) -> list[dict]:
        sql = "SELECT * FROM mente_canal_decisoes WHERE canal_id=?"
        args: list = [canal]
        if estado:
            sql += " AND estado=?"
            args.append(estado)
        sql += " ORDER BY criada_em DESC, rowid DESC LIMIT ?"
        args.append(limite)
        with self.db.connection() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [_decisao(r) for r in rows]

    def painel(self, canal: str, estado: EstadoDecisao | None = None, historico: int = 50) -> list[dict]:
        """Toda decisão pendente (nunca cortada) e só as `historico` resolvidas mais recentes."""
        if estado == "pendente":
            return self.decisoes(canal, "pendente", limite=-1)
        if estado is not None:
            return self.decisoes(canal, estado, limite=historico)
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM (SELECT * FROM mente_canal_decisoes WHERE canal_id=? AND estado='pendente' "
                "UNION ALL SELECT * FROM (SELECT * FROM mente_canal_decisoes WHERE canal_id=? "
                "AND estado<>'pendente' ORDER BY criada_em DESC, rowid DESC LIMIT ?)) "
                "ORDER BY criada_em DESC",
                (canal, canal, historico),
            ).fetchall()
        return [_decisao(r) for r in rows]

    def decisao_da_run(self, canal: str, run_id: str, tipo: TipoDecisao) -> dict | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM mente_canal_decisoes WHERE canal_id=? AND tipo=? AND run_id=?",
                (canal, tipo, run_id),
            ).fetchone()
        return _decisao(row) if row else None

    def promocao_pendente(self, canal: str, fluxo_id: str, versao: str) -> dict | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM mente_canal_decisoes WHERE canal_id=? AND tipo='promocao' "
                "AND fluxo_id=? AND versao=? AND estado='pendente'",
                (canal, fluxo_id, versao),
            ).fetchone()
        return _decisao(row) if row else None

    def recusas_recentes(self, canal: str, limite: int) -> list[dict]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM mente_canal_decisoes WHERE canal_id=? AND estado='recusada' "
                "ORDER BY decidido_em DESC, rowid DESC LIMIT ?",
                (canal, limite),
            ).fetchall()
        return [_decisao(r) for r in rows]

    def pendentes(self, canal: str) -> int:
        with self.db.connection() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM mente_canal_decisoes WHERE canal_id=? AND estado='pendente'",
                (canal,),
            ).fetchone()[0]

    def resolver(
        self,
        canal: str,
        decisao_id: str,
        acao: AcaoDecisao,
        *,
        conta: str,
        motivo: str | None,
        quando: datetime,
    ) -> dict:
        instante = _instante(quando)
        with self.db.transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT * FROM mente_canal_decisoes WHERE canal_id=? AND id=?", (canal, decisao_id)
            ).fetchone()
            if row is None:
                raise KeyError(decisao_id)
            novo = resolver_estado(row["tipo"], row["estado"], acao)
            conn.execute(
                "UPDATE mente_canal_decisoes SET estado=?, motivo=?, decidido_por=?, decidido_em=? WHERE id=?",
                (novo, motivo, conta, instante, decisao_id),
            )
            MenteRepository._evento(
                conn,
                canal,
                conta,
                f"decisao_{novo}",
                _json({
                    "decisao_id": decisao_id, "tipo": row["tipo"], "run_id": row["run_id"],
                    "fluxo_id": row["fluxo_id"], "versao": row["versao"], "motivo": motivo,
                }),
            )
            registrar_marco(conn, lambda: marco_decisao_resolvida(
                decisao_id, canal, row["tipo"], novo, row["titulo"], motivo, conta, quando,
                row["run_id"], row["fluxo_id"], row["versao"],
            ))
            atual = conn.execute("SELECT * FROM mente_canal_decisoes WHERE id=?", (decisao_id,)).fetchone()
        return _decisao(atual)

    # --- publicações -----------------------------------------------------
    def registrar_publicacao(
        self,
        canal: str,
        run_id: str,
        *,
        sessao_id: str | None,
        publicar_em: datetime,
        titulo: str,
        quando: datetime,
    ) -> None:
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT INTO mente_canal_publicacoes (run_id, canal_id, sessao_id, publicar_em, titulo, "
                "criada_em) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(run_id) DO UPDATE SET "
                "sessao_id=excluded.sessao_id, publicar_em=excluded.publicar_em, titulo=excluded.titulo",
                (run_id, canal, sessao_id, _instante(publicar_em), titulo, _instante(quando)),
            )

    def publicacao(self, run_id: str) -> dict | None:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM mente_canal_publicacoes WHERE run_id=?", (run_id,)).fetchone()
        return dict(row) if row is not None else None

    def desfazer_publicacao(self, run_id: str, anterior: dict | None) -> None:
        """Tira a linha de um envio que não começou; a `anterior` (de outra tentativa) volta como era."""
        with self.db.transaction(immediate=True) as conn:
            conn.execute("DELETE FROM mente_canal_publicacoes WHERE run_id=?", (run_id,))
            if anterior is not None:
                conn.execute(
                    "INSERT INTO mente_canal_publicacoes (run_id, canal_id, sessao_id, publicar_em, titulo, "
                    "criada_em) VALUES (?, ?, ?, ?, ?, ?)",
                    (anterior["run_id"], anterior["canal_id"], anterior["sessao_id"], anterior["publicar_em"],
                     anterior["titulo"], anterior["criada_em"]),
                )

    def publicacoes(self, canal: str) -> list[dict]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM mente_canal_publicacoes WHERE canal_id=? ORDER BY publicar_em", (canal,)
            ).fetchall()
        return [dict(r) for r in rows]
