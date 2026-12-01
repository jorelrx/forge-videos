"""Canais do YouTube da conta e o passo do canal do login único.

O vínculo nasce no callback do login (`/api/sessao/google/callback`), pelo
cliente web do Studio, numa aba só: sem loopback e sem sondagem. Este módulo
inicia o passo (`GET /api/youtube/google`, ou encadeado ao login) e o conclui
quando o callback recebe uma tentativa do tipo `canal`.
"""
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from forge.api.routes.sessao import (
    CALLBACK, COOKIE, COOKIE_LOGIN, Selecao, _cookie, _retorno_interno, conta_atual,
    exigir_canal, selecionar,
)
from forge.infrastructure.logging import get_logger
from forge.repositories.acesso_canais import AcessoCanais
from forge.services.sessao_studio import TENTATIVA, digest
from forge.services.youtube import YouTubeError
from forge.services.youtube_auth import ESCOPOS_CANAL, credenciais_google, desafio_pkce, gravar_token
from forge.services.youtube_canais import canal_de

youtube_router = APIRouter()
log = get_logger(__name__)


def canais_da_conta(request: Request):
    services = request.app.state.services
    return AcessoCanais(services.commands.db, conta_atual(request), services.settings)


@youtube_router.get("/canais")
@youtube_router.get("/youtube")
def get_youtube(request: Request):
    return canais_da_conta(request).painel()


def _com_vinculo(origem: str, retorno: str, codigo: str) -> RedirectResponse:
    partes = urlsplit(retorno)
    consulta = [(k, v) for k, v in parse_qsl(partes.query, keep_blank_values=True) if k != "vinculo"]
    consulta.append(("vinculo", codigo))
    destino = urlunsplit(("", "", partes.path, urlencode(consulta), partes.fragment))
    return RedirectResponse(origem + destino, 303)


def iniciar_vinculo(request: Request, retorno: str, sessao_digest: str,
                    canal: str | None = None) -> RedirectResponse:
    """Cria a tentativa `canal` presa à sessão e manda o navegador ao Google."""
    origem = request.app.state.services.settings.studio_public_origin
    state, navegador, verificador = request.app.state.sessoes.tentar_canal(
        retorno, sessao_digest, canal)
    try:
        destino = request.app.state.vinculo.url(origem + CALLBACK, state, desafio_pkce(verificador))
    except YouTubeError:
        raise HTTPException(503, "Vínculo do YouTube indisponível. Verifique o cliente web do Studio.") from None
    resposta = RedirectResponse(destino, 302)
    _cookie(resposta, origem, COOKIE_LOGIN, navegador, TENTATIVA, CALLBACK)
    return resposta


@youtube_router.get("/youtube/google")
def vincular_canal(request: Request, retorno: str = "/", canal: str | None = None):
    origem = request.app.state.services.settings.studio_public_origin
    retorno = _retorno_interno(retorno)
    host = request.headers.get("x-forwarded-host") or request.url.netloc
    # O cookie de tentativa precisa ser emitido no mesmo endereço do callback.
    if host.lower() != urlsplit(origem).netloc.lower():
        consulta = urlencode({"retorno": retorno, **({"canal": canal} if canal else {})})
        return RedirectResponse(f"{origem}/api/youtube/google?{consulta}", status_code=307)
    if canal:
        exigir_canal(request, canal)
    return iniciar_vinculo(request, retorno, digest(request.cookies[COOKIE]), canal)


class _Recusa(Exception):
    def __init__(self, codigo: str, motivo: str):
        super().__init__(motivo)
        self.codigo = codigo


async def concluir_vinculo(request: Request, tentativa) -> RedirectResponse:
    """Callback de uma tentativa `canal`: troca o código e grava o vínculo."""
    services = request.app.state.services
    settings = services.settings
    origem = settings.studio_public_origin
    retorno = tentativa["retorno"]
    chave = request.cookies.get(COOKIE, "")
    pessoa = request.app.state.sessoes.pessoa(chave) if chave else None
    if (pessoa is None or not tentativa["sessao"]
            or not secrets.compare_digest(digest(chave), tentativa["sessao"])):
        # Nada é trocado nem gravado; quem trocou de sessão no meio (login em outra aba)
        # volta ao Studio com o aviso, em vez de uma página de erro crua.
        log.warning("youtube_vinculo_falhou", motivo="sessao_diferente")
        return _com_vinculo(origem, retorno, "sessao")
    params = request.query_params
    if params.get("error") == "access_denied":
        log.info("youtube_vinculo_falhou", motivo="recusado")
        return _com_vinculo(origem, retorno, "recusado")
    if "error" in params or len(params.getlist("code")) != 1:
        log.warning("youtube_vinculo_falhou", motivo="sem_codigo")
        return _com_vinculo(origem, retorno, "falhou")
    pendentes = Path(settings.youtube_canais_dir).resolve() / "vinculos" / ".novos"
    pendentes.mkdir(parents=True, exist_ok=True)
    temporario = pendentes / f"{secrets.token_hex(16)}.json"
    esperado = tentativa["canal"]
    try:
        tokens = await run_in_threadpool(request.app.state.vinculo.trocar, origem + CALLBACK,
                                         params["code"], tentativa["verificador"])
        gravar_token(temporario, tokens, ESCOPOS_CANAL)
        concedidos = credenciais_google(temporario, settings).escopos()
        if not set(ESCOPOS_CANAL) <= concedidos:
            raise _Recusa("escopo", "permissões incompletas")
        canal = canal_de(await run_in_threadpool(request.app.state.vinculo.identificar,
                                                 tokens["access_token"]))
        if esperado and canal.id != esperado:
            raise _Recusa("canal_diferente", "canal diferente do pedido")
        acesso = AcessoCanais(services.commands.db, pessoa["id"], settings)
        await run_in_threadpool(acesso.vincular, temporario, canal, concedidos, tentativa["sessao"],
                                esperado, time.time() + TENTATIVA)
    except _Recusa as recusa:
        log.warning("youtube_vinculo_falhou", motivo=recusa.codigo, canal=esperado)
        return _com_vinculo(origem, retorno, recusa.codigo)
    except YouTubeError as erro:
        # Mensagens nossas (permissão, prazo, troca recusada), nunca token ou código.
        log.warning("youtube_vinculo_falhou", motivo=str(erro)[:200], tipo=type(erro).__name__,
                    canal=esperado)
        return _com_vinculo(origem, retorno, "falhou")
    finally:
        temporario.unlink(missing_ok=True)
    log.info("youtube_vinculo_concluido", canal=canal.id, reconexao=bool(esperado))
    return _com_vinculo(origem, retorno, "ok")


@youtube_router.post("/youtube/channels/{canal_id}/default")
def set_default(canal_id: str, request: Request):
    selecionar(request, Selecao(canal_id=canal_id))
    return get_youtube(request)


@youtube_router.post("/youtube/channels/{canal_id}/disconnect")
def disconnect(canal_id: str, request: Request):
    acesso = canais_da_conta(request)
    acesso.desconectar(canal_id)
    return acesso.painel()
