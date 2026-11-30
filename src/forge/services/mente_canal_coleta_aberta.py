"""Coletor aberto da Mente: yt-dlp e autocomplete do YouTube, sem credencial.

Nunca passa pelo `YouTubeClient` nem usa cookie ou token: lê só o que a página
pública mostra. Falha nunca levanta para quem chama; vira `ResultadoAberto`
com um `EstadoAberto`. Três proteções, nesta ordem em cada chamada:

- coleta desligada por configuração;
- disjuntor em arquivo (`estado_path`), compartilhado entre processos: um
  bloqueio anti-bot do YouTube para todo mundo até `bloqueado_ate`;
- teto de idas à rede por instância, mais uma pausa entre elas.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Generic, Literal, Protocol, TypeVar

import httpx
from filelock import FileLock

from forge.domain.mente_canal_demanda import busca_incompleta
from forge.infrastructure.config import Settings
from forge.infrastructure.logging import get_logger

log = get_logger(__name__)

T = TypeVar("T")
EstadoAberto = Literal["ok", "sem_dado", "bloqueado", "indisponivel", "erro", "limite"]

URL_AUTOCOMPLETE = "https://suggestqueries.google.com/complete/search"
OPCOES_BASE: dict[str, Any] = {
    "skip_download": True,
    "quiet": True,
    "no_warnings": True,
    "ignoreconfig": True,
    "noplaylist": True,
}
# Textos de bloqueio anti-bot. Só "Sign in to confirm" e "HTTP Error 429" foram
# conhecidos de antemão; o spike não chegou a ser bloqueado.
MARCAS_BLOQUEIO = ("confirm you're not a bot", "sign in to confirm", "http error 429")
# O aviso "No supported JavaScript runtime" é só WARNING e não é erro; só um
# texto que exija o runtime explicitamente vira indisponível.
MARCAS_RUNTIME_JS = ("javascript runtime is required", "requires a javascript runtime")


@dataclass
class ResultadoAberto(Generic[T]):
    estado: EstadoAberto
    dados: T | None = None
    motivo: str | None = None
    operacao: str | None = None


class ColetorAberto(Protocol):
    def video(self, video_id: str) -> ResultadoAberto[dict]: ...
    def comentarios(self, video_id: str, maximo: int) -> ResultadoAberto[list[dict]]: ...
    def buscar_videos(self, consulta: str, maximo: int) -> ResultadoAberto[list[dict]]: ...
    def sugestoes(self, termo: str) -> ResultadoAberto[list[str]]: ...
    def estado(self) -> dict: ...


def classificar_erro(mensagem: str) -> EstadoAberto:
    texto = mensagem.lower()
    if any(m in texto for m in MARCAS_BLOQUEIO):
        return "bloqueado"
    if any(m in texto for m in MARCAS_RUNTIME_JS):
        return "indisponivel"
    return "erro"


class _LoggerMudo:
    """O yt-dlp escreve avisos em stderr mesmo com `quiet`; aqui nada sai."""

    def debug(self, msg): ...
    def info(self, msg): ...
    def warning(self, msg): ...
    def error(self, msg): ...


class _Falha(Exception):
    """Resultado já decidido, levantado de dentro de uma ida à rede."""

    def __init__(self, resultado: ResultadoAberto):
        self.resultado = resultado


def caminho_estado(settings: Settings) -> Path:
    """Arquivo do disjuntor, na mesma raiz do `.gpu.lock` e do `.tts-servidor.json`.

    `output_dir` é `output/roteiros`; um literal relativo daria um disjuntor por
    diretório de trabalho, e a CLI e a API discordariam sobre o bloqueio.
    """
    return settings.output_dir.parent / ".coleta-aberta.json"


def _fabrica_padrao() -> Callable[[dict], Any]:
    import yt_dlp  # noqa: PLC0415 - dependência opcional, ImportError vira indisponivel

    return yt_dlp.YoutubeDL


def _iso_utc(epoch: Any) -> str | None:
    if not isinstance(epoch, (int, float)):
        return None
    return datetime.fromtimestamp(epoch, UTC).isoformat()


def _decodificar(corpo: bytes) -> str:
    try:
        return corpo.decode("utf-8")
    except UnicodeDecodeError:
        return corpo.decode("latin-1")


class _ColetorAbertoReal:
    def __init__(self, settings: Settings, ydl_factory, http, agora, dormir, estado_path):
        self._cfg = settings
        self._fabrica = ydl_factory
        self._http = http
        self._agora = agora
        self._dormir = dormir
        self._estado_path = estado_path
        self._lock = FileLock(str(estado_path.with_suffix(".lock")))
        self._chamadas = 0
        self._ultima: datetime | None = None

    # -- disjuntor ---------------------------------------------------------
    def _ler_bloqueio(self) -> datetime | None:
        try:
            bruto = json.loads(self._estado_path.read_text(encoding="utf-8"))
            ate = datetime.fromisoformat(bruto["bloqueado_ate"])
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return ate if ate.tzinfo else ate.replace(tzinfo=UTC)

    def _bloqueio_ativo(self) -> datetime | None:
        # Trava que não abre (disco, permissão) conta como sem bloqueio: o coletor nunca levanta.
        try:
            with self._lock:
                ate = self._ler_bloqueio()
        except OSError as erro:
            log.warning("mente_canal_coleta_aberta_estado_nao_lido", motivo=type(erro).__name__)
            return None
        return ate if ate and ate > self._agora() else None

    def _abrir_disjuntor(self, motivo: str) -> None:
        ate = self._agora() + timedelta(hours=self._cfg.mente_canal_aberta_bloqueio_horas)
        try:
            with self._lock:
                self._estado_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self._estado_path.with_name(self._estado_path.name + ".tmp")
                tmp.write_text(json.dumps({"bloqueado_ate": ate.isoformat()}), encoding="utf-8")
                os.replace(tmp, self._estado_path)
        except OSError as erro:
            log.warning("mente_canal_coleta_aberta_estado_nao_gravado", motivo=type(erro).__name__)
        log.warning("mente_canal_coleta_aberta_bloqueada", bloqueado_ate=ate.isoformat(),
                    motivo=motivo)

    # -- ida à rede --------------------------------------------------------
    def _ir(self, operacao: str, corpo: Callable[[], Any], *, usa_ydl: bool) -> ResultadoAberto:
        """Aplica desligada, disjuntor, teto e pausa; `corpo` devolve `dados` ou levanta."""
        if not self._cfg.mente_canal_coleta_aberta:
            return ResultadoAberto("indisponivel", motivo="coleta_aberta_desligada")
        if self._bloqueio_ativo():
            return ResultadoAberto("bloqueado", motivo="disjuntor_aberto")
        if self._chamadas >= self._cfg.mente_canal_max_chamadas_abertas:
            return ResultadoAberto("limite", motivo="limite_coleta_aberta")
        if usa_ydl and self._fabrica is None:
            try:
                self._fabrica = _fabrica_padrao()
            except ImportError:
                return ResultadoAberto("indisponivel", motivo="yt_dlp_ausente")
        if self._ultima is not None:
            espera = self._cfg.mente_canal_aberta_pausa_s - (
                self._agora() - self._ultima).total_seconds()
            if espera > 0:
                self._dormir(espera)
        self._chamadas += 1
        self._ultima = self._agora()
        try:
            dados = corpo()
        except _Falha as falha:
            if falha.resultado.estado == "bloqueado":
                self._abrir_disjuntor(falha.resultado.motivo or "")
            return falha.resultado
        except Exception as erro:  # noqa: BLE001 - nada levanta para quem chama
            mensagem = str(erro)
            estado = classificar_erro(mensagem)
            log.info("mente_canal_coleta_aberta_falhou", operacao=operacao, estado=estado,
                     motivo=type(erro).__name__)
            if estado == "bloqueado":
                self._abrir_disjuntor(mensagem[:200])
            motivo = {"bloqueado": "bloqueio_anti_bot", "indisponivel": "runtime_js_ausente"}.get(
                estado, type(erro).__name__)
            return ResultadoAberto(estado, motivo=motivo, operacao=operacao)
        if not dados:
            return ResultadoAberto("sem_dado", operacao=operacao)
        return ResultadoAberto("ok", dados=dados, operacao=operacao)

    def _extrair(self, url: str, opcoes: dict) -> dict | None:
        ydl = self._fabrica({**OPCOES_BASE, "logger": _LoggerMudo(), **opcoes})
        try:
            return ydl.extract_info(url, download=False)
        finally:
            fechar = getattr(ydl, "close", None)
            if callable(fechar):
                fechar()

    # -- operações ---------------------------------------------------------
    def video(self, video_id: str) -> ResultadoAberto[dict]:
        def corpo():
            info = self._extrair(f"https://www.youtube.com/watch?v={video_id}", {})
            if not info:
                return None
            return {"video_id": video_id, "heatmap": info.get("heatmap") or None,
                    "capitulos": info.get("chapters") or [], "tags": info.get("tags") or [],
                    "duracao": info.get("duration")}

        return self._ir("aberta.video", corpo, usa_ydl=True)

    def comentarios(self, video_id: str, maximo: int) -> ResultadoAberto[list[dict]]:
        def corpo():
            info = self._extrair(f"https://www.youtube.com/watch?v={video_id}", {
                "getcomments": True,
                "extractor_args": {"youtube": {"max_comments": [str(maximo)],
                                               "comment_sort": ["top"]}}})
            # Nenhum campo de autor é copiado, de propósito. Sem id o comentário não tem
            # chave para gravar (`comentario_id` é NOT NULL) e fica de fora.
            return [{"comentario_id": c["id"], "texto": c.get("text") or "",
                     "curtidas": c.get("like_count") or 0,
                     "resposta": c.get("parent") not in (None, "root"),
                     "publicado_em": _iso_utc(c.get("timestamp"))}
                    for c in (info or {}).get("comments") or [] if c and c.get("id")]

        return self._ir("aberta.comentarios", corpo, usa_ydl=True)

    def buscar_videos(self, consulta: str, maximo: int) -> ResultadoAberto[list[dict]]:
        def corpo():
            info = self._extrair(f"ytsearch{maximo}:{consulta}", {"extract_flat": "in_playlist"})
            # A busca plana não traz data: publicado_em fica None.
            return [{"video_id": e.get("id"), "titulo": e.get("title"),
                     "canal_id": e.get("channel_id"), "views": e.get("view_count"),
                     "duracao": e.get("duration"), "publicado_em": None}
                    for e in (info or {}).get("entries") or [] if e and e.get("id")]

        primeira = self._ir("aberta.busca", corpo, usa_ydl=True)
        if primeira.estado != "ok" or not busca_incompleta(primeira.dados or []):
            return primeira
        # Medido ao vivo em 2026-11-30: parte das respostas da busca plana chega sem
        # views nem canal (variação do lado do YouTube), e a concorrência sairia vazia.
        # Uma nova tentativa, que conta no teto e respeita a pausa como qualquer ida.
        log.info("mente_canal_busca_incompleta", consulta_chars=len(consulta))
        segunda = self._ir("aberta.busca", corpo, usa_ydl=True)
        if segunda.estado == "ok" and not busca_incompleta(segunda.dados or []):
            return segunda
        melhor = segunda if segunda.estado == "ok" else primeira
        return replace(melhor, motivo="busca_incompleta")

    def sugestoes(self, termo: str) -> ResultadoAberto[list[str]]:
        def corpo():
            http = self._http or httpx.Client(timeout=20)
            try:
                resposta = http.get(URL_AUTOCOMPLETE, params={
                    "client": "firefox", "ds": "yt", "hl": self._cfg.mente_canal_demanda_idioma,
                    "gl": self._cfg.mente_canal_demanda_regiao, "q": termo})
            finally:
                if self._http is None:
                    http.close()
            if resposta.status_code == 429:
                raise _Falha(ResultadoAberto("bloqueado", motivo="http_429",
                                             operacao="aberta.sugestoes"))
            if resposta.status_code != 200:
                raise _Falha(ResultadoAberto("erro", motivo=f"http_{resposta.status_code}",
                                             operacao="aberta.sugestoes"))
            try:
                corpo_json = json.loads(_decodificar(resposta.content))
                lista = corpo_json[1]
                if not isinstance(lista, list):
                    raise TypeError("sugestoes")
            except (ValueError, IndexError, TypeError, KeyError):
                raise _Falha(ResultadoAberto("erro", motivo="corpo_invalido",
                                             operacao="aberta.sugestoes")) from None
            return [s for s in lista if isinstance(s, str) and s.strip()]

        return self._ir("aberta.sugestoes", corpo, usa_ydl=False)

    def estado(self) -> dict:
        ativo = self._bloqueio_ativo()
        return {"ligada": self._cfg.mente_canal_coleta_aberta,
                "bloqueado_ate": ativo.isoformat() if ativo else None,
                "chamadas": self._chamadas,
                "max_chamadas": self._cfg.mente_canal_max_chamadas_abertas}


def ler_estado_disjuntor(estado_path: Path, *, agora: datetime | None = None) -> str | None:
    """`bloqueado_ate` (ISO) se o disjuntor ainda está aberto, senão None. Só lê o arquivo."""
    try:
        bruto = json.loads(estado_path.read_text(encoding="utf-8"))
        ate = datetime.fromisoformat(bruto["bloqueado_ate"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if ate.tzinfo is None:
        ate = ate.replace(tzinfo=UTC)
    return ate.isoformat() if ate > (agora or datetime.now(UTC)) else None


def coletor_aberto_real(settings: Settings, *, ydl_factory=None, http: httpx.Client | None = None,
                        agora=None, dormir=time.sleep,
                        estado_path: Path | None = None) -> ColetorAberto:
    return _ColetorAbertoReal(settings, ydl_factory, http,
                              agora or (lambda: datetime.now(UTC)), dormir,
                              estado_path or caminho_estado(settings))
