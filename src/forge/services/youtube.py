"""Cliente mínimo da YouTube Data API v3: upload retomável, thumbnail e legenda.

Quatro chamadas REST não justificam o `google-api-python-client`: httpx basta
e mantém o controle do upload retomável, que é o que importa aqui — um vídeo
de 400 MB não pode recomeçar do zero porque a rede piscou.
"""

from __future__ import annotations

import json
import secrets
import time
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable

import httpx

UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
THUMBNAIL_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
LEGENDA_URL = "https://www.googleapis.com/upload/youtube/v3/captions"
CANAIS_URL = "https://www.googleapis.com/youtube/v3/channels"
# Múltiplo de 256 KiB, exigência do upload retomável.
TRECHO = 8 * 1024 * 1024
TENTATIVAS = 5
_MOTIVOS_COTA = {"quotaExceeded", "uploadLimitExceeded", "dailyLimitExceeded", "rateLimitExceeded"}


class YouTubeError(RuntimeError):
    """Falha explícita da publicação; a mensagem diz o que fazer."""

    codigo = "youtube_error"

    def __init__(self, mensagem: str, *, status: int | None = None):
        super().__init__(mensagem)
        self.status = status


class YouTubeAuthError(YouTubeError):
    """Sessão Google ausente, revogada ou cliente OAuth inválido."""

    codigo = "youtube_auth"


class YouTubeQuotaError(YouTubeError):
    """Cota diária da API esgotada; renova à meia-noite do Pacífico."""

    codigo = "youtube_quota"


class VideoJaPublico(YouTubeError):
    """O vídeo não está mais agendado (público, não listado ou data vencida): nada a cancelar."""

    codigo = "video_ja_publico"


class YouTubeApiDesativada(YouTubeError):
    codigo = "api_desativada"


class YouTubeSessaoExpirada(YouTubeError):
    """A sessão de upload retomável não existe mais; o envio recomeça do zero."""

    codigo = "youtube_upload_session_expired"


class _Transitorio(Exception):
    """Rede ou 5xx: vale consultar a sessão e tentar de novo."""


def _motivo(resposta: httpx.Response) -> tuple[str, str]:
    try:
        erro = resposta.json().get("error", {})
        motivos = [e.get("reason", "") for e in erro.get("errors", []) if isinstance(e, dict)]
        return (motivos[0] if motivos else ""), str(erro.get("message") or "")
    except (ValueError, AttributeError):
        return "", ""


def _verificar(resposta: httpx.Response) -> httpx.Response:
    if resposta.status_code < 400 or resposta.status_code == 308:
        return resposta
    if resposta.status_code >= 500:
        raise _Transitorio(f"HTTP {resposta.status_code}")
    motivo, mensagem = _motivo(resposta)
    if motivo in _MOTIVOS_COTA:
        raise YouTubeQuotaError(
            "Cota da YouTube Data API esgotada (renova à meia-noite do horário do "
            f"Pacífico); tente de novo depois. Detalhe: {motivo}"
        )
    if resposta.status_code == 401:
        raise YouTubeAuthError(
            "Sessão Google recusada pela API; reconecte o canal pelo aviso no topo do Studio"
        )
    raise YouTubeError(f"YouTube recusou ({resposta.status_code} {motivo}): {mensagem}".strip(),
                       status=resposta.status_code)


class YouTubeClient:
    def __init__(self, token: Callable[[], str], *, client: httpx.Client | None = None,
                 trecho: int = TRECHO, espera: Callable[[float], None] = time.sleep):
        self._token = token
        self._client = client
        self._trecho = trecho
        self._espera = espera
        # Recurso de cada chamada pública feita, para o coletor somar a cota.
        self.chamadas_publicas: list[str] = []

    def _http(self):
        return nullcontext(self._client) if self._client is not None else httpx.Client(timeout=120)

    def _cabecalhos(self, **extra) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token()}", **extra}

    def _pedir(self, metodo: str, url: str, **kwargs) -> httpx.Response:
        try:
            with self._http() as http:
                return _verificar(http.request(metodo, url, **kwargs))
        except httpx.TransportError as erro:
            raise _Transitorio(type(erro).__name__) from erro

    def _com_tentativas(self, acao):
        for tentativa in range(TENTATIVAS):
            try:
                return acao()
            except _Transitorio as erro:
                ultimo = erro
                self._espera(min(2 ** tentativa, 30))
        raise YouTubeError(
            f"Falha de rede ou do servidor do YouTube após {TENTATIVAS} tentativas "
            f"({ultimo}); tente publicar de novo, o envio continua de onde parou"
        )

    def iniciar_upload(self, metadados: dict, tamanho: int) -> str:
        def acao():
            resposta = self._pedir(
                "POST", UPLOAD_URL,
                params={"uploadType": "resumable", "part": "snippet,status"},
                headers=self._cabecalhos(**{
                    "Content-Type": "application/json; charset=UTF-8",
                    "X-Upload-Content-Length": str(tamanho),
                    "X-Upload-Content-Type": "video/mp4",
                }),
                content=json.dumps(metadados, ensure_ascii=False).encode("utf-8"),
            )
            sessao = resposta.headers.get("Location")
            if not sessao:
                raise YouTubeError("YouTube não devolveu a sessão de upload")
            return sessao
        return self._com_tentativas(acao)

    @staticmethod
    def _resultado(resposta: httpx.Response) -> int | dict:
        """308: bytes já recebidos. 200/201: o recurso do vídeo."""
        if resposta.status_code == 308:
            intervalo = resposta.headers.get("Range")
            return int(intervalo.rsplit("-", 1)[1]) + 1 if intervalo else 0
        return resposta.json()

    def _consultar(self, sessao: str, tamanho: int) -> int | dict:
        try:
            resposta = self._pedir("PUT", sessao, headers=self._cabecalhos(**{
                "Content-Range": f"bytes */{tamanho}", "Content-Length": "0"}))
        except YouTubeError as erro:
            if erro.status in (404, 410):
                raise YouTubeSessaoExpirada(
                    "Sessão de upload expirou no YouTube; o envio recomeça do zero"
                ) from erro
            raise
        return self._resultado(resposta)

    def enviar_arquivo(self, sessao: str, arquivo: Path, *, inicio: int,
                       ao_avancar: Callable[[int], None] | None = None) -> dict:
        tamanho = Path(arquivo).stat().st_size
        estado: dict = {"offset": inicio, "consultar": inicio > 0}

        def passo():
            if estado["consultar"]:
                resultado = self._consultar(sessao, tamanho)
                estado["consultar"] = False
                if isinstance(resultado, dict):
                    return resultado
                estado["offset"] = resultado
            offset = estado["offset"]
            fim = min(offset + self._trecho, tamanho) - 1
            with open(arquivo, "rb") as origem:
                origem.seek(offset)
                dados = origem.read(fim - offset + 1)
            try:
                resposta = self._pedir("PUT", sessao, headers=self._cabecalhos(**{
                    "Content-Range": f"bytes {offset}-{fim}/{tamanho}",
                    "Content-Type": "video/mp4"}), content=dados)
            except _Transitorio:
                estado["consultar"] = True
                raise
            return self._resultado(resposta)

        while True:
            resultado = self._com_tentativas(passo)
            if isinstance(resultado, dict):
                return resultado
            estado["offset"] = resultado
            if ao_avancar:
                ao_avancar(resultado)

    def meu_canal(self) -> dict:
        """O canal a que o token pertence: o Google o fixa na tela de login."""
        resposta = self._com_tentativas(lambda: self._pedir(
            "GET", CANAIS_URL, params={"part": "snippet", "mine": "true"},
            headers=self._cabecalhos()))
        itens = resposta.json().get("items") or []
        if not itens:
            raise YouTubeError(
                "A conta Google não tem canal do YouTube; crie o canal em youtube.com e conecte de novo")
        snippet = itens[0].get("snippet") or {}
        fotos = snippet.get("thumbnails") or {}
        foto = next((fotos[k]["url"] for k in ("medium", "default", "high")
                     if isinstance(fotos.get(k), dict) and fotos[k].get("url")), None)
        return {"id": str(itens[0].get("id") or ""), "titulo": str(snippet.get("title") or ""),
                "thumbnail": foto}

    def situacao_video(self, video_id: str) -> dict:
        """Título, privacidade e data agendada de um vídeo, como o YouTube os tem agora."""
        resposta = self._com_tentativas(lambda: self._pedir(
            "GET", "https://www.googleapis.com/youtube/v3/videos",
            params={"part": "snippet,status", "id": video_id},
            headers=self._cabecalhos()))
        itens = resposta.json().get("items") or []
        if not itens:
            raise YouTubeError(
                f"Vídeo longo não encontrado no YouTube (id {video_id}); confira o link")
        status = itens[0].get("status") or {}
        return {"titulo": str((itens[0].get("snippet") or {}).get("title") or ""),
                "privacidade": str(status.get("privacyStatus") or ""),
                "publicar_em": status.get("publishAt") or None}

    def cancelar_agendamento(self, video_id: str) -> None:
        """Devolve o vídeo a privado sem data, mantendo os demais campos de `status`."""
        url = "https://www.googleapis.com/youtube/v3/videos"
        resposta = self._com_tentativas(lambda: self._pedir(
            "GET", url, params={"part": "status", "id": video_id}, headers=self._cabecalhos()))
        itens = resposta.json().get("items") or []
        if not itens:
            raise YouTubeError(f"Vídeo não encontrado no YouTube (id {video_id})")
        status = dict(itens[0].get("status") or {})
        if status.get("privacyStatus") != "private":
            raise VideoJaPublico("O vídeo já está publicado ou não listado no YouTube; nada a cancelar.")
        publicar_em = status.get("publishAt")
        if not publicar_em:
            return  # já cancelado: o PUT seria inútil e a marca local pode seguir
        try:
            quando = datetime.fromisoformat(str(publicar_em).replace("Z", "+00:00"))
        except ValueError:
            raise VideoJaPublico("Data de publicação ilegível no YouTube; confira no Studio.") from None
        if quando.tzinfo is None:
            quando = quando.replace(tzinfo=UTC)
        if quando <= datetime.now(UTC):
            raise VideoJaPublico("O horário agendado já passou; o vídeo está público ou prestes a ser.")
        status.pop("publishAt", None)
        status["privacyStatus"] = "private"
        self._com_tentativas(lambda: self._pedir(
            "PUT", url, params={"part": "status"}, headers=self._cabecalhos(),
            json={"id": video_id, "status": status}))

    def comentarios_publicos(self, video_id: str) -> list[dict]:
        """Amostra de perguntas públicas de um vídeo já verificado no catálogo."""
        resposta = self._com_tentativas(lambda: self._pedir(
            "GET", "https://www.googleapis.com/youtube/v3/commentThreads",
            params={"part": "snippet", "videoId": video_id, "maxResults": 12,
                    "order": "relevance", "textFormat": "plainText",
                    "fields": "items(snippet(videoId,isPublic,topLevelComment(id,snippet(textDisplay,publishedAt))))"},
            headers=self._cabecalhos(), timeout=5,
        ))
        perguntas = []
        for item in resposta.json().get("items", []):
            thread = item["snippet"]
            if thread.get("videoId") != video_id or thread.get("isPublic") is not True:
                continue
            comentario = thread["topLevelComment"]
            texto = comentario["snippet"]["textDisplay"].strip()[:400]
            if "?" in texto:
                perguntas.append({"id": comentario["id"], "texto": texto,
                                  "publicado_em": comentario["snippet"]["publishedAt"]})
            if len(perguntas) == 2:
                break
        return perguntas

    def catalogo_publico(self, canal_id: str):
        """Só entrega vídeos públicos confirmados pela lista de detalhes."""
        from datetime import datetime, timezone

        def buscar(recurso, **params):
            resposta = self._com_tentativas(lambda: self._pedir(
                "GET", f"https://www.googleapis.com/youtube/v3/{recurso}",
                params=params, headers=self._cabecalhos()))
            return resposta.json()

        canais = buscar("channels", part="contentDetails", mine="true")["items"]
        canal = next((item for item in canais if item["id"] == canal_id), None)
        if not canal:
            raise YouTubeAuthError("A credencial pertence a outro canal")
        playlist = canal["contentDetails"]["relatedPlaylists"]["uploads"]
        params = dict(part="contentDetails", playlistId=playlist, maxResults=50)
        vistos, paginas = set(), set()
        while True:
            pagina = buscar("playlistItems", **params)
            ids = dict.fromkeys(i["contentDetails"]["videoId"] for i in pagina["items"])
            novos = [i for i in ids if i not in vistos]
            vistos.update(novos)
            if novos:
                detalhes = buscar("videos", part="snippet,status,statistics", id=",".join(novos))
                for item in detalhes["items"]:
                    snippet = item["snippet"]
                    if (item["id"] not in novos or snippet["channelId"] != canal_id
                            or item["status"]["privacyStatus"] != "public"):
                        continue
                    data = datetime.fromisoformat(snippet["publishedAt"])
                    if data.tzinfo is None:
                        raise ValueError("Publicação sem fuso horário")
                    fotos = snippet.get("thumbnails", {})
                    foto = next((fotos[k]["url"] for k in ("medium", "high", "default")
                                 if k in fotos), None)
                    estatisticas = item.get("statistics", {})
                    yield dict(video_id=item["id"], titulo=snippet["title"], thumbnail=foto,
                               publicado_em=data.astimezone(timezone.utc).isoformat(),
                               views_total=int(estatisticas["viewCount"]) if "viewCount" in estatisticas else None,
                               comentarios_total=int(estatisticas["commentCount"]) if "commentCount" in estatisticas else None,
                               curtidas_total=int(estatisticas["likeCount"]) if "likeCount" in estatisticas else None)
            token = pagina.get("nextPageToken")
            if not token:
                return
            if token in paginas:
                raise YouTubeError("Paginação repetida no catálogo")
            paginas.add(token)
            params["pageToken"] = token

    def definir_thumbnail(self, video_id: str, caminho: Path) -> None:
        dados = Path(caminho).read_bytes()
        self._com_tentativas(lambda: self._pedir(
            "POST", THUMBNAIL_URL, params={"videoId": video_id, "uploadType": "media"},
            headers=self._cabecalhos(**{"Content-Type": "image/jpeg"}), content=dados))

    def enviar_legenda(self, video_id: str, caminho: Path, *, idioma: str, nome: str) -> None:
        fronteira = "forge" + secrets.token_hex(12)
        snippet = json.dumps({"snippet": {
            "videoId": video_id, "language": idioma, "name": nome, "isDraft": False,
        }}, ensure_ascii=False)
        corpo = (
            f"--{fronteira}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
            f"{snippet}\r\n--{fronteira}\r\nContent-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8") + Path(caminho).read_bytes() + f"\r\n--{fronteira}--\r\n".encode()
        self._com_tentativas(lambda: self._pedir(
            "POST", LEGENDA_URL, params={"part": "snippet", "uploadType": "multipart"},
            headers=self._cabecalhos(**{
                "Content-Type": f"multipart/related; boundary={fronteira}"}),
            content=corpo))

    # --- leitura pública de qualquer canal (estudos da Mente) -------------------

    def _ler_publico(self, recurso: str, **params) -> dict:
        resposta = self._com_tentativas(lambda: self._pedir(
            "GET", f"https://www.googleapis.com/youtube/v3/{recurso}",
            params=params, headers=self._cabecalhos()))
        self.chamadas_publicas.append(recurso)
        return resposta.json()

    @staticmethod
    def _inteiro(valor) -> int | None:
        try:
            return int(valor)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _handle(snippet: dict) -> str | None:
        """`customUrl` vem como "@nome"; guardamos sem o "@" e quem mostra o prefixa."""
        return str(snippet.get("customUrl") or "").lstrip("@") or None

    def canal_publico(self, *, canal_id: str | None = None, handle: str | None = None) -> dict | None:
        if bool(canal_id) == bool(handle):
            raise ValueError("Informe canal_id ou handle, só um dos dois")
        filtro = {"id": canal_id} if canal_id else {"forHandle": handle}
        itens = self._ler_publico("channels", part="snippet,statistics,contentDetails",
                                  **filtro).get("items") or []
        if not itens:
            return None
        item = itens[0]
        snippet, stats = item.get("snippet") or {}, item.get("statistics") or {}
        uploads = ((item.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
        return {"id": str(item.get("id") or ""), "titulo": str(snippet.get("title") or ""),
                "handle": self._handle(snippet),
                "inscritos": None if stats.get("hiddenSubscriberCount")
                else self._inteiro(stats.get("subscriberCount")),
                "total_videos": self._inteiro(stats.get("videoCount")),
                "playlist_uploads": uploads}

    def canais_publicos(self, ids: list[str]) -> list[dict]:
        """Título e handle de vários canais, em lotes de 50 ids (1 unidade por lote)."""
        saida = []
        for inicio in range(0, len(ids), 50):
            lote = ids[inicio:inicio + 50]
            pagina = self._ler_publico("channels", part="snippet", id=",".join(lote),
                                       maxResults=50)
            for item in pagina.get("items") or []:
                snippet = item.get("snippet") or {}
                saida.append({"id": str(item.get("id") or ""),
                              "titulo": str(snippet.get("title") or "") or None,
                              "handle": self._handle(snippet)})
        return saida

    def uploads(self, playlist_id: str, maximo: int) -> list[str]:
        maximo = min(max(maximo, 0), 200)
        ids: list[str] = []
        token = None
        while len(ids) < maximo:
            params = dict(part="contentDetails", playlistId=playlist_id, maxResults=50)
            if token:
                params["pageToken"] = token
            pagina = self._ler_publico("playlistItems", **params)
            ids.extend(str(i["contentDetails"]["videoId"]) for i in pagina.get("items") or [])
            token = pagina.get("nextPageToken")
            if not token:
                break
        return ids[:maximo]

    def videos_publicos(self, ids: list[str]) -> list[dict]:
        saida = []
        for inicio in range(0, len(ids), 50):
            lote = ids[inicio:inicio + 50]
            pagina = self._ler_publico("videos", part="snippet,contentDetails,statistics",
                                       id=",".join(lote), maxResults=50)
            for item in pagina.get("items") or []:
                snippet, stats = item.get("snippet") or {}, item.get("statistics") or {}
                fotos = snippet.get("thumbnails") or {}
                foto = next((fotos[k]["url"] for k in ("maxres", "high", "medium", "default")
                             if isinstance(fotos.get(k), dict) and fotos[k].get("url")), None)
                saida.append({
                    "video_id": str(item.get("id") or ""),
                    "ref_canal_id": snippet.get("channelId"),
                    "titulo": str(snippet.get("title") or ""),
                    "descricao": str(snippet.get("description") or ""),
                    "tags": list(snippet.get("tags") or []),
                    "categoria": snippet.get("categoryId"),
                    "publicado_em": snippet.get("publishedAt"),
                    "duracao_iso": (item.get("contentDetails") or {}).get("duration"),
                    "views": self._inteiro(stats.get("viewCount")),
                    "likes": self._inteiro(stats.get("likeCount")),
                    "comentarios": self._inteiro(stats.get("commentCount")),
                    "thumbnail_url": foto})
        return saida

    def canais_em_destaque(self, canal_id: str) -> list[str]:
        pagina = self._ler_publico("channelSections", part="contentDetails", channelId=canal_id)
        ids: list[str] = []
        for secao in pagina.get("items") or []:
            ids.extend(str(c) for c in (secao.get("contentDetails") or {}).get("channels") or [])
        return ids

    def buscar_canais(self, consulta: str, maximo: int) -> list[dict]:
        pagina = self._ler_publico("search", part="snippet", type="channel", q=consulta,
                                   maxResults=min(max(maximo, 1), 50))
        return [{"id": str((i.get("id") or {}).get("channelId") or ""),
                 "titulo": str((i.get("snippet") or {}).get("title") or "")}
                for i in pagina.get("items") or []]


__all__ = [
    "YouTubeAuthError", "YouTubeClient", "YouTubeError", "YouTubeQuotaError",
    "YouTubeSessaoExpirada",
]
