import json
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from forge.api.app import create_app
from forge.repositories.acesso_canais import AcessoCanais

from .conftest import autenticar
from .test_youtube_conta import autorizar, cliente, credencial, entrar, montar


def test_isola_contas_e_sair_no_meio_invalida_o_vinculo(services, settings, tmp_path):
    app, _, settings = montar(services, settings, tmp_path)
    a = cliente(app, settings)
    passo = entrar(a)
    assert a.post("/api/sessao/sair").status_code == 204
    # A tentativa era da sessão que saiu: o callback não acha pessoa e não grava nada.
    assert autorizar(a, passo).headers["location"].endswith("vinculo=sessao")
    b = cliente(app, settings)
    autorizar(b, entrar(b))
    with services.commands.db.connection() as conn:
        assert [tuple(r) for r in conn.execute("SELECT conta_id, canal_id FROM acesso_canais")] == [
            ("pessoa", "UC1")]
    outra = autenticar(cliente(app, settings), services, conta="outra", canais=())
    assert outra.get("/api/canais").json()["canais"] == []


def test_desconexao_preserva_snapshot_do_upload(services, settings, tmp_path):
    app, _, settings = montar(services, settings, tmp_path)
    api = cliente(app, settings)
    autorizar(api, entrar(api))
    fachada = AcessoCanais(services.commands.db, "pessoa", settings)
    snapshot = fachada.credenciais("UC1")
    api.post("/api/youtube/channels/UC1/disconnect")
    assert snapshot.disponivel()
    snapshot.liberar()
    assert not snapshot.path.exists()


def test_refresh_recusado_na_copia_do_upload_marca_o_vinculo_vivo(services, settings, tmp_path):
    import httpx
    from forge.services.youtube import YouTubeAuthError
    from forge.services.youtube_auth import ClienteOAuth
    app, _, settings = montar(services, settings, tmp_path)
    api = cliente(app, settings)
    autorizar(api, entrar(api))
    copia = AcessoCanais(services.commands.db, "pessoa", settings).credenciais("UC1")
    store = json.loads(copia.path.read_text())
    store["tokens"]["expires_at"] = 0
    copia.path.write_text(json.dumps(store))
    copia.cliente_web = ClienteOAuth("web", "s")
    copia.client = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(400, json={"error": "invalid_grant"})))
    try:
        copia.access_token()
        raise AssertionError("refresh devia falhar")
    except YouTubeAuthError:
        pass
    # O aviso do cabeçalho aparece já na falha da publicação, não só na próxima leitura.
    assert api.get("/api/canais").json()["canais"][0]["conectado"] is False
    copia.liberar()


def _revogar(services, canal_id):
    """O que `GoogleCredentials.access_token` grava quando o Google responde invalid_grant."""
    path, _ = credencial(services, canal_id)
    store = json.loads(path.read_text(encoding="utf-8"))
    store["revogado"] = True
    path.write_text(json.dumps(store), encoding="utf-8")


def test_credencial_revogada_aparece_desconectada(services, settings, tmp_path):
    app, _, settings = montar(services, settings, tmp_path)
    api = cliente(app, settings)
    autorizar(api, entrar(api))
    _revogar(services, "UC1")
    # Com o arquivo ainda no disco, o painel dizia "conectado" e escondia o aviso de reconexão.
    assert api.get("/api/canais").json()["canais"][0]["conectado"] is False
    assert AcessoCanais(services.commands.db, "pessoa", settings).listar() == []
    # Reconectar pelo aviso devolve o canal.
    autorizar(api, api.get("/api/youtube/google", params={"canal": "UC1"}))
    assert api.get("/api/canais").json()["canais"][0]["conectado"] is True


def test_canais_e_preferencia_sao_pessoais(services, settings, tmp_path):
    api = autenticar(TestClient(create_app(replace(services, settings=settings))), services, canais=())
    # O índice legado da instalação nunca concede vínculo.
    legado = Path(settings.youtube_canais_dir)
    legado.mkdir(parents=True, exist_ok=True)
    (legado / "canais.json").write_text('{"padrao":"A","canais":{"A":{"titulo":"Legado"}}}')
    (legado / "A.json").write_text("{}")
    assert api.get("/api/canais").json()["canais"] == []
    a = autenticar(api, services, conta="um", canais=("A", "B"))
    b = autenticar(TestClient(a.app), services, conta="dois", canais=("B",))
    assert a.put("/api/sessao/canal", json={"canal_id": "A"}).status_code == 204
    assert b.put("/api/sessao/canal", json={"canal_id": "A"}).status_code == 404
    assert b.get("/api/canais").json()["ultimo_canal_id"] is None
    assert a.get("/api/canais").json()["ultimo_canal_id"] == "A"
    assert a.post("/api/youtube/channels/A/disconnect").json()["ultimo_canal_id"] is None
    assert a.put("/api/sessao/canal", json={"canal_id": "A"}).status_code == 404


def test_vinculo_sem_analytics_aparece_desconectado(services, settings, tmp_path):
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
