"""Identidade Google e sessões opacas do Studio."""
import hashlib
import secrets
import time

from authlib.integrations.starlette_client import OAuth

DURACAO = 7 * 86400
TENTATIVA = 600


def digest(valor: str) -> str:
    return hashlib.sha256(valor.encode()).hexdigest()


class GoogleOIDC:
    def __init__(self, settings):
        self.cliente = OAuth().register(
            "google", client_id=settings.studio_google_client_id,
            client_secret=settings.studio_google_client_secret.get_secret_value(),
            server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
            client_kwargs={"scope": "openid profile"},
        )

    async def iniciar(self, callback, state, nonce):
        if not self.cliente.client_id or not self.cliente.client_secret:
            raise ValueError("Cliente web ausente")
        dados = await self.cliente.create_authorization_url(callback, state=state, nonce=nonce)
        return dados["url"]

    async def identificar(self, callback, code, nonce):
        token = await self.cliente.fetch_access_token(redirect_uri=callback, code=code)
        return await self.cliente.parse_id_token(
            token, nonce, claims_options={
                "iss": {"essential": True, "value": "https://accounts.google.com"},
                "aud": {"essential": True, "value": self.cliente.client_id},
            },
        )


class SessaoStudio:
    def __init__(self, db):
        self.db = db

    def _inserir(self, retorno, *, nonce="", tipo="sessao", canal=None, verificador=None, sessao=None):
        state, navegador = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with self.db.transaction(immediate=True) as conn:
            conn.execute("DELETE FROM tentativas_oidc WHERE expira<=?", (time.time(),))
            conn.execute("""INSERT INTO tentativas_oidc
                (state,navegador,nonce,retorno,expira,tipo,canal,verificador,sessao)
                VALUES(?,?,?,?,?,?,?,?,?)""",
                (digest(state), digest(navegador), nonce, retorno, time.time() + TENTATIVA,
                 tipo, canal, verificador, sessao))
        return state, navegador

    def tentar(self, retorno):
        nonce = secrets.token_urlsafe(32)
        state, navegador = self._inserir(retorno, nonce=nonce)
        return state, navegador, nonce

    def tentar_canal(self, retorno, sessao_digest, canal=None):
        """Tentativa do passo do canal: presa à sessão que a pediu, com o PKCE."""
        verificador = secrets.token_urlsafe(64)
        state, navegador = self._inserir(retorno, tipo="canal", canal=canal,
                                         verificador=verificador, sessao=sessao_digest)
        return state, navegador, verificador

    def consumir(self, state, navegador):
        with self.db.transaction(immediate=True) as conn:
            return conn.execute("""DELETE FROM tentativas_oidc
                WHERE state=? AND navegador=? AND expira>?
                RETURNING tipo,nonce,retorno,canal,verificador,sessao""",
                (digest(state), digest(navegador), time.time())).fetchone()

    def criar(self, conta_id, nome, avatar=None, *, anterior=""):
        chave = secrets.token_urlsafe(32)
        with self.db.transaction(immediate=True) as conn:
            # Sessões vencidas há mais de um dia só ocupam a tabela.
            conn.execute("DELETE FROM sessoes WHERE expira<?", (time.time() - 86400,))
            conn.execute("""INSERT INTO contas(id,nome,avatar) VALUES(?,?,?)
                ON CONFLICT(id) DO UPDATE SET nome=excluded.nome, avatar=excluded.avatar""",
                (conta_id, nome, avatar))
            conn.execute("UPDATE sessoes SET revogada=1 WHERE digest=?", (digest(anterior),))
            conn.execute("INSERT INTO sessoes(digest,conta_id,expira) VALUES(?,?,?)",
                         (digest(chave), conta_id, time.time() + DURACAO))
        return chave

    def pessoa(self, chave):
        with self.db.connection() as conn:
            row = conn.execute("""SELECT c.id,c.nome,c.avatar FROM sessoes s
                JOIN contas c ON c.id=s.conta_id WHERE digest=? AND expira>? AND revogada=0""",
                (digest(chave), time.time())).fetchone()
            return dict(row) if row else None

    def sair(self, chave):
        with self.db.transaction(immediate=True) as conn:
            conn.execute("UPDATE sessoes SET revogada=1 WHERE digest=?", (digest(chave),))
