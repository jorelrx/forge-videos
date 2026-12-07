import json

import httpx
import pytest
from fastapi.testclient import TestClient
from forge.api.app import ApiServices, create_app
from forge.infrastructure.config import Settings
from forge.repositories.connection import Database
from forge.repositories.schema import init_db
from forge.services.control_plane import ControlPlaneService
from forge.services.saude import StudioHealthService
from forge.services.studio_query import StudioQueryService

from .conftest import _fake_probes, autenticar


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch):
    def falha(*a, **k):
        raise httpx.ConnectError("sem rede")

    monkeypatch.setattr(httpx, "get", falha)


def _com_chaves(tmp_path, **extra):
    s = Settings(_env_file=None, studio_db_path=tmp_path / "forge.db",
                 studio_runs_dir=tmp_path / "runs", **extra)
    db = Database(s.studio_db_path)
    init_db(db)
    svc = ApiServices(settings=s, commands=ControlPlaneService(db), queries=StudioQueryService(db),
                      health=StudioHealthService(probes=_fake_probes()), git_commit="t", workflow_version=1)
    return autenticar(TestClient(create_app(svc)), svc)


def test_get_sem_linha_vem_do_env(client):
    corpo = client.get("/api/configuracao/modelos").json()
    assert corpo["producao"]["origem"] == "env" and "sk-" not in json.dumps(corpo)
    assert corpo["mente"]["origem"] == "env"
    assert corpo["opcoes"]["producao"]["chave_presente"] == {"anthropic": False, "openai": False}
    assert "lm-studio" in corpo["opcoes"]["producao"]["sugestoes"]
    assert corpo["opcoes"]["mente"]["providers"] == ["claude", "anthropic", "openai"]


def test_chave_presente_por_escopo(tmp_path):
    c = _com_chaves(tmp_path, api_key="sk-gen", provider="openai", anthropic_api_key="sk-a")
    o = c.get("/api/configuracao/modelos").json()["opcoes"]
    assert o["producao"]["chave_presente"] == {"anthropic": True, "openai": True}
    assert o["mente"]["chave_presente"] == {"anthropic": True, "openai": False}


def test_put_grava_e_get_reflete(client):
    r = client.put("/api/configuracao/modelos/producao", json={"provider": "claude", "modelo": None})
    assert r.status_code == 200 and r.json()["modelo"] == "claude-opus-5-5" and r.json()["origem"] == "tela"
    assert r.json()["modelo_salvo"] is None and r.json()["atualizado_por_nome"] == "pessoa"
    assert client.get("/api/configuracao/modelos").json()["producao"]["provider"] == "claude"


def test_put_chave_ausente(client):
    r = client.put("/api/configuracao/modelos/producao", json={"provider": "anthropic", "modelo": None})
    assert r.status_code == 409 and r.json()["error"]["code"] == "chave_ausente"
    assert "FORGE_ANTHROPIC_API_KEY" in r.json()["error"]["message"]


def test_put_mente_sem_preco(tmp_path):
    c = _com_chaves(tmp_path, openai_api_key="k")
    url = "/api/configuracao/modelos/mente"
    r = c.put(url, json={"provider": "openai", "modelo": "gpt-x"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "preco_obrigatorio"
    r = c.put(url, json={"provider": "openai", "modelo": None})
    assert r.status_code == 409 and r.json()["error"]["code"] == "modelo_obrigatorio"
    r = c.put(url, json={"provider": "openai", "modelo": "gpt-x",
                         "preco_entrada_usd_mtok": 1, "preco_saida_usd_mtok": 4})
    assert r.status_code == 200
    assert r.json()["preco_entrada_usd_mtok"] == 1 and r.json()["preco_da_tabela"] is False


@pytest.mark.parametrize("corpo", [
    {"provider": "lm-studio", "modelo": None},
    {"provider": "claude", "modelo": "   "},
    {"provider": "claude", "modelo": "x" * 201},
    {"provider": "claude", "modelo": None, "preco_entrada_usd_mtok": 1},
    {"provider": "claude", "modelo": None, "preco_entrada_usd_mtok": 0, "preco_saida_usd_mtok": 1},
])
def test_put_mente_422(client, corpo):
    assert client.put("/api/configuracao/modelos/mente", json=corpo).status_code == 422


def test_put_producao_com_preco_422(client):
    r = client.put("/api/configuracao/modelos/producao", json={
        "provider": "claude", "modelo": None, "preco_entrada_usd_mtok": 1, "preco_saida_usd_mtok": 2})
    assert r.status_code == 422


def test_delete_volta_ao_env(client):
    client.put("/api/configuracao/modelos/producao", json={"provider": "codex", "modelo": None})
    assert client.delete("/api/configuracao/modelos/producao").status_code == 204
    assert client.get("/api/configuracao/modelos").json()["producao"]["origem"] == "env"


def test_sem_login_401(api_factory, services):
    assert TestClient(api_factory(services)).get("/api/configuracao/modelos").status_code == 401
