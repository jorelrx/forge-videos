from __future__ import annotations

from datetime import UTC, datetime

from forge.repositories.connection import Database
from forge.repositories.demanda import DemandaRepository
from forge.repositories.schema import init_db


def _repo(tmp_path):
    db = Database(tmp_path / "d.db")
    init_db(db)
    return DemandaRepository(db)


def test_demanda_upsert_e_recentes(tmp_path):
    repo = _repo(tmp_path)
    t1 = datetime(2026, 11, 1, tzinfo=UTC)
    t2 = datetime(2026, 11, 2, tzinfo=UTC)
    assert repo.ler("estoicismo", "pt", "BR") is None
    repo.salvar("estoicismo", "pt", "BR", sugestoes=["estoicismo ção"], busca=[{"id": "a"}],
                palavras_chave=["calma"], quando=t1)
    repo.salvar("sono", "pt", "BR", sugestoes=[], busca=[], palavras_chave=[], quando=t2)
    repo.salvar("estoicismo", "pt", "BR", sugestoes=["novo"], busca=[], palavras_chave=["x"],
                quando=datetime(2026, 11, 3, tzinfo=UTC))
    lido = repo.ler("estoicismo", "pt", "BR")
    assert lido["sugestoes"] == ["novo"] and lido["palavras_chave"] == ["x"]
    assert repo.ler("estoicismo", "en", "BR") is None
    assert [d["termo"] for d in repo.recentes()] == ["estoicismo", "sono"]
    assert len(repo.recentes(1)) == 1
