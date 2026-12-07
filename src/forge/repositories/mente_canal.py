"""Estado, sessões, passos, notas e relatórios da Mente do canal."""
from __future__ import annotations

import json
import sqlite3
from datetime import UTC, date, datetime, time, timedelta
from typing import get_args
from uuid import uuid4
from zoneinfo import ZoneInfo

from forge.domain.mente_canal import (
    AcaoEvento,
    EstadoMente,
    EstadoSessao,
    Relatorio,
    TipoSessao,
    Uso,
)
from forge.domain.atividade import marco_mente_estado, marco_sessao_mente
from forge.infrastructure.logging import get_logger
from forge.services.atividades import registrar_marco

log = get_logger(__name__)


class MenteOcupada(ValueError):
    """O canal já tem uma sessão da Mente em andamento."""


def _viola_uma_ativa(exc: sqlite3.IntegrityError) -> bool:
    """Só a violação do índice parcial (um canal, uma sessão em andamento) é ocupação."""
    return "UNIQUE constraint failed" in str(exc) and "mente_canal_sessoes.canal_id" in str(exc)


def _agora() -> str:
    return datetime.now(UTC).isoformat()


def _instante(quando: datetime) -> str:
    """UTC com microssegundos sempre presentes: a ordem do texto é a ordem do tempo."""
    return quando.astimezone(UTC).isoformat(timespec="microseconds")


def _json(valor: object) -> str:
    return json.dumps(valor, ensure_ascii=False)


def liberar_sessoes_orfas(db) -> int:
    """Sessão `em_andamento` na subida da API não tem mais processo vivo: vira `falhou`."""
    quando = datetime.now(UTC)
    agora = quando.isoformat()
    with db.transaction(immediate=True) as conn:
        presas = conn.execute(
            "SELECT id, canal_id, tipo, conta_id, iniciada_em, ferramentas, custo_usd "
            "FROM mente_canal_sessoes WHERE estado='em_andamento'"
        ).fetchall()
        varridas = conn.execute(
            "UPDATE mente_canal_sessoes SET estado='falhou', erro_codigo='interrompida', "
            "terminada_em=? WHERE estado='em_andamento'",
            (agora,),
        ).rowcount
        for presa in presas:
            registrar_marco(conn, lambda presa=presa: _marco_da_sessao(
                presa, "falhou", presa["ferramentas"], presa["custo_usd"], quando, "interrompida", None,
            ))
        return varridas


def _marco_da_sessao(row, estado, ferramentas, custo, terminada_em, erro_codigo, erro):
    """Marco do fechamento de uma sessão; `iniciada_em` ilegível vira `None` e o builder tolera."""
    try:
        iniciada = datetime.fromisoformat(str(row["iniciada_em"]).replace("Z", "+00:00"))
    except ValueError:
        iniciada = None
    return marco_sessao_mente(
        row["id"], row["canal_id"], row["tipo"], estado, row["conta_id"], ferramentas, custo,
        iniciada, terminada_em, erro_codigo, erro,
    )


def _estado(row: sqlite3.Row) -> EstadoMente:
    ciclo = row["ultimo_ciclo_diario"]
    return EstadoMente(
        canal_id=row["canal_id"],
        dono=row["dono"],
        ativa=bool(row["ativa"]),
        pausada=bool(row["pausada"]),
        ultimo_ciclo_diario=date.fromisoformat(ciclo) if ciclo else None,
    )


class MenteRepository:
    def __init__(self, db) -> None:
        self.db = db

    # --- estado da Mente -------------------------------------------------
    def estado(self, canal: str) -> EstadoMente | None:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM mentes_canal WHERE canal_id=?", (canal,)).fetchone()
        return _estado(row) if row else None

    def ativas(self) -> list[EstadoMente]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM mentes_canal WHERE ativa=1 ORDER BY canal_id"
            ).fetchall()
        return [_estado(r) for r in rows]

    @staticmethod
    def _evento(
        conn, canal: str, conta: str, acao: AcaoEvento, detalhe: str | None = None
    ) -> int:
        if acao not in get_args(AcaoEvento):
            raise ValueError(f"ação de evento desconhecida: {acao}")
        return conn.execute(
            "INSERT INTO mente_canal_eventos (canal_id, conta_id, acao, detalhe, criado_em) "
            "VALUES (?, ?, ?, ?, ?)",
            (canal, conta, acao, detalhe, _agora()),
        ).lastrowid

    def registrar_evento(
        self, canal: str, conta: str, acao: AcaoEvento, detalhe: str | None
    ) -> int:
        with self.db.transaction(immediate=True) as conn:
            return self._evento(conn, canal, conta, acao, detalhe)

    def ativar(self, canal: str, conta: str) -> EstadoMente:
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT INTO mentes_canal (canal_id, dono, ativa, pausada, criada_em) "
                "VALUES (?, ?, 1, 0, ?) ON CONFLICT(canal_id) DO UPDATE SET "
                "dono=excluded.dono, ativa=1, pausada=0",
                (canal, conta, _agora()),
            )
            evento_id = self._evento(conn, canal, conta, "ativar")
            registrar_marco(conn, lambda: marco_mente_estado(str(evento_id), "ativar", canal, conta, datetime.now(UTC)))
        return self.estado(canal)  # type: ignore[return-value]

    def _definir_pausa(self, canal: str, conta: str, pausada: bool) -> None:
        with self.db.transaction(immediate=True) as conn:
            n = conn.execute(
                "UPDATE mentes_canal SET pausada=? WHERE canal_id=?", (int(pausada), canal)
            ).rowcount
            if not n:
                raise KeyError(canal)
            acao = "pausar" if pausada else "retomar"
            evento_id = self._evento(conn, canal, conta, acao)
            registrar_marco(conn, lambda: marco_mente_estado(str(evento_id), acao, canal, conta, datetime.now(UTC)))

    def pausar(self, canal: str, conta: str) -> None:
        self._definir_pausa(canal, conta, True)

    def retomar(self, canal: str, conta: str) -> None:
        self._definir_pausa(canal, conta, False)

    def titulo_canal(self, canal: str, conta: str) -> str | None:
        """Título do canal como a conta o vinculou (`acesso_canais`), se vinculou."""
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT titulo FROM acesso_canais WHERE conta_id=? AND canal_id=?",
                (conta, canal),
            ).fetchone()
        return row["titulo"] if row else None

    def marcar_ciclo_diario(self, canal: str, dia: date) -> None:
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "UPDATE mentes_canal SET ultimo_ciclo_diario=? WHERE canal_id=?",
                (dia.isoformat(), canal),
            )

    def eventos(self, canal: str, limite: int = 50) -> list[dict]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT conta_id, acao, detalhe, criado_em FROM mente_canal_eventos "
                "WHERE canal_id=? ORDER BY id DESC LIMIT ?",
                (canal, limite),
            ).fetchall()
        return [dict(r) for r in rows]

    # --- sessões ---------------------------------------------------------
    def abrir_sessao(
        self,
        canal: str,
        tipo: TipoSessao,
        conta: str | None,
        modelo: str,
        *,
        provider: str | None = None,
        preco: tuple[float, float] | None = None,
    ) -> str:
        sid = uuid4().hex
        try:
            with self.db.transaction(immediate=True) as conn:
                conn.execute(
                    "INSERT INTO mente_canal_sessoes "
                    "(id, canal_id, tipo, estado, conta_id, modelo, custo_usd, iniciada_em, "
                    "provider, preco_entrada_usd_mtok, preco_saida_usd_mtok) "
                    "VALUES (?, ?, ?, 'em_andamento', ?, ?, 0.0, ?, ?, ?, ?)",
                    (
                        sid, canal, tipo, conta, modelo, _agora(), provider,
                        preco[0] if preco else None, preco[1] if preco else None,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            if not _viola_uma_ativa(exc):
                raise
            raise MenteOcupada(canal) from exc
        return sid

    def reabrir_conversa(self, canal: str, sessao_id: str) -> None:
        try:
            with self.db.transaction(immediate=True) as conn:
                row = conn.execute(
                    "SELECT tipo, estado FROM mente_canal_sessoes WHERE id=? AND canal_id=?",
                    (sessao_id, canal),
                ).fetchone()
                if row is None:
                    raise KeyError(sessao_id)
                if row["tipo"] != "conversa":
                    raise ValueError("só conversa pode ser reaberta")
                if row["estado"] == "em_andamento":
                    raise MenteOcupada(canal)
                conn.execute(
                    "UPDATE mente_canal_sessoes SET estado='em_andamento', "
                    "erro_codigo=NULL, erro=NULL, terminada_em=NULL WHERE id=?",
                    (sessao_id,),
                )
        except sqlite3.IntegrityError as exc:
            if not _viola_uma_ativa(exc):
                raise
            raise MenteOcupada(canal) from exc

    def fechar_sessao(
        self,
        sessao_id: str,
        estado: EstadoSessao,
        uso: Uso,
        erro_codigo: str | None = None,
        erro: str | None = None,
    ) -> bool:
        """Fecha só uma sessão ainda `em_andamento`; devolve se fechou.

        Uma sessão já fechada (por exemplo, varrida como órfã na subida da API)
        não é reescrita: o `concluida` de uma execução atrasada apagaria o
        `interrompida` que soltou o canal para outra sessão.
        """
        with self.db.transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT id, estado, custo_usd, tipo, canal_id, conta_id, iniciada_em, ferramentas "
                "FROM mente_canal_sessoes WHERE id=?", (sessao_id,)
            ).fetchone()
            if row is None:
                raise KeyError(sessao_id)
            if row["estado"] != "em_andamento":
                log.warning(
                    "mente_canal_fechar_sessao_ja_fechada",
                    sessao_id=sessao_id,
                    estado_atual=row["estado"],
                    estado_pedido=estado,
                )
                return False
            anterior = row["custo_usd"]
            custo = None if anterior is None or uso.custo_usd is None else anterior + uso.custo_usd
            quando = datetime.now(UTC)
            conn.execute(
                "UPDATE mente_canal_sessoes SET estado=?, "
                "tokens_entrada=tokens_entrada+?, tokens_saida=tokens_saida+?, "
                "custo_usd=?, ferramentas=ferramentas+?, erro_codigo=?, erro=?, "
                "terminada_em=? WHERE id=? AND estado='em_andamento'",
                (
                    estado, uso.tokens_entrada, uso.tokens_saida, custo, uso.ferramentas,
                    erro_codigo, erro, quando.isoformat(), sessao_id,
                ),
            )
            registrar_marco(conn, lambda: _marco_da_sessao(
                row, estado, row["ferramentas"] + uso.ferramentas, custo, quando, erro_codigo, erro,
            ))
        return True

    def adicionar_mensagem(self, sessao_id: str, papel: str, texto: str) -> None:
        with self.db.transaction(immediate=True) as conn:
            ordem = conn.execute(
                "SELECT COALESCE(MAX(ordem), 0) + 1 FROM mente_canal_mensagens WHERE sessao_id=?",
                (sessao_id,),
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO mente_canal_mensagens (sessao_id, ordem, papel, texto, criada_em) "
                "VALUES (?, ?, ?, ?, ?)",
                (sessao_id, ordem, papel, texto, _agora()),
            )

    def mensagens(self, sessao_id: str) -> list[dict]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT ordem, papel, texto, criada_em FROM mente_canal_mensagens "
                "WHERE sessao_id=? ORDER BY ordem",
                (sessao_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def adicionar_passo(
        self,
        sessao_id: str,
        ferramenta: str,
        entrada: dict,
        saida: object,
        estado: str,
        duracao_ms: int,
    ) -> int:
        with self.db.transaction(immediate=True) as conn:
            ordem = conn.execute(
                "SELECT COALESCE(MAX(ordem), 0) + 1 FROM mente_canal_passos WHERE sessao_id=?",
                (sessao_id,),
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO mente_canal_passos (sessao_id, ordem, ferramenta, entrada_json, "
                "saida_json, estado, duracao_ms, criado_em) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    sessao_id, ordem, ferramenta, _json(entrada), _json(saida),
                    estado, duracao_ms, _agora(),
                ),
            )
        return ordem

    def passos(self, sessao_id: str) -> list[dict]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT ordem, ferramenta, entrada_json, saida_json, estado, duracao_ms, "
                "criado_em FROM mente_canal_passos WHERE sessao_id=? ORDER BY ordem",
                (sessao_id,),
            ).fetchall()
        saida = []
        for r in rows:
            d = dict(r)
            d["entrada"] = json.loads(d.pop("entrada_json"))
            d["saida"] = json.loads(d.pop("saida_json"))
            saida.append(d)
        return saida

    # --- notas e relatórios ---------------------------------------------
    def gravar_nota(self, canal: str, sessao_id: str, texto: str) -> None:
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT INTO mente_canal_notas (canal_id, sessao_id, texto, criada_em) "
                "VALUES (?, ?, ?, ?)",
                (canal, sessao_id, texto, _agora()),
            )

    def notas(self, canal: str, limite: int = 20) -> list[dict]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT sessao_id, texto, criada_em FROM mente_canal_notas "
                "WHERE canal_id=? ORDER BY id DESC LIMIT ?",
                (canal, limite),
            ).fetchall()
        return [dict(r) for r in rows]

    def gravar_relatorio(self, canal: str, sessao_id: str, relatorio: Relatorio) -> None:
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT INTO mente_canal_relatorios (canal_id, sessao_id, relatorio_json, "
                "criado_em) VALUES (?, ?, ?, ?)",
                (canal, sessao_id, _json(relatorio.model_dump(mode="json")), _agora()),
            )

    def ultimo_relatorio(self, canal: str) -> dict | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT sessao_id, criado_em, relatorio_json FROM mente_canal_relatorios "
                "WHERE canal_id=? ORDER BY id DESC LIMIT 1",
                (canal,),
            ).fetchone()
        if row is None:
            return None
        return {
            "sessao_id": row["sessao_id"],
            "criado_em": row["criado_em"],
            "relatorio": json.loads(row["relatorio_json"]),
        }

    # --- gastos ----------------------------------------------------------
    def registrar_gasto(
        self,
        sessao_id: str,
        tokens_entrada: int,
        tokens_saida: int,
        custo_usd: float | None,
        quando: datetime | None = None,
    ) -> None:
        """Grava o gasto de uma chamada de modelo; o canal vem da sessão."""
        with self.db.transaction(immediate=True) as conn:
            n = conn.execute(
                "INSERT INTO mente_canal_gastos (canal_id, sessao_id, tokens_entrada, "
                "tokens_saida, custo_usd, criado_em) "
                "SELECT canal_id, id, ?, ?, ?, ? FROM mente_canal_sessoes WHERE id=?",
                (
                    tokens_entrada, tokens_saida, custo_usd,
                    _instante(quando or datetime.now(UTC)), sessao_id,
                ),
            ).rowcount
        if not n:
            raise KeyError(sessao_id)

    def custo_do_dia(self, canal: str, dia: date, fuso: ZoneInfo) -> float:
        """Soma dos gastos com `criado_em` no dia local `dia` em `fuso`."""
        inicio = datetime.combine(dia, time(), tzinfo=fuso)
        fim = datetime.combine(dia + timedelta(days=1), time(), tzinfo=fuso)
        with self.db.connection() as conn:
            total = conn.execute(
                "SELECT COALESCE(SUM(custo_usd), 0.0) FROM mente_canal_gastos "
                "WHERE canal_id=? AND criado_em >= ? AND criado_em < ?",
                (canal, _instante(inicio), _instante(fim)),
            ).fetchone()[0]
        return float(total)

    # --- consultas -------------------------------------------------------

    def sessoes(
        self, canal: str, tipo: TipoSessao | None, limite: int, antes: str | None
    ) -> list[dict]:
        sql = "SELECT * FROM mente_canal_sessoes WHERE canal_id=?"
        args: list[object] = [canal]
        if tipo is not None:
            sql += " AND tipo=?"
            args.append(tipo)
        if antes is not None:
            sql += " AND iniciada_em < ?"
            args.append(antes)
        sql += " ORDER BY iniciada_em DESC LIMIT ?"
        args.append(limite)
        with self.db.connection() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def sessao(self, canal: str, sessao_id: str) -> dict | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM mente_canal_sessoes WHERE id=? AND canal_id=?",
                (sessao_id, canal),
            ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["mensagens"] = self.mensagens(sessao_id)
        d["passos"] = self.passos(sessao_id)
        return d

    def sessao_resumo(self, canal: str, sessao_id: str) -> dict | None:
        """Só a linha da sessão (`id`, `tipo`, `estado`, `modelo`, `provider` e preços), sem mensagens nem passos."""
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT id, tipo, estado, modelo, provider, preco_entrada_usd_mtok, "
                "preco_saida_usd_mtok FROM mente_canal_sessoes "
                "WHERE id=? AND canal_id=?",
                (sessao_id, canal),
            ).fetchone()
        return dict(row) if row else None

    def sessao_em_andamento(self, canal: str) -> dict | None:
        """Só `id` e `tipo` da sessão em andamento: o painel consulta o estado a todo instante."""
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT id, tipo FROM mente_canal_sessoes "
                "WHERE canal_id=? AND estado='em_andamento'",
                (canal,),
            ).fetchone()
        return dict(row) if row else None
