"""Quadro de indicações de pauta da Mente: uma linha por tema indicado, com a evidência e a verificação."""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import uuid4

from forge.domain.mente_canal_indicacoes import chave_do_tema
from forge.infrastructure.logging import get_logger
from forge.repositories.mente_canal import MenteRepository, _instante

log = get_logger(__name__)

_JSON = ("evidencia", "verificacao", "novidade")


class IndicacaoDuplicada(Exception):
    def __init__(self, existente: str) -> None:
        super().__init__(f"já existe indicação aberta com este tema: {existente}")
        self.existente = existente


class IndicacaoNaoAberta(Exception):
    pass


def _dump(valor: dict | None) -> str | None:
    return None if valor is None else json.dumps(valor, ensure_ascii=False)


def _decodificar(row: sqlite3.Row) -> dict[str, Any]:
    ind = {k: row[k] for k in row.keys()}
    for campo in _JSON:
        bruto = ind.pop(f"{campo}_json")
        padrao: dict | None = {} if campo == "evidencia" else None
        if bruto is None:
            ind[campo] = padrao
            continue
        try:
            valor = json.loads(bruto)
            if not isinstance(valor, dict):
                raise ValueError("não é objeto")
            ind[campo] = valor
        except ValueError:
            log.warning("mente_canal_indicacao_ilegivel", indicacao=ind["id"], campo=campo)
            ind[campo] = padrao
    return ind


def _marcas(estados: Collection[str]) -> str:
    return ",".join("?" * len(estados))


class IndicacoesRepository:
    def __init__(self, db) -> None:
        self.db = db

    # leitura ---------------------------------------------------------------
    def _ler(self, conn: sqlite3.Connection | None, sql: str, params: tuple) -> list[sqlite3.Row]:
        if conn is not None:
            return conn.execute(sql, params).fetchall()
        with self.db.connection() as c:
            return c.execute(sql, params).fetchall()

    def obter(self, canal: str, indicacao_id: str, *, conn: sqlite3.Connection | None = None) -> dict | None:
        rows = self._ler(
            conn, "SELECT * FROM mente_canal_indicacoes WHERE canal_id=? AND id=?", (canal, indicacao_id)
        )
        return _decodificar(rows[0]) if rows else None

    def do_pedido(self, sessao_id: str) -> dict | None:
        rows = self._ler(None, "SELECT * FROM mente_canal_indicacoes WHERE pedido_sessao_id=?", (sessao_id,))
        return _decodificar(rows[0]) if rows else None

    def por_tema(
        self,
        canal: str,
        tema_chave: str,
        *,
        estados: Collection[str],
        motivo_codigo: str | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> dict | None:
        if not estados:
            return None
        sql = (
            "SELECT * FROM mente_canal_indicacoes WHERE canal_id=? AND tema_chave=? "
            f"AND estado IN ({_marcas(estados)})"
        )
        params: tuple = (canal, tema_chave, *estados)
        if motivo_codigo is not None:
            sql += " AND motivo_codigo=?"
            params += (motivo_codigo,)
        rows = self._ler(conn, sql + " ORDER BY criada_em DESC, rowid DESC LIMIT 1", params)
        return _decodificar(rows[0]) if rows else None

    def listar(self, canal: str, *, estados: Collection[str] | None = None, limite: int = 50) -> list[dict]:
        sql = "SELECT * FROM mente_canal_indicacoes WHERE canal_id=?"
        params: list[Any] = [canal]
        if estados is not None:
            if not estados:
                return []
            sql += f" AND estado IN ({_marcas(estados)})"
            params += list(estados)
        sql += " ORDER BY criada_em DESC, rowid DESC LIMIT ?"
        params.append(limite)
        return [_decodificar(r) for r in self._ler(None, sql, tuple(params))]

    def abertas(self, canal: str, *, conn: sqlite3.Connection | None = None) -> list[dict]:
        rows = self._ler(
            conn,
            "SELECT * FROM mente_canal_indicacoes WHERE canal_id=? AND estado='aberta' "
            "ORDER BY criada_em DESC, rowid DESC",
            (canal,),
        )
        return [_decodificar(r) for r in rows]

    @staticmethod
    def contar_abertas(canal: str, origens: Collection[str], *, conn: sqlite3.Connection) -> int:
        """Abertas dessas origens, sem as do pedido do criador."""
        if not origens:
            return 0
        return conn.execute(
            "SELECT COUNT(*) FROM mente_canal_indicacoes WHERE canal_id=? AND estado='aberta' "
            f"AND pedido_sessao_id IS NULL AND origem IN ({_marcas(origens)})",
            (canal, *origens),
        ).fetchone()[0]

    # escrita ---------------------------------------------------------------
    def _escrever(self, conn: sqlite3.Connection | None, fn):
        if conn is not None:
            return fn(conn)
        with self.db.transaction(immediate=True) as c:
            return fn(c)

    def criar(
        self,
        canal: str,
        *,
        origem: str,
        tema: str,
        titulo: str = "",
        promessa: str = "",
        angulo: str = "",
        evidencia: dict,
        verificacao: dict | None,
        novidade: dict | None,
        eixo: str | None,
        familia: str | None,
        sessao_id: str | None,
        agente: str | None,
        pedido_sessao_id: str | None = None,
        estado: Literal["aberta", "reprovada"] = "aberta",
        motivo_codigo: str | None = None,
        motivo: str | None = None,
        agora: datetime,
        conn: sqlite3.Connection | None = None,
    ) -> str:
        iid = uuid4().hex
        chave = chave_do_tema(tema)
        quando = _instante(agora)
        fechada = quando if estado != "aberta" else None

        def _inserir(c: sqlite3.Connection) -> str:
            try:
                c.execute(
                    "INSERT INTO mente_canal_indicacoes (id, canal_id, origem, estado, tema, tema_chave, titulo, "
                    "promessa, angulo, eixo, familia, evidencia_json, verificacao_json, verificada_em, "
                    "novidade_json, julgada_em, sessao_id, agente, pedido_sessao_id, motivo_codigo, motivo, "
                    "criada_em, atualizada_em, fechada_em) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        iid, canal, origem, estado, tema.strip(), chave, titulo, promessa, angulo, eixo, familia,
                        _dump(evidencia) or "{}", _dump(verificacao), (verificacao or {}).get("verificada_em"),
                        _dump(novidade), (novidade or {}).get("julgada_em"), sessao_id, agente,
                        pedido_sessao_id, motivo_codigo, motivo, quando, quando, fechada,
                    ),
                )
            except sqlite3.IntegrityError:
                if estado == "aberta" and pedido_sessao_id is None:
                    r = c.execute(
                        "SELECT id FROM mente_canal_indicacoes WHERE canal_id=? AND tema_chave=? "
                        "AND estado='aberta' AND pedido_sessao_id IS NULL",
                        (canal, chave),
                    ).fetchone()
                    if r is not None:
                        raise IndicacaoDuplicada(r["id"]) from None
                raise
            return iid

        return self._escrever(conn, _inserir)

    def atualizar_verificacao(
        self,
        canal: str,
        indicacao_id: str,
        *,
        tema: str,
        titulo: str,
        promessa: str,
        eixo: str | None,
        familia: str | None,
        verificacao: dict,
        novidade: dict | None,
        agora: datetime,
    ) -> bool:
        with self.db.transaction(immediate=True) as c:
            return c.execute(
                "UPDATE mente_canal_indicacoes SET tema=?, tema_chave=?, titulo=?, promessa=?, eixo=?, familia=?, "
                "verificacao_json=?, verificada_em=?, novidade_json=?, julgada_em=?, atualizada_em=? "
                "WHERE canal_id=? AND id=? AND estado='aberta'",
                (
                    tema.strip(), chave_do_tema(tema), titulo, promessa, eixo, familia, _dump(verificacao),
                    verificacao.get("verificada_em"), _dump(novidade), (novidade or {}).get("julgada_em"),
                    _instante(agora), canal, indicacao_id,
                ),
            ).rowcount > 0

    def atualizar_novidade(
        self, canal: str, indicacao_id: str, *, eixo: str | None, familia: str | None, novidade: dict, agora: datetime
    ) -> bool:
        with self.db.transaction(immediate=True) as c:
            return c.execute(
                "UPDATE mente_canal_indicacoes SET eixo=?, familia=?, novidade_json=?, julgada_em=?, atualizada_em=? "
                "WHERE canal_id=? AND id=? AND estado='aberta'",
                (eixo, familia, _dump(novidade), novidade.get("julgada_em"), _instante(agora), canal, indicacao_id),
            ).rowcount > 0

    @staticmethod
    def marcar_usada(conn: sqlite3.Connection, canal: str, indicacao_id: str, run_id: str, agora: datetime) -> bool:
        quando = _instante(agora)
        return conn.execute(
            "UPDATE mente_canal_indicacoes SET estado='usada', run_id=?, atualizada_em=?, fechada_em=? "
            "WHERE canal_id=? AND id=? AND estado='aberta'",
            (run_id, quando, quando, canal, indicacao_id),
        ).rowcount > 0

    def fechar(
        self,
        canal: str,
        indicacao_id: str,
        estado: Literal["reprovada", "vencida"],
        *,
        codigo: str,
        motivo: str | None,
        agora: datetime,
        conn: sqlite3.Connection | None = None,
    ) -> bool:
        quando = _instante(agora)
        return self._escrever(
            conn,
            lambda c: c.execute(
                "UPDATE mente_canal_indicacoes SET estado=?, motivo_codigo=?, motivo=?, atualizada_em=?, fechada_em=? "
                "WHERE canal_id=? AND id=? AND estado='aberta'",
                (estado, codigo, motivo, quando, quando, canal, indicacao_id),
            ).rowcount > 0,
        )

    def descartar(self, canal: str, indicacao_id: str, conta: str, motivo: str | None, agora: datetime) -> dict:
        quando = _instante(agora)
        with self.db.transaction(immediate=True) as c:
            row = c.execute(
                "SELECT estado FROM mente_canal_indicacoes WHERE canal_id=? AND id=?", (canal, indicacao_id)
            ).fetchone()
            if row is None:
                raise KeyError(indicacao_id)
            if row["estado"] != "aberta":
                raise IndicacaoNaoAberta(indicacao_id)
            c.execute(
                "UPDATE mente_canal_indicacoes SET estado='descartada', decidida_por=?, motivo=?, "
                "atualizada_em=?, fechada_em=? WHERE canal_id=? AND id=?",
                (conta, motivo, quando, quando, canal, indicacao_id),
            )
            MenteRepository._evento(c, canal, conta, "indicacao_descartada", indicacao_id)
            return _decodificar(
                c.execute("SELECT * FROM mente_canal_indicacoes WHERE id=?", (indicacao_id,)).fetchone()
            )

    def vencer(self, canal: str, *, agora: datetime, dias: int) -> int:
        """Abertas sem pedido com `dias` ou mais viram `vencida`."""
        limite = _instante(agora - timedelta(days=dias))
        quando = _instante(agora)
        with self.db.transaction(immediate=True) as c:
            return c.execute(
                "UPDATE mente_canal_indicacoes SET estado='vencida', motivo_codigo='vencida', "
                "atualizada_em=?, fechada_em=? WHERE canal_id=? AND estado='aberta' "
                "AND pedido_sessao_id IS NULL AND criada_em <= ?",
                (quando, quando, canal, limite),
            ).rowcount

    def fechar_pedidos_orfaos(self, canal: str, *, agora: datetime) -> int:
        """Indicação de pedido cuja sessão já não está na fila nem em andamento."""
        quando = _instante(agora)
        with self.db.transaction(immediate=True) as c:
            return c.execute(
                "UPDATE mente_canal_indicacoes SET estado='reprovada', motivo_codigo='pedido_encerrado', "
                "atualizada_em=?, fechada_em=? WHERE canal_id=? AND estado='aberta' "
                "AND pedido_sessao_id IS NOT NULL AND NOT EXISTS ("
                "SELECT 1 FROM mente_canal_sessoes s WHERE s.id=pedido_sessao_id "
                "AND s.estado IN ('na_fila','em_andamento'))",
                (quando, quando, canal),
            ).rowcount
