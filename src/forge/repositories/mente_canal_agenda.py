"""Interruptor da Agenda de publicação da Mente e as tentativas por run."""
from __future__ import annotations

import json
from datetime import datetime

from forge.repositories.mente_canal import MenteRepository, _ler_instante, _instante


def _linha(row) -> dict:
    d = dict(row)
    d["tentada_em"] = _ler_instante(d["tentada_em"])
    d["publicar_em"] = _ler_instante(d["publicar_em"]) if d["publicar_em"] else None
    return d


class AgendaRepository:
    def __init__(self, db) -> None:
        self.db = db

    def ligar(self, canal: str, ligada: bool, conta: str, *, previa: list[str] | None = None) -> bool:
        """Liga ou desliga a Agenda; `False` quando o valor já era esse (sem evento)."""
        with self.db.transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT agenda_ligada FROM mentes_canal WHERE canal_id=?", (canal,)
            ).fetchone()
            if row is None:
                raise KeyError(canal)
            if bool(row["agenda_ligada"]) == ligada:
                return False
            conn.execute(
                "UPDATE mentes_canal SET agenda_ligada=? WHERE canal_id=?", (int(ligada), canal)
            )
            if ligada:
                MenteRepository._evento(
                    conn, canal, conta, "agenda_ligada", json.dumps({"previa": previa or []})
                )
            else:
                MenteRepository._evento(conn, canal, conta, "agenda_desligada")
            return True

    def registrar_tentativa(
        self,
        canal: str,
        run_id: str,
        *,
        titulo: str,
        publicar_em: datetime | None,
        quando: datetime,
        codigo: str | None = None,
        mensagem: str | None = None,
    ) -> None:
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT INTO mente_canal_agenda_tentativas "
                "(run_id, canal_id, titulo, publicar_em, tentativas, tentada_em, codigo, mensagem) "
                "VALUES (?, ?, ?, ?, 1, ?, ?, ?) "
                "ON CONFLICT(run_id) DO UPDATE SET canal_id=excluded.canal_id, titulo=excluded.titulo, "
                "publicar_em=excluded.publicar_em, tentativas=tentativas + 1, "
                "tentada_em=excluded.tentada_em, codigo=excluded.codigo, mensagem=excluded.mensagem",
                (
                    run_id, canal, titulo,
                    _instante(publicar_em) if publicar_em else None,
                    _instante(quando), codigo, mensagem,
                ),
            )

    def marcar_falha(self, run_id: str, codigo: str, mensagem: str | None) -> None:
        """Dá o código a um envio iniciado que falhou depois; linha já com código fica."""
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "UPDATE mente_canal_agenda_tentativas SET codigo=?, mensagem=? "
                "WHERE run_id=? AND codigo IS NULL",
                (codigo, mensagem, run_id),
            )

    def tentativas(self, canal: str) -> dict[str, dict]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM mente_canal_agenda_tentativas WHERE canal_id=?", (canal,)
            ).fetchall()
        return {r["run_id"]: _linha(r) for r in rows}

    def ultima_iniciada(self, canal: str) -> dict | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM mente_canal_agenda_tentativas WHERE canal_id=? AND codigo IS NULL "
                "ORDER BY tentada_em DESC, run_id DESC LIMIT 1",
                (canal,),
            ).fetchone()
        return _linha(row) if row else None
