"""Lotes de propostas de Short e suas propostas, ligados à run longa de origem."""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from uuid import uuid4

from pydantic import BaseModel

from forge.domain.atividade import Ator, marco_lote_shorts, marco_proposta_short
from forge.domain.shorts import Descarte, PropostaShort
from forge.infrastructure.logging import get_logger
from forge.services.atividades import dados_da_execucao, registrar

log = get_logger(__name__)


class LoteEmAndamento(ValueError):
    """A run longa já tem um lote em geração."""


class PropostaView(BaseModel):
    id: str
    indice: int
    proposta: PropostaShort
    status: str
    short_run_id: str | None = None


class LoteView(BaseModel):
    id: str
    run_id: str
    status: str
    roteiro_sha256: str
    descartes: list[Descarte]
    erro: str | None = None
    criado_em: str
    concluido_em: str | None = None
    propostas: list[PropostaView]


def _agora() -> str:
    return datetime.now(UTC).isoformat()


def _descartes_json(descartes: Sequence[Descarte]) -> str:
    return json.dumps([d.model_dump() for d in descartes], ensure_ascii=False)


def _dados_da_run(conn: sqlite3.Connection, run_id: str):
    """Dados da execução longa para o marco; dado gravado ilegível nunca derruba a ação."""
    try:
        return dados_da_execucao(conn, run_id)
    except ValueError as erro:  # data ou snapshot ilegível (JSONDecodeError é ValueError)
        log.warning("atividade_nao_registrada", run_id=run_id, erro=str(erro))
        return None


def _marco_do_lote(
    conn: sqlite3.Connection, lote_id: str, run_id: str, erro: str | None, propostas: int = 0,
) -> None:
    """Marco do desfecho do lote, na transação do chamador; execução sem canal não grava."""
    dados = _dados_da_run(conn, run_id)
    if dados is not None:
        registrar(conn, marco_lote_shorts(
            lote_id, run_id, dados.canal_id, dados.tema, propostas, erro, datetime.now(UTC),
        ))


def liberar_lotes_orfaos(db) -> int:
    """Marca como falhou todo lote preso em `gerando` por uma API que parou.

    A geração roda como tarefa de fundo do processo da API: ao subir, nenhum
    lote em `gerando` tem tarefa viva, e sem isso a run ficaria bloqueada.
    """
    with db.transaction(immediate=True) as conn:
        presos = conn.execute("SELECT id, run_id FROM shorts_lotes WHERE status='gerando'").fetchall()
        liberados = conn.execute(
            "UPDATE shorts_lotes SET status='falhou', erro='interrompido', concluido_em=? "
            "WHERE status='gerando'",
            (_agora(),),
        ).rowcount
        for lote in presos:
            _marco_do_lote(conn, lote["id"], lote["run_id"], "interrompido")
        return liberados


class ShortsRepository:
    def __init__(self, db) -> None:
        self.db = db

    def reservar_lote(self, run_id: str, roteiro_sha256: str) -> str:
        lote_id = uuid4().hex
        try:
            with self.db.transaction(immediate=True) as conn:
                conn.execute(
                    "INSERT INTO shorts_lotes (id, run_id, status, roteiro_sha256, criado_em) "
                    "VALUES (?, ?, 'gerando', ?, ?)",
                    (lote_id, run_id, roteiro_sha256, _agora()),
                )
        except sqlite3.IntegrityError as exc:
            if "shorts_lotes.run_id" in str(exc):
                raise LoteEmAndamento(run_id) from exc
            raise
        return lote_id

    def concluir_lote(
        self, lote_id: str, propostas: list[PropostaShort], descartes: list[Descarte]
    ) -> None:
        with self.db.transaction(immediate=True) as conn:
            # Só o lote ainda em `gerando` é concluído; um lote já resolvido
            # (liberado como órfão, por exemplo) não ganha propostas tardias.
            atualizado = conn.execute(
                "UPDATE shorts_lotes SET status='pronto', descartes_json=?, concluido_em=? "
                "WHERE id=? AND status='gerando'",
                (_descartes_json(descartes), _agora(), lote_id),
            ).rowcount
            if not atualizado:
                return
            for indice, proposta in enumerate(propostas):
                conn.execute(
                    "INSERT INTO shorts_propostas (id, lote_id, indice, proposta_json, status) "
                    "VALUES (?, ?, ?, ?, 'proposta')",
                    (uuid4().hex, lote_id, indice, proposta.model_dump_json()),
                )
            lote = conn.execute("SELECT run_id FROM shorts_lotes WHERE id=?", (lote_id,)).fetchone()
            _marco_do_lote(conn, lote_id, lote["run_id"], None, len(propostas))

    def falhar_lote(
        self, lote_id: str, erro: str, descartes: Sequence[Descarte] = ()
    ) -> None:
        with self.db.transaction(immediate=True) as conn:
            atualizado = conn.execute(
                "UPDATE shorts_lotes SET status='falhou', erro=?, descartes_json=?, "
                "concluido_em=? WHERE id=? AND status='gerando'",
                (erro, _descartes_json(descartes), _agora(), lote_id),
            ).rowcount
            if atualizado:
                lote = conn.execute("SELECT run_id FROM shorts_lotes WHERE id=?", (lote_id,)).fetchone()
                _marco_do_lote(conn, lote_id, lote["run_id"], erro)

    def listar(self, run_id: str) -> list[LoteView]:
        with self.db.connection() as conn:
            lotes = conn.execute(
                "SELECT * FROM shorts_lotes WHERE run_id=? ORDER BY criado_em DESC, rowid DESC",
                (run_id,),
            ).fetchall()
            views = []
            for lote in lotes:
                linhas = conn.execute(
                    "SELECT * FROM shorts_propostas WHERE lote_id=? ORDER BY indice",
                    (lote["id"],),
                ).fetchall()
                views.append(
                    LoteView(
                        id=lote["id"],
                        run_id=lote["run_id"],
                        status=lote["status"],
                        roteiro_sha256=lote["roteiro_sha256"],
                        descartes=[Descarte(**d) for d in json.loads(lote["descartes_json"])],
                        erro=lote["erro"],
                        criado_em=lote["criado_em"],
                        concluido_em=lote["concluido_em"],
                        propostas=[
                            PropostaView(
                                id=r["id"],
                                indice=r["indice"],
                                proposta=PropostaShort.model_validate_json(r["proposta_json"]),
                                status=r["status"],
                                short_run_id=r["short_run_id"],
                            )
                            for r in linhas
                        ],
                    )
                )
        return views

    def aprovar(
        self,
        conn: sqlite3.Connection,
        proposta_ids: list[str],
        criar_run: Callable[[PropostaShort], str],
        *, ator: Ator = "criador", conta_id: str | None = None,
    ) -> dict[str, str]:
        """Aprova na transação do chamador; a proposta já aprovada devolve a run que tem."""
        resultado: dict[str, str] = {}
        for proposta_id in proposta_ids:
            row = conn.execute(
                "SELECT * FROM shorts_propostas WHERE id=?", (proposta_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Proposta {proposta_id} não encontrada")
            if row["status"] == "descartada":
                raise ValueError(f"Proposta {proposta_id} foi descartada")
            if row["status"] == "aprovada":
                resultado[proposta_id] = row["short_run_id"]
                continue
            short_run_id = criar_run(PropostaShort.model_validate_json(row["proposta_json"]))
            conn.execute(
                "UPDATE shorts_propostas SET status='aprovada', short_run_id=? WHERE id=?",
                (short_run_id, proposta_id),
            )
            resultado[proposta_id] = short_run_id
            self._marco_da_proposta(conn, proposta_id, True, row, ator, conta_id)
        return resultado

    @staticmethod
    def _marco_da_proposta(
        conn: sqlite3.Connection, proposta_id: str, aprovada: bool, row: sqlite3.Row,
        ator: Ator, conta_id: str | None,
    ) -> None:
        """Marco da decisão sobre a proposta, na transação do chamador."""
        lote = conn.execute("SELECT run_id FROM shorts_lotes WHERE id=?", (row["lote_id"],)).fetchone()
        dados = _dados_da_run(conn, lote["run_id"])
        if dados is None:
            return
        gancho = PropostaShort.model_validate_json(row["proposta_json"]).gancho
        registrar(conn, marco_proposta_short(
            proposta_id, aprovada, lote["run_id"], dados.canal_id, gancho, datetime.now(UTC),
            ator, conta_id,
        ))

    def descartar(self, proposta_ids: list[str], *, conta_id: str | None = None) -> None:
        with self.db.transaction(immediate=True) as conn:
            for proposta_id in proposta_ids:
                mudou = conn.execute(
                    "UPDATE shorts_propostas SET status='descartada' "
                    "WHERE id=? AND status='proposta'",
                    (proposta_id,),
                ).rowcount
                if mudou:
                    row = conn.execute("SELECT * FROM shorts_propostas WHERE id=?", (proposta_id,)).fetchone()
                    self._marco_da_proposta(conn, proposta_id, False, row, "criador", conta_id)
