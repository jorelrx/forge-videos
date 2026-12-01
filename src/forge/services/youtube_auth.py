"""Credencial Google de um canal do YouTube.

O vínculo nasce no Studio, pelo cliente web (`FORGE_STUDIO_GOOGLE_CLIENT_ID`),
no mesmo callback do login; o arquivo do token grava `"cliente": "studio"` e a
renovação usa esse cliente. Vínculos anteriores, feitos pelo cliente desktop
(`client_secret.json`) em loopback, não têm o campo e seguem renovando por ele
até a próxima reconexão. Gravação atômica sob `FileLock`; nenhum token ou
código em log.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import tempfile
import time
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path

import httpx
from filelock import FileLock

from forge.services.youtube import YouTubeAuthError, YouTubeError

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ESCOPOS = (
    "https://www.googleapis.com/auth/youtube.upload",
    # Legenda (captions.insert) não aceita só o escopo de upload.
    "https://www.googleapis.com/auth/youtube.force-ssl",
)
# O vínculo pede sempre tudo: escopos diferentes por botão faziam a reconexão
# perder permissão e ser recusada.
ESCOPOS_CANAL = (
    *ESCOPOS,
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
)
CLIENTE_STUDIO = "studio"
_LOGIN = "Conexão do YouTube ausente ou expirada; reconecte o canal pelo aviso no topo do Studio"


@dataclass(frozen=True)
class ClienteOAuth:
    client_id: str
    client_secret: str = ""

    def __repr__(self) -> str:  # o segredo não vai para log nem traceback
        return f"ClienteOAuth(client_id={self.client_id!r})"


def ler_cliente(path: Path) -> ClienteOAuth:
    """Lê o JSON de cliente OAuth baixado do Google Cloud (tipo desktop)."""
    try:
        dados = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as erro:
        raise YouTubeAuthError(
            f"Cliente OAuth do Google não encontrado em {path}; baixe o JSON do "
            "cliente desktop no Google Cloud e aponte FORGE_YOUTUBE_CLIENT_SECRETS para ele"
        ) from erro
    instalado = dados.get("installed") if isinstance(dados, dict) else None
    if not isinstance(instalado, dict):
        raise YouTubeAuthError(
            "Cliente OAuth precisa ser do tipo desktop (chave 'installed'); "
            "crie um cliente 'App para computador' no Google Cloud"
        )
    client_id = instalado.get("client_id")
    if not isinstance(client_id, str) or not client_id.strip():
        raise YouTubeAuthError("Cliente OAuth sem client_id; baixe o JSON de novo")
    segredo = instalado.get("client_secret")
    return ClienteOAuth(client_id.strip(), segredo.strip() if isinstance(segredo, str) else "")


def cliente_web(settings) -> ClienteOAuth | None:
    """Cliente web do Studio, ou None se faltar o id ou o segredo."""
    client_id = (settings.studio_google_client_id or "").strip()
    segredo = settings.studio_google_client_secret.get_secret_value().strip()
    return ClienteOAuth(client_id, segredo) if client_id and segredo else None


def desafio_pkce(verificador: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verificador.encode()).digest()).decode().rstrip("=")


def _gravar_atomico(path: Path, store: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, nome = tempfile.mkstemp(prefix=".oauth-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as saida:
            json.dump(store, saida, ensure_ascii=False)
            saida.flush()
            os.fsync(saida.fileno())
        os.chmod(nome, 0o600)
        os.replace(nome, path)
    finally:
        Path(nome).unlink(missing_ok=True)


def gravar_token(path: Path, tokens: dict, escopos_pedidos) -> None:
    """Grava o token recém-trocado pelo cliente web do Studio."""
    if not all(isinstance(tokens.get(k), str) and tokens[k].strip()
               for k in ("access_token", "refresh_token")):
        raise YouTubeAuthError("O Google não devolveu um token renovável")
    tokens = {k: tokens[k] for k in ("access_token", "refresh_token", "scope", "expires_in")
              if k in tokens}
    # RFC 6749: scope omitido na resposta significa os mesmos escopos pedidos.
    tokens.setdefault("scope", " ".join(escopos_pedidos))
    if isinstance(tokens.get("expires_in"), (int, float)):
        tokens["expires_at"] = time.time() + tokens.pop("expires_in")
    _gravar_atomico(Path(path), {"cliente": CLIENTE_STUDIO, "tokens": tokens, "ultimo_login":
                                 time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})


class GoogleCredentials:
    def __init__(self, token_path: Path, client_secrets_path: Path, *,
                 client: httpx.Client | None = None, cliente_web: ClienteOAuth | None = None):
        self.path = Path(token_path)
        self.client_secrets_path = Path(client_secrets_path)
        self.client = client
        self.cliente_web = cliente_web
        # Cópia de upload (`AcessoCanais.credenciais`): o Google recusar o refresh nela
        # precisa marcar também o vínculo vivo, senão o painel segue dizendo "conectado".
        self.ao_revogar = None

    def marcar_revogado(self) -> None:
        """Grava `revogado` sem rede; arquivo ausente ou ilegível fica como está."""
        if not self.path.is_file():
            return
        with FileLock(str(self.path) + ".lock", timeout=30):
            try:
                store = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return
            if isinstance(store, dict) and not store.get("revogado"):
                store["revogado"] = True
                self._gravar(store)

    def _http(self):
        return nullcontext(self.client) if self.client is not None else httpx.Client(timeout=20)

    def _ler(self) -> dict:
        try:
            store = json.loads(self.path.read_text(encoding="utf-8"))
            tokens = store["tokens"]
            if store.get("revogado"):
                raise ValueError("credencial revogada")
            if not all(isinstance(tokens.get(k), str) and tokens[k].strip()
                       for k in ("access_token", "refresh_token")):
                raise ValueError("tokens ausentes")
            return store
        except (OSError, ValueError, KeyError, TypeError) as erro:
            raise YouTubeAuthError(_LOGIN) from erro

    def _gravar(self, store: dict) -> None:
        _gravar_atomico(self.path, store)

    def _cliente(self, store: dict) -> ClienteOAuth:
        if store.get("cliente") == CLIENTE_STUDIO:
            if self.cliente_web is None:
                raise YouTubeAuthError("Cliente web do Studio não configurado; " + _LOGIN)
            return self.cliente_web
        return ler_cliente(self.client_secrets_path)

    def escopos(self) -> set[str]:
        return set(self._ler()["tokens"].get("scope", "").split())

    def disponivel(self) -> bool:
        """Há login gravado. Sem rede: não prova que o refresh ainda vale."""
        try:
            self._ler()
            return True
        except YouTubeAuthError:
            return False

    def access_token(self) -> str:
        self._ler()  # sem login, não cria pasta nem lock
        with FileLock(str(self.path) + ".lock", timeout=30):
            store = self._ler()
            tokens = store["tokens"]
            expira = tokens.get("expires_at", 0)
            if isinstance(expira, (int, float)) and expira > time.time() + 120:
                return tokens["access_token"].strip()
            cliente = self._cliente(store)
            try:
                with self._http() as http:
                    resposta = http.post(TOKEN_URL, data={
                        "grant_type": "refresh_token",
                        "refresh_token": tokens["refresh_token"],
                        "client_id": cliente.client_id,
                        "client_secret": cliente.client_secret,
                    })
                resposta.raise_for_status()
                novo = resposta.json()
                token = novo["access_token"]
                if not isinstance(token, str) or not token.strip():
                    raise ValueError("access token ausente")
            except httpx.HTTPStatusError as erro:
                try:
                    motivo = erro.response.json().get("error")
                except (ValueError, AttributeError):
                    motivo = None
                if motivo == "invalid_grant":
                    store["revogado"] = True
                    self._gravar(store)
                    if self.ao_revogar is not None:
                        self.ao_revogar()
                    raise YouTubeAuthError(_LOGIN) from None
                raise YouTubeError("Renovação indisponível no Google", status=erro.response.status_code) from None
            except (httpx.RequestError, ValueError, KeyError, TypeError):
                raise YouTubeError("Falha temporária na renovação do Google") from None
            tokens["access_token"] = token.strip()
            if isinstance(novo.get("scope"), str):
                tokens["scope"] = novo["scope"]
            if isinstance(novo.get("refresh_token"), str) and novo["refresh_token"].strip():
                tokens["refresh_token"] = novo["refresh_token"].strip()
            if isinstance(novo.get("expires_in"), (int, float)):
                tokens["expires_at"] = time.time() + novo["expires_in"]
            self._gravar(store)
            return tokens["access_token"]


def credenciais_google(path: Path, settings, **kwargs) -> GoogleCredentials:
    """A única forma de abrir uma credencial de canal fora deste módulo."""
    return GoogleCredentials(Path(path), settings.youtube_client_secrets,
                             cliente_web=cliente_web(settings), **kwargs)


__all__ = ["CLIENTE_STUDIO", "ESCOPOS", "ESCOPOS_CANAL", "ClienteOAuth", "GoogleCredentials",
           "cliente_web", "credenciais_google", "desafio_pkce", "gravar_token", "ler_cliente"]
