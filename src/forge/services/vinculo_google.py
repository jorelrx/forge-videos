"""Passo do canal do login único: consentimento do YouTube pelo cliente web do Studio.

Authorization code com PKCE, pelo mesmo callback já registrado para o login
(`/api/sessao/google/callback`); a tentativa diz se o código é de identidade ou
de canal. `access_type=offline` + `prompt=consent` garantem o refresh token. É
outra tela de consentimento, não o login de identidade: com conta de marca o
Google devolveria outra identidade se os dois fossem juntos.
"""

from __future__ import annotations

from urllib.parse import urlencode

import httpx

from forge.services.youtube import YouTubeAuthError, YouTubeClient
from forge.services.youtube_auth import AUTH_URL, ESCOPOS_CANAL, TOKEN_URL, cliente_web


class VinculoGoogle:
    def __init__(self, settings, *, client: httpx.Client | None = None):
        self.settings = settings
        self.client = client

    def _cliente(self):
        cliente = cliente_web(self.settings)
        if cliente is None:
            raise YouTubeAuthError("Cliente web do Studio não configurado")
        return cliente

    def url(self, callback: str, state: str, desafio: str) -> str:
        return AUTH_URL + "?" + urlencode({
            "response_type": "code",
            "client_id": self._cliente().client_id,
            "redirect_uri": callback,
            "scope": " ".join(ESCOPOS_CANAL),
            "code_challenge": desafio,
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "false",
            "state": state,
        })

    def trocar(self, callback: str, code: str, verificador: str) -> dict:
        """Tokens crus do Google; o chamador grava com `gravar_token`."""
        cliente = self._cliente()
        try:
            http = self.client or httpx.Client(timeout=20)
            try:
                resposta = http.post(TOKEN_URL, data={
                    "grant_type": "authorization_code", "code": code, "redirect_uri": callback,
                    "client_id": cliente.client_id, "client_secret": cliente.client_secret,
                    "code_verifier": verificador,
                })
            finally:
                if self.client is None:
                    http.close()
            resposta.raise_for_status()
            tokens = resposta.json()
            if not isinstance(tokens, dict):
                raise ValueError("resposta inesperada")
            return tokens
        except (httpx.HTTPError, ValueError):
            raise YouTubeAuthError("Falha ao trocar a autorização do Google") from None

    def identificar(self, access_token: str) -> dict:
        return YouTubeClient(lambda: access_token).meu_canal()


__all__ = ["VinculoGoogle"]
