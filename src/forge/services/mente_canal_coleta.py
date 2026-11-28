"""Coletor público da Mente: leituras da Data API, transcrição e thumbnail.

Cada chamada devolve também a cota gasta (`CUSTO_COTA`), para o ciclo de
estudos respeitar o teto diário. Transcrição e thumbnail nunca derrubam quem
chama: falha vira `sem_transcricao` / `False`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Generic, Literal, Protocol, TypeVar
from urllib.parse import urlparse

import httpx

from forge.domain.mente_canal_estudos import CUSTO_COTA
from forge.infrastructure.logging import get_logger
from forge.services.youtube import YouTubeClient

log = get_logger(__name__)

T = TypeVar("T")
IDIOMAS_TRANSCRICAO = ("pt", "pt-BR", "en", "de", "es")
HOSTS_THUMBNAIL = {"i.ytimg.com", "i9.ytimg.com"}


@dataclass
class Coleta(Generic[T]):
    dados: T
    unidades: int = 0
    operacoes: list[tuple[str, int]] = field(default_factory=list)


@dataclass
class ResultadoTranscricao:
    estado: Literal["ok", "sem_transcricao"]
    idioma: str | None = None
    texto: str | None = None
    motivo: str | None = None
    segmentos: list[dict] | None = None


class ColetorPublico(Protocol):
    def canal(self, *, canal_id: str | None = None, handle: str | None = None) -> Coleta[dict | None]: ...
    def canais_publicos(self, ids: list[str]) -> Coleta[list[dict]]: ...
    def videos_recentes(self, playlist_id: str, maximo: int) -> Coleta[list[str]]: ...
    def videos(self, ids: list[str]) -> Coleta[list[dict]]: ...
    def destaques(self, canal_id: str) -> Coleta[list[str]]: ...
    def buscar(self, consulta: str, maximo: int) -> Coleta[list[dict]]: ...
    def transcricao(self, video_id: str) -> ResultadoTranscricao: ...
    def baixar_thumbnail(self, url: str, destino: Path) -> bool: ...


class _ColetorReal:
    def __init__(self, youtube: YouTubeClient, transcritor: Any, http: httpx.Client | None):
        self._yt = youtube
        self._transcritor = transcritor
        self._http = http

    def _medir(self, chamada) -> Coleta:
        antes = len(self._yt.chamadas_publicas)
        dados = chamada()
        operacoes = [(r, CUSTO_COTA[r]) for r in self._yt.chamadas_publicas[antes:]]
        return Coleta(dados, sum(c for _, c in operacoes), operacoes)

    def canal(self, *, canal_id=None, handle=None):
        return self._medir(lambda: self._yt.canal_publico(canal_id=canal_id, handle=handle))

    def canais_publicos(self, ids):
        return self._medir(lambda: self._yt.canais_publicos(ids))

    def videos_recentes(self, playlist_id, maximo):
        return self._medir(lambda: self._yt.uploads(playlist_id, maximo))

    def videos(self, ids):
        return self._medir(lambda: self._yt.videos_publicos(ids))

    def destaques(self, canal_id):
        return self._medir(lambda: self._yt.canais_em_destaque(canal_id))

    def buscar(self, consulta, maximo):
        return self._medir(lambda: self._yt.buscar_canais(consulta, maximo))

    def transcricao(self, video_id: str) -> ResultadoTranscricao:
        try:
            transcritor = self._transcritor
            if transcritor is None:
                from youtube_transcript_api import YouTubeTranscriptApi
                transcritor = YouTubeTranscriptApi()
            buscada = transcritor.fetch(video_id, languages=IDIOMAS_TRANSCRICAO)
            trechos = [t for t in buscada if t.text.strip()]
            texto = " ".join(t.text.strip() for t in trechos)
            if not texto:
                return ResultadoTranscricao("sem_transcricao", motivo="TranscricaoVazia")
            segmentos = [{"start": getattr(t, "start", None),
                          "duration": getattr(t, "duration", None),
                          "text": t.text.strip()} for t in trechos]
            return ResultadoTranscricao("ok", idioma=getattr(buscada, "language_code", None),
                                        texto=texto, segmentos=segmentos)
        except Exception as erro:  # noqa: BLE001 - qualquer falha vira sem_transcricao
            log.info("mente_canal_transcricao_falhou", video_id=video_id,
                     motivo=type(erro).__name__)
            return ResultadoTranscricao("sem_transcricao", motivo=type(erro).__name__)

    def baixar_thumbnail(self, url: str, destino: Path) -> bool:
        partes = urlparse(url)
        if partes.scheme != "https" or partes.hostname not in HOSTS_THUMBNAIL:
            return False
        tmp = destino.with_name(destino.name + ".tmp")
        try:
            http = self._http or httpx.Client(timeout=30)
            try:
                resposta = http.get(url)
            finally:
                if self._http is None:
                    http.close()
            tipo = resposta.headers.get("content-type", "")
            if resposta.status_code != 200 or not tipo.startswith("image/") or not resposta.content:
                return False
            destino.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes(resposta.content)
            os.replace(tmp, destino)
            return True
        except (httpx.HTTPError, OSError) as erro:
            log.info("mente_canal_thumbnail_falhou", motivo=type(erro).__name__)
            tmp.unlink(missing_ok=True)
            return False


def coletor_real(youtube: YouTubeClient, *, transcritor=None, http=None) -> ColetorPublico:
    return _ColetorReal(youtube, transcritor, http)
