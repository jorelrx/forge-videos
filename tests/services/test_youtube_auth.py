import json
import time
from urllib.parse import parse_qs

import httpx
import pytest


def cliente(path, tipo="installed"):
    path.write_text(json.dumps({tipo: {
        "client_id": "id.apps.googleusercontent.com",
        "client_secret": "segredo-cliente",
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
    }}), encoding="utf-8")
    return path


def salvar_token(path, access="acesso", refresh="refresh-secreto", expira=None):
    path.write_text(json.dumps({"tokens": {
        "access_token": access, "refresh_token": refresh,
        "expires_at": time.time() + 3600 if expira is None else expira,
    }}), encoding="utf-8")


def sem_rede(request):
    raise AssertionError("não devia chamar a rede")


def credenciais(tmp_path, handler=sem_rede):
    from forge.services.youtube_auth import GoogleCredentials
    return GoogleCredentials(
        tmp_path / "token.json", cliente(tmp_path / "client_secret.json"),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_token_valido_nao_usa_rede(tmp_path):
    auth = credenciais(tmp_path)
    salvar_token(tmp_path / "token.json")
    assert auth.access_token() == "acesso"
    assert auth.disponivel() is True


def test_sem_login_falha_com_acao_e_nao_cria_arquivo(tmp_path):
    from forge.services.youtube import YouTubeAuthError
    auth = credenciais(tmp_path)
    assert auth.disponivel() is False
    with pytest.raises(YouTubeAuthError, match="reconecte o canal"):
        auth.access_token()
    assert not (tmp_path / "token.json").exists()


def test_cliente_oauth_web_e_recusado(tmp_path):
    from forge.services.youtube import YouTubeAuthError
    from forge.services.youtube_auth import ler_cliente
    with pytest.raises(YouTubeAuthError, match="desktop"):
        ler_cliente(cliente(tmp_path / "c.json", tipo="web"))


def test_cliente_ausente_explica_onde_colocar(tmp_path):
    from forge.services.youtube import YouTubeAuthError
    from forge.services.youtube_auth import ler_cliente
    with pytest.raises(YouTubeAuthError, match="FORGE_YOUTUBE_CLIENT_SECRETS"):
        ler_cliente(tmp_path / "nada.json")


def test_token_vencido_renova_e_mantem_refresh(tmp_path):
    def renovar(request):
        form = parse_qs(request.content.decode())
        assert form["grant_type"] == ["refresh_token"]
        assert form["refresh_token"] == ["refresh-secreto"]
        assert form["client_secret"] == ["segredo-cliente"]
        # O Google não devolve refresh token novo na renovação.
        return httpx.Response(200, json={"access_token": "novo", "expires_in": 3599})

    auth = credenciais(tmp_path, renovar)
    salvar_token(tmp_path / "token.json", expira=time.time() - 10)
    assert auth.access_token() == "novo"
    gravado = json.loads((tmp_path / "token.json").read_text())["tokens"]
    assert gravado["refresh_token"] == "refresh-secreto"
    assert gravado["expires_at"] > time.time() + 3000


def test_refresh_revogado_pede_novo_login_sem_vazar_segredo(tmp_path):
    from forge.services.youtube import YouTubeAuthError

    def revogado(request):
        return httpx.Response(400, json={"error": "invalid_grant"})

    auth = credenciais(tmp_path, revogado)
    salvar_token(tmp_path / "token.json", expira=0)
    with pytest.raises(YouTubeAuthError, match="reconecte o canal") as erro:
        auth.access_token()
    assert "refresh-secreto" not in str(erro.value)


def _token_studio(path, expira=0):
    path.write_text(json.dumps({"cliente": "studio", "tokens": {
        "access_token": "velho", "refresh_token": "refresh-studio", "expires_at": expira}}),
        encoding="utf-8")


def test_token_studio_renova_com_cliente_web(tmp_path):
    from forge.services.youtube_auth import ClienteOAuth, GoogleCredentials

    def renovar(request):
        form = parse_qs(request.content.decode())
        assert form["client_id"] == ["web.apps.googleusercontent.com"]
        assert form["client_secret"] == ["segredo-web"]
        return httpx.Response(200, json={"access_token": "novo", "expires_in": 3599})

    _token_studio(tmp_path / "token.json")
    # Sem client_secret.json no disco: o vínculo do Studio não depende do cliente desktop.
    auth = GoogleCredentials(tmp_path / "token.json", tmp_path / "nada.json",
                             client=httpx.Client(transport=httpx.MockTransport(renovar)),
                             cliente_web=ClienteOAuth("web.apps.googleusercontent.com", "segredo-web"))
    assert auth.access_token() == "novo"
    assert json.loads((tmp_path / "token.json").read_text())["cliente"] == "studio"


def test_token_antigo_renova_com_cliente_desktop(tmp_path):
    from forge.services.youtube_auth import ClienteOAuth, GoogleCredentials

    def renovar(request):
        assert parse_qs(request.content.decode())["client_id"] == ["id.apps.googleusercontent.com"]
        return httpx.Response(200, json={"access_token": "novo", "expires_in": 3599})

    salvar_token(tmp_path / "token.json", expira=0)
    auth = GoogleCredentials(tmp_path / "token.json", cliente(tmp_path / "client_secret.json"),
                             client=httpx.Client(transport=httpx.MockTransport(renovar)),
                             cliente_web=ClienteOAuth("web.apps.googleusercontent.com", "segredo-web"))
    assert auth.access_token() == "novo"


def test_token_studio_sem_cliente_web_pede_reconexao(tmp_path):
    from forge.services.youtube import YouTubeAuthError
    from forge.services.youtube_auth import GoogleCredentials
    _token_studio(tmp_path / "token.json")
    auth = GoogleCredentials(tmp_path / "token.json", tmp_path / "nada.json",
                             client=httpx.Client(transport=httpx.MockTransport(sem_rede)))
    with pytest.raises(YouTubeAuthError, match="Cliente web do Studio"):
        auth.access_token()


def test_gravar_token_marca_cliente_studio(tmp_path):
    from forge.services.youtube import YouTubeAuthError
    from forge.services.youtube_auth import ESCOPOS_CANAL, gravar_token
    gravar_token(tmp_path / "t.json", {"access_token": "a", "refresh_token": "r", "expires_in": 3599,
                                       "id_token": "nao-guardar"}, ESCOPOS_CANAL)
    store = json.loads((tmp_path / "t.json").read_text())
    assert store["cliente"] == "studio"
    assert set(store["tokens"]["scope"].split()) == set(ESCOPOS_CANAL)
    assert store["tokens"]["expires_at"] > time.time() + 3000
    assert "id_token" not in store["tokens"]
    with pytest.raises(YouTubeAuthError):
        gravar_token(tmp_path / "u.json", {"access_token": "a"}, ESCOPOS_CANAL)
    assert not (tmp_path / "u.json").exists()


def test_cliente_web_exige_id_e_segredo():
    from pydantic import SecretStr
    from forge.infrastructure.config import Settings
    settings = Settings(_env_file=None)
    from forge.services.youtube_auth import cliente_web
    assert cliente_web(settings.model_copy(update={"studio_google_client_id": "x",
                                                   "studio_google_client_secret": SecretStr("")})) is None
    web = cliente_web(settings.model_copy(update={"studio_google_client_id": " x ",
                                                  "studio_google_client_secret": SecretStr("s")}))
    assert (web.client_id, web.client_secret) == ("x", "s")
