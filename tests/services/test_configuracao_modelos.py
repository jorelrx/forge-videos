from __future__ import annotations

import sqlite3

from forge.domain.configuracao_modelos import LinhaModelo
from forge.infrastructure.config import Settings
from forge.repositories.configuracao_modelos import ConfiguracaoModelosRepository
from forge.services.configuracao_modelos import ModelosEfetivos


def _linha(escopo, provider, modelo):
    return LinhaModelo(escopo, provider, modelo, None, None, "pessoa", "2026-12-07T00:00:00+00:00")


def _levanta(erro):
    def _ler(self):
        raise erro
    return _ler


def test_linha_vence_o_env(db):
    ConfiguracaoModelosRepository(db).gravar(_linha("producao", "claude", None))
    assert ModelosEfetivos(db, Settings(_env_file=None, provider="codex")).settings().provider == "claude"


def test_sem_linha_reler_env_pega_edicao(db):
    atual = {"provider": "codex"}
    m = ModelosEfetivos(db, Settings(_env_file=None), reler_env=lambda: Settings(_env_file=None, **atual))
    assert m.settings().provider == "codex"
    atual["provider"] = "claude"
    assert m.settings().provider == "claude"


def test_reler_env_nao_mexe_em_outros_campos(db):
    base = Settings(_env_file=None, image_provider="codex")
    m = ModelosEfetivos(db, base, reler_env=lambda: Settings(_env_file=None, image_provider="comfyui"))
    assert m.settings().image_provider == "codex"


def test_env_ilegivel_usa_a_base(db):
    def quebra():
        raise ValueError("env ruim")
    m = ModelosEfetivos(db, Settings(_env_file=None, provider="codex"), reler_env=quebra)
    assert m.settings().provider == "codex"


def test_banco_ilegivel_cai_no_env(db, monkeypatch):
    monkeypatch.setattr(ConfiguracaoModelosRepository, "ler", _levanta(sqlite3.OperationalError("locked")))
    m = ModelosEfetivos(db, Settings(_env_file=None, provider="codex"))
    assert m.settings().provider == "codex"
    assert m.producao() is None


def test_producao_so_com_linha(db):
    m = ModelosEfetivos(db, Settings(_env_file=None))
    assert m.producao() is None
    ConfiguracaoModelosRepository(db).gravar(_linha("producao", "claude", None))
    assert m.producao().provider == "claude"


def test_linha_corrompida_cai_no_env(db):
    ConfiguracaoModelosRepository(db).gravar(_linha("producao", "inexistente", None))
    m = ModelosEfetivos(db, Settings(_env_file=None, provider="codex"))
    assert m.settings().provider == "codex"
    assert m.producao() is None
