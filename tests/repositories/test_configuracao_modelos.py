import sqlite3

import pytest

from forge.domain.configuracao_modelos import LinhaModelo
from forge.repositories.configuracao_modelos import ConfiguracaoModelosRepository
from forge.repositories.connection import Database
from forge.repositories.schema import init_db


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "f.db")
    init_db(db)
    return db


def _linha(escopo, provider, modelo, pe=None, ps=None):
    return LinhaModelo(escopo, provider, modelo, pe, ps, "conta", "2026-12-07T00:00:00+00:00")


def test_repositorio_upsert_e_apagar(db):
    repo = ConfiguracaoModelosRepository(db)
    repo.gravar(_linha("producao", "codex", None))
    repo.gravar(_linha("producao", "claude", "claude-opus-5-5"))
    assert repo.ler()["producao"].provider == "claude"
    assert repo.apagar("producao") is True
    assert repo.ler() == {}
    assert repo.apagar("producao") is False


def test_preco_so_um_dos_dois_e_recusado(db):
    with pytest.raises(sqlite3.IntegrityError):
        ConfiguracaoModelosRepository(db).gravar(_linha("mente", "openai", "x", 1.0, None))


def test_escopo_fora_do_conjunto_e_recusado(db):
    with pytest.raises(sqlite3.IntegrityError):
        ConfiguracaoModelosRepository(db).gravar(_linha("outro", "claude", None))


def test_ida_e_volta_com_preco(db):
    repo = ConfiguracaoModelosRepository(db)
    repo.gravar(_linha("mente", "openai", "gpt-x", 1.0, 4.0))
    assert repo.ler()["mente"] == _linha("mente", "openai", "gpt-x", 1.0, 4.0)
