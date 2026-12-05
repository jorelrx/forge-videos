"""Estudos da Mente do canal: referências, canais e vídeos estudados, lições e cota."""
from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from forge.domain.atividade import marco_licao
from forge.repositories.mente_canal import _agora, _instante, _json
from forge.services.atividades import registrar_marco

_CAMPOS_CANAL = (
    "titulo", "handle", "link", "inscritos", "total_videos", "frequencia_dias", "mediana_views",
)
_CAMPOS_VIDEO = (
    "ref_canal_id", "titulo", "link", "publicado_em", "duracao_s", "formato", "views", "likes",
    "comentarios", "descricao", "categoria", "thumbnail_url", "thumbnail_arquivo",
    "transcricao_estado", "transcricao_motivo", "outlier",
)

TEXTO_COMENTARIO_MAX = 500

_CAMPOS_PRESERVADOS = ("outlier", "thumbnail_arquivo", "transcricao_estado", "transcricao_motivo")


def _video(row) -> dict:
    d = dict(row)
    d["tags"] = json.loads(d.pop("tags_json") or "[]")
    return d


def _licao(row) -> dict:
    d = dict(row)
    d["videos"] = json.loads(d.pop("videos_json"))
    d["aplicacoes"] = json.loads(d.pop("aplicacoes_json"))
    return d


class EstudosRepository:
    def __init__(self, db) -> None:
        self.db = db

    # --- referências -----------------------------------------------------
    def referencia(self, canal: str, ref: str) -> dict | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM mente_canal_referencias WHERE canal_id=? AND ref_canal_id=?",
                (canal, ref),
            ).fetchone()
        return dict(row) if row else None

    def referencias(self, canal: str, estado: str | None = None) -> list[dict]:
        sql = "SELECT * FROM mente_canal_referencias WHERE canal_id=?"
        args: list[object] = [canal]
        if estado is not None:
            sql += " AND estado=?"
            args.append(estado)
        sql += " ORDER BY atualizada_em DESC, ref_canal_id"
        with self.db.connection() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def salvar_referencia(
        self,
        canal: str,
        ref: str,
        *,
        titulo: str | None,
        handle: str | None,
        estado: str,
        origem: str,
        origem_detalhe: str | None,
        conta: str | None,
    ) -> dict:
        """Upsert. `lista` vence sempre; sugestão nova não rebaixa `lista` nem reabre `descartado`."""
        agora = _agora()
        with self.db.transaction(immediate=True) as conn:
            atual = conn.execute(
                "SELECT estado FROM mente_canal_referencias WHERE canal_id=? AND ref_canal_id=?",
                (canal, ref),
            ).fetchone()
            if atual is None:
                conn.execute(
                    "INSERT INTO mente_canal_referencias (canal_id, ref_canal_id, titulo, handle, "
                    "estado, origem, origem_detalhe, conta_id, criada_em, atualizada_em) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (canal, ref, titulo, handle, estado, origem, origem_detalhe, conta, agora, agora),
                )
            elif estado == "sugerido" and atual["estado"] in ("lista", "descartado"):
                pass
            else:
                conn.execute(
                    "UPDATE mente_canal_referencias SET titulo=COALESCE(?, titulo), "
                    "handle=COALESCE(?, handle), estado=?, origem=?, origem_detalhe=?, "
                    "conta_id=?, atualizada_em=? WHERE canal_id=? AND ref_canal_id=?",
                    (titulo, handle, estado, origem, origem_detalhe, conta, agora, canal, ref),
                )
        return self.referencia(canal, ref)  # type: ignore[return-value]

    def mudar_estado_referencia(self, canal: str, ref: str, estado: str) -> dict:
        with self.db.transaction(immediate=True) as conn:
            n = conn.execute(
                "UPDATE mente_canal_referencias SET estado=?, atualizada_em=? "
                "WHERE canal_id=? AND ref_canal_id=?",
                (estado, _agora(), canal, ref),
            ).rowcount
        if not n:
            raise KeyError(ref)
        return self.referencia(canal, ref)  # type: ignore[return-value]

    def remover_referencia(self, canal: str, ref: str) -> None:
        """Apaga só a linha da lista; os dados já estudados ficam. Sem a linha, KeyError."""
        with self.db.transaction(immediate=True) as conn:
            n = conn.execute(
                "DELETE FROM mente_canal_referencias WHERE canal_id=? AND ref_canal_id=?",
                (canal, ref),
            ).rowcount
        if not n:
            raise KeyError(ref)

    # --- canais estudados ------------------------------------------------
    def salvar_canal_estudado(self, canal: str, dados: dict) -> None:
        valores = [dados.get(c) for c in _CAMPOS_CANAL]
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT INTO mente_canal_canais_estudados (canal_id, ref_canal_id, "
                + ", ".join(_CAMPOS_CANAL)
                + ", estudado_em) VALUES (?, ?, " + ", ".join("?" * len(_CAMPOS_CANAL)) + ", ?) "
                "ON CONFLICT(canal_id, ref_canal_id) DO UPDATE SET "
                + ", ".join(f"{c}=excluded.{c}" for c in _CAMPOS_CANAL)
                + ", estudado_em=excluded.estudado_em",
                (canal, dados["ref_canal_id"], *valores, _agora()),
            )

    def canal_estudado(self, canal: str, ref: str) -> dict | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM mente_canal_canais_estudados WHERE canal_id=? AND ref_canal_id=?",
                (canal, ref),
            ).fetchone()
        return dict(row) if row else None

    def canais_estudados(self, canal: str) -> list[dict]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM mente_canal_canais_estudados WHERE canal_id=? "
                "ORDER BY estudado_em DESC, ref_canal_id",
                (canal,),
            ).fetchall()
        return [dict(r) for r in rows]

    # --- vídeos estudados ------------------------------------------------
    def salvar_video(self, canal: str, dados: dict) -> None:
        with self.db.transaction(immediate=True) as conn:
            atual = conn.execute(
                "SELECT " + ", ".join(_CAMPOS_PRESERVADOS)
                + " FROM mente_canal_videos_estudados WHERE canal_id=? AND video_id=?",
                (canal, dados["video_id"]),
            ).fetchone()
            # Reenviar só as estatísticas não pode apagar transcrição, miniatura nem outlier.
            dados = {
                **dados,
                **{
                    c: dados.get(c) if dados.get(c) is not None else (atual[c] if atual else None)
                    for c in _CAMPOS_PRESERVADOS
                },
            }
            if dados["transcricao_estado"] is None:
                dados["transcricao_estado"] = "pendente"
            valores = [dados.get(c) for c in _CAMPOS_VIDEO]
            conn.execute(
                "INSERT INTO mente_canal_videos_estudados (canal_id, video_id, "
                + ", ".join(_CAMPOS_VIDEO)
                + ", tags_json, estudado_em) VALUES (?, ?, " + ", ".join("?" * len(_CAMPOS_VIDEO))
                + ", ?, ?) ON CONFLICT(canal_id, video_id) DO UPDATE SET "
                + ", ".join(f"{c}=excluded.{c}" for c in _CAMPOS_VIDEO)
                + ", tags_json=excluded.tags_json, estudado_em=excluded.estudado_em",
                (canal, dados["video_id"], *valores, _json(list(dados.get("tags") or [])), _agora()),
            )

    def video(self, canal: str, video_id: str) -> dict | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM mente_canal_videos_estudados WHERE canal_id=? AND video_id=?",
                (canal, video_id),
            ).fetchone()
        return _video(row) if row else None

    def videos_do_canal(self, canal: str, ref: str) -> list[dict]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM mente_canal_videos_estudados WHERE canal_id=? AND ref_canal_id=? "
                "ORDER BY publicado_em DESC",
                (canal, ref),
            ).fetchall()
        return [_video(r) for r in rows]

    def atualizar_outliers(self, canal: str, pontuacoes: dict[str, float | None]) -> None:
        with self.db.transaction(immediate=True) as conn:
            conn.executemany(
                "UPDATE mente_canal_videos_estudados SET outlier=? WHERE canal_id=? AND video_id=?",
                [(p, canal, vid) for vid, p in pontuacoes.items()],
            )

    def videos(
        self,
        canal: str,
        *,
        ref: str | None = None,
        formato: str | None = None,
        outlier_min: float | None = None,
        com_licao: bool | None = None,
        desde: str | None = None,
        limite: int = 50,
        ordem: Literal["outlier", "data"] = "outlier",
    ) -> list[dict]:
        sql = "SELECT v.* FROM mente_canal_videos_estudados v WHERE v.canal_id=?"
        args: list[object] = [canal]
        if ref is not None:
            sql += " AND v.ref_canal_id=?"
            args.append(ref)
        if formato is not None:
            sql += " AND v.formato=?"
            args.append(formato)
        if outlier_min is not None:
            sql += " AND v.outlier >= ?"
            args.append(outlier_min)
        if desde is not None:
            sql += " AND v.publicado_em >= ?"
            args.append(desde)
        if com_licao is not None:
            # `videos_json` guarda ids em JSON: casar com aspas evita prefixo de outro id.
            existe = (
                "EXISTS (SELECT 1 FROM mente_canal_licoes l WHERE l.canal_id=v.canal_id "
                "AND instr(l.videos_json, json_quote(v.video_id)) > 0)"
            )
            sql += f" AND {'' if com_licao else 'NOT '}{existe}"
        if ordem == "outlier":
            sql += " ORDER BY (v.outlier IS NULL), v.outlier DESC, v.publicado_em DESC"
        else:
            sql += " ORDER BY v.publicado_em DESC"
        sql += " LIMIT ?"
        args.append(limite)
        with self.db.connection() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [_video(r) for r in rows]

    # --- retratos --------------------------------------------------------
    def gravar_retrato(
        self,
        canal: str,
        video_id: str,
        views: int | None,
        likes: int | None,
        comentarios: int | None,
        quando: datetime,
    ) -> None:
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT INTO mente_canal_retratos (canal_id, video_id, views, likes, "
                "comentarios, coletado_em) VALUES (?, ?, ?, ?, ?, ?)",
                (canal, video_id, views, likes, comentarios, _instante(quando)),
            )

    def retratos(self, canal: str, video_id: str) -> list[dict]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT video_id, views, likes, comentarios, coletado_em "
                "FROM mente_canal_retratos WHERE canal_id=? AND video_id=? "
                "ORDER BY coletado_em, id",
                (canal, video_id),
            ).fetchall()
        return [dict(r) for r in rows]

    def ultimo_retrato(self, canal: str, video_id: str) -> dict | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT video_id, views, likes, comentarios, coletado_em "
                "FROM mente_canal_retratos WHERE canal_id=? AND video_id=? "
                "ORDER BY coletado_em DESC, id DESC LIMIT 1",
                (canal, video_id),
            ).fetchone()
        return dict(row) if row else None

    # --- transcrições e análises -----------------------------------------
    def salvar_transcricao(
        self, canal: str, video_id: str, idioma: str | None, texto: str,
        segmentos: list[dict] | None = None,
    ) -> None:
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT INTO mente_canal_transcricoes (canal_id, video_id, idioma, texto, "
                "segmentos_json, coletada_em) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(canal_id, video_id) DO UPDATE SET idioma=excluded.idioma, "
                "texto=excluded.texto, segmentos_json=excluded.segmentos_json, "
                "coletada_em=excluded.coletada_em",
                (canal, video_id, idioma, texto,
                 None if segmentos is None else _json(segmentos), _agora()),
            )

    def marcar_transcricao(
        self, canal: str, video_id: str, estado: str, motivo: str | None
    ) -> None:
        """Grava estado e motivo juntos: `salvar_video` não apaga um motivo antigo."""
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "UPDATE mente_canal_videos_estudados SET transcricao_estado=?, "
                "transcricao_motivo=? WHERE canal_id=? AND video_id=?",
                (estado, motivo, canal, video_id),
            )

    def transcricao(self, canal: str, video_id: str) -> dict | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT video_id, idioma, texto, segmentos_json, coletada_em "
                "FROM mente_canal_transcricoes WHERE canal_id=? AND video_id=?",
                (canal, video_id),
            ).fetchone()
        if row is None:
            return None
        d = dict(row)
        bruto = d.pop("segmentos_json")
        d["segmentos"] = None if bruto is None else json.loads(bruto)
        return d

    # --- coleta aberta: heatmap e comentários ----------------------------
    def salvar_heatmap(
        self, canal: str, video_id: str, *, estado: str, pontos: list[dict] | None,
        capitulos: list[dict], quando: datetime,
    ) -> None:
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT INTO mente_canal_heatmaps (canal_id, video_id, estado, pontos_json, "
                "capitulos_json, coletado_em) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(canal_id, video_id) DO UPDATE SET estado=excluded.estado, "
                "pontos_json=excluded.pontos_json, capitulos_json=excluded.capitulos_json, "
                "coletado_em=excluded.coletado_em",
                (canal, video_id, estado, None if pontos is None else _json(pontos),
                 _json(capitulos), _instante(quando)),
            )

    def heatmap(self, canal: str, video_id: str) -> dict | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT estado, pontos_json, capitulos_json, coletado_em "
                "FROM mente_canal_heatmaps WHERE canal_id=? AND video_id=?",
                (canal, video_id),
            ).fetchone()
        if row is None:
            return None
        return {
            "estado": row["estado"],
            "pontos": None if row["pontos_json"] is None else json.loads(row["pontos_json"]),
            "capitulos": json.loads(row["capitulos_json"]),
            "coletado_em": row["coletado_em"],
        }

    def substituir_comentarios(
        self, canal: str, video_id: str, comentarios: list[dict], *, quando: datetime
    ) -> None:
        """Apaga os comentários do vídeo e grava os novos; o autor nunca é gravado."""
        instante = _instante(quando)
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "DELETE FROM mente_canal_comentarios WHERE canal_id=? AND video_id=?",
                (canal, video_id),
            )
            for c in comentarios:
                conn.execute(
                    "INSERT OR REPLACE INTO mente_canal_comentarios (canal_id, video_id, "
                    "comentario_id, texto, curtidas, resposta, publicado_em, coletado_em) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (canal, video_id, c["comentario_id"], str(c["texto"])[:TEXTO_COMENTARIO_MAX],
                     int(c.get("curtidas") or 0), 1 if c.get("resposta") else 0,
                     c.get("publicado_em"), instante),
                )

    def comentarios(self, canal: str, video_id: str) -> list[dict]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT comentario_id, texto, curtidas, resposta, publicado_em, coletado_em "
                "FROM mente_canal_comentarios WHERE canal_id=? AND video_id=? "
                "ORDER BY curtidas DESC, comentario_id",
                (canal, video_id),
            ).fetchall()
        return [{**dict(r), "resposta": bool(r["resposta"])} for r in rows]

    def comentarios_coletados_em(self, canal: str, video_id: str) -> str | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT MAX(coletado_em) FROM mente_canal_comentarios "
                "WHERE canal_id=? AND video_id=?",
                (canal, video_id),
            ).fetchone()
        return row[0]

    def gravar_analise(
        self, canal: str, video_id: str, sessao_id: str | None, analise: dict
    ) -> None:
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT INTO mente_canal_analises (canal_id, video_id, sessao_id, analise_json, "
                "criada_em) VALUES (?, ?, ?, ?, ?)",
                (canal, video_id, sessao_id, _json(analise), _agora()),
            )

    def ultima_analise(self, canal: str, video_id: str) -> dict | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT sessao_id, analise_json, criada_em FROM mente_canal_analises "
                "WHERE canal_id=? AND video_id=? ORDER BY id DESC LIMIT 1",
                (canal, video_id),
            ).fetchone()
        if row is None:
            return None
        return {
            "sessao_id": row["sessao_id"],
            "criada_em": row["criada_em"],
            "analise": json.loads(row["analise_json"]),
        }

    # --- lições ----------------------------------------------------------
    def gravar_licao(
        self,
        canal: str,
        sessao_id: str | None,
        regra: str,
        confianca: str,
        amostra: int,
        videos: list[str],
    ) -> int:
        agora = _agora()
        with self.db.transaction(immediate=True) as conn:
            licao_id = conn.execute(
                "INSERT INTO mente_canal_licoes (canal_id, sessao_id, regra, confianca, amostra, "
                "videos_json, criada_em) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (canal, sessao_id, regra, confianca, amostra, _json(videos), agora),
            ).lastrowid
            registrar_marco(conn, lambda: marco_licao(
                str(licao_id), canal, sessao_id, regra, confianca, amostra, datetime.fromisoformat(agora),
            ))
            return licao_id

    def registrar_aplicacao(
        self, canal: str, licao_id: int, aplicacao: dict, *, conn=None
    ) -> None:
        """Anexa uma aplicação à lição. Com `conn`, a transação é de quem chamou."""
        if conn is None:
            with self.db.transaction(immediate=True) as own:
                self.registrar_aplicacao(canal, licao_id, aplicacao, conn=own)
            return
        row = conn.execute(
            "SELECT aplicacoes_json FROM mente_canal_licoes WHERE id=? AND canal_id=?",
            (licao_id, canal),
        ).fetchone()
        if row is None:
            raise KeyError(licao_id)
        aplicacoes = [*json.loads(row["aplicacoes_json"]), aplicacao]
        conn.execute(
            "UPDATE mente_canal_licoes SET aplicacoes_json=? WHERE id=?",
            (_json(aplicacoes), licao_id),
        )

    def licoes(self, canal: str, limite: int = 50, video_id: str | None = None) -> list[dict]:
        sql = "SELECT * FROM mente_canal_licoes WHERE canal_id=?"
        args: list[object] = [canal]
        if video_id is not None:
            sql += " AND instr(videos_json, json_quote(?)) > 0"
            args.append(video_id)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limite)
        with self.db.connection() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [_licao(r) for r in rows]

    # --- cota da API do YouTube ------------------------------------------
    def registrar_cota(
        self,
        canal: str,
        sessao_id: str | None,
        operacao: str,
        unidades: int,
        quando: datetime | None = None,
    ) -> None:
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT INTO mente_canal_cota (canal_id, sessao_id, operacao, unidades, criado_em) "
                "VALUES (?, ?, ?, ?, ?)",
                (canal, sessao_id, operacao, unidades, _instante(quando or datetime.now(UTC))),
            )

    def cota_do_dia(
        self, canal: str, dia: date, fuso: ZoneInfo, operacao: str | None = None
    ) -> int:
        inicio = datetime.combine(dia, time(), tzinfo=fuso)
        fim = datetime.combine(dia + timedelta(days=1), time(), tzinfo=fuso)
        sql = (
            "SELECT COALESCE(SUM(unidades), 0) FROM mente_canal_cota "
            "WHERE canal_id=? AND criado_em >= ? AND criado_em < ?"
        )
        args: list[object] = [canal, _instante(inicio), _instante(fim)]
        if operacao is not None:
            sql += " AND operacao=?"
            args.append(operacao)
        with self.db.connection() as conn:
            return int(conn.execute(sql, args).fetchone()[0])
