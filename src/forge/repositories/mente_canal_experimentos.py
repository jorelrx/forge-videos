"""Experimentos da Mente: versões de fluxo, janelas de views e formato dos vídeos."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Literal

from forge.domain.atividade import marco_fluxo_criado, marco_fluxo_decidido
from forge.domain.fluxo_geracao import FluxoGeracao
from forge.domain.mente_canal_experimentos import (
    AcaoFluxo,
    EstadoFluxo,
    OrigemFluxo,
    proximo_estado,
)
from forge.repositories.mente_canal import MenteRepository, _instante, _json
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.services.atividades import registrar_marco


COLUNAS_JANELA_EXTRAS = (
    "views_engajadas", "minutos", "duracao_media_s", "curtidas", "comentarios",
    "compartilhamentos", "inscritos_ganhos", "inscritos_perdidos",
)


def _manter(coluna: str) -> str:
    return (f"CASE WHEN mente_canal_janelas.origem='analytics' "
            f"THEN COALESCE(excluded.{coluna}, mente_canal_janelas.{coluna}) ELSE excluded.{coluna} END")


def _versao(row) -> dict:
    d = dict(row)
    d["licoes"] = json.loads(d.pop("licoes_json"))
    return d


class ExperimentosRepository:
    def __init__(self, db) -> None:
        self.db = db

    # --- versões de fluxo ------------------------------------------------
    def versao(self, canal: str, fluxo_id: str, versao: str) -> dict | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM mente_canal_fluxo_versoes WHERE canal_id=? AND fluxo_id=? AND versao=?",
                (canal, fluxo_id, versao),
            ).fetchone()
        return _versao(row) if row else None

    def versoes(self, canal: str) -> list[dict]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM mente_canal_fluxo_versoes WHERE canal_id=? "
                "ORDER BY criada_em, fluxo_id, versao",
                (canal,),
            ).fetchall()
        return [_versao(r) for r in rows]

    def criar_fluxo_mente(
        self,
        canal: str,
        fluxo: FluxoGeracao,
        *,
        sessao_id: str | None,
        raciocinio: str,
        licoes: list[int],
        base_fluxo_id: str | None,
        quando: datetime,
        metrica_alvo: str | None = None,
    ) -> None:
        """Fluxo, versão experimental e aplicações das lições: tudo ou nada."""
        estudos = EstudosRepository(self.db)
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT INTO fluxos_geracao (id, nome, descricao, instrucoes, canal_id) "
                "VALUES (:id, :nome, :descricao, :instrucoes, :canal_id)",
                {**fluxo.model_dump(), "canal_id": canal},
            )
            conn.execute(
                "INSERT INTO mente_canal_fluxo_versoes (canal_id, fluxo_id, versao, estado, origem, "
                "sessao_id, raciocinio, licoes_json, base_fluxo_id, criada_em, metrica_alvo) "
                "VALUES (?, ?, ?, 'experimental', 'mente', ?, ?, ?, ?, ?, ?)",
                (canal, fluxo.id, fluxo.versao, sessao_id, raciocinio, _json(licoes),
                 base_fluxo_id, _instante(quando), metrica_alvo),
            )
            for licao_id in licoes:
                estudos.registrar_aplicacao(
                    canal,
                    licao_id,
                    {"tipo": "fluxo", "fluxo_id": fluxo.id, "versao": fluxo.versao,
                     "sessao_id": sessao_id, "em": _instante(quando)},
                    conn=conn,
                )
            registrar_marco(conn, lambda: marco_fluxo_criado(
                canal, fluxo.id, fluxo.versao, fluxo.nome, quando, "mente", sessao_id=sessao_id,
            ))

    def decidir(
        self,
        canal: str,
        fluxo_id: str,
        versao: str,
        acao: AcaoFluxo,
        *,
        conta: str,
        motivo: str | None,
        origem_padrao: OrigemFluxo,
        quando: datetime,
    ) -> EstadoFluxo:
        instante = _instante(quando)
        with self.db.transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT estado FROM mente_canal_fluxo_versoes "
                "WHERE canal_id=? AND fluxo_id=? AND versao=?",
                (canal, fluxo_id, versao),
            ).fetchone()
            novo = proximo_estado(row["estado"] if row else "experimental", acao)
            conn.execute(
                "INSERT INTO mente_canal_fluxo_versoes (canal_id, fluxo_id, versao, estado, origem, "
                "criada_em, decidido_por, decidido_em, motivo) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(canal_id, fluxo_id, versao) DO UPDATE SET estado=excluded.estado, "
                "decidido_por=excluded.decidido_por, decidido_em=excluded.decidido_em, "
                "motivo=excluded.motivo",
                (canal, fluxo_id, versao, novo, origem_padrao, instante, conta, instante, motivo),
            )
            evento_id = MenteRepository._evento(
                conn,
                canal,
                conta,
                "fluxo_aprovado" if acao == "aprovar" else "fluxo_rebaixado",
                json.dumps({"fluxo_id": fluxo_id, "versao": versao, "motivo": motivo},
                           ensure_ascii=False),
            )
            # Fluxo embutido não tem linha em `fluxos_geracao`: sem nome, o marco usa o id.
            linha = conn.execute(
                "SELECT nome FROM fluxos_geracao WHERE id=? AND canal_id=?", (fluxo_id, canal)
            ).fetchone()
            registrar_marco(conn, lambda: marco_fluxo_decidido(
                str(evento_id), canal, fluxo_id, versao, linha["nome"] if linha else None,
                acao == "aprovar", motivo, conta, quando,
            ))
        return novo

    def definir_alvo(
        self,
        canal: str,
        fluxo_id: str,
        versao: str,
        alvo: str | None,
        *,
        conta: str,
        origem_padrao: OrigemFluxo,
        quando: datetime,
    ) -> None:
        """Grava a métrica-alvo da versão (nula volta ao alvo do código); cria a linha se faltar."""
        instante = _instante(quando)
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT INTO mente_canal_fluxo_versoes (canal_id, fluxo_id, versao, estado, origem, "
                "criada_em, metrica_alvo) VALUES (?, ?, ?, 'experimental', ?, ?, ?) "
                "ON CONFLICT(canal_id, fluxo_id, versao) DO UPDATE SET metrica_alvo=excluded.metrica_alvo",
                (canal, fluxo_id, versao, origem_padrao, instante, alvo),
            )
            MenteRepository._evento(
                conn, canal, conta, "fluxo_alvo_definido",
                json.dumps({"fluxo_id": fluxo_id, "versao": versao, "metrica_alvo": alvo},
                           ensure_ascii=False),
            )

    def experimentais_da_mente(self, canal: str) -> int:
        with self.db.connection() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM mente_canal_fluxo_versoes "
                "WHERE canal_id=? AND estado='experimental' AND origem='mente'",
                (canal,),
            ).fetchone()[0]

    def rebaixamentos(self, canal: str, limite: int) -> list[dict]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM mente_canal_fluxo_versoes WHERE canal_id=? AND estado='rebaixado' "
                "ORDER BY decidido_em DESC LIMIT ?",
                (canal, limite),
            ).fetchall()
        return [_versao(r) for r in rows]

    # --- janelas e formatos ----------------------------------------------
    def salvar_janela(
        self,
        canal: str,
        video_id: str,
        janela: Literal[7, 28],
        *,
        views: int | None,
        pct: float | None,
        origem: Literal["analytics", "manual"],
        quando: datetime,
        extras: dict | None = None,
    ) -> None:
        """Leitura manual nunca sobrescreve a do Analytics. `extras` leva as métricas novas."""
        extras = extras or {}
        valores = [extras.get(c) for c in COLUNAS_JANELA_EXTRAS]
        colunas = "".join(f", {c}" for c in COLUNAS_JANELA_EXTRAS)
        interrog = ", ?" * len(COLUNAS_JANELA_EXTRAS)
        # Releitura do Analytics sem a média (400) mantém a guardada; sobre uma linha manual não herda.
        mantem = ("duracao_media_s",)
        atualiza = "".join(
            f", {c}=" + (_manter(c) if c in mantem else f"excluded.{c}") for c in COLUNAS_JANELA_EXTRAS
        )
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT INTO mente_canal_janelas (canal_id, video_id, janela, views, "
                f"percentual_assistido, origem, lido_em{colunas}) "
                f"VALUES (?, ?, ?, ?, ?, ?, ?{interrog}) "
                "ON CONFLICT(canal_id, video_id, janela) DO UPDATE SET views=excluded.views, "
                f"percentual_assistido={_manter('percentual_assistido')}, origem=excluded.origem, "
                f"lido_em=excluded.lido_em{atualiza} "
                "WHERE excluded.origem='analytics' OR mente_canal_janelas.origem='manual'",
                (canal, video_id, janela, views, pct, origem, _instante(quando), *valores),
            )

    def janelas(self, canal: str) -> dict[tuple[str, int], dict]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM mente_canal_janelas WHERE canal_id=?", (canal,)
            ).fetchall()
        return {(r["video_id"], r["janela"]): dict(r) for r in rows}

    def salvar_formato(
        self, canal: str, video_id: str, duracao_s: int | None,
        formato: Literal["longo", "short"], quando: datetime,
    ) -> None:
        with self.db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT INTO mente_canal_formatos_video (canal_id, video_id, duracao_s, formato, "
                "lido_em) VALUES (?, ?, ?, ?, ?) ON CONFLICT(canal_id, video_id) DO UPDATE SET "
                "duracao_s=excluded.duracao_s, formato=excluded.formato, lido_em=excluded.lido_em",
                (canal, video_id, duracao_s, formato, _instante(quando)),
            )

    def formatos(self, canal: str) -> dict[str, str]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT video_id, formato FROM mente_canal_formatos_video WHERE canal_id=?",
                (canal,),
            ).fetchall()
        return {r["video_id"]: r["formato"] for r in rows}
