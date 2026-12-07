from __future__ import annotations

import pytest

from forge.repositories import migrations
from forge.repositories.connection import Database
from forge.repositories.mente_canal_variedade import FamiliasRepository
from forge.repositories.migrations import LATEST_SCHEMA_VERSION
from forge.repositories.schema import init_db


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "v.db")
    init_db(db)
    return db


def _tabelas(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_migracao_v22_cria_tabela_familias(db, tmp_path):
    assert LATEST_SCHEMA_VERSION == 25
    with db.connection() as conn:
        assert "mente_canal_familias" in _tabelas(conn)
    # base v21 migrada
    velho = Database(tmp_path / "v21.db")
    migrations.migrate(velho)
    with velho.transaction(immediate=True) as conn:
        conn.execute("DROP TABLE mente_canal_agenda_tentativas")
        conn.execute("ALTER TABLE mentes_canal DROP COLUMN agenda_ligada")
        conn.execute("DROP TABLE mente_canal_indicacoes")
        conn.execute("DROP TABLE mente_canal_familias")
        conn.execute("DROP INDEX idx_mente_canal_agente_unico")
        conn.execute("DROP INDEX idx_mente_canal_sessoes_fila")
        conn.execute("DROP TABLE mente_canal_agentes")
        for coluna in ("enfileirada_em", "prioridade", "ordem_fila", "resultado"):
            conn.execute(f"ALTER TABLE mente_canal_sessoes DROP COLUMN {coluna}")
        conn.execute("UPDATE schema_version SET version = 21")
    assert migrations.migrate(velho) == LATEST_SCHEMA_VERSION
    with velho.connection() as conn:
        assert "mente_canal_familias" in _tabelas(conn)


def test_gravar_e_ler_familias(db):
    repo = FamiliasRepository(db)
    repo.gravar("UC1", {"r1": "Relações do  Dia a Dia"})
    assert repo.familias("UC1") == {"r1": "relações do dia a dia"}


def test_gravar_de_novo_substitui(db):
    repo = FamiliasRepository(db)
    repo.gravar("UC1", {"r1": "a"})
    repo.gravar("UC1", {"r1": "b", "r2": "c"})
    assert repo.familias("UC1") == {"r1": "b", "r2": "c"}


def test_familias_sao_por_canal(db):
    repo = FamiliasRepository(db)
    repo.gravar("UC1", {"r1": "a"})
    repo.gravar("UC2", {"r1": "z"})
    assert repo.familias("UC1") == {"r1": "a"}
    assert repo.familias("UC2") == {"r1": "z"}


def test_corta_em_80(db):
    repo = FamiliasRepository(db)
    repo.gravar("UC1", {"r1": "x" * 200})
    assert len(repo.familias("UC1")["r1"]) == 80


def test_gravar_na_transacao_de_quem_chama(db):
    repo = FamiliasRepository(db)
    with pytest.raises(RuntimeError):
        with db.transaction(immediate=True) as conn:
            repo.gravar("UC1", {"r1": "a"}, conn=conn)
            raise RuntimeError("volta")
    assert repo.familias("UC1") == {}
