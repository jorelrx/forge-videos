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
}


def init_db(db: Database) -> None:
    _migrate(db)
