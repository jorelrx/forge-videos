"""Login único: identidade e canal encadeados no mesmo callback, sem loopback."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from fastapi.testclient import TestClient

from forge.api.app import create_app
from forge.services.youtube_auth import ESCOPOS, ESCOPOS_CANAL, desafio_pkce

from .test_sessao_studio import OIDC

CALLBACK = "/api/sessao/google/callback"


class FakeVinculo:
    def __init__(self):
        self.canal = {"id": "UC1", "titulo": "Canal Um", "thumbnail": "https://img/1"}
        self.escopos = ESCOPOS_CANAL
        self.desafios = {}

    def url(self, callback, state, desafio):
        assert callback.endswith(CALLBACK)
        self.desafios[state] = desafio
        return "https://accounts.example/youtube?" + urlencode({"state": state})

    def trocar(self, callback, code, verificador):
        assert code == "ok" and desafio_pkce(verificador) in self.desafios.values()
        return {"access_token": "a", "refresh_token": "r", "expires_in": 3600,
                "scope": " ".join(self.escopos)}

    def identificar(self, access_token):
        assert access_token == "a"
        return self.canal


def montar(services, settings, tmp_path):
    settings = settings.model_copy(update={"youtube_canais_dir": tmp_path / "yt" / "canais"})
    vinculo = FakeVinculo()
    app = create_app(replace(services, settings=settings, oidc=OIDC(), vinculo=vinculo))
    return app, vinculo, settings


def cliente(app, settings):
    api = TestClient(app, base_url=settings.studio_public_origin, follow_redirects=False)
    api.headers["Origin"] = settings.studio_public_origin
    return api


def _state(resposta):
    return parse_qs(urlsplit(resposta.headers["location"]).query)["state"][0]


def entrar(api, retorno="/canais/A"):
    login = api.get("/api/sessao/google", params={"retorno": retorno})
    return api.get(CALLBACK, params={"state": _state(login), "code": "ok"})


def autorizar(api, resposta, **params):
    assert resposta.status_code == 302, resposta.text
    assert resposta.headers["location"].startswith("https://accounts.example/youtube?")
    return api.get(CALLBACK, params={"state": _state(resposta), **(params or {"code": "ok"})})


def credencial(services, canal="UC1"):
    with services.commands.db.connection() as conn:
        row = conn.execute("SELECT credencial, escopos FROM acesso_canais WHERE canal_id=?",
                           (canal,)).fetchone()
    return (Path(row[0]), row[1]) if row else None


def test_login_sem_canal_encadeia_passo_do_canal(services, settings, tmp_path):
    app, _, settings = montar(services, settings, tmp_path)
    api = cliente(app, settings)
    passo = entrar(api)
    # A sessão já existe enquanto o Google pede o canal: a recusa não desloga.
    assert api.get("/api/sessao").status_code == 200
    fim = autorizar(api, passo)
    assert fim.status_code == 303
    assert fim.headers["location"] == settings.studio_public_origin + "/canais/A?vinculo=ok"
    assert api.get("/api/canais").json() == {"ultimo_canal_id": "UC1", "canais": [
        {"id": "UC1", "titulo": "Canal Um", "thumbnail": "https://img/1", "conectado": True, "padrao": True}]}
    path, escopos = credencial(services)
    assert set(escopos.split()) == set(ESCOPOS_CANAL)
    assert json.loads(path.read_text())["cliente"] == "studio"
    assert list((path.parent / ".novos").iterdir()) == []


def test_login_com_canal_volta_ao_retorno(services, settings, tmp_path):
    app, _, settings = montar(services, settings, tmp_path)
    autorizar(primeira := cliente(app, settings), entrar(primeira))
    segunda = entrar(cliente(app, settings), "/canais/UC1")
    assert segunda.status_code == 303
    assert segunda.headers["location"] == settings.studio_public_origin + "/canais/UC1"


def test_reconexao_substitui_credencial(services, settings, tmp_path):
    app, _, settings = montar(services, settings, tmp_path)
    api = cliente(app, settings)
    autorizar(api, entrar(api))
    anterior, _ = credencial(services)
    inicio = api.get("/api/youtube/google", params={"canal": "UC1", "retorno": "/canais/UC1"})
    fim = autorizar(api, inicio)
    assert fim.headers["location"].endswith("/canais/UC1?vinculo=ok")
    atual, _ = credencial(services)
    assert atual != anterior and atual.is_file() and not anterior.exists()


def test_canal_diferente_preserva_anterior(services, settings, tmp_path):
    app, vinculo, settings = montar(services, settings, tmp_path)
    api = cliente(app, settings)
    autorizar(api, entrar(api))
    anterior = credencial(services)
    vinculo.canal = {"id": "UC2", "titulo": "Outro"}
    fim = autorizar(api, api.get("/api/youtube/google", params={"canal": "UC1"}))
    assert fim.headers["location"].endswith("/?vinculo=canal_diferente")
    assert credencial(services) == anterior and anterior[0].is_file()
    assert credencial(services, "UC2") is None


def test_escopo_negado_recusado(services, settings, tmp_path):
    app, vinculo, settings = montar(services, settings, tmp_path)
    api = cliente(app, settings)
    autorizar(api, entrar(api))
    anterior = credencial(services)
    vinculo.escopos = ESCOPOS  # a pessoa desmarcou leitura e indicadores no Google
    fim = autorizar(api, api.get("/api/youtube/google", params={"canal": "UC1"}))
    assert fim.headers["location"].endswith("vinculo=escopo")
    assert credencial(services) == anterior
    assert list((anterior[0].parent / ".novos").iterdir()) == []


def test_tentativa_de_outra_sessao_recusada(services, settings, tmp_path):
    from .conftest import autenticar
    app, _, settings = montar(services, settings, tmp_path)
    dono = cliente(app, settings)
    autorizar(dono, entrar(dono))
    inicio = dono.get("/api/youtube/google", params={"canal": "UC1"})
    intruso = autenticar(cliente(app, settings), services, conta="outra", canais=())
    intruso.cookies.set("forge_tentativa", dono.cookies.get("forge_tentativa"), path=CALLBACK)
    resposta = intruso.get(CALLBACK, params={"state": _state(inicio), "code": "ok"})
    assert resposta.headers["location"].endswith("vinculo=sessao")
    assert intruso.get("/api/canais").json()["canais"] == []
    # Tentativa de consumo único: o dono não a reaproveita depois.
    assert dono.get(CALLBACK, params={"state": _state(inicio), "code": "ok"}).status_code == 400


def test_recusa_no_google_volta_com_vinculo_recusado(services, settings, tmp_path):
    app, _, settings = montar(services, settings, tmp_path)
    api = cliente(app, settings)
    fim = autorizar(api, entrar(api), error="access_denied")
    assert fim.headers["location"].endswith("/canais/A?vinculo=recusado")
    assert api.get("/api/sessao").status_code == 200
    assert api.get("/api/canais").json()["canais"] == []


def test_retorno_com_query_recebe_vinculo(services, settings, tmp_path):
    app, _, settings = montar(services, settings, tmp_path)
    api = cliente(app, settings)
    fim = autorizar(api, entrar(api, "/canais/A?aba=b&vinculo=velho#topo"))
    assert fim.headers["location"] == (settings.studio_public_origin
                                       + "/canais/A?aba=b&vinculo=ok#topo")


def test_vincular_exige_sessao_e_canal_da_conta(services, settings, tmp_path):
    app, _, settings = montar(services, settings, tmp_path)
    api = cliente(app, settings)
    assert api.get("/api/youtube/google").status_code == 401
    autorizar(api, entrar(api))
    assert api.get("/api/youtube/google", params={"canal": "UC9"}).status_code == 404
    novo = api.get("/api/youtube/google", params={"retorno": "https://fora.example"})
    assert novo.status_code == 302
    # Retorno externo vira a raiz do Studio.
    assert autorizar(api, novo).headers["location"] == settings.studio_public_origin + "/?vinculo=ok"


def test_vincular_em_outro_host_redireciona_para_a_origem(services, settings, tmp_path):
    from .conftest import autenticar
    app, _, settings = montar(services, settings, tmp_path)
    api = autenticar(cliente(app, settings), services)
    resposta = api.get("/api/youtube/google", params={"retorno": "/x", "canal": "UC1"},
                       headers={"X-Forwarded-Host": "localhost:3100"})
    assert resposta.status_code == 307
    assert resposta.headers["location"] == (
        "http://127.0.0.1:3100/api/youtube/google?retorno=%2Fx&canal=UC1")


def test_desconexao_e_padrao(services, settings, tmp_path):
    app, _, settings = montar(services, settings, tmp_path)
    api = cliente(app, settings)
    autorizar(api, entrar(api))
    assert api.post("/api/youtube/channels/UC1/default").json()["ultimo_canal_id"] == "UC1"
    assert api.post("/api/youtube/channels/UC9/default").status_code == 404
    assert api.post("/api/youtube/channels/UC9/disconnect").status_code == 404
    assert api.post("/api/youtube/channels/UC1/disconnect").json()["canais"] == []
    assert api.post("/api/youtube/login").status_code in (404, 405)
