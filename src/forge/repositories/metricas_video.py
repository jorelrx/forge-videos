"""Métricas por vídeo guardadas do Analytics (`metricas_video_dia`, `retencao_video`, `trafego_video`, v19)."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime

from forge.domain.atividade import instante
from forge.repositories.connection import Database

_COLUNAS_DIA = (
    "views", "views_engajadas", "minutos", "duracao_media_s", "percentual_assistido", "curtidas",
    "comentarios", "compartilhamentos", "inscritos_ganhos", "inscritos_perdidos", "impressoes", "ctr",
)
# `duracao_media` é o nome da coluna do cliente do Analytics; no banco a unidade vai no nome.
_ALIAS_DIA = {"duracao_media": "duracao_media_s"}
_CAMPOS_COLETA = (
    "dias_lidos_ate", "retencao_abertura", "retencao_lida_em", "trafego_lido_em", "coletado_em",
)


class MetricasVideoRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def gravar_dias(
        self, conn: sqlite3.Connection, canal_id: str, video_id: str, linhas: list[dict], lido_em: datetime
    ) -> None:
        """UPSERT por dia; coluna ausente (nula) na releitura mantém o valor gravado. Impressões e CTR (vindos do Reporting API) sobrevivem à releitura do Analytics."""
        lido = instante(lido_em)
        analytics = _COLUNAS_DIA[:-2]
        for linha in linhas:
            valores = {_ALIAS_DIA.get(k, k): v for k, v in linha.items()}
            conn.execute(
                "INSERT INTO metricas_video_dia (canal_id, video_id, dia, " + ", ".join(analytics)
                + ", lido_em) VALUES (?, ?, ?, " + ", ".join("?" for _ in analytics) + ", ?) "
                "ON CONFLICT(canal_id, video_id, dia) DO UPDATE SET "
                + ", ".join(f"{c}=COALESCE(excluded.{c}, {c})" for c in analytics) + ", lido_em=excluded.lido_em",
                (canal_id, video_id, valores["dia"], *(valores.get(c) for c in analytics), lido),
            )

    def gravar_alcance(
        self, conn: sqlite3.Connection, canal_id: str, linhas: list[dict], lido_em: datetime
    ) -> None:
        """Impressões e CTR do Reporting API por dia. Só toca as duas colunas: um dia que o Analytics
        ainda não leu nasce com o resto nulo, e a coleta do Analytics o completa depois (`COALESCE`)."""
        lido = instante(lido_em)
        for linha in linhas:
            conn.execute(
                "INSERT INTO metricas_video_dia (canal_id, video_id, dia, impressoes, ctr, lido_em)"
                " VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(canal_id, video_id, dia) DO UPDATE SET"
                " impressoes=excluded.impressoes, ctr=excluded.ctr",
                (canal_id, linha["video_id"], linha["dia"], linha["impressoes"], linha["ctr"], lido),
            )

    def job_alcance(self, canal_id: str) -> dict | None:
        with self.db.connection() as conn:
            linha = conn.execute("SELECT * FROM reporting_jobs WHERE canal_id=?", (canal_id,)).fetchone()
        return dict(linha) if linha else None

    def gravar_job_alcance(
        self, conn: sqlite3.Connection, canal_id: str, job_id: str, tipo: str, criado_em: str
    ) -> None:
        conn.execute(
            "INSERT INTO reporting_jobs (canal_id, job_id, tipo, criado_em) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(canal_id) DO UPDATE SET job_id=excluded.job_id, tipo=excluded.tipo,"
            " criado_em=excluded.criado_em, ultimo_relatorio=NULL",
            (canal_id, job_id, tipo, criado_em),
        )

    def marcar_relatorio(self, conn: sqlite3.Connection, canal_id: str, criado_em: str) -> None:
        conn.execute("UPDATE reporting_jobs SET ultimo_relatorio=? WHERE canal_id=?", (criado_em, canal_id))

    def esquecer_job_alcance(self, canal_id: str) -> None:
        with self.db.transaction(immediate=True) as conn:
            conn.execute("DELETE FROM reporting_jobs WHERE canal_id=?", (canal_id,))

    def gravar_retencao(
        self, conn: sqlite3.Connection, canal_id: str, video_id: str, pontos: list[dict], lido_em: datetime
    ) -> None:
        """Substitui a curva inteira; `posicao` (0,01 a 1,00) vira o ponto 1 a 100. Lista vazia mantém o gravado."""
        if not pontos:
            return
        conn.execute("DELETE FROM retencao_video WHERE canal_id=? AND video_id=?", (canal_id, video_id))
        lido = instante(lido_em)
        for p in pontos:
            conn.execute(
                "INSERT INTO retencao_video (canal_id, video_id, ponto, proporcao, relativa, lido_em)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (canal_id, video_id, round(p["posicao"] * 100), p.get("proporcao"), p.get("relativa"), lido),
            )

    def gravar_trafego(
        self, conn: sqlite3.Connection, canal_id: str, video_id: str, origens: list[dict],
        inicio: date, fim: date, lido_em: datetime,
    ) -> None:
        if not origens:
            return
        conn.execute("DELETE FROM trafego_video WHERE canal_id=? AND video_id=?", (canal_id, video_id))
        lido = instante(lido_em)
        for o in origens:
            conn.execute(
                "INSERT INTO trafego_video (canal_id, video_id, origem, views, minutos, inicio, fim, lido_em)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (canal_id, video_id, o["origem"], o.get("views"), o.get("minutos"),
                 inicio.isoformat(), fim.isoformat(), lido),
            )

    def coleta(self, canal_id: str) -> dict[str, dict]:
        with self.db.connection() as conn:
            linhas = conn.execute("SELECT * FROM videos_coleta WHERE canal_id=?", (canal_id,)).fetchall()
        return {linha["video_id"]: dict(linha) for linha in linhas}

    def marcar_coleta(self, conn: sqlite3.Connection, canal_id: str, video_id: str, **campos) -> None:
        """UPSERT parcial: só os campos passados mudam."""
        invalidos = set(campos) - set(_CAMPOS_COLETA)
        if invalidos:
            raise ValueError(f"campos de coleta desconhecidos: {sorted(invalidos)}")
        conn.execute(
            "INSERT OR IGNORE INTO videos_coleta (canal_id, video_id) VALUES (?, ?)", (canal_id, video_id)
        )
        if campos:
            conn.execute(
                "UPDATE videos_coleta SET " + ", ".join(f"{c}=?" for c in campos)
                + " WHERE canal_id=? AND video_id=?",
                (*campos.values(), canal_id, video_id),
            )

    def dias(
        self, canal_id: str, video_id: str, inicio: date | None = None, fim: date | None = None
    ) -> list[dict]:
        sql = "SELECT * FROM metricas_video_dia WHERE canal_id=? AND video_id=?"
        args: list = [canal_id, video_id]
        if inicio is not None:
            sql += " AND dia >= ?"
            args.append(inicio.isoformat())
        if fim is not None:
            sql += " AND dia <= ?"
            args.append(fim.isoformat())
        with self.db.connection() as conn:
            return [dict(r) for r in conn.execute(sql + " ORDER BY dia", args).fetchall()]

    def retencao(self, canal_id: str, video_id: str) -> list[dict]:
        with self.db.connection() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM retencao_video WHERE canal_id=? AND video_id=? ORDER BY ponto",
                (canal_id, video_id)).fetchall()]

    def curvas(self, canal_id: str, video_ids: list[str]) -> dict[str, list[float | None]]:
        """Curva de retenção (100 posições, pontos 1 a 100) de vários vídeos numa consulta só.

        Vídeo sem nenhum ponto gravado fica fora do resultado.
        """
        ids = list(dict.fromkeys(video_ids))
        if not ids:
            return {}
        curvas: dict[str, list[float | None]] = {}
        with self.db.connection() as conn:
            for i in range(0, len(ids), 500):  # abaixo do limite de variáveis do SQLite
                lote = ids[i:i + 500]
                linhas = conn.execute(
                    "SELECT video_id, ponto, proporcao FROM retencao_video WHERE canal_id=? "
                    "AND video_id IN (" + ",".join("?" for _ in lote) + ")",
                    (canal_id, *lote),
                ).fetchall()
                for linha in linhas:
                    curva = curvas.setdefault(linha["video_id"], [None] * 100)
                    curva[linha["ponto"] - 1] = linha["proporcao"]
        return curvas

    def trafego(self, canal_id: str, video_id: str) -> list[dict]:
        with self.db.connection() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM trafego_video WHERE canal_id=? AND video_id=? ORDER BY views DESC, origem",
                (canal_id, video_id)).fetchall()]
