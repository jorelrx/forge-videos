"""Estado, sessões, passos, notas e relatórios da Mente do canal."""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal, get_args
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
from forge.domain.mente_canal_agentes import (
    AGENTES,
    TIPOS_LEGADOS,
    Agente,
    agente_da_sessao,
    prioridade_da_sessao,
)
from forge.infrastructure.logging import get_logger
from forge.services.atividades import registrar_marco

log = get_logger(__name__)


class MenteOcupada(ValueError):
    """O canal já tem uma sessão da Mente em andamento."""


def _viola_uma_ativa(exc: sqlite3.IntegrityError) -> bool:
    """Só a violação do índice parcial (um canal, uma sessão em andamento) é ocupação.

    As duas violações começam por `mente_canal_sessoes.canal_id`; a do índice
    de agente (`idx_mente_canal_agente_unico`) cita também a coluna `tipo`.
    """
    texto = str(exc)
    return (
        "UNIQUE constraint failed" in texto
        and "mente_canal_sessoes.canal_id" in texto
        and "mente_canal_sessoes.tipo" not in texto
    )


def _viola_agente_unico(exc: sqlite3.IntegrityError) -> bool:
    """Violação do índice de agente: já há rodada desse agente na fila ou em andamento."""
    texto = str(exc)
    return "UNIQUE constraint failed" in texto and "mente_canal_sessoes.tipo" in texto


def _ler_instante(texto: str) -> datetime:
    quando = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    return quando if quando.tzinfo else quando.replace(tzinfo=UTC)


def _de_outro_dia(linha, hoje: date, fuso: ZoneInfo, *, canal: str | None = None) -> bool:
    """A sessão entrou na fila em outro dia local? Instante ilegível conta como outro dia:
    levantar aqui travaria a fila do canal."""
    try:
        entrada = _ler_instante(linha["enfileirada_em"] or linha["iniciada_em"])
    except (TypeError, ValueError):
        log.warning("mente_canal_fila_instante_ilegivel", canal=canal, sessao_id=linha["id"])
        return True
    return entrada.astimezone(fuso).date() != hoje


ResultadoInicio = Literal["iniciada", "aguarda", "expirada", "ausente"]
# A cabeça da fila: prioridade (0 = criador, 1 = agente), depois a ordem de entrada.
_ORDEM_FILA = "ORDER BY prioridade, ordem_fila"
LIMITE_RESULTADO = 300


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
    # A coluna do ciclo diário antigo fica na tabela, sem leitura: a marca diária é por agente.
    return EstadoMente(
        canal_id=row["canal_id"],
        dono=row["dono"],
        ativa=bool(row["ativa"]),
        pausada=bool(row["pausada"]),
        agenda_ligada=bool(row["agenda_ligada"]),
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
            if pausada:
                # Agente na fila não roda com a Mente pausada; conversa e pedido do criador ficam.
                for row in conn.execute(
                    "SELECT id FROM mente_canal_sessoes "
                    "WHERE canal_id=? AND estado='na_fila' AND prioridade=1",
                    (canal,),
                ).fetchall():
                    self._expirar(conn, row["id"], "mente_pausada")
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

    def eventos(self, canal: str, limite: int = 50) -> list[dict]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT conta_id, acao, detalhe, criado_em FROM mente_canal_eventos "
                "WHERE canal_id=? ORDER BY id DESC LIMIT ?",
                (canal, limite),
            ).fetchall()
        return [dict(r) for r in rows]

    # --- agentes ---------------------------------------------------------
    def agentes(self, canal: str) -> dict[Agente, dict]:
        """Estado de cada agente; linha ausente é agente ligado e nunca rodado."""
        with self.db.connection() as conn:
            rows = {
                r["agente"]: r
                for r in conn.execute(
                    "SELECT agente, ligado, ultimo_dia FROM mente_canal_agentes WHERE canal_id=?",
                    (canal,),
                )
            }
        saida: dict[Agente, dict] = {}
        for agente in AGENTES:
            row = rows.get(agente)
            if row is None:
                saida[agente] = {"ligado": True, "ultimo_dia": None}
            else:
                dia = row["ultimo_dia"]
                saida[agente] = {
                    "ligado": bool(row["ligado"]),
                    "ultimo_dia": date.fromisoformat(dia) if dia else None,
                }
        return saida

    def marcar_agente(self, canal: str, agente: Agente, dia: date) -> None:
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT INTO mente_canal_agentes (canal_id, agente, ultimo_dia) VALUES (?, ?, ?) "
                "ON CONFLICT(canal_id, agente) DO UPDATE SET ultimo_dia=excluded.ultimo_dia",
                (canal, agente, dia.isoformat()),
            )

    def ligar_agente(self, canal: str, agente: Agente, ligado: bool, conta: str) -> None:
        """Liga ou desliga um agente; desligar expira a rodada dele que estava na fila."""
        if agente not in AGENTES:
            raise ValueError(f"agente desconhecido: {agente}")
        with self.db.transaction(immediate=True) as conn:
            if conn.execute("SELECT 1 FROM mentes_canal WHERE canal_id=?", (canal,)).fetchone() is None:
                raise KeyError(canal)
            conn.execute(
                "INSERT INTO mente_canal_agentes (canal_id, agente, ligado) VALUES (?, ?, ?) "
                "ON CONFLICT(canal_id, agente) DO UPDATE SET ligado=excluded.ligado",
                (canal, agente, int(ligado)),
            )
            self._evento(conn, canal, conta, "agente_ligado" if ligado else "agente_desligado", agente)
            if not ligado:
                # Só o tipo do agente: o pedido do criador (`pedido_video`) nunca expira.
                for row in conn.execute(
                    "SELECT id FROM mente_canal_sessoes "
                    "WHERE canal_id=? AND tipo=? AND estado='na_fila'",
                    (canal, agente),
                ).fetchall():
                    self._expirar(conn, row["id"], "agente_desligado")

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

    # --- fila --------------------------------------------------------------
    def enfileirar_sessao(
        self,
        canal: str,
        tipo: TipoSessao,
        conta: str | None,
        modelo: str,
        *,
        provider: str | None = None,
        preco: tuple[float, float] | None = None,
        agora: datetime | None = None,
        mensagem: str | None = None,
        fuso: ZoneInfo | None = None,
    ) -> tuple[str, bool]:
        """Põe a sessão na fila do canal; devolve o id e se ela é nova.

        Agente que já tem rodada na fila ou em andamento não entra de novo: o
        índice único devolve a sessão existente (dedupe por índice, não por `if`).
        Com `fuso`, a rodada existente que ainda está `na_fila` mas entrou em
        outro dia local (presa atrás de uma sessão longa) expira `dia_vencido`
        na mesma transação e a nova entra no lugar: devolvê-la faria o agente
        perder o dia, porque a promoção a expiraria. Sem `fuso`, a existente
        sempre volta. `mensagem` é a primeira fala do criador, gravada na mesma
        transação: um dreno já ativo no canal nunca promove a sessão sem ela.
        """
        sid = uuid4().hex
        instante = agora or datetime.now(UTC)
        quando = _instante(instante)
        with self.db.transaction(immediate=True) as conn:
            ordem = conn.execute(
                "SELECT COALESCE(MAX(ordem_fila), 0) + 1 FROM mente_canal_sessoes WHERE canal_id=?",
                (canal,),
            ).fetchone()[0]
            valores = (
                sid, canal, tipo, conta, modelo, quando, provider,
                preco[0] if preco else None, preco[1] if preco else None,
                quando, prioridade_da_sessao(tipo), ordem,
            )
            try:
                self._inserir_na_fila(conn, valores)
            except sqlite3.IntegrityError as exc:
                if not _viola_agente_unico(exc):
                    raise
                existente = conn.execute(
                    "SELECT id, estado, enfileirada_em, iniciada_em FROM mente_canal_sessoes "
                    "WHERE canal_id=? AND tipo=? AND estado IN ('na_fila','em_andamento')",
                    (canal, tipo),
                ).fetchone()
                if existente is None:  # pragma: no cover - a mesma transação viu a violação
                    raise
                if not (
                    fuso is not None
                    and existente["estado"] == "na_fila"
                    and _de_outro_dia(existente, instante.astimezone(fuso).date(), fuso)
                ):
                    return existente["id"], False
                self._expirar(conn, existente["id"], "dia_vencido", instante)
                self._inserir_na_fila(conn, valores)
            if mensagem is not None:
                self._inserir_mensagem(conn, sid, "criador", mensagem)
        return sid, True

    @staticmethod
    def _inserir_na_fila(conn: sqlite3.Connection, valores: tuple) -> None:
        conn.execute(
            "INSERT INTO mente_canal_sessoes "
            "(id, canal_id, tipo, estado, conta_id, modelo, custo_usd, iniciada_em, "
            "provider, preco_entrada_usd_mtok, preco_saida_usd_mtok, "
            "enfileirada_em, prioridade, ordem_fila) "
            "VALUES (?, ?, ?, 'na_fila', ?, ?, 0.0, ?, ?, ?, ?, ?, ?, ?)",
            valores,
        )

    @staticmethod
    def _expirar(
        conn: sqlite3.Connection, sessao_id: str, codigo: str, agora: datetime | None = None
    ) -> None:
        """Fecha uma sessão que ainda está na fila como `expirada`; nunca toca outra."""
        conn.execute(
            "UPDATE mente_canal_sessoes SET estado='expirada', erro_codigo=?, terminada_em=? "
            "WHERE id=? AND estado='na_fila'",
            (codigo, _instante(agora or datetime.now(UTC)), sessao_id),
        )
        log.info("mente_canal_sessao_expirada", sessao_id=sessao_id, codigo=codigo)

    def _expirar_cabecas_vencidas(
        self, conn: sqlite3.Connection, canal: str, hoje: date, fuso: ZoneInfo,
        agora: datetime | None = None,
    ) -> None:
        """Expira, da cabeça para trás, os agentes que perderam a vez.

        Vence o agente (prioridade 1) enfileirado em outro dia local ou com a
        Mente pausada. Conversa e pedido do criador nunca vencem: a primeira
        cabeça válida para a varredura. Agente com instante de entrada ilegível
        vence como `dia_vencido`: levantar aqui travaria a fila do canal.
        """
        mente = conn.execute(
            "SELECT pausada FROM mentes_canal WHERE canal_id=?", (canal,)
        ).fetchone()
        pausada = bool(mente["pausada"]) if mente else False
        while True:
            cabeca = conn.execute(
                "SELECT id, prioridade, enfileirada_em, iniciada_em FROM mente_canal_sessoes "
                f"WHERE canal_id=? AND estado='na_fila' {_ORDEM_FILA} LIMIT 1",
                (canal,),
            ).fetchone()
            if cabeca is None or cabeca["prioridade"] != 1:
                return
            if _de_outro_dia(cabeca, hoje, fuso, canal=canal):
                self._expirar(conn, cabeca["id"], "dia_vencido", agora)
            elif pausada:
                self._expirar(conn, cabeca["id"], "mente_pausada", agora)
            else:
                return

    @staticmethod
    def _cabeca(conn: sqlite3.Connection, canal: str) -> str | None:
        row = conn.execute(
            f"SELECT id FROM mente_canal_sessoes WHERE canal_id=? AND estado='na_fila' "
            f"{_ORDEM_FILA} LIMIT 1",
            (canal,),
        ).fetchone()
        return row["id"] if row else None

    @staticmethod
    def _rodando(conn: sqlite3.Connection, canal: str) -> dict | None:
        row = conn.execute(
            "SELECT id, tipo FROM mente_canal_sessoes WHERE canal_id=? AND estado='em_andamento'",
            (canal,),
        ).fetchone()
        return dict(row) if row else None

    def iniciar_sessao(
        self, canal: str, sessao_id: str, *, hoje: date, fuso: ZoneInfo, agora: datetime
    ) -> ResultadoInicio:
        """Promove a sessão a `em_andamento` se ela é a cabeça e o canal está livre.

        `ausente` também cobre a sessão que não está na fila (já em andamento
        pelo atalho `abrir_sessao`, ou já fechada): não há o que iniciar.
        """
        with self.db.transaction(immediate=True) as conn:
            self._expirar_cabecas_vencidas(conn, canal, hoje, fuso, agora)
            row = conn.execute(
                "SELECT estado FROM mente_canal_sessoes WHERE id=? AND canal_id=?",
                (sessao_id, canal),
            ).fetchone()
            if row is None:
                return "ausente"
            if row["estado"] == "expirada":
                return "expirada"
            if row["estado"] != "na_fila":
                return "ausente"
            if self._rodando(conn, canal) is not None or self._cabeca(conn, canal) != sessao_id:
                return "aguarda"
            conn.execute(
                "UPDATE mente_canal_sessoes SET estado='em_andamento', iniciada_em=? "
                "WHERE id=? AND estado='na_fila'",
                (_instante(agora), sessao_id),
            )
        return "iniciada"

    def proxima_da_fila(
        self, canal: str, *, hoje: date, fuso: ZoneInfo, agora: datetime | None = None,
    ) -> str | None:
        """Expira as cabeças vencidas e devolve a próxima; `None` com o canal ocupado ou sem fila.

        `agora` é o instante gravado nas expirações (o relógio de quem drena).
        """
        with self.db.transaction(immediate=True) as conn:
            self._expirar_cabecas_vencidas(conn, canal, hoje, fuso, agora)
            if self._rodando(conn, canal) is not None:
                return None
            return self._cabeca(conn, canal)

    def _na_fila(self, conn: sqlite3.Connection, canal: str) -> list[dict]:
        rows = conn.execute(
            f"SELECT id, tipo FROM mente_canal_sessoes WHERE canal_id=? AND estado='na_fila' "
            f"{_ORDEM_FILA}",
            (canal,),
        ).fetchall()
        return [{"id": r["id"], "tipo": r["tipo"], "posicao": i} for i, r in enumerate(rows, 1)]

    def lugar_na_fila(self, canal: str, sessao_id: str) -> dict:
        """Estado da sessão, posição na fila (1 = próxima) e quem está rodando."""
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT estado FROM mente_canal_sessoes WHERE id=? AND canal_id=?",
                (sessao_id, canal),
            ).fetchone()
            rodando = self._rodando(conn, canal)
            fila = self._na_fila(conn, canal) if row and row["estado"] == "na_fila" else []
        posicao = next((x["posicao"] for x in fila if x["id"] == sessao_id), None)
        return {"estado": row["estado"] if row else None, "posicao": posicao, "rodando": rodando}

    def fila(self, canal: str) -> dict:
        with self.db.connection() as conn:
            return {"rodando": self._rodando(conn, canal), "na_fila": self._na_fila(conn, canal)}

    def canais_com_fila(self) -> list[str]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT DISTINCT canal_id FROM mente_canal_sessoes WHERE estado='na_fila' "
                "ORDER BY canal_id"
            ).fetchall()
        return [r["canal_id"] for r in rows]

    def reabrir_conversa(
        self,
        canal: str,
        sessao_id: str,
        *,
        agora: datetime | None = None,
        mensagem: str | None = None,
    ) -> None:
        """Devolve a conversa à fila com a nova pergunta (`mensagem`), na mesma transação.

        Em andamento é `MenteOcupada` (o painel já trava o envio); já na fila só
        ganha a mensagem; fechada volta `na_fila` com prioridade 0 e `ordem_fila`
        nova. `iniciada_em` fica: a promoção a reescreve com o início real.
        """
        quando = _instante(agora or datetime.now(UTC))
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
            if row["estado"] != "na_fila":
                ordem = conn.execute(
                    "SELECT COALESCE(MAX(ordem_fila), 0) + 1 FROM mente_canal_sessoes WHERE canal_id=?",
                    (canal,),
                ).fetchone()[0]
                conn.execute(
                    "UPDATE mente_canal_sessoes SET estado='na_fila', erro_codigo=NULL, erro=NULL, "
                    "terminada_em=NULL, enfileirada_em=?, prioridade=?, ordem_fila=? WHERE id=?",
                    (quando, prioridade_da_sessao("conversa"), ordem, sessao_id),
                )
            if mensagem is not None:
                self._inserir_mensagem(conn, sessao_id, "criador", mensagem)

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
            ultima = conn.execute(
                "SELECT texto FROM mente_canal_mensagens WHERE sessao_id=? AND papel='mente' "
                "ORDER BY ordem DESC LIMIT 1",
                (sessao_id,),
            ).fetchone()
            resultado = (ultima["texto"].strip()[:LIMITE_RESULTADO] or None) if ultima else None
            conn.execute(
                "UPDATE mente_canal_sessoes SET estado=?, "
                "tokens_entrada=tokens_entrada+?, tokens_saida=tokens_saida+?, "
                "custo_usd=?, ferramentas=ferramentas+?, erro_codigo=?, erro=?, "
                "terminada_em=?, resultado=? WHERE id=? AND estado='em_andamento'",
                (
                    estado, uso.tokens_entrada, uso.tokens_saida, custo, uso.ferramentas,
                    erro_codigo, erro, quando.isoformat(), resultado, sessao_id,
                ),
            )
            registrar_marco(conn, lambda: _marco_da_sessao(
                row, estado, row["ferramentas"] + uso.ferramentas, custo, quando, erro_codigo, erro,
            ))
        return True

    @staticmethod
    def _inserir_mensagem(conn: sqlite3.Connection, sessao_id: str, papel: str, texto: str) -> None:
        ordem = conn.execute(
            "SELECT COALESCE(MAX(ordem), 0) + 1 FROM mente_canal_mensagens WHERE sessao_id=?",
            (sessao_id,),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO mente_canal_mensagens (sessao_id, ordem, papel, texto, criada_em) "
            "VALUES (?, ?, ?, ?, ?)",
            (sessao_id, ordem, papel, texto, _agora()),
        )

    def adicionar_mensagem(self, sessao_id: str, papel: str, texto: str) -> None:
        with self.db.transaction(immediate=True) as conn:
            self._inserir_mensagem(conn, sessao_id, papel, texto)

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

    def notas(
        self,
        canal: str,
        limite: int = 20,
        *,
        tipos: Collection[str] | None = None,
        com_agente: bool = False,
    ) -> list[dict]:
        """Notas mais novas primeiro.

        O autor é o tipo da sessão da nota. Com `tipos`, só as notas dessas
        sessões mais as legadas (sessão `ciclo_*` ou nota sem sessão).
        """
        sql = (
            "SELECT n.sessao_id, n.texto, n.criada_em, s.tipo FROM mente_canal_notas n "
            "LEFT JOIN mente_canal_sessoes s ON s.id = n.sessao_id WHERE n.canal_id=?"
        )
        args: list[object] = [canal]
        if tipos is not None:
            aceitos = sorted(set(tipos) | TIPOS_LEGADOS)
            marcas = ", ".join("?" for _ in aceitos)
            sql += f" AND (n.sessao_id IS NULL OR s.tipo IN ({marcas}))"
            args.extend(aceitos)
        sql += " ORDER BY n.id DESC LIMIT ?"
        args.append(limite)
        with self.db.connection() as conn:
            rows = conn.execute(sql, args).fetchall()
        saida = []
        for r in rows:
            nota = {"sessao_id": r["sessao_id"], "texto": r["texto"], "criada_em": r["criada_em"]}
            if com_agente:
                nota["agente"] = agente_da_sessao(r["tipo"]) if r["tipo"] else None
            saida.append(nota)
        return saida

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

    def sessoes_do_dia(self, canal: str, dia: date, fuso: ZoneInfo) -> list[dict]:
        """Sessões que entraram (ou, antigas, começaram) no dia local, da mais antiga à mais nova.

        A comparação é feita em Python: `iniciada_em` das sessões antigas vem
        sem microssegundos e o texto não ordenaria certo contra `_instante`.
        """
        inicio = datetime.combine(dia, time(), tzinfo=fuso)
        fim = datetime.combine(dia + timedelta(days=1), time(), tzinfo=fuso)
        # Faixa larga em texto só para não ler o histórico inteiro; o corte exato vem depois.
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT id, tipo, estado, erro_codigo, resultado, enfileirada_em, iniciada_em, "
                "terminada_em FROM mente_canal_sessoes WHERE canal_id=? "
                "AND COALESCE(enfileirada_em, iniciada_em) >= ? "
                "AND COALESCE(enfileirada_em, iniciada_em) < ?",
                (canal, _instante(inicio - timedelta(days=1)), _instante(fim + timedelta(days=1))),
            ).fetchall()
        saida = []
        for r in rows:
            try:
                entrada = _ler_instante(r["enfileirada_em"] or r["iniciada_em"])
            except ValueError:
                log.warning("mente_canal_sessao_data_ilegivel", sessao_id=r["id"])
                continue
            if inicio <= entrada < fim:
                saida.append((entrada, dict(r)))
        saida.sort(key=lambda par: par[0])
        return [d for _, d in saida]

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
