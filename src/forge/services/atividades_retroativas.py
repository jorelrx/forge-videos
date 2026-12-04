"""Preenchimento do passado do diário de atividades.

Lê o que já existe (banco e `publicacao.json`) e gera os marcos com os mesmos
construtores e as mesmas chaves da escrita ao vivo: o que já foi gravado ao vivo
não duplica (`registrar` ignora a chave repetida e a linha ao vivo fica como está).
`marcos_do_passado` só lê; `preencher` só grava.
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from forge.domain.atividade import (
    Marco,
    ler_instante,
    marco_agendamento_cancelado,
    marco_decisao_criada,
    marco_decisao_resolvida,
    marco_etapa_refeita,
    marco_fluxo_criado,
    marco_fluxo_decidido,
    marco_licao,
    marco_lote_shorts,
    marco_mente_estado,
    marco_pauta_aprovada,
    marco_publicacao_concluida,
    marco_publicacao_falhou,
    marco_referencia,
    marco_sessao_mente,
    marco_video_cancelado,
    marco_video_concluido,
    marco_video_criado,
    marco_video_editado,
    marco_video_falhou,
)
from forge.infrastructure.logging import get_logger
from forge.repositories.connection import Database
from forge.services.atividades import registrar
from forge.services.publicacao import EstadoPublicacao, ler_estado

log = get_logger(__name__)

_ESTADO_MENTE = ("ativar", "pausar", "retomar")
_REFERENCIA = {
    "referencia_adicionada": "adicionada",
    "referencia_aceita": "aceita",
    "referencia_descartada": "descartada",
    "referencia_removida": "removida",
}


@dataclass(frozen=True)
class _Execucao:
    id: str
    canal_id: str
    tema: str
    snapshot: dict
    status: str
    created_at: str
    finished_at: str | None
    failure_code: str | None
    failure_message: str | None


def _ignorar(fonte: str, id_: object, erro: object) -> None:
    log.warning("atividade_retroativa_ignorada", fonte=fonte, id=str(id_), erro=str(erro))


def _por_linha(fonte: str, linhas, construir: Callable[[sqlite3.Row], list[Marco]]) -> Iterator[Marco]:
    """Uma linha ilegível ou rejeitada pelo construtor é pulada e logada; as outras seguem."""
    for linha in linhas:
        try:
            yield from construir(linha)
        except (ValueError, TypeError, KeyError, AttributeError, OSError) as erro:
            _ignorar(fonte, linha["id"] if "id" in linha.keys() else "?", erro)


def _data(texto: str) -> datetime:
    return ler_instante(texto)


def _json(texto: str | None) -> dict:
    valor = json.loads(texto) if texto else {}
    if not isinstance(valor, dict):
        raise ValueError("JSON não é objeto")
    return valor


# --- execuções ------------------------------------------------------------

def _execucoes(conn: sqlite3.Connection) -> tuple[dict[str, _Execucao], int]:
    """Execuções geradas pelo Studio (não importadas) com canal; e quantas ficaram sem canal."""
    linhas = conn.execute(
        "SELECT r.id, r.canal_id, r.status, r.config_snapshot_json, r.created_at, r.finished_at, "
        "r.failure_code, r.failure_message, v.tema FROM runs r JOIN videos v ON v.id = r.video_id "
        "WHERE r.is_read_only = 0 ORDER BY r.created_at, r.id"
    ).fetchall()
    execucoes: dict[str, _Execucao] = {}
    sem_canal = 0
    for linha in linhas:
        if linha["canal_id"] is None:
            sem_canal += 1
            continue
        try:
            execucoes[linha["id"]] = _Execucao(
                linha["id"], linha["canal_id"], linha["tema"], _json(linha["config_snapshot_json"]),
                linha["status"], linha["created_at"], linha["finished_at"],
                linha["failure_code"], linha["failure_message"],
            )
        except ValueError as erro:
            _ignorar("runs", linha["id"], erro)
    return execucoes, sem_canal


def _marcos_da_execucao(e: _Execucao) -> list[Marco]:
    marcos = [marco_video_criado(
        e.id, e.canal_id, e.tema, e.snapshot, _data(e.created_at), origem="retroativo")]
    if e.status == "completed" and e.finished_at:
        marcos.append(marco_video_concluido(
            e.id, e.canal_id, e.tema, e.snapshot, _data(e.finished_at), origem="retroativo"))
    elif e.status == "failed" and e.finished_at:
        marcos.append(marco_video_falhou(
            e.id, e.canal_id, e.tema, e.snapshot, None, e.failure_code, e.failure_message,
            _data(e.finished_at), origem="retroativo"))
    elif e.status == "cancelled":
        marcos.append(marco_video_cancelado(
            e.id, e.canal_id, e.tema, e.snapshot, _data(e.finished_at or e.created_at),
            origem="retroativo"))
    return marcos


def _marcos_das_execucoes(execucoes: dict[str, _Execucao]) -> Iterator[Marco]:
    for e in execucoes.values():
        try:
            yield from _marcos_da_execucao(e)
        except (ValueError, TypeError) as erro:
            _ignorar("runs", e.id, erro)


def _marcos_dos_comandos(conn: sqlite3.Connection, execucoes: dict[str, _Execucao]) -> Iterator[Marco]:
    linhas = conn.execute(
        "SELECT id, run_id, type, stage, created_at, applied_at FROM commands "
        "WHERE type IN ('editar', 'retry_stage') ORDER BY created_at, id"
    ).fetchall()

    def construir(linha: sqlite3.Row) -> list[Marco]:
        e = execucoes.get(linha["run_id"])
        if e is None:
            return []
        quando = _data(linha["applied_at"] or linha["created_at"])
        if linha["type"] == "editar":
            return [marco_video_editado(
                linha["id"], e.id, e.canal_id, e.tema, e.snapshot, {}, quando, origem="retroativo")]
        return [marco_etapa_refeita(
            linha["id"], e.id, e.canal_id, e.tema, e.snapshot, linha["stage"], quando,
            origem="retroativo")]

    yield from _por_linha("commands", linhas, construir)


def _marcos_dos_lotes(conn: sqlite3.Connection, execucoes: dict[str, _Execucao]) -> Iterator[Marco]:
    linhas = conn.execute(
        "SELECT l.id, l.run_id, l.status, l.erro, l.criado_em, l.concluido_em, "
        "(SELECT COUNT(*) FROM shorts_propostas p WHERE p.lote_id = l.id) AS propostas "
        "FROM shorts_lotes l WHERE l.status IN ('pronto', 'falhou') ORDER BY l.criado_em, l.id"
    ).fetchall()

    def construir(linha: sqlite3.Row) -> list[Marco]:
        e = execucoes.get(linha["run_id"])
        if e is None:
            return []
        erro = None if linha["status"] == "pronto" else (linha["erro"] or "falhou")
        return [marco_lote_shorts(
            linha["id"], e.id, e.canal_id, e.tema, linha["propostas"], erro,
            _data(linha["concluido_em"] or linha["criado_em"]), origem="retroativo")]

    yield from _por_linha("shorts_lotes", linhas, construir)


def _marcos_das_pautas(conn: sqlite3.Connection) -> Iterator[Marco]:
    linhas = conn.execute("SELECT * FROM aprovacoes_pauta ORDER BY criada_em, id").fetchall()

    def construir(linha: sqlite3.Row) -> list[Marco]:
        pauta = _json(linha["pauta"])
        da_mente = linha["origem"] == "mente"
        return [marco_pauta_aprovada(
            linha["id"], linha["run_id"], linha["canal_id"], pauta.get("titulo") or pauta.get("tema"),
            linha["fluxo_id"], _data(linha["criada_em"]), "mente" if da_mente else "criador",
            None if da_mente else linha["conta_id"], linha["mente_sessao_id"] if da_mente else None,
            origem="retroativo")]

    yield from _por_linha("aprovacoes_pauta", linhas, construir)


# --- Mente ----------------------------------------------------------------

def _marcos_das_sessoes(conn: sqlite3.Connection) -> Iterator[Marco]:
    linhas = conn.execute(
        "SELECT * FROM mente_canal_sessoes WHERE estado != 'em_andamento' AND tipo != 'conversa' "
        "ORDER BY iniciada_em, id"
    ).fetchall()

    def construir(linha: sqlite3.Row) -> list[Marco]:
        marco = marco_sessao_mente(
            linha["id"], linha["canal_id"], linha["tipo"], linha["estado"], linha["conta_id"],
            linha["ferramentas"], linha["custo_usd"], _data(linha["iniciada_em"]),
            _data(linha["terminada_em"]) if linha["terminada_em"] else None,
            linha["erro_codigo"], linha["erro"], origem="retroativo")
        return [marco] if marco is not None else []

    yield from _por_linha("mente_canal_sessoes", linhas, construir)


def _estado_publicacao(runs_dir: Path, run_id: str) -> EstadoPublicacao | None:
    try:
        return ler_estado(runs_dir / run_id)
    except (ValueError, OSError) as erro:  # pydantic ValidationError e JSON inválido são ValueError
        _ignorar("publicacao.json", run_id, erro)
        return None


def _marcos_dos_eventos(conn: sqlite3.Connection, runs_dir: Path) -> Iterator[Marco]:
    titulos_ref = {
        (r["canal_id"], r["ref_canal_id"]): r["titulo"]
        for r in conn.execute("SELECT canal_id, ref_canal_id, titulo FROM mente_canal_referencias")
    }
    nomes_fluxo = {
        (r["canal_id"], r["id"]): r["nome"]
        for r in conn.execute("SELECT id, canal_id, nome FROM fluxos_geracao WHERE canal_id IS NOT NULL")
    }
    linhas = conn.execute("SELECT * FROM mente_canal_eventos ORDER BY id").fetchall()

    def construir(linha: sqlite3.Row) -> list[Marco]:
        acao, canal, conta = linha["acao"], linha["canal_id"], linha["conta_id"]
        evento_id, quando = str(linha["id"]), _data(linha["criado_em"])
        if acao in _ESTADO_MENTE:
            return [marco_mente_estado(evento_id, acao, canal, conta, quando, origem="retroativo")]
        if acao in _REFERENCIA:
            ref = linha["detalhe"] or ""
            return [marco_referencia(
                evento_id, _REFERENCIA[acao], canal, ref, titulos_ref.get((canal, ref)), conta, quando,
                origem="retroativo")]
        if acao in ("fluxo_aprovado", "fluxo_rebaixado"):
            d = _json(linha["detalhe"])
            return [marco_fluxo_decidido(
                evento_id, canal, d["fluxo_id"], d.get("versao"), nomes_fluxo.get((canal, d["fluxo_id"])),
                acao == "fluxo_aprovado", d.get("motivo"), conta, quando, origem="retroativo")]
        if acao == "agendamento_cancelado":
            d = _json(linha["detalhe"])
            estado = _estado_publicacao(runs_dir, d["run_id"])
            return [marco_agendamento_cancelado(
                evento_id, d["run_id"], canal, d.get("video_id"), estado.titulo if estado else None,
                d.get("publicar_em"), quando, conta, origem="retroativo")]
        return []

    yield from _por_linha("mente_canal_eventos", linhas, construir)


def _marcos_das_decisoes(conn: sqlite3.Connection) -> Iterator[Marco]:
    linhas = conn.execute("SELECT * FROM mente_canal_decisoes ORDER BY criada_em, id").fetchall()

    def construir(linha: sqlite3.Row) -> list[Marco]:
        marcos = [marco_decisao_criada(
            linha["id"], linha["canal_id"], linha["tipo"], linha["titulo"], _data(linha["criada_em"]),
            linha["run_id"], linha["fluxo_id"], linha["versao"], linha["sessao_id"], origem="retroativo")]
        if linha["estado"] != "pendente":
            marcos.append(marco_decisao_resolvida(
                linha["id"], linha["canal_id"], linha["tipo"], linha["estado"], linha["titulo"],
                linha["motivo"], linha["decidido_por"], _data(linha["decidido_em"]),
                linha["run_id"], linha["fluxo_id"], linha["versao"], origem="retroativo"))
        return marcos

    yield from _por_linha("mente_canal_decisoes", linhas, construir)


def _marcos_dos_fluxos(conn: sqlite3.Connection) -> Iterator[Marco]:
    nomes = {
        (r["canal_id"], r["id"]): r["nome"]
        for r in conn.execute("SELECT id, canal_id, nome FROM fluxos_geracao WHERE canal_id IS NOT NULL")
    }
    linhas = conn.execute(
        "SELECT rowid AS id, * FROM mente_canal_fluxo_versoes WHERE origem = 'mente' ORDER BY criada_em, rowid"
    ).fetchall()

    def construir(linha: sqlite3.Row) -> list[Marco]:
        return [marco_fluxo_criado(
            linha["canal_id"], linha["fluxo_id"], linha["versao"], nomes.get((linha["canal_id"], linha["fluxo_id"])),
            _data(linha["criada_em"]), "mente", sessao_id=linha["sessao_id"], origem="retroativo")]

    yield from _por_linha("mente_canal_fluxo_versoes", linhas, construir)


def _marcos_das_licoes(conn: sqlite3.Connection) -> Iterator[Marco]:
    linhas = conn.execute("SELECT * FROM mente_canal_licoes ORDER BY criada_em, id").fetchall()

    def construir(linha: sqlite3.Row) -> list[Marco]:
        return [marco_licao(
            str(linha["id"]), linha["canal_id"], linha["sessao_id"], linha["regra"], linha["confianca"],
            linha["amostra"], _data(linha["criada_em"]), origem="retroativo")]

    yield from _por_linha("mente_canal_licoes", linhas, construir)


# --- publicações ----------------------------------------------------------

def _publicar_em_cancelado(conn: sqlite3.Connection) -> dict[str, str | None]:
    """Data original de cada agendamento cancelado, do evento da própria execução (o último vence)."""
    datas: dict[str, str | None] = {}
    for linha in conn.execute(
        "SELECT id, detalhe FROM mente_canal_eventos WHERE acao = 'agendamento_cancelado' ORDER BY id"
    ):
        try:
            d = _json(linha["detalhe"])
            datas[d["run_id"]] = d.get("publicar_em")
        except (ValueError, KeyError):
            continue  # o próprio evento é pulado (e logado) por `_marcos_dos_eventos`
    return datas


def _marcos_das_publicacoes(
    conn: sqlite3.Connection, execucoes: dict[str, _Execucao], runs_dir: Path, fuso: ZoneInfo,
) -> Iterator[Marco]:
    da_mente = {r["run_id"] for r in conn.execute("SELECT run_id FROM mente_canal_publicacoes")}
    cancelados = _publicar_em_cancelado(conn)
    for e in execucoes.values():
        estado = _estado_publicacao(runs_dir, e.id)
        if estado is None or estado.etapa not in ("concluida", "falhou"):
            continue
        try:
            quando = _data(estado.atualizado_em)
            canal = estado.canal_id or e.canal_id
            ator = "mente" if e.id in da_mente else None
            if estado.etapa == "falhou":
                marco = marco_publicacao_falhou(
                    e.id, canal, estado.titulo, e.snapshot, estado.erro_codigo, estado.erro, quando,
                    ator, origem="retroativo")
            else:
                if not estado.video_id:
                    raise ValueError("publicação concluída sem video_id")
                foi_agendada = bool(estado.agendamento_cancelado_em)
                publicar_em = estado.publicar_em or (cancelados.get(e.id) if foi_agendada else None)
                marco = marco_publicacao_concluida(
                    e.id, canal, estado.video_id, estado.titulo, e.snapshot, publicar_em, quando, fuso,
                    ator, foi_agendada=foi_agendada, origem="retroativo")
            yield marco
        except (ValueError, TypeError) as erro:
            _ignorar("publicacao.json", e.id, erro)


# --- API ------------------------------------------------------------------

def marcos_do_passado(db: Database, runs_dir: Path, fuso: ZoneInfo) -> list[Marco]:
    """Todos os marcos reconstruíveis do passado; só lê (banco e arquivos). Conexão curta, fechada ao fim."""
    runs_dir = Path(runs_dir)
    with db.connection() as conn:
        execucoes, sem_canal = _execucoes(conn)
        marcos: list[Marco] = []
        marcos.extend(_marcos_das_execucoes(execucoes))
        marcos.extend(_marcos_dos_comandos(conn, execucoes))
        marcos.extend(_marcos_dos_lotes(conn, execucoes))
        marcos.extend(_marcos_das_pautas(conn))
        marcos.extend(_marcos_das_sessoes(conn))
        marcos.extend(_marcos_dos_eventos(conn, runs_dir))
        marcos.extend(_marcos_das_decisoes(conn))
        marcos.extend(_marcos_dos_fluxos(conn))
        marcos.extend(_marcos_das_licoes(conn))
        marcos.extend(_marcos_das_publicacoes(conn, execucoes, runs_dir, fuso))
    if sem_canal:
        log.info("atividades_retroativas_sem_canal", execucoes=sem_canal)
    return marcos


def _gravar(conn: sqlite3.Connection, marcos: list[Marco]) -> int:
    return sum(1 for marco in marcos if registrar(conn, marco))


def preencher(db: Database, runs_dir: Path, fuso: ZoneInfo) -> int:
    """Grava os marcos do passado numa transação; devolve quantos entraram (chave nova)."""
    marcos = marcos_do_passado(db, runs_dir, fuso)  # arquivos lidos antes da trava de escrita
    with db.transaction(immediate=True) as conn:
        return _gravar(conn, marcos)


def preencher_uma_vez(db: Database, runs_dir: Path, fuso: ZoneInfo) -> int | None:
    """`None` se o preenchimento já rodou; senão preenche e grava a marca na mesma transação."""
    with db.connection() as conn:
        if conn.execute("SELECT 1 FROM atividades_retroativas WHERE id = 1").fetchone():
            return None
    marcos = marcos_do_passado(db, runs_dir, fuso)
    with db.transaction(immediate=True) as conn:
        if conn.execute("SELECT 1 FROM atividades_retroativas WHERE id = 1").fetchone():
            return None  # outro processo terminou primeiro
        entraram = _gravar(conn, marcos)
        conn.execute(
            "INSERT INTO atividades_retroativas (id, concluido_em, marcos) VALUES (1, ?, ?)",
            (datetime.now(UTC).isoformat(timespec="microseconds"), entraram),
        )
        return entraram
