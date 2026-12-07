from __future__ import annotations

import sqlite3

from forge.repositories.connection import Database
from forge.repositories.migrations import LATEST_SCHEMA_VERSION as SCHEMA_VERSION, migrate as _migrate

TABLES = {
    "mentes_canal",
    "mente_canal_eventos",
    "mente_canal_sessoes",
    "mente_canal_mensagens",
    "mente_canal_passos",
    "mente_canal_notas",
    "mente_canal_relatorios",
    "mente_canal_gastos",
    "mente_canal_referencias",
    "mente_canal_canais_estudados",
    "mente_canal_videos_estudados",
    "mente_canal_retratos",
    "mente_canal_transcricoes",
    "mente_canal_analises",
    "mente_canal_licoes",
    "mente_canal_cota",
    "mente_canal_fluxo_versoes",
    "mente_canal_janelas",
    "mente_canal_formatos_video",
    "mente_canal_decisoes",
    "mente_canal_publicacoes",
    "mente_canal_heatmaps",
    "mente_canal_comentarios",
    "demanda_termos",
    "mente_canal_familias",
    "mente_canal_agentes",
    "mente_canal_indicacoes",
    "mente_canal_agenda_tentativas",
    "schema_version",
    "videos",
    "runs",
    "stage_runs",
    "work_items",
    "artifacts",
    "events",
    "commands",
    "fluxos_geracao",
    "contas", "sessoes", "tentativas_oidc", "acesso_canais",
    "catalogo_canal", "leituras_canal", "boards_criativos", "aprovacoes_pauta",
    "shorts_lotes", "shorts_propostas",
    "atividades", "atividades_retroativas", "producao_runs",
    "metricas_video_dia", "retencao_video", "trafego_video", "videos_coleta", "reporting_jobs", "configuracao_modelos",
}


def init_db(db: Database) -> None:
    _migrate(db)
