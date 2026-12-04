"""Publicação de uma run aprovada no YouTube, retomável pelo estado em disco.

`<run>/video/publicacao.json` é a verdade: cada passo regrava o arquivo, e
repetir a publicação continua de onde parou — a mesma sessão de upload, nunca
um segundo vídeo. O vídeo sobe sempre privado (ou agendado com `publishAt`);
liberar é do dono do canal no YouTube Studio.

Thumbnail e legenda recusadas não desfazem o upload: viram aviso. Só cota e
sessão Google interrompem, e a retomada refaz apenas o que faltou.
"""

from __future__ import annotations

import json
import hashlib
import os
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Literal

from filelock import FileLock, Timeout
from pydantic import BaseModel, Field

from forge.domain.atividade import Ator
from forge.domain.embalagem import Embalagem
from forge.domain.editorial import AberturaAprovada
from forge.services.persistencia import carregar_modelo
from forge.infrastructure.logging import get_logger
from forge.services.youtube import (
    YouTubeAuthError, YouTubeError, YouTubeQuotaError, YouTubeSessaoExpirada,
)

log = get_logger(__name__)

ANTECEDENCIA_MINIMA = timedelta(minutes=15)
LIMITE_TITULO = 100
IDIOMA = "pt-BR"


class PublicacaoRecusada(YouTubeError):
    """A run ou o pedido não servem para publicar; nada foi enviado."""

    codigo = "publication_refused"


class OrdemDoShortRecusada(PublicacaoRecusada):
    """Short derivado fora da ordem do longo; a API responde 422."""


class JaPublicado(YouTubeError):
    codigo = "already_published"


class PublicacaoEmAndamento(YouTubeError):
    codigo = "publication_running"


class CanalDesconhecido(YouTubeError):
    codigo = "youtube_channel_unknown"


Passo = Literal["pendente", "ok", "recusada"]


class EstadoPublicacao(BaseModel):
    etapa: Literal["enviando", "thumbnail", "legenda", "concluida", "falhou"]
    titulo: str
    publicar_em: str | None = None
    agendamento_cancelado_em: str | None = None
    upload_uri: str | None = None
    bytes_enviados: int = 0
    total_bytes: int = 0
    video_id: str | None = None
    # A sessão de upload pertence ao token do canal: a retomada usa este.
    canal_id: str | None = None
    canal_titulo: str | None = None
    fluxo_geracao: str | None = None
    abertura_sha256: str | None = None
    thumbnail_sha256: str | None = None
    thumbnail: Passo = "pendente"
    legenda: Passo = "pendente"
    avisos: list[str] = Field(default_factory=list)
    erro: str | None = None
    erro_codigo: str | None = None
    atualizado_em: str = ""

    @property
    def url(self) -> str | None:
        return f"https://studio.youtube.com/video/{self.video_id}/edit" if self.video_id else None

    def para_api(self) -> dict:
        return {**self.model_dump(exclude={"upload_uri"}), "url": self.url}


def _caminho(run_dir: Path) -> Path:
    return Path(run_dir) / "video" / "publicacao.json"


def ler_estado(run_dir: Path) -> EstadoPublicacao | None:
    caminho = _caminho(run_dir)
    if not caminho.is_file():
        return None
    return EstadoPublicacao.model_validate_json(caminho.read_text(encoding="utf-8"))


def _gravar(run_dir: Path, estado: EstadoPublicacao) -> None:
    caminho = _caminho(run_dir)
    estado.atualizado_em = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    fd, nome = tempfile.mkstemp(prefix=".publicacao-", dir=caminho.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as saida:
            saida.write(estado.model_dump_json(indent=2))
        os.replace(nome, caminho)
    finally:
        Path(nome).unlink(missing_ok=True)


def _validar_run(run_dir: Path) -> Embalagem:
    video = Path(run_dir) / "video"
    try:
        validacao = json.loads((video / "validation.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        validacao = {}
    if validacao.get("approved") is not True:
        raise PublicacaoRecusada("Run sem validação final aprovada; só vídeo pronto é publicado")
    if not (video / "final.mp4").is_file():
        raise PublicacaoRecusada("Run sem video/final.mp4")
    try:
        return Embalagem.model_validate_json((video / "embalagem.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as erro:
        raise PublicacaoRecusada("Run sem embalagem válida (video/embalagem.json)") from erro


def _validar_titulo(titulo: str) -> str:
    titulo = titulo.strip()
    if not titulo:
        raise PublicacaoRecusada("Título vazio")
    if len(titulo) > LIMITE_TITULO:
        raise PublicacaoRecusada(f"Título passa de {LIMITE_TITULO} caracteres")
    if "<" in titulo or ">" in titulo:
        raise PublicacaoRecusada("O YouTube não aceita < ou > no título")
    return titulo


def _validar_agenda(quando: datetime | None, agora: datetime) -> str | None:
    if quando is None:
        return None
    if quando.tzinfo is None:
        raise PublicacaoRecusada("Data de agendamento precisa de fuso horário")
    if quando < agora + ANTECEDENCIA_MINIMA:
        raise PublicacaoRecusada("Agendamento precisa estar ao menos 15 minutos no futuro")
    return quando.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _como_utc(texto: str) -> datetime:
    quando = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    return quando if quando.tzinfo else quando.replace(tzinfo=timezone.utc)


def conferir_ordem_do_short(run_dir: Path, runs_root: Path, cliente,
                            publicar_em: str | None) -> dict | None:
    """Regra de ordem do Short derivado; `None` quando a run não é derivada.

    A situação do longo vem da API agora: a data que o forge gravou pode ter
    mudado no Studio. `privacidade` vazia ou desconhecida vale como privado sem
    data — na dúvida o Short só sobe privado.
    """
    from forge.services.origem_short import ler_origem, resolver_longo

    if ler_origem(run_dir) is None:
        return None
    longo = resolver_longo(run_dir, runs_root)
    if longo is None:
        raise OrdemDoShortRecusada("Publique o vídeo longo antes, ou informe o link dele")
    situacao = cliente.situacao_video(longo.video_id)
    privacidade = situacao.get("privacidade")
    data_longo = situacao.get("publicar_em")
    if privacidade == "public":
        pass
    elif privacidade == "private" and data_longo:
        if publicar_em is None or _como_utc(publicar_em) < _como_utc(data_longo):
            raise OrdemDoShortRecusada(
                f"O vídeo longo está agendado para {data_longo}; "
                "agende o Short para essa data ou depois")
    elif publicar_em is not None:
        raise OrdemDoShortRecusada(
            "O vídeo longo ainda é privado e sem data; o Short só pode subir como privado")
    return {"video_id": longo.video_id, "titulo": situacao.get("titulo") or longo.titulo or ""}


def montar_metadados(embalagem: Embalagem, estado: EstadoPublicacao, settings, *,
                     longo: dict | None = None) -> dict:
    status = {
        "privacyStatus": "private",
        "selfDeclaredMadeForKids": False,
        "containsSyntheticMedia": bool(settings.youtube_sintetico),
        "embeddable": True,
        "license": "youtube",
    }
    if estado.publicar_em:
        status["publishAt"] = estado.publicar_em
    descricao = embalagem.descricao
    if longo:
        descricao += f"\n\nVídeo completo: {longo['titulo']} — https://youtu.be/{longo['video_id']}"
    return {
        "snippet": {
            "title": estado.titulo,
            "description": descricao,
            "tags": list(embalagem.tags),
            "categoryId": settings.youtube_categoria,
            "defaultLanguage": IDIOMA,
            "defaultAudioLanguage": IDIOMA,
        },
        "status": status,
    }


def publicar(run_dir: Path, *, cliente, settings, titulo: str | None,
             publicar_em: datetime | None,
             agora: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
             ao_progredir: Callable[[EstadoPublicacao], None] | None = None,
             canal_id: str | None = None, canal_titulo: str | None = None,
             runs_root: Path | None = None, ator: Ator | None = None,
             conta_id: str | None = None) -> EstadoPublicacao:
    run_dir = Path(run_dir)
    trava = FileLock(str(_caminho(run_dir)) + ".lock", timeout=0)
    try:
        trava.acquire()
    except Timeout:
        raise PublicacaoEmAndamento("Publicação desta run já está em andamento") from None
    try:
        return _publicar(run_dir, cliente, settings, titulo, publicar_em, agora(), ao_progredir,
                         canal_id, canal_titulo, runs_root, ator=ator, conta_id=conta_id)
    finally:
        trava.release()


def marcar_agendamento_cancelado(run_dir: Path, quando: datetime) -> EstadoPublicacao:
    """Registra que o agendamento foi desfeito no YouTube: a data sai, a marca entra."""
    run_dir = Path(run_dir)
    trava = FileLock(str(_caminho(run_dir)) + ".lock", timeout=5)
    try:
        trava.acquire()
    except Timeout:
        raise PublicacaoEmAndamento("Publicação desta run está em andamento") from None
    try:
        estado = ler_estado(run_dir)
        if estado is None:
            raise PublicacaoRecusada("Run sem publicação registrada")
        estado.publicar_em = None
        estado.agendamento_cancelado_em = quando.isoformat()
        _gravar(run_dir, estado)
        return estado
    finally:
        trava.release()


def canal_da_retomada(run_dir: Path) -> str | None:
    """Canal de uma publicação que já começou no YouTube; `None` se nada subiu."""
    estado = ler_estado(run_dir)
    if estado is None or (estado.upload_uri is None and estado.video_id is None):
        return None
    return estado.canal_id


def verificar_pedido(run_dir: Path, *, titulo: str | None, publicar_em: datetime | None,
                     agora: datetime, canal_id: str | None = None,
                     canal_titulo: str | None = None) -> tuple[Embalagem, EstadoPublicacao]:
    """Tudo que recusa a publicação sem tocar a rede. Devolve o estado de partida."""
    embalagem = _validar_run(run_dir)
    estado = ler_estado(run_dir)
    if estado is not None and estado.etapa == "concluida":
        raise JaPublicado(f"Run já publicada: {estado.url}")
    if estado is None or (estado.upload_uri is None and estado.video_id is None):
        # Nada chegou ao YouTube ainda: o pedido novo vale inteiro.
        escolhido = titulo if titulo is not None else (
            embalagem.titulos[0].texto if embalagem.titulos else "")
        estado = EstadoPublicacao(
            etapa="enviando", titulo=_validar_titulo(escolhido),
            publicar_em=_validar_agenda(publicar_em, agora),
            total_bytes=(Path(run_dir) / "video" / "final.mp4").stat().st_size,
            canal_id=canal_id, canal_titulo=canal_titulo,
        )
    return embalagem, estado


def _registrar_marco(settings, run_dir: Path, estado: EstadoPublicacao, construir) -> None:
    """Grava o marco do desfecho no diário, depois de `publicacao.json` já estar no disco.

    A publicação escreve arquivo, não banco: aqui `registrar` recebe um `Database` e abre a
    conexão curta dele; a leitura da execução usa outra, fechada antes. O instante é o
    `atualizado_em` que acabou de ser gravado, para o preenchimento do passado remontar a
    mesma chave. Sem banco do Studio, ou com a execução desconhecida dele, nada é gravado e a
    publicação segue.
    """
    db_path = getattr(settings, "studio_db_path", None)
    if not db_path or not Path(db_path).is_file():
        return
    try:
        from zoneinfo import ZoneInfo

        from forge.domain.atividade import ler_instante
        from forge.repositories.connection import Database
        from forge.services.atividades import dados_da_execucao, registrar

        banco = Database(db_path)
        with banco.connection() as conn:
            dados = dados_da_execucao(conn, Path(run_dir).name)
        if dados is None:
            return
        marco = construir(
            dados, estado.canal_id or dados.canal_id, ler_instante(estado.atualizado_em),
            ZoneInfo(settings.mente_canal_fuso))
        registrar(banco, marco)
    except Exception as erro:  # noqa: BLE001 — o diário nunca derruba a publicação
        log.warning("atividade_nao_registrada", run=Path(run_dir).name, erro=str(erro))


def _marco_de_falha(run_dir: Path, estado: EstadoPublicacao, codigo: str, settings,
                    ator, conta_id) -> None:
    from forge.domain.atividade import marco_publicacao_falhou

    _registrar_marco(settings, run_dir, estado, lambda dados, canal, quando, fuso: (
        marco_publicacao_falhou(
            Path(run_dir).name, canal, estado.titulo, dados.snapshot, codigo, estado.erro,
            quando, ator, conta_id)))


def _publicar(run_dir, cliente, settings, titulo, publicar_em, agora, ao_progredir,
              canal_id=None, canal_titulo=None, runs_root=None, *, ator=None, conta_id=None):
    embalagem, estado = verificar_pedido(run_dir, titulo=titulo, publicar_em=publicar_em,
                                         agora=agora, canal_id=canal_id,
                                         canal_titulo=canal_titulo)
    video = run_dir / "video"
    estado.erro = estado.erro_codigo = None

    def salvar():
        _gravar(run_dir, estado)
        if ao_progredir:
            ao_progredir(estado)

    try:
        longo = None
        if estado.video_id is None and estado.upload_uri is None:
            # Só antes de qualquer envio: o vídeo que já existe não se reconfere.
            longo = conferir_ordem_do_short(
                run_dir, Path(runs_root) if runs_root else run_dir.parent, cliente,
                estado.publicar_em)
        if estado.video_id is None:
            estado.etapa = "enviando"
            _registrar_versao_editorial(video, estado)
            salvar()
            _enviar_video(cliente, settings, embalagem, estado, video / "final.mp4", salvar,
                          longo=longo)
        estado.etapa = "thumbnail"
        salvar()
        # Short: sem thumbnail, e a legenda já vai queimada no vídeo; enviar o
        # .srt duplicaria o texto no CC. O dado vem do artefato (embalagem).
        short = embalagem.formato == "short"
        if short:
            estado.thumbnail = "ok"
        if estado.thumbnail == "pendente":
            estado.thumbnail = _passo_opcional(
                lambda: cliente.definir_thumbnail(estado.video_id, video / "thumbnail.jpg"),
                video / "thumbnail.jpg", "thumbnail_recusada", estado)
            if estado.thumbnail == "ok":
                try:
                    estado.thumbnail_sha256 = hashlib.sha256((video / "thumbnail.jpg").read_bytes()).hexdigest()
                except OSError:
                    estado.thumbnail_sha256 = None
        estado.etapa = "legenda"
        salvar()
        if short:
            estado.legenda = "ok"
        if estado.legenda == "pendente":
            estado.legenda = _passo_opcional(
                lambda: cliente.enviar_legenda(estado.video_id, video / "legendas.srt",
                                               idioma=IDIOMA, nome="Português"),
                video / "legendas.srt", "legenda_recusada", estado)
        estado.etapa = "concluida"
        salvar()
        from forge.domain.atividade import marco_publicacao_concluida
        _registrar_marco(settings, run_dir, estado, lambda dados, canal, quando, fuso: (
            marco_publicacao_concluida(
                run_dir.name, canal, estado.video_id, estado.titulo, dados.snapshot,
                estado.publicar_em, quando, fuso, ator, conta_id)))
        db_path = getattr(settings, "studio_db_path", None)
        if estado.canal_id and db_path and Path(db_path).is_file():
            from sqlite3 import Error as DatabaseError
            from forge.repositories.connection import Database
            from forge.repositories.observacoes_canal import invalidar_catalogo
            try:
                invalidar_catalogo(Database(db_path), estado.canal_id)
            except DatabaseError as erro:
                # Upload já confirmado. O prazo normal do cache permite recuperação.
                log.warning("catalogo_invalidacao_falhou", canal=estado.canal_id, erro=type(erro).__name__)
        log.info("publicacao_concluida", run=run_dir.name, video_id=estado.video_id)
        return estado
    except YouTubeError as erro:
        estado.etapa = "falhou"
        estado.erro = str(erro)
        estado.erro_codigo = erro.codigo
        salvar()
        _marco_de_falha(run_dir, estado, erro.codigo, settings, ator, conta_id)
        log.warning("publicacao_falhou", run=run_dir.name, codigo=erro.codigo)
        raise


def _registrar_versao_editorial(video: Path, estado: EstadoPublicacao) -> None:
    entrada = video / "input.json"
    if entrada.is_file():
        try:
            fluxo = json.loads(entrada.read_text(encoding="utf-8")).get("fluxo_geracao") or {}
            estado.fluxo_geracao = fluxo.get("id", "padrao")
        except (OSError, ValueError, AttributeError):
            estado.fluxo_geracao = None
    aprovada = video / "abertura-aprovada.json"
    if aprovada.is_file():
        try:
            estado.abertura_sha256 = carregar_modelo(aprovada, AberturaAprovada).previa_sha256
            return
        except (OSError, ValueError):
            estado.abertura_sha256 = None
    roteiro = video / "roteiro.json"
    if roteiro.is_file():
        try:
            secoes = json.loads(roteiro.read_text(encoding="utf-8")).get("secoes", [])
            gancho = next((item.get("conteudo") for item in secoes if item.get("nome") == "Gancho"), None)
            if gancho:
                estado.abertura_sha256 = hashlib.sha256(gancho.encode("utf-8")).hexdigest()
        except (OSError, ValueError, AttributeError, TypeError):
            estado.abertura_sha256 = None


def _enviar_video(cliente, settings, embalagem, estado, arquivo, salvar, *, longo=None):
    def avancar(offset: int):
        estado.bytes_enviados = offset
        salvar()

    for tentativa in range(2):
        if estado.upload_uri is None:
            estado.upload_uri = cliente.iniciar_upload(
                montar_metadados(embalagem, estado, settings, longo=longo), estado.total_bytes)
            estado.bytes_enviados = 0
            salvar()
        try:
            recurso = cliente.enviar_arquivo(
                estado.upload_uri, arquivo, inicio=estado.bytes_enviados, ao_avancar=avancar)
            break
        except YouTubeSessaoExpirada:
            if tentativa:
                raise
            estado.upload_uri = None
    video_id = recurso.get("id") if isinstance(recurso, dict) else None
    if not isinstance(video_id, str) or not video_id:
        raise YouTubeError("Upload terminou sem id de vídeo na resposta do YouTube")
    estado.video_id = video_id
    estado.bytes_enviados = estado.total_bytes
    estado.upload_uri = None


def _passo_opcional(acao, arquivo: Path, aviso: str, estado: EstadoPublicacao) -> Passo:
    """Thumbnail e legenda: recusa vira aviso; cota e sessão interrompem."""
    if not arquivo.is_file():
        estado.avisos.append(f"{aviso}: {arquivo.name} ausente")
        return "recusada"
    try:
        acao()
        return "ok"
    except (YouTubeQuotaError, YouTubeAuthError):
        raise
    except YouTubeError as erro:
        estado.avisos.append(f"{aviso}: {erro}")
        return "recusada"


def registrar_falha_inesperada(run_dir: Path, erro: BaseException, *, settings=None,
                               ator: Ator | None = None, conta_id: str | None = None) -> None:
    """Erro fora do contrato (disco, bug): o estado não pode ficar "enviando"."""
    estado = ler_estado(run_dir)
    if estado is None or estado.etapa == "concluida":
        return
    estado.etapa = "falhou"
    estado.erro = f"Erro inesperado: {type(erro).__name__}: {erro}"
    estado.erro_codigo = "unexpected"
    _gravar(run_dir, estado)
    if settings is not None:
        _marco_de_falha(run_dir, estado, "unexpected", settings, ator, conta_id)


class Publicador:
    """Dispara publicações em segundo plano para o painel, uma por run.

    Upload é rede, não GPU: não passa pelo worker nem vira etapa da run, que já
    terminou. Se a API cair no meio, o estado em disco fica "enviando" sem
    ninguém trabalhando — `em_andamento` diz a diferença, e publicar de novo
    retoma a mesma sessão de upload.
    """

    def __init__(self, settings, *, canais=None, cliente_factory=None,
                 iniciar_thread=None):
        self.settings = settings
        # Vínculos de `acesso_canais` (`AcessoCanais`); sem padrão: quem publica diz de qual conta.
        self.canais = canais
        if cliente_factory is None:
            from forge.services.youtube import YouTubeClient
            cliente_factory = lambda credenciais: YouTubeClient(credenciais.access_token)  # noqa: E731
        self._cliente_factory = cliente_factory
        self._iniciar_thread = iniciar_thread or self._thread
        self._ativos: set[str] = set()
        self._trava = threading.Lock()

    @staticmethod
    def _thread(alvo) -> None:
        threading.Thread(target=alvo, name="forge-publicacao", daemon=True).start()

    def conectado(self) -> bool:
        return bool(self.canais and self.canais.listar())

    def em_andamento(self, run_dir: Path) -> bool:
        with self._trava:
            return str(Path(run_dir).resolve()) in self._ativos

    def _conferir_ordem(self, run_dir: Path, credenciais, titulo, publicar_em) -> None:
        """Short derivado: recusa na hora, antes da thread, para a API poder responder."""
        _, estado = verificar_pedido(run_dir, titulo=titulo, publicar_em=publicar_em,
                                     agora=datetime.now(timezone.utc))
        if estado.video_id is not None or estado.upload_uri is not None:
            return
        conferir_ordem_do_short(
            run_dir, Path(self.settings.studio_runs_dir),
            self._cliente_factory(credenciais), estado.publicar_em)

    def iniciar(self, run_dir: Path, *, titulo: str | None, publicar_em: datetime | None,
                canal_id: str | None = None, canais=None, ator: Ator | None = None,
                conta_id: str | None = None) -> None:
        canais = self.canais if canais is None else canais
        run_dir = Path(run_dir)
        chave = str(run_dir.resolve())
        with self._trava:
            if chave in self._ativos:
                raise PublicacaoEmAndamento("Publicação desta run já está em andamento")
            verificar_pedido(run_dir, titulo=titulo, publicar_em=publicar_em,
                             agora=datetime.now(timezone.utc))
            if canais is None or not canais.listar():
                raise YouTubeAuthError(
                    "Nenhum canal do YouTube conectado. Conecte o canal pelo Studio "
                    "(Entrar com Google ou aviso no topo da página)")
            # O que já subiu pertence ao canal gravado; o pedido só vale do zero.
            canal = canal_da_retomada(run_dir) or canal_id or canais.padrao()
            try:
                credenciais = canais.credenciais(canal)
            except KeyError:
                raise CanalDesconhecido(
                    f"Canal {canal} não está conectado; conecte-o de novo") from None
            canal_titulo = canais.titulo(canal)
            self._ativos.add(chave)

        def liberar():
            with self._trava:
                self._ativos.discard(chave)
            if fechar := getattr(credenciais, "liberar", None):
                fechar()

        try:
            # Rede com retentativas: fora da trava, com a run já reservada.
            self._conferir_ordem(run_dir, credenciais, titulo, publicar_em)
        except BaseException:
            liberar()
            raise

        def alvo():
            try:
                publicar(run_dir, cliente=self._cliente_factory(credenciais),
                         settings=self.settings, titulo=titulo, publicar_em=publicar_em,
                         canal_id=canal, canal_titulo=canal_titulo,
                         runs_root=Path(self.settings.studio_runs_dir),
                         ator=ator, conta_id=conta_id)
            except YouTubeError:
                pass  # já gravado no estado
            except Exception as erro:  # noqa: BLE001 — a thread não tem quem a ouça
                log.exception("publicacao_erro_inesperado", run=run_dir.name)
                registrar_falha_inesperada(run_dir, erro, settings=self.settings,
                                           ator=ator, conta_id=conta_id)
            finally:
                liberar()

        try:
            self._iniciar_thread(alvo)
        except Exception:
            liberar()
            raise


__all__ = [
    "CanalDesconhecido", "EstadoPublicacao", "OrdemDoShortRecusada", "conferir_ordem_do_short", "JaPublicado", "canal_da_retomada", "PublicacaoEmAndamento", "PublicacaoRecusada",
    "Publicador", "ler_estado", "marcar_agendamento_cancelado", "montar_metadados", "publicar", "verificar_pedido",
]
