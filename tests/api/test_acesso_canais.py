from dataclasses import replace

from fastapi.testclient import TestClient

from forge.api.app import create_app

from .conftest import autenticar
from .test_youtube_conta import CLIENTE, concluir, montar


def test_isola_duas_tentativas_e_revogacao(services, settings, tmp_path):
    a, liberar, canais = montar(services, settings, tmp_path)
    canais.salvar_cliente(CLIENTE)
    b = autenticar(TestClient(a.app), services, conta="outra", canais=())
    primeira = a.post("/api/youtube/login").json()["tentativa_id"]
    segunda = b.post("/api/youtube/login").json()["tentativa_id"]
    assert primeira != segunda
    assert b.get("/api/youtube/login/" + primeira).status_code == 404
    assert b.get(liberar.retornos[primeira]).status_code == 404
    assert a.get(liberar.retornos[primeira]).status_code == 200
    assert a.post("/api/sessao/sair").status_code == 204
    assert concluir(b, segunda, liberar)["status"] == "concluido"
    assert a.app.state.tentativas_youtube[primeira].login.aguardar(3)
    autenticar(a, services, canais=())
    assert a.get("/api/canais").json()["canais"] == []
    assert len(b.get("/api/canais").json()["canais"]) == 1


def test_reconexao_exige_o_mesmo_canal_e_preserva_credencial(services, settings, tmp_path):
    api, liberar, canais = montar(services, settings, tmp_path)
    canais.salvar_cliente(CLIENTE)
    tentativa = api.post("/api/youtube/login").json()["tentativa_id"]
    assert concluir(api, tentativa, liberar)["status"] == "concluido"
    from forge.repositories.acesso_canais import AcessoCanais
    fachada = AcessoCanais(services.commands.db, "pessoa", canais.settings)
    snapshot = fachada.credenciais("UC1")
    canais._identificar = lambda cred: {"id": "UC2", "titulo": "Canal 2"}
    diferente = api.post("/api/youtube/login", json={"canal_id": "UC1", "analytics": True})
    assert concluir(api, diferente.json()["tentativa_id"], liberar)["status"] == "falhou"
    assert [c.id for c in fachada.listar()] == ["UC1"]
    api.post("/api/youtube/channels/UC1/disconnect")
    assert snapshot.disponivel()
    snapshot.liberar()
    assert not snapshot.path.exists()


def _revogar(fachada, canal_id):
    """O que `GoogleCredentials.access_token` grava quando o Google responde invalid_grant."""
    import json
    from pathlib import Path
    with fachada.db.connection() as conn:
        path = Path(conn.execute("SELECT credencial FROM acesso_canais WHERE canal_id=?",
                                 (canal_id,)).fetchone()[0])
    store = json.loads(path.read_text(encoding="utf-8"))
    store["revogado"] = True
    path.write_text(json.dumps(store), encoding="utf-8")


def test_credencial_revogada_aparece_desconectada(services, settings, tmp_path):
    api, liberar, canais = montar(services, settings, tmp_path)
    canais.salvar_cliente(CLIENTE)
    tentativa = api.post("/api/youtube/login").json()["tentativa_id"]
    assert concluir(api, tentativa, liberar)["status"] == "concluido"
    from forge.repositories.acesso_canais import AcessoCanais
    fachada = AcessoCanais(services.commands.db, "pessoa", canais.settings)
    _revogar(fachada, "UC1")
    # Com o arquivo ainda no disco, o painel dizia "conectado" e escondia o aviso de reconexão.
    assert api.get("/api/canais").json()["canais"][0]["conectado"] is False
    assert fachada.listar() == []


def test_reconectar_sem_analytics_pede_as_permissoes_ja_concedidas(services, settings, tmp_path):
    api, liberar, canais = montar(services, settings, tmp_path)
    canais.salvar_cliente(CLIENTE)
    primeira = api.post("/api/youtube/login").json()["tentativa_id"]
    assert concluir(api, primeira, liberar)["status"] == "concluido"
    com_analytics = api.post("/api/youtube/login", json={"canal_id": "UC1", "analytics": True})
    assert concluir(api, com_analytics.json()["tentativa_id"], liberar)["status"] == "concluido"
    from forge.repositories.acesso_canais import AcessoCanais
    fachada = AcessoCanais(services.commands.db, "pessoa", canais.settings)
    _revogar(fachada, "UC1")
    # O botão "Reconectar YouTube" do aviso geral, da Publicação e dos indicadores não
    # pede Analytics; a reconexão tem de pedir de novo tudo o que o vínculo já tinha.
    reconexao = api.post("/api/youtube/login", json={"canal_id": "UC1"})
    assert concluir(api, reconexao.json()["tentativa_id"], liberar)["status"] == "concluido"
    canal = api.get("/api/canais").json()["canais"][0]
    assert canal["conectado"] is True
    with fachada.db.connection() as conn:
        escopos = conn.execute("SELECT escopos FROM acesso_canais WHERE canal_id='UC1'").fetchone()[0]
    assert "https://www.googleapis.com/auth/yt-analytics.readonly" in escopos.split()


def test_canais_e_preferencia_sao_pessoais(services, settings, tmp_path):
    api, _, canais = montar(services, settings, tmp_path)
    # O índice legado da instalação nunca concede vínculo.
    canais.dir.mkdir(parents=True)
    (canais.dir / "canais.json").write_text('{"padrao":"A","canais":{"A":{"titulo":"Legado"}}}')
    (canais.dir / "A.json").write_text("{}")
    assert [c.id for c in canais.listar()] == ["A"]
    assert api.get("/api/canais").json()["canais"] == []
    a = autenticar(api, services, conta="um", canais=("A","B"))
    b = autenticar(TestClient(a.app), services, conta="dois", canais=("B",))
    assert a.put("/api/sessao/canal",json={"canal_id":"A"}).status_code == 204
    assert b.put("/api/sessao/canal",json={"canal_id":"A"}).status_code == 404
    assert b.get("/api/canais").json()["ultimo_canal_id"] is None
    assert a.get("/api/canais").json()["ultimo_canal_id"] == "A"
    assert a.post("/api/youtube/channels/A/disconnect").json()["ultimo_canal_id"] is None
    assert a.put("/api/sessao/canal",json={"canal_id":"A"}).status_code == 404


def test_vinculo_sem_analytics_aparece_desconectado(services, settings, tmp_path):
    import json
    from forge.repositories.acesso_canais import AcessoCanais
    from forge.services.youtube_auth import ESCOPOS, ESCOPOS_CANAL
    token = tmp_path / "token.json"
    token.write_text(json.dumps({"tokens": {"access_token": "a", "refresh_token": "r"}}), encoding="utf-8")
    api = autenticar(TestClient(create_app(replace(services, settings=settings))), services, canais=())
    with services.commands.db.transaction() as conn:
        conn.execute("""INSERT INTO acesso_canais(conta_id,canal_id,titulo,credencial,escopos)
                        VALUES('pessoa','UC1','Um',?,?), ('pessoa','UC2','Dois',?,?)""",
                     (str(token), " ".join(ESCOPOS), str(token), " ".join(ESCOPOS_CANAL)))
    # Vínculo antigo sem Analytics: o aviso do cabeçalho pede a reconexão, que traz tudo.
    assert {c["id"]: c["conectado"] for c in api.get("/api/canais").json()["canais"]} == {
        "UC1": False, "UC2": True}
    assert [c.id for c in AcessoCanais(services.commands.db, "pessoa", settings).listar()] == ["UC2"]
