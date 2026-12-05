"""Rotas de experimentos da Mente do canal, com fonte falsa e sem rede."""
from __future__ import annotations

import json

import pytest

from forge.services.catalogo_canal import ANALYTICS, LEITURA
from forge.services.youtube import YouTubeAuthError, YouTubeQuotaError, YouTubeSessaoExpirada

CANAL = "UC1"
BASE = f"/api/canais/{CANAL}/mente"


class FonteVazia:
    def __init__(self, erro=None):
        self.erro = erro

    def catalogo(self):
        if self.erro:
            raise self.erro
        return []

    def janela(self, video_id, inicio, fim):
        return None

    def videos(self, ids):
        raise AssertionError("sem vídeos")


@pytest.fixture(autouse=True)
def _sem_coleta_real(monkeypatch):
    """A coleta de métricas roda em fundo e nunca pode ir à rede nestes testes."""
    monkeypatch.setattr("forge.services.coleta_metricas.coletar", lambda *a, **k: {"videos": 0})
    monkeypatch.setattr("forge.services.mente_canal_experimentos.ExperimentosMente.completar_formatos",
                        lambda *a, **k: 0)


def _codigo(r):
    return r.json()["error"]["code"]


def _versoes(client):
    return client.get(BASE + "/experimentos").json()["versoes"]


def _conectar(services, tmp_path, escopos):
    token = tmp_path / "credencial-local"
    token.write_text(json.dumps({"tokens": {"access_token": "t", "refresh_token": "t",
                                            "scope": " ".join(escopos)}}))
    with services.commands.db.transaction() as conn:
        conn.execute("UPDATE acesso_canais SET escopos=?,credencial=? WHERE canal_id=?",
                     (" ".join(escopos), str(token), CANAL))


def test_get_experimentos_lista_embutidos_como_experimental(client):
    r = client.get(BASE + "/experimentos")
    assert r.status_code == 200
    embutidos = [v for v in r.json()["versoes"] if v["origem"] == "embutido"]
    assert len(embutidos) == 3
    assert {v["estado"] for v in embutidos} == {"experimental"}


def test_aprovar_e_rebaixar_registram_evento_com_conta(api_factory, services):
    from fastapi.testclient import TestClient

    from .conftest import autenticar

    client = autenticar(TestClient(api_factory(services)), services, conta="ana-revisora")
    v = _versoes(client)[0]
    url = f"{BASE}/experimentos/{v['fluxo_id']}/{v['versao']}"
    r = client.post(url + "/aprovar", json={"motivo": "  ganhou  "})
    assert r.status_code == 200, r.text
    assert r.json()["estado"] == "aprovado"
    r = client.post(url + "/rebaixar", json={"motivo": "  piorou  "})
    assert r.status_code == 200, r.text
    assert r.json()["estado"] == "rebaixado"
    assert r.json()["motivo"] == "piorou"

    eventos = {e["acao"]: e for e in client.get(BASE + "/eventos").json()["eventos"]}
    for acao, motivo in (("fluxo_aprovado", "ganhou"), ("fluxo_rebaixado", "piorou")):
        assert eventos[acao]["conta_id"] == "ana-revisora"
        assert json.loads(eventos[acao]["detalhe"]) == {
            "fluxo_id": v["fluxo_id"], "versao": v["versao"], "motivo": motivo}


def test_aprovar_com_motivo_em_branco_grava_sem_motivo(client):
    v = _versoes(client)[0]
    r = client.post(f"{BASE}/experimentos/{v['fluxo_id']}/{v['versao']}/aprovar", json={"motivo": "   "})
    assert r.status_code == 200, r.text
    assert r.json()["motivo"] is None


def test_rebaixar_sem_motivo_422(client):
    v = _versoes(client)[0]
    url = f"{BASE}/experimentos/{v['fluxo_id']}/{v['versao']}/rebaixar"
    assert client.post(url, json={}).status_code == 422
    assert client.post(url, json={"motivo": "   "}).status_code == 422
    assert client.post(url, json={"motivo": "x" * 501}).status_code == 422


def test_transicao_invalida_409(client):
    v = _versoes(client)[0]
    url = f"{BASE}/experimentos/{v['fluxo_id']}/{v['versao']}"
    assert client.post(url + "/aprovar").status_code == 200
    r = client.post(url + "/aprovar")
    assert r.status_code == 409
    assert _codigo(r) == "transicao_invalida"


def test_versao_desconhecida_404(client):
    v = _versoes(client)[0]
    r = client.post(f"{BASE}/experimentos/{v['fluxo_id']}/{'0' * 12}/aprovar")
    assert r.status_code == 404


def test_versao_malformada_422(client):
    v = _versoes(client)[0]
    assert client.post(f"{BASE}/experimentos/{v['fluxo_id']}/XYZ/aprovar").status_code == 422
    assert client.post(f"{BASE}/experimentos/Fluxo_Mau/{'0' * 12}/aprovar").status_code == 422


def test_atualizar_sem_credencial_409_reconectar(client):
    r = client.post(BASE + "/experimentos/atualizar")
    assert r.status_code == 409
    assert _codigo(r) == "reconectar"


def test_atualizar_com_fonte_falsa(client, services, tmp_path, monkeypatch):
    _conectar(services, tmp_path, [LEITURA, ANALYTICS])
    monkeypatch.setattr("forge.api.routes.mente_canal_experimentos.fonte_real", lambda ctx: FonteVazia())
    r = client.post(BASE + "/experimentos/atualizar")
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"lidas", "gravadas", "pendentes", "unidades", "coleta_metricas"}


def test_atualizar_sem_escopo_de_analytics_409(client, services, tmp_path):
    _conectar(services, tmp_path, [LEITURA])
    assert _codigo(client.post(BASE + "/experimentos/atualizar")) == "reconectar"


@pytest.mark.parametrize("erro,status,codigo", [
    (YouTubeAuthError("recusada"), 409, "reconectar"),
    (YouTubeSessaoExpirada("expirou"), 409, "reconectar"),
    (YouTubeQuotaError("cota"), 429, "cota_youtube"),
])
def test_atualizar_erros_do_youtube(client, services, tmp_path, monkeypatch, erro, status, codigo):
    _conectar(services, tmp_path, [LEITURA, ANALYTICS])
    monkeypatch.setattr("forge.api.routes.mente_canal_experimentos.fonte_real",
                        lambda ctx: FonteVazia(erro))
    r = client.post(BASE + "/experimentos/atualizar")
    assert (r.status_code, _codigo(r)) == (status, codigo)


def test_atualizar_agenda_a_coleta_de_metricas_sem_chamar_o_analytics(
        client, services, tmp_path, monkeypatch):
    from fastapi import BackgroundTasks

    guardadas = []
    monkeypatch.setattr(BackgroundTasks, "add_task", lambda self, f, *a, **k: guardadas.append(f))
    chamadas = []
    monkeypatch.setattr("forge.services.coleta_metricas.coletar",
                        lambda *a, **k: chamadas.append(a) or {"videos": 0})
    _conectar(services, tmp_path, [LEITURA, ANALYTICS])
    monkeypatch.setattr("forge.api.routes.mente_canal_experimentos.fonte_real", lambda ctx: FonteVazia())
    r = client.post(BASE + "/experimentos/atualizar")
    assert r.status_code == 200, r.text
    assert r.json()["coleta_metricas"] == {"estado": "sincronizando", "lida_em": None}
    assert chamadas == [] and len(guardadas) == 1  # a requisição não esperou a coleta
    guardadas[0]()
    assert len(chamadas) == 1


def test_escrita_exige_origem_do_studio(client):
    v = _versoes(client)[0]
    del client.headers["Origin"]
    assert client.post(f"{BASE}/experimentos/{v['fluxo_id']}/{v['versao']}/aprovar").status_code == 403
    assert client.post(BASE + "/experimentos/atualizar").status_code == 403


def test_canal_alheio_404(client):
    assert client.get("/api/canais/UCX/mente/experimentos").status_code == 404


def test_put_alvo(client):
    versoes = _versoes(client)
    comentarios = next(v for v in versoes if v["fluxo_id"] == "comentarios")
    assert comentarios["metrica_alvo"] is None
    assert comentarios["metrica_alvo_efetiva"] == "comentarios_mil"
    url = f"{BASE}/experimentos/comentarios/{comentarios['versao']}/alvo"
    r = client.put(url, json={"metrica_alvo": "views_d7"})
    assert r.status_code == 200, r.text
    assert r.json() == {"fluxo_id": "comentarios", "versao": comentarios["versao"],
                        "metrica_alvo": "views_d7", "metrica_alvo_efetiva": "views_d7"}
    r = client.put(url, json={"metrica_alvo": None})
    assert r.status_code == 200 and r.json()["metrica_alvo_efetiva"] == "comentarios_mil"
    r = client.put(f"{BASE}/experimentos/comentarios/{'0' * 12}/alvo", json={"metrica_alvo": None})
    assert r.status_code == 404 and _codigo(r) == "versao_nao_encontrada"
    assert client.put(url, json={"metrica_alvo": "outra"}).status_code == 422
