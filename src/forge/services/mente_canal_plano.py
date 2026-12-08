"""Plano e execução da Mente: gera vídeo e Shorts derivados pela fila, dentro dos limites semanais."""
from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable, Collection
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import get_args
from zoneinfo import ZoneInfo

from forge.domain.atividade import marco_agendamento_cancelado
from forge.domain.embalagem import Embalagem
from forge.domain.formato import formato_da_run
from forge.agents.mente_canal_novidade import PautaCandidata, VereditoNovidade
from forge.domain.mente_canal_agenda import liberada_para_publicar
from forge.domain.mente_canal_experimentos import EstadoFluxo, TransicaoInvalida
from forge.domain.mente_canal_indicacoes import (
    ORIGEM_DO_AGENTE,
    ORIGENS_COM_TETO,
    RECUSAS_QUE_FECHAM_O_PEDIDO,
    TIPOS_QUE_INDICAM,
    FinalidadeVerificacao,
    IndicarPauta,
    chave_do_tema,
    LIMITE_JSON_INDICACOES,
    contar_autores,
    dentro_do_prazo,
    evidencia_faltante,
    origens_da_sessao,
    origens_implicitas,
    sem_autores_travados,
)
from forge.domain.mente_canal_variedade import (
    EixoPauta,
    ItemHistorico,
    Travas,
    autores_principais,
    calcular_travas,
    conferir_travas,
)
from forge.domain.mente_canal_plano import (
    DIAS_ORIGEM_SHORT,
    SEMANA,
    AcaoDecisao,
    AgendarPublicacao,
    DecisaoInvalida,
    EstadoDecisao,
    NovaPautaMente,
    PropostaPromocao,
    VerificarTema,
    cabe_no_limite_semanal,
)
from forge.gpu.liberadores import montar_broker
from forge.infrastructure.logging import get_logger
from forge.llms.model import build_chat_model
from forge.repositories.acesso_canais import AcessoCanais
from forge.repositories.board_criativo import BoardRepository, aprovar_pela_mente
from forge.repositories.fluxos_geracao import FluxosGeracaoRepository
from forge.repositories.mente_canal import MenteRepository
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.repositories.mente_canal_experimentos import ExperimentosRepository
from forge.repositories.mente_canal_indicacoes import IndicacaoDuplicada, IndicacoesRepository
from forge.repositories.mente_canal_plano import PlanoRepository
from forge.repositories.mente_canal_variedade import FamiliasRepository
from forge.repositories.operacao import OperacaoRepository
from forge.repositories.shorts import LoteEmAndamento, ShortsRepository
from forge.services.atividades import registrar_marco
from forge.services.board_criativo import snapshot_de_pauta
from forge.services.acervo import Acervo, AcervoIndisponivel, Livro, Passagem
from forge.services.control_plane import ControlPlaneService
from forge.services.mente_canal_execucao import RecusaRegra
from forge.services.mente_canal_experimentos import ExperimentosMente, versao_da_run
from forge.services.mente_canal_variedade import historico_longos
from forge.services.publicacao import (
    CanalDesconhecido,
    JaPublicado,
    OrdemDoShortRecusada,
    PublicacaoEmAndamento,
    PublicacaoRecusada,
    ler_estado,
    marcar_agendamento_cancelado,
)
from forge.services.shorts import ErroShorts, aprovar_propostas, elegivel, gerar_lote, sha_roteiro
from forge.services.youtube import (
    VideoJaPublico,
    YouTubeAuthError,
    YouTubeError,
    YouTubeQuotaError,
)

log = get_logger(__name__)

MARCA_MENTE = "mente_canal"
_MOTIVO_MAX = 500
_CATALOGO_BYTES = 7000  # abaixo de LIMITE_SAIDA, com folga
_LIVROS_MAX = 200  # o catálogo devolvido à Mente tem teto, como toda saída de ferramenta
_EM_PRODUCAO = ("queued", "preparing", "running", "pausing", "paused", "validating")
# O limite semanal é conferido e consumido sem intervalo: dois pedidos simultâneos não furam o teto.
_TRAVA_AGENDA = threading.Lock()


def _quando(publicar_em: str) -> datetime | None:
    """`publicar_em` do `publicacao.json` como data com fuso; ilegível devolve `None`."""
    try:
        quando = datetime.fromisoformat(publicar_em.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    return quando if quando.tzinfo else quando.replace(tzinfo=UTC)


@dataclass(frozen=True)
class ExecutoresMente:
    """Efeitos externos da Mente; os testes injetam falsos."""

    gerar_lote: Callable[[str, Path, str], None]
    publicar: Callable[[Path, str, datetime], None]
    cancelar_agendamento: Callable[[str], None]
    buscar_acervo: Callable[[str], list[Passagem]]
    # (tema, consultas, passagens) -> as que o juiz de relevância aprova.
    julgar_passagens: Callable[[str, list[str], list[Passagem]], list[Passagem]]
    livros_acervo: Callable[[], list[Livro]]
    # termo -> resultado de `DemandaService.pesquisar` (None = pulado, como na pausa). A sessão
    # injeta o serviço dela (`PlanoMente.usar_demanda`); fora de sessão não há demanda.
    pesquisar_demanda: Callable[[str], dict | None] | None = None
    # Variedade dos longos: juiz de novidade (candidata, histórico, janela de família), rotulador de
    # famílias (itens, famílias existentes) e detalhe de livro (`/books/{id}`, com autores).
    julgar_novidade: Callable[[PautaCandidata, list[ItemHistorico], int], VereditoNovidade] | None = None
    rotular_familias: Callable[[list[ItemHistorico], list[str]], dict[str, str]] | None = None
    detalhe_livro: Callable[[int], Livro] | None = None


@dataclass(frozen=True)
class Verificacao:
    """O que `verificar_tema` guardou de um tema sustentado; `gerar_video` usa isto, sem julgar de novo.

    `passagens` e `autores` são as sementes (no modo `gerar`, sem as de autor travado); `aprovadas`
    são todas as que o juiz de relevância aprovou, a forma que a indicação grava.
    """

    eixo: str
    familia: str | None
    autores: dict[str, int]
    julgada: bool
    motivo: str
    passagens: list[Passagem]
    tema: str = ""
    titulo: str = ""
    promessa: str = ""
    consultas: list[str] = field(default_factory=list)
    aprovadas: list[Passagem] = field(default_factory=list)
    demanda: dict | None = None
    modo: FinalidadeVerificacao = "gerar"
    julgada_em: datetime | None = None


def _recusa_de_trava(travas: Travas, codigo: str, mensagem: str) -> RecusaRegra:
    """A recusa diz o que travou e o que está livre: os eixos livres e, para autor, os travados."""
    livres = [e for e in get_args(EixoPauta) if e not in travas.eixos_travados]
    texto = f"{mensagem} Eixos livres agora: {', '.join(livres) or 'nenhum'}."
    if codigo == "autor_repetido":
        texto += f" Autores travados agora: {', '.join(sorted(travas.autores_travados))}."
    return RecusaRegra(codigo, texto)


def executores_reais(db, settings, canal: str, conta: str, *, publicador=None) -> ExecutoresMente:
    def gerar(lote_id: str, run_dir: Path, sha: str) -> None:
        threading.Thread(
            target=gerar_lote, args=(ShortsRepository(db), lote_id, run_dir, settings, None, sha),
            name="forge-mente-shorts", daemon=True,
        ).start()

    def publicar(run_dir: Path, titulo, publicar_em: datetime) -> None:
        from forge.services.publicacao import Publicador

        canais = AcessoCanais(db, conta, settings)
        (publicador or Publicador(settings, canais=canais)).iniciar(
            run_dir, titulo=titulo, publicar_em=publicar_em, canal_id=canal, canais=canais,
            ator="mente", conta_id=conta)

    def cancelar(video_id: str) -> None:
        from forge.services.youtube import YouTubeClient

        credenciais = AcessoCanais(db, conta, settings).credenciais(canal)
        YouTubeClient(credenciais.access_token).cancelar_agendamento(video_id)

    # Estes executores são montados a cada leitura de decisões e calendário: o cliente do
    # acervo só nasce na primeira busca e é reaproveitado por esta instância.
    acervo: list[Acervo] = []
    trava = threading.Lock()

    def cliente() -> Acervo:
        with trava:
            if not acervo:
                acervo.append(Acervo(settings.acervo_url, timeout=settings.acervo_timeout))
        return acervo[0]

    def buscar(consulta: str) -> list[Passagem]:
        return cliente().buscar(consulta, top=8)

    def julgar(tema: str, consultas: list[str], passagens: list[Passagem]) -> list[Passagem]:
        from forge.agents.research import julgar_relevancia

        # Mesmo modelo do escritor; com o LM Studio ele disputa a GPU, então vai pelo broker.
        slot = montar_broker(settings).exclusivo("llm") if settings.provider == "lm-studio" else nullcontext()
        with slot:
            aprovadas, _ = julgar_relevancia(build_chat_model(settings), tema, passagens, queries=consultas)
        return aprovadas

    def _slot():
        # Mesmo modelo do escritor; no LM Studio disputa a GPU, então vai pelo broker.
        return montar_broker(settings).exclusivo("llm") if settings.provider == "lm-studio" else nullcontext()

    def julgar_nov(candidata: PautaCandidata, historico: list[ItemHistorico], janela: int) -> VereditoNovidade:
        from forge.agents.mente_canal_novidade import julgar_novidade

        with _slot():
            return julgar_novidade(build_chat_model(settings), candidata, historico, janela_familia=janela)

    def rotular(itens: list[ItemHistorico], familias: list[str]) -> dict[str, str]:
        from forge.agents.mente_canal_novidade import rotular_familias

        with _slot():
            return rotular_familias(build_chat_model(settings), itens, familias)

    # Sem `pesquisar_demanda`: a demanda de `verificar_tema` é a da sessão (cota registrada e
    # teto de chamadas abertas único), injetada por `PlanoMente.usar_demanda`.
    return ExecutoresMente(
        gerar_lote=gerar, publicar=publicar, cancelar_agendamento=cancelar,
        buscar_acervo=buscar, julgar_passagens=julgar, livros_acervo=lambda: cliente().livros(),
        julgar_novidade=julgar_nov, rotular_familias=rotular,
        detalhe_livro=lambda book_id: cliente().livro(book_id),
    )


def _instante_de(texto: str | None) -> datetime | None:
    if not texto:
        return None
    try:
        quando = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return None
    return quando if quando.tzinfo is not None else quando.replace(tzinfo=UTC)


class PlanoMente:
    def __init__(
        self, db, settings, canal: str, *, dono: str, sessao_id: str | None = None,
        executores: ExecutoresMente | None = None, workflow_version: int = 1,
        git_commit: str = "scaffold", agora: Callable[[], datetime] = lambda: datetime.now(UTC),
        pedido: bool = False, tipo_sessao: str | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.canal = canal
        self.dono = dono
        self.sessao_id = sessao_id
        self._executores = executores
        self.workflow_version = workflow_version
        self.git_commit = git_commit
        self.agora = agora
        # Pedido do criador: vídeo extra, fora do vídeo do dia e limitado a um por sessão.
        self.pedido = pedido
        # Temas que o acervo sustentou nesta execução (`_normalizar`); `gerar_video` só aceita esses.
        # O último registro do mesmo tema vence.
        self._verificados: dict[str, Verificacao] = {}
        self._verificacoes = 0  # chamadas de `verificar_tema` que chegaram ao acervo
        self._julgamentos = 0  # chamadas ao juiz de novidade nesta execução
        # Rotulador de famílias que falhou não é chamado de novo nesta execução (cada chamada é modelo).
        self._rotulador_falhou = False
        # Tipo da sessão (`estudos`, `produtor`, ...): decide o modo de `verificar_tema` e as origens.
        self.tipo_sessao = tipo_sessao
        self.indicacoes = IndicacoesRepository(db)
        # Indicações cuja novidade o juiz julgou nesta execução (ids, por instância, como `_verificados`).
        self._indicacoes_julgadas: set[str] = set()
        self._indicacoes_criadas = 0
        # A indicação do pedido de vídeo com tema desta sessão (preenchida ao abrir o pedido).
        self.indicacao_pedido: str | None = None

    @property
    def executores(self) -> ExecutoresMente:
        if self._executores is None:
            self._executores = executores_reais(self.db, self.settings, self.canal, self.dono)
        return self._executores

    def usar_demanda(self, pesquisar: Callable[[str], dict | None] | None) -> None:
        """Troca só a demanda dos executores; o resto (acervo, publicação) fica como estava."""
        self._executores = replace(self.executores, pesquisar_demanda=pesquisar)

    def _run_dir(self, run_id: str) -> Path:
        return Path(self.settings.studio_runs_dir) / run_id

    # --- limites --------------------------------------------------------------
    def _geracoes(self, conn, *, short: bool, desde: datetime, com_pedidos: bool = True) -> int:
        """Runs marcadas da Mente no formato pedido criadas a partir de `desde`.

        `com_pedidos=False` deixa de fora os vídeos pedidos pelo criador: eles são extras.
        """
        if conn is None:
            with self.db.connection() as propria:
                return self._geracoes(propria, short=short, desde=desde, com_pedidos=com_pedidos)
        linhas = conn.execute(
            "SELECT created_at, json_extract(config_snapshot_json, '$.formato'), "
            "json_extract(config_snapshot_json, ?) FROM runs WHERE canal_id=? "
            "AND json_extract(config_snapshot_json, ?) IS NOT NULL",
            (f"$.{MARCA_MENTE}.pedido", self.canal, f"$.{MARCA_MENTE}"),
        ).fetchall()
        return sum(1 for criada, formato, pedido in linhas
                   if (formato == "short") == short and datetime.fromisoformat(criada) >= desde
                   and (com_pedidos or not pedido))

    def _inicio_do_dia(self) -> datetime:
        """Meia-noite de hoje no fuso da Mente: o dia do vídeo é o dia local do criador."""
        local = self.agora().astimezone(ZoneInfo(self.settings.mente_canal_fuso))
        return local.replace(hour=0, minute=0, second=0, microsecond=0)

    def geracoes_semana(self, conn=None) -> int:
        """Vídeos longos gerados pela Mente nos últimos 7 dias."""
        return self._geracoes(conn, short=False, desde=self.agora() - SEMANA)

    def geracoes_hoje(self, conn=None) -> int:
        """Vídeos longos da Mente desde a meia-noite local, sem os pedidos do criador."""
        return self._geracoes(conn, short=False, desde=self._inicio_do_dia(), com_pedidos=False)

    def shorts_semana(self, conn=None) -> int:
        """Shorts derivados aprovados pela Mente nos últimos 7 dias; teto próprio."""
        return self._geracoes(conn, short=True, desde=self.agora() - SEMANA)

    def video_do_dia_pendente(self) -> bool:
        """A meta diária ainda cabe hoje: nem cumprida nem barrada pelo teto semanal."""
        meta = self.settings.mente_canal_videos_por_dia
        if meta <= 0:
            return False
        with self.db.connection() as conn:
            return (self.geracoes_hoje(conn) < meta
                    and self.geracoes_semana(conn) < self.settings.mente_canal_max_geracoes_semana)

    def _conferir_limite(self, conn=None) -> None:
        """Teto do vídeo longo. Com `conn`, conta na transação que vai criar a run."""
        limite = self.settings.mente_canal_max_geracoes_semana
        if self.geracoes_semana(conn) >= limite:
            raise RecusaRegra(
                "limite_semanal_geracoes", f"Limite de {limite} vídeos longos pela Mente em 7 dias.")
        por_dia = self.settings.mente_canal_videos_por_dia
        # O pedido do criador é extra: o teto do dia não o barra (0 desliga a meta e o teto do dia).
        if not self.pedido and por_dia > 0 and self.geracoes_hoje(conn) >= por_dia:
            raise RecusaRegra(
                "limite_diario_geracoes", f"Limite de {por_dia} vídeo(s) longo(s) pela Mente por dia.")

    def _conferir_limite_shorts(self, conn=None) -> None:
        limite = self.settings.mente_canal_max_shorts_semana
        if self.shorts_semana(conn) >= limite:
            raise RecusaRegra(
                "limite_semanal_shorts", f"Limite de {limite} Shorts derivados pela Mente em 7 dias.")

    def _marca(self) -> dict:
        marca = {"sessao_id": self.sessao_id}
        if self.pedido:
            marca["pedido"] = True
        return {MARCA_MENTE: marca}

    def _conferir_pedido_unico(self, conn) -> None:
        """Um pedido gera no máximo um vídeo: conta, na transação da run, as já marcadas com a sessão."""
        if not self.pedido:
            return
        ja = conn.execute(
            "SELECT COUNT(*) FROM runs WHERE canal_id=? AND json_extract(config_snapshot_json, ?) = ? "
            "AND COALESCE(json_extract(config_snapshot_json, '$.formato'), 'longo') != 'short'",
            (self.canal, f"$.{MARCA_MENTE}.sessao_id", self.sessao_id),
        ).fetchone()[0]
        if ja:
            raise RecusaRegra("pedido_ja_atendido", "Este pedido já gerou o vídeo; um pedido gera um só.")

    # --- verificação no acervo ----------------------------------------------------
    @staticmethod
    def _normalizar(tema: str) -> str:
        return chave_do_tema(tema)

    def catalogo_acervo(self) -> dict:
        """Os livros do acervo, para a Mente escolher tema entre o que eles cobrem."""
        try:
            livros = self.executores.livros_acervo()
        except AcervoIndisponivel as erro:
            raise RecusaRegra("acervo_indisponivel", f"O acervo não respondeu: {erro}") from None
        # A saída da ferramenta é cortada em LIMITE_SAIDA (8000): corta-se aqui, por tamanho,
        # para o JSON chegar inteiro e a Mente saber (total x listados) que a lista foi aparada.
        saida = {"total": len(livros), "listados": 0, "livros": []}
        for livro in livros[:_LIVROS_MAX]:
            entrada = {
                "titulo": livro.title[:80], "autores": [a[:60] for a in livro.authors[:2]],
                "idiomas": livro.languages[:3], "assuntos": [a[:30] for a in livro.subjects[:3]],
            }
            if len(json.dumps({**saida, "livros": [*saida["livros"], entrada]}, ensure_ascii=False)) > _CATALOGO_BYTES:
                break
            saida["livros"].append(entrada)
            saida["listados"] = len(saida["livros"])
        return saida

    # --- variedade dos longos ----------------------------------------------------
    def _historico(self, conn=None) -> list[ItemHistorico]:
        return historico_longos(
            self.db, Path(self.settings.studio_runs_dir), self.canal, agora=self.agora(),
            dias_tema_falho=self.settings.mente_canal_dias_tema_falho, conn=conn)

    def _travas(self, historico: list[ItemHistorico]) -> Travas:
        s = self.settings
        return calcular_travas(
            historico, max_eixo_seguidos=s.mente_canal_max_eixo_seguidos,
            max_autor=s.mente_canal_max_autor_na_janela, janela_autor=s.mente_canal_janela_autor,
            janela_familia=s.mente_canal_janela_familia)

    def _historico_rotulado(self) -> list[ItemHistorico]:
        """Histórico dos longos com as famílias que faltam preenchidas numa chamada só ao rotulador."""
        historico = self._historico()
        sem_familia = [i for i in historico if i.familia is None]
        rotular = self.executores.rotular_familias
        if not sem_familia or rotular is None or self._rotulador_falhou:
            return historico
        existentes = list(dict.fromkeys(i.familia for i in historico if i.familia is not None))
        try:
            rotulos = rotular(sem_familia, existentes)
            if rotulos:
                FamiliasRepository(self.db).gravar(self.canal, rotulos)
        except Exception as erro:  # noqa: BLE001 - sem rótulo o item só fica fora da janela de família
            self._rotulador_falhou = True
            log.warning("mente_canal_familias_nao_rotuladas", canal=self.canal, itens=len(sem_familia),
                        tipo_erro=type(erro).__name__)
            return historico
        return self._historico()

    def _uso_dos_livros(self, historico: list[ItemHistorico]) -> dict[int, datetime]:
        """`book_id` -> data do longo mais recente que o citou (`video/citacoes.json` do histórico)."""
        runs_dir = Path(self.settings.studio_runs_dir)
        uso: dict[int, datetime] = {}

        def usar(livro: object, quando: datetime) -> None:
            if isinstance(livro, int) and not isinstance(livro, bool):
                if livro not in uso or quando > uso[livro]:
                    uso[livro] = quando

        sem_citacoes: dict[str, datetime] = {}
        for item in historico:
            if item.run_id is None:
                continue
            caminho = runs_dir / item.run_id / "video" / "citacoes.json"
            if not caminho.is_file():
                # Run em produção ou pausada ainda não tem citações: valem as passagens verificadas.
                sem_citacoes[item.run_id] = item.quando
                continue
            try:
                entradas = json.loads(caminho.read_text(encoding="utf-8"))
                if not isinstance(entradas, list):
                    raise ValueError("citacoes.json não é lista")
            except (OSError, ValueError) as erro:
                log.warning("mente_canal_historico_ilegivel", chave=item.chave, motivo=f"citacoes: {erro}")
                continue
            for entrada in entradas:
                usar(entrada.get("book_id") if isinstance(entrada, dict) else None, item.quando)
        for run_id, livros in self._livros_verificados(list(sem_citacoes)).items():
            for livro in livros:
                usar(livro, sem_citacoes[run_id])
        return uso

    def _livros_verificados(self, run_ids: list[str]) -> dict[str, list[object]]:
        """`run_id` -> `book_id` das passagens verificadas no snapshot (`variedade.passagens`)."""
        if not run_ids:
            return {}
        marcas = ",".join("?" * len(run_ids))
        with self.db.connection() as conn:
            linhas = conn.execute(
                f"SELECT id, config_snapshot_json FROM runs WHERE id IN ({marcas})", run_ids).fetchall()
        livros: dict[str, list[object]] = {}
        for linha in linhas:
            try:
                snapshot = json.loads(linha["config_snapshot_json"] or "{}")
            except ValueError as erro:
                log.warning("mente_canal_historico_ilegivel", chave=linha["id"], motivo=f"snapshot: {erro}")
                continue
            variedade = snapshot.get("variedade") if isinstance(snapshot, dict) else None
            passagens = variedade.get("passagens") if isinstance(variedade, dict) else None
            if isinstance(passagens, list):
                livros[linha["id"]] = [p.get("book_id") for p in passagens if isinstance(p, dict)]
        return livros

    def _reserva(self, historico: list[ItemHistorico], travados: frozenset[str], base: dict) -> list[dict]:
        """Livros para a pauta de reserva: os nunca usados primeiro, depois o uso mais antigo."""
        try:
            livros = self.executores.livros_acervo()
        except AcervoIndisponivel as erro:
            raise RecusaRegra("acervo_indisponivel", f"O acervo não respondeu: {erro}") from None
        uso = self._uso_dos_livros(historico)
        # sorted é estável: entre os nunca usados fica a ordem do catálogo.
        candidatos = sorted(livros[:_LIVROS_MAX], key=lambda lv: (lv.id in uso, uso.get(lv.id) or datetime.min.replace(tzinfo=UTC)))
        quantos = self.settings.mente_canal_reserva_livros
        detalhes_restantes = 3 * quantos
        reserva: list[dict] = []
        for livro in candidatos:
            if len(reserva) >= quantos:
                break
            autores = livro.authors
            if self.executores.detalhe_livro is not None:
                if detalhes_restantes <= 0:
                    # Sem detalhe o autor é desconhecido: listar o livro poderia devolver autor travado.
                    break
                detalhes_restantes -= 1
                try:
                    autores = self.executores.detalhe_livro(livro.id).authors
                except Exception as erro:  # noqa: BLE001 - sem detalhe o livro segue, com autores vazios
                    log.warning("mente_canal_detalhe_livro_falhou", canal=self.canal, livro=livro.id,
                                tipo_erro=type(erro).__name__)
                    autores = []
            if travados & set(autores):
                continue
            usado = uso.get(livro.id)
            entrada = {
                "titulo": livro.title[:80], "autores": [a[:60] for a in autores[:2]],
                "idiomas": livro.languages[:3], "assuntos": [a[:30] for a in livro.subjects[:3]],
                "usado_em": usado.isoformat() if usado is not None else None,
            }
            if len(json.dumps({**base, "reserva": [*reserva, entrada]}, ensure_ascii=False)) > _CATALOGO_BYTES:
                break
            reserva.append(entrada)
        return reserva

    def estado_variedade(self) -> dict:
        """O que o rodízio trava agora e os livros do acervo para uma pauta de reserva."""
        historico = self._historico_rotulado()
        travas = self._travas(historico)
        janela = self.settings.mente_canal_janela_familia
        base = {
            "eixos_travados": sorted(travas.eixos_travados),
            "eixos_livres": [e for e in get_args(EixoPauta) if e not in travas.eixos_travados],
            "autores_travados": sorted(travas.autores_travados),
            "familias_recentes": list(travas.familias_recentes),
            "ultimos": [
                {"tema": i.tema[:120], "eixo": i.eixo, "familia": i.familia,
                 "autores": sorted(autores_principais(i.autores))}
                for i in historico[:janela]
            ],
        }
        return {**base, "reserva": self._reserva(historico, travas.autores_travados, base)}

    def _julgar_novidade(self, candidata: PautaCandidata, historico: list[ItemHistorico]) -> VereditoNovidade | None:
        """Até 2 tentativas, dentro do teto da execução; `None` quando não julgou (falha ou sem juiz)."""
        julgar = self.executores.julgar_novidade
        if julgar is None:
            log.warning("mente_canal_novidade_nao_julgada", canal=self.canal, motivo="sem_juiz")
            return None
        teto = self.settings.mente_canal_max_julgamentos
        for tentativa in (1, 2):
            if tentativa > 1 and self._julgamentos >= teto:
                break
            self._julgamentos += 1
            try:
                return julgar(candidata, historico, self.settings.mente_canal_janela_familia)
            except Exception as erro:  # noqa: BLE001 - juiz que falha não bloqueia a geração
                log.warning("mente_canal_juiz_novidade_falhou", canal=self.canal, tentativa=tentativa,
                            tipo_erro=type(erro).__name__)
        log.warning("mente_canal_novidade_nao_julgada", canal=self.canal, motivo="falhou")
        return None

    @staticmethod
    def _limite_verificacoes(teto: int) -> RecusaRegra:
        return RecusaRegra(
            "limite_verificacoes",
            f"Já houve {teto} verificações nesta execução. Pare de buscar e relate ao criador "
            "o que encontrou (use catalogo_acervo para saber o que o acervo cobre).")

    # --- quadro de indicações ------------------------------------------------------
    def _no_quadro(self, acao: str, indicacao_id: str | None, escrever: Callable[[], bool]) -> bool:
        """Escrita no quadro durante uma verificação: falha do banco vira log e `False`, nunca troca a
        recusa nem a resposta que quem chamou espera (a varredura e a próxima verificação a refazem)."""
        try:
            return escrever()
        except sqlite3.Error as erro:
            log.warning("mente_canal_indicacao_nao_gravada", canal=self.canal, sessao_id=self.sessao_id,
                        acao=acao, indicacao_id=indicacao_id, tipo_erro=type(erro).__name__)
            return False

    def _verificacao_gravavel(self, v: Verificacao, agora: datetime) -> dict:
        """A verificação como a indicação grava: todas as aprovadas, sem o filtro de autor (ele é do momento)."""
        autores = contar_autores(v.aprovadas)
        livros: dict[int, str] = {}
        for p in v.aprovadas:
            livros.setdefault(p.book_id, p.book_title)
        return {
            "consultas": list(v.consultas),
            "livros": [{"book_id": b, "titulo": t} for b, t in livros.items()],
            "autores": autores,
            "autores_principais": sorted(autores_principais(autores)),
            "passagens": [p.model_dump() for p in v.aprovadas],
            "verificada_em": agora.isoformat(),
        }

    def _novidade_gravavel(self, v: Verificacao, mesmo_assunto_de: str | None = None) -> dict:
        return {
            "julgada": v.julgada, "motivo": v.motivo, "mesmo_assunto_de": mesmo_assunto_de,
            "julgada_em": v.julgada_em.isoformat() if v.julgada_em is not None else None,
            "sessao_id": self.sessao_id,
        }

    def _alvo_da_verificacao(self, e: VerificarTema) -> dict | None:
        """A indicação que esta verificação reverifica, já conferida; `None` sem alvo."""
        indicacao_id = e.indicacao_id
        if indicacao_id is None:
            # No pedido com tema, a verificação sem id é a da indicação do pedido enquanto ela está aberta.
            if self.indicacao_pedido is None:
                return None
            ind = self.indicacoes.obter(self.canal, self.indicacao_pedido)
            if ind is None or ind["estado"] != "aberta":
                return None
        elif self.indicacao_pedido is not None and indicacao_id != self.indicacao_pedido:
            raise RecusaRegra("indicacao_do_pedido",
                              "Este pedido verifica a indicação do tema do criador; não escolha outra.")
        else:
            ind = self.indicacoes.obter(self.canal, indicacao_id)
        if ind is None or ind["estado"] != "aberta":
            raise RecusaRegra("indicacao_indisponivel",
                              "Esta indicação não está aberta no quadro deste canal; escolha outra.")
        pedido = ind["pedido_sessao_id"]
        if pedido is not None and pedido != self.sessao_id:
            raise RecusaRegra("indicacao_do_pedido",
                              "Esta indicação é do pedido de vídeo de outra sessão; escolha outra.")
        if ind["verificacao"] is not None and chave_do_tema(ind["tema"]) != chave_do_tema(e.tema):
            raise RecusaRegra("tema_diferente_da_indicacao",
                              f"A indicação é sobre '{ind['tema']}'; verifique com esse tema exato.")
        return ind

    def _conferir_quadro(self, chave: str) -> None:
        """Pauta que o criador descartou ou que o juiz já reprovou pelo assunto não volta (sem juiz)."""
        if self.indicacoes.por_tema(self.canal, chave, estados=("descartada",)) is not None:
            raise RecusaRegra("indicacao_descartada",
                              "O criador descartou esta pauta do quadro; proponha outro assunto.")
        reprovada = self.indicacoes.por_tema(
            self.canal, chave, estados=("reprovada",), motivo_codigo="tema_parecido")
        if reprovada is not None:
            motivo = (reprovada["novidade"] or {}).get("motivo") or reprovada["motivo"] or "mesmo assunto"
            raise RecusaRegra(
                "tema_parecido",
                f"Esta pauta já foi reprovada por repetir o assunto de um vídeo do canal. Motivo: {motivo}. "
                "Proponha outro assunto.")

    @staticmethod
    def _recusa_tema_parecido(historico: list[ItemHistorico], veredito: VereditoNovidade) -> RecusaRegra:
        parecido = next((i for i in historico if i.chave == veredito.mesmo_assunto_de), None)
        qual = (f"'{parecido.titulo}' (tema: '{parecido.tema}')" if parecido is not None
                else veredito.mesmo_assunto_de)
        return RecusaRegra(
            "tema_parecido",
            f"A pauta repete o assunto de um vídeo do canal: {qual}. "
            f"Motivo: {veredito.motivo or 'mesmo assunto'}. Proponha outro assunto.")

    def _limite_julgamentos(self) -> None:
        teto_juiz = self.settings.mente_canal_max_julgamentos
        if self._julgamentos >= teto_juiz:
            raise RecusaRegra(
                "limite_julgamentos",
                f"Já houve {teto_juiz} julgamentos de novidade nesta execução. Pare de propor pautas "
                "e relate ao criador o que tentou e o que travou.")

    def _gravar_tema_parecido(
        self, alvo: dict | None, v: Verificacao, veredito: VereditoNovidade, modo: FinalidadeVerificacao
    ) -> None:
        """Reprova a indicação reverificada, ou grava a reprovada do Estudos e do Analista; nunca derruba a recusa."""
        novidade = self._novidade_gravavel(v, veredito.mesmo_assunto_de)
        try:
            if alvo is not None:
                self.indicacoes.atualizar_novidade(self.canal, alvo["id"], eixo=v.eixo, familia=v.familia,
                                                   novidade=novidade, agora=self.agora())
                self.indicacoes.fechar(self.canal, alvo["id"], "reprovada", codigo="tema_parecido",
                                       motivo=veredito.motivo or None, agora=self.agora())
            elif self.tipo_sessao in TIPOS_QUE_INDICAM:
                self.indicacoes.criar(
                    self.canal, origem=ORIGEM_DO_AGENTE[self.tipo_sessao], tema=v.tema, titulo=v.titulo,
                    promessa=v.promessa, evidencia={}, verificacao=None, novidade=novidade, eixo=v.eixo,
                    familia=v.familia, sessao_id=self.sessao_id, agente=self.tipo_sessao, estado="reprovada",
                    motivo_codigo="tema_parecido", motivo=veredito.motivo or None, agora=self.agora())
        except sqlite3.Error as erro:
            log.warning("mente_canal_indicacao_nao_gravada", canal=self.canal, sessao_id=self.sessao_id,
                        modo=modo, indicacao_id=alvo["id"] if alvo else None, tipo_erro=type(erro).__name__)

    def _gravar_reverificacao(self, alvo: dict, v: Verificacao, julgou: bool, agora: datetime, *,
                              proteger: bool = True) -> bool:
        """A verificação nova vai para a indicação; o veredicto só quando o juiz respondeu agora.

        Falha do banco devolve `False` (log `mente_canal_indicacao_nao_gravada`), como indicação que saiu.
        Com `proteger=False` (o caminho de `gerar_video`) o erro do banco sobe como está: `False` fica só
        para a indicação que não está mais aberta, e uma trava passageira não a dá por perdida."""
        if julgou or not (alvo["novidade"] or {}).get("julgada"):
            eixo, familia, novidade = v.eixo, v.familia, self._novidade_gravavel(v)
        else:
            # Juiz que falhou não apaga o veredicto gravado (nem a família que segura o rodízio).
            eixo, familia, novidade = alvo["eixo"], alvo["familia"], alvo["novidade"]
        verificacao = self._verificacao_gravavel(v, agora)
        def escrever() -> bool:
            return self.indicacoes.atualizar_verificacao(
                self.canal, alvo["id"], tema=v.tema, titulo=v.titulo, promessa=v.promessa, eixo=eixo,
                familia=familia, verificacao=verificacao, novidade=novidade, agora=agora)

        gravou = self._no_quadro("reverificar", alvo["id"], escrever) if proteger else escrever()
        if gravou and julgou:
            self._indicacoes_julgadas.add(alvo["id"])
        return gravou

    def verificar_tema(self, e: VerificarTema) -> dict:
        """Julga a novidade e o rodízio; só então roda as consultas no acervo e confere o autor.

        No modo `indicar` (sempre no Estudos e no Analista) só o mesmo assunto recusa: o rodízio, a
        família e o autor travado viram informação do momento. Com `indicacao_id`, reverifica uma
        indicação aberta e grava nela o resultado.
        """
        teto = self.settings.mente_canal_max_verificacoes
        if self._verificacoes >= teto:
            # Sem verificação sobrando, julgar a pauta só gastaria modelo.
            raise self._limite_verificacoes(teto)
        # Antes do rotulador: sem julgamento sobrando, rotular o histórico só gastaria modelo.
        self._limite_julgamentos()
        alvo = self._alvo_da_verificacao(e)
        try:
            return self._verificar_com_alvo(e, alvo)
        except RecusaRegra as recusa:
            if alvo is not None and alvo["pedido_sessao_id"] == self.sessao_id \
                    and recusa.codigo in RECUSAS_QUE_FECHAM_O_PEDIDO:
                self._no_quadro("fechar_pedido", alvo["id"],
                                lambda: self.fechar_indicacao_do_pedido(recusa.codigo, str(recusa)))
            raise

    def _verificar_com_alvo(self, e: VerificarTema, alvo: dict | None) -> dict:
        modo: FinalidadeVerificacao = "indicar" if self.tipo_sessao in TIPOS_QUE_INDICAM else e.finalidade
        # Daqui em diante a pauta é julgada de novo: se não passar, um registro anterior do mesmo
        # tema deixa de valer (só limite e acervo fora do ar o mantêm, porque não a julgaram).
        chave = self._normalizar(e.tema)
        if alvo is None or alvo["pedido_sessao_id"] is None:  # o pedido do criador pula o quadro
            try:
                self._conferir_quadro(chave)
            except RecusaRegra as recusa:
                self._verificados.pop(chave, None)
                if alvo is not None:
                    # O assunto já foi reprovado, ou a gêmea descartada pelo criador barra o tema para
                    # sempre: a indicação aberta do mesmo tema nunca mais passaria, e sai do quadro.
                    self._no_quadro("fechar", alvo["id"], lambda: self.indicacoes.fechar(
                        self.canal, alvo["id"], "reprovada", codigo=recusa.codigo, motivo=str(recusa),
                        agora=self.agora()))
                raise
        # A indicação já verificada guarda tema, título e promessa; a nunca verificada (a do pedido)
        # adota os da entrada.
        verificada = alvo is not None and alvo["verificacao"] is not None
        tema = alvo["tema"] if verificada else e.tema
        titulo = (alvo["titulo"] if verificada else "") or e.titulo
        promessa = (alvo["promessa"] if verificada else "") or e.promessa
        historico = self._historico_rotulado()
        veredito = self._julgar_novidade(PautaCandidata(tema=tema, titulo=titulo, promessa=promessa), historico)
        agora = self.agora()
        if veredito is not None:
            eixo, familia = veredito.eixo, veredito.familia
        elif verificada and (alvo["novidade"] or {}).get("julgada"):
            # Juiz que falhou: vale o veredicto gravado na indicação, não o eixo declarado.
            eixo, familia = alvo["eixo"] or e.eixo, alvo["familia"]
        else:
            eixo, familia = e.eixo, None
        base = Verificacao(
            eixo=eixo, familia=familia, autores={}, julgada=veredito is not None,
            motivo=veredito.motivo if veredito is not None else "", passagens=[], tema=tema, titulo=titulo,
            promessa=promessa, consultas=list(e.consultas), modo=modo,
            julgada_em=agora if veredito is not None else None)
        if veredito is not None and veredito.mesmo_assunto_de is not None:
            self._verificados.pop(chave, None)
            self._gravar_tema_parecido(alvo, base, veredito, modo)
            raise self._recusa_tema_parecido(historico, veredito)
        travas = self._travas(historico)
        if modo == "gerar":
            trava = conferir_travas(travas, eixo=eixo, autores={}, familia=familia)
            if trava is not None:
                # Rodízio e família nunca reprovam indicação: ela fica aberta, com o veredicto novo.
                self._verificados.pop(chave, None)
                if alvo is not None and veredito is not None and self._no_quadro(
                        "atualizar_novidade", alvo["id"], lambda: self.indicacoes.atualizar_novidade(
                            self.canal, alvo["id"], eixo=eixo, familia=familia,
                            novidade=self._novidade_gravavel(base), agora=agora)):
                    self._indicacoes_julgadas.add(alvo["id"])
                raise _recusa_de_trava(travas, *trava)

        self._verificacoes += 1  # só a pauta que passou do juiz e do rodízio gasta verificação
        por_path: dict[str, Passagem] = {}
        for consulta in e.consultas:
            try:
                achadas = self.executores.buscar_acervo(consulta)
            except AcervoIndisponivel as erro:
                raise RecusaRegra("acervo_indisponivel", f"O acervo não respondeu: {erro}") from None
            for passagem in achadas:
                por_path.setdefault(passagem.path, passagem)
        pool = list(por_path.values())
        aprovadas, juiz = pool, "desligado"
        if self.settings.juiz_relevancia and pool:
            try:
                aprovadas = self.executores.julgar_passagens(e.tema, e.consultas, pool)
                juiz = "aplicado"
            except Exception as erro:  # noqa: BLE001 - como a pesquisa: sem juiz, vale o pool inteiro
                juiz = "falhou"
                log.warning("mente_canal_juiz_falhou", canal=self.canal, tipo_erro=type(erro).__name__)
        aprovadas = list({p.path: p for p in aprovadas}.values())
        minimo = self.settings.research_min_sources
        if modo == "indicar":
            # O autor travado é do momento: a indicação guarda todas, e o filtro vale no consumo.
            sementes, descartadas_por_autor = aprovadas, 0
        else:
            # Passagem só de autor travado não pode sustentar a pauta nem semear a pesquisa da run:
            # sai antes da contagem. Passagem sem autor, ou com algum autor livre, fica.
            sementes, descartadas_por_autor = sem_autores_travados(aprovadas, travas.autores_travados)
        sustentado = len(sementes) >= minimo
        autores = contar_autores(sementes)
        trava_agora = None
        if sustentado:
            trava = conferir_travas(travas, eixo=eixo, autores=autores, familia=familia)
            trava_agora = trava[0] if trava is not None else None
        # Demanda só para tema que o acervo sustenta; falha ou ausência deixa a chave de fora.
        demanda = None
        pesquisar = self.executores.pesquisar_demanda
        if sustentado and pesquisar is not None:
            try:
                demanda = pesquisar(e.tema)
            except Exception as erro:  # noqa: BLE001 - sinal extra, nunca derruba a verificação
                log.warning("mente_canal_demanda_falhou", canal=self.canal, tipo_erro=type(erro).__name__)
        verificacao = replace(base, autores=autores, passagens=sementes, aprovadas=aprovadas, demanda=demanda)
        if sustentado:
            # Travada também fica registrada: `gerar_video` recusa depois, com a regra.
            self._verificados[chave] = verificacao
        else:
            self._verificados.pop(chave, None)
        if alvo is not None:
            # O destino da indicação conta as aprovadas antes do filtro de autor: a trava não a reprova.
            if len(aprovadas) >= minimo:
                self._gravar_reverificacao(alvo, verificacao, veredito is not None, agora)
            else:
                self._no_quadro("fechar", alvo["id"], lambda: self.indicacoes.fechar(
                    self.canal, alvo["id"], "reprovada", codigo="nao_sustentado",
                    motivo="O acervo não sustenta mais o tema.", agora=agora))
            if alvo["pedido_sessao_id"] == self.sessao_id:
                # O pedido não espera por outra rodada: sem sementes livres ou com trava, fecha na hora.
                if trava_agora is not None and modo == "gerar":
                    self._no_quadro("fechar_pedido", alvo["id"], lambda: self.fechar_indicacao_do_pedido(
                        trava_agora, f"O tema do pedido está travado pelo rodízio: {trava_agora}."))
                elif not sustentado and len(aprovadas) >= minimo:
                    self._no_quadro("fechar_pedido", alvo["id"], lambda: self.fechar_indicacao_do_pedido(
                        "autor_repetido", "As passagens do tema são de autores travados no rodízio."))
        log.info("mente_canal_tema_verificado", canal=self.canal, sessao_id=self.sessao_id, modo=modo,
                 indicacao_id=alvo["id"] if alvo else None, recebidas=len(pool), aprovadas=len(aprovadas),
                 descartadas_por_autor=descartadas_por_autor, fontes=len(sementes), minimo=minimo, juiz=juiz,
                 sustentado=sustentado, eixo=eixo, familia=familia, julgada=veredito is not None,
                 trava=trava_agora)
        saida = {
            "tema": e.tema,
            "consultas": e.consultas,
            "passagens": [
                {"path": p.path, "livro": p.book_title, "autores": p.authors, "trecho": p.text[:300]}
                for p in sementes[:15]
            ],
            "recebidas": len(pool),
            "aprovadas": len(aprovadas),
            "descartadas_por_autor": descartadas_por_autor,
            "juiz": juiz,
            "fontes_distintas": len(sementes),
            "livros": sorted({p.book_title for p in sementes}),
            "minimo": minimo,
            "sustentado": sustentado,
        }
        if sustentado:
            saida["variedade"] = {
                "eixo": eixo, "familia": familia, "autores_principais": sorted(autores_principais(autores)),
                "julgada": veredito is not None, "liberada": trava_agora is None, "trava": trava_agora,
                "modo": modo,
            }
            if alvo is not None:
                saida["variedade"]["indicacao_id"] = alvo["id"]
        if alvo is not None:
            atual = self.indicacoes.obter(self.canal, alvo["id"])
            saida["indicacao"] = {"id": alvo["id"], "estado": atual["estado"] if atual else None}
        if demanda is not None:
            saida["demanda"] = demanda
        return saida

    def _evidencia_da_indicacao(self, e: IndicarPauta, v: Verificacao) -> dict:
        """Confere no banco o que a indicação cita e devolve a evidência como ela é gravada."""
        if e.licoes:
            ids = set(e.licoes)
            with self.db.connection() as conn:
                achadas = conn.execute(
                    f"SELECT id FROM mente_canal_licoes WHERE canal_id=? AND id IN ({','.join('?' * len(ids))})",
                    [self.canal, *ids]).fetchall()
            if len(achadas) != len(ids):
                raise RecusaRegra("licao_desconhecida", "Alguma lição citada não existe neste canal.")
        estudos = EstudosRepository(self.db)
        for video_id in e.videos:
            if estudos.video(self.canal, video_id) is None:
                raise RecusaRegra("video_nao_estudado", f"O vídeo {video_id} não foi estudado neste canal.")
        if e.dado_canal is not None and e.dado_canal.video_id is not None:
            with self.db.connection() as conn:
                achado = conn.execute("SELECT 1 FROM catalogo_canal WHERE canal_id=? AND video_id=?",
                                      (self.canal, e.dado_canal.video_id)).fetchone()
            if achado is None:
                raise RecusaRegra("video_desconhecido",
                                  f"O vídeo {e.dado_canal.video_id} não está no catálogo deste canal.")
        ideia = None
        if e.ideia_board is not None:
            guardadas = BoardRepository(self.db, self.dono, self.canal).ler()[0].guardadas
            achada = next((i for i in guardadas if i.id == e.ideia_board), None)
            if achada is None:
                raise RecusaRegra("ideia_desconhecida", "Esta ideia não está guardada no Board do canal.")
            ideia = {"id": achada.id, "titulo": achada.pauta.titulo or achada.pauta.tema}
        demanda = None
        if v.demanda is not None:
            demanda = {k: v.demanda[k] for k in ("termo", "estado", "demanda", "concorrencia") if k in v.demanda}
        return {
            "licoes": list(dict.fromkeys(e.licoes)), "videos": list(dict.fromkeys(e.videos)),
            "dado_canal": e.dado_canal.model_dump() if e.dado_canal is not None else None,
            "ideia_board": ideia, "demanda": demanda, "pedido": None,
            "conversa": self.sessao_id if e.origem == "criador" and self.tipo_sessao in ("conversa", None) else None,
        }

    def _criar_indicacao(
        self, *, origem: str, tema: str, titulo: str, promessa: str, angulo: str, evidencia: dict,
        verificacao: Verificacao, com_teto: bool,
    ) -> str:
        """Grava a indicação com a verificação desta execução; os tetos são conferidos na transação que insere.

        Tema já aberto no quadro levanta `IndicacaoDuplicada` (com o id da existente).
        """
        agora = self.agora()
        with self.db.transaction(immediate=True) as conn:
            if com_teto:
                abertas = IndicacoesRepository.contar_abertas(self.canal, ORIGENS_COM_TETO, conn=conn)
                if abertas >= self.settings.mente_canal_max_indicacoes_abertas:
                    raise RecusaRegra(
                        "limite_indicacoes_abertas",
                        f"O quadro já tem {abertas} indicações abertas dos agentes; deixe o criador e o "
                        "Produtor esvaziá-lo antes de indicar mais.")
            iid = self.indicacoes.criar(
                self.canal, origem=origem, tema=tema, titulo=titulo or verificacao.titulo,
                promessa=promessa or verificacao.promessa, angulo=angulo, evidencia=evidencia,
                verificacao=self._verificacao_gravavel(verificacao, agora),
                novidade=self._novidade_gravavel(verificacao), eixo=verificacao.eixo,
                familia=verificacao.familia, sessao_id=self.sessao_id, agente=self.tipo_sessao,
                agora=agora, conn=conn)
        if verificacao.julgada:
            self._indicacoes_julgadas.add(iid)
        if com_teto:
            self._indicacoes_criadas += 1
        return iid

    # --- indicação do pedido de vídeo com tema -------------------------------------------
    def abrir_indicacao_do_pedido(self, texto: str) -> str:
        """A indicação `criador` do pedido desta sessão, sem verificação; idempotente por sessão."""
        existente = self.indicacoes.do_pedido(self.sessao_id) if self.sessao_id else None
        if existente is not None:
            self.indicacao_pedido = existente["id"]
            return existente["id"]
        texto = texto.strip()
        evidencia = {"licoes": [], "videos": [], "dado_canal": None, "ideia_board": None, "demanda": None,
                     "pedido": texto, "conversa": None}
        iid = self.indicacoes.criar(
            self.canal, origem="criador", tema=texto[:200], evidencia=evidencia, verificacao=None,
            novidade=None, eixo=None, familia=None, sessao_id=self.sessao_id, agente=self.tipo_sessao,
            pedido_sessao_id=self.sessao_id, agora=self.agora())
        self.indicacao_pedido = iid
        return iid

    def fechar_indicacao_do_pedido(self, codigo: str, motivo: str) -> bool:
        """Fecha `reprovada` a indicação do pedido se ainda está aberta; sem indicação, nada a fechar."""
        if self.indicacao_pedido is None:
            return False
        return self.indicacoes.fechar(self.canal, self.indicacao_pedido, "reprovada", codigo=codigo,
                                      motivo=motivo[:500] or None, agora=self.agora())

    def pedido_aberto(self) -> bool:
        """A indicação do pedido desta sessão existe e ainda está aberta (lida agora, no banco)."""
        if self.indicacao_pedido is None:
            return False
        ind = self.indicacoes.obter(self.canal, self.indicacao_pedido)
        return ind is not None and ind["estado"] == "aberta"

    # --- quadro filtrado pelas travas -------------------------------------------------
    def travas_agora(self) -> Travas:
        """Travas do histórico de agora, sem rotular (nada de modelo)."""
        return self._travas(self._historico())

    @staticmethod
    def _sementes(ind: dict, travas: Travas) -> list[Passagem]:
        """As passagens gravadas, sem as de autores todos travados agora (o filtro R9 no consumo).

        Passagem gravada que não valida é pulada com log, como o JSON ilegível no repositório."""
        brutas = (ind.get("verificacao") or {}).get("passagens")
        passagens: list[Passagem] = []
        for bruta in brutas if isinstance(brutas, list) else []:
            try:
                passagens.append(Passagem.model_validate(bruta))
            except ValueError:
                log.warning("mente_canal_indicacao_passagem_ilegivel", indicacao=ind.get("id"))
        return sem_autores_travados(passagens, travas.autores_travados)[0]

    def trava_da_indicacao(self, ind: dict, travas: Travas) -> tuple[str, str] | None:
        """R9 sobre as passagens gravadas: sementes abaixo do mínimo é `autor_repetido`, senão as travas.

        Indicação nunca verificada (a do pedido) não tem passagens para travar: `None`."""
        if ind.get("verificacao") is None:
            return None
        sementes = self._sementes(ind, travas)
        if len(sementes) < self.settings.research_min_sources:
            return ("autor_repetido", "Os autores das passagens desta indicação estão travados no rodízio.")
        return conferir_travas(travas, eixo=ind.get("eixo") or "sem_eixo", autores=contar_autores(sementes),
                               familia=ind.get("familia"))

    def quadro_de_indicacoes(self, *, liberadas: bool = True, limite: int = 10) -> dict:
        """Abertas verificadas, da mais nova à mais antiga; `liberadas` tira as que as travas de agora barram."""
        agora = self.agora()
        validade = self.settings.mente_canal_validade_indicacao_dias
        validade_verificacao = self.settings.mente_canal_validade_verificacao_dias
        travas = self.travas_agora()
        abertas = [
            i for i in self.indicacoes.abertas(self.canal)
            if i["pedido_sessao_id"] is None and i.get("verificacao") is not None
            and dentro_do_prazo(_instante_de(i["criada_em"]), agora, validade)
        ]
        itens: list[dict] = []
        travadas = 0
        for ind in abertas:
            trava = self.trava_da_indicacao(ind, travas)
            travadas += trava is not None
            if liberadas and trava is not None:
                continue
            itens.append(self._item_do_quadro(ind, trava, liberadas, agora, validade_verificacao,
                                              self._sementes(ind, travas)))
        # `cortadas` conta as que o `limite` e o tamanho deixaram de fora: listadas + cortadas = filtradas.
        filtradas = len(itens)
        itens = itens[:limite]
        saida = {"indicacoes": itens, "abertas": len(abertas), "travadas": travadas, "listadas": len(itens),
                 "cortadas": filtradas - len(itens)}
        while itens and len(json.dumps(saida, ensure_ascii=False)) > LIMITE_JSON_INDICACOES:
            itens.pop()  # descarta as mais antigas
            saida["listadas"] = len(itens)
            saida["cortadas"] = filtradas - len(itens)
        return saida

    @staticmethod
    def _item_do_quadro(ind: dict, trava: tuple[str, str] | None, com_trava: bool, agora: datetime,
                        validade_dias: int, sementes: list[Passagem]) -> dict:
        verificacao = ind.get("verificacao") or {}
        e = ind.get("evidencia") or {}
        demanda = e.get("demanda")
        ideia = e.get("ideia_board")
        item = {
            "id": ind["id"], "tema": ind["tema"], "titulo": ind["titulo"], "promessa": ind["promessa"],
            "angulo": ind["angulo"], "origem": ind["origem"], "eixo": ind["eixo"], "familia": ind["familia"],
            "autores_principais": sorted(autores_principais(contar_autores(sementes))),
            "livros": [l.get("titulo") for l in verificacao.get("livros", [])][:5],
            "evidencia": {
                "licoes": e.get("licoes", []), "videos": e.get("videos", []), "dado_canal": e.get("dado_canal"),
                "ideia_board": ideia.get("titulo") if isinstance(ideia, dict) else None,
                "demanda": ({"total_sugestoes": (demanda.get("demanda") or {}).get("total_sugestoes")}
                            if isinstance(demanda, dict) else None),
            },
            "verificacao_valida": dentro_do_prazo(_instante_de(ind.get("verificada_em")), agora, validade_dias),
            "verificada_em": ind.get("verificada_em"), "criada_em": ind["criada_em"],
        }
        if not com_trava:
            item["trava"] = {"codigo": trava[0], "mensagem": trava[1]} if trava is not None else None
        return item

    def manter_quadro(self) -> dict:
        """Varredura: vence as abertas velhas e fecha a indicação de pedido cuja sessão acabou."""
        agora = self.agora()
        return {
            "vencidas": self.indicacoes.vencer(
                self.canal, agora=agora, dias=self.settings.mente_canal_validade_indicacao_dias),
            "pedidos_fechados": self.indicacoes.fechar_pedidos_orfaos(self.canal, agora=agora),
        }

    def indicar_pauta(self, e: IndicarPauta) -> dict:
        """Deixa no quadro o tema que `verificar_tema` sustentou nesta execução, com a evidência da origem."""
        if e.origem not in origens_da_sessao(self.tipo_sessao):
            permitidas = ", ".join(sorted(origens_da_sessao(self.tipo_sessao)))
            raise RecusaRegra("origem_nao_permitida", f"Nesta sessão a origem só pode ser: {permitidas}.")
        if e.origem == "criador" and self.indicacao_pedido is not None:
            raise RecusaRegra("indicacao_do_pedido",
                              "O tema do criador já é a indicação deste pedido; verifique-o e gere o vídeo.")
        chave = self._normalizar(e.tema)
        verificacao = self._verificados.get(chave)
        if verificacao is None:
            raise RecusaRegra(
                "tema_nao_verificado",
                "Chame verificar_tema com este tema exato antes de indicar; o acervo precisa sustentá-lo.")
        self._conferir_quadro(chave)
        if evidencia_faltante(e, tipo_sessao=self.tipo_sessao):
            raise RecusaRegra(
                "evidencia_obrigatoria",
                {"estudo": "Cite ao menos uma lição ou um vídeo estudado.",
                 "analise": "Informe o dado do canal que motivou a pauta (dado_canal).",
                 "criador": "Cite a ideia guardada no Board (ideia_board)."}[e.origem])
        evidencia = self._evidencia_da_indicacao(e, verificacao)
        com_teto = e.origem in ORIGENS_COM_TETO
        teto = self.settings.mente_canal_max_indicacoes_rodada
        if com_teto and self._indicacoes_criadas >= teto:
            raise RecusaRegra(
                "limite_indicacoes_rodada",
                f"Já foram {teto} indicações nesta execução. Pare de indicar e relate ao criador.")
        try:
            iid = self._criar_indicacao(
                origem=e.origem, tema=e.tema, titulo=e.titulo, promessa=e.promessa, angulo=e.angulo,
                evidencia=evidencia, verificacao=verificacao, com_teto=com_teto)
        except IndicacaoDuplicada as erro:
            raise RecusaRegra(
                "indicacao_duplicada", f"Este tema já está aberto no quadro (indicação {erro.existente}).") from None
        gravada = self._verificacao_gravavel(verificacao, self.agora())
        # Rodízio e família nunca reprovam: a trava só diz se o Produtor poderia usá-la agora.
        trava = self.trava_da_indicacao(
            {"verificacao": gravada, "eixo": verificacao.eixo, "familia": verificacao.familia},
            self._travas(self._historico()))
        trava_agora = trava[0] if trava is not None else None
        log.info("mente_canal_indicacao_criada", canal=self.canal, sessao_id=self.sessao_id, indicacao_id=iid,
                 origem=e.origem, agente=self.tipo_sessao, eixo=verificacao.eixo, familia=verificacao.familia,
                 julgada=verificacao.julgada, trava=trava_agora)
        return {
            "indicacao_id": iid, "estado": "aberta", "origem": e.origem, "eixo": verificacao.eixo,
            "familia": verificacao.familia, "autores_principais": gravada["autores_principais"],
            "novidade": "julgada" if verificacao.julgada else "nao_julgada", "trava_agora": trava_agora,
        }

    # --- vídeo longo ----------------------------------------------------------
    def _indicacao_disponivel(self, indicacao_id: str) -> dict:
        """A indicação aberta deste canal, ainda no prazo; a vencida fecha `vencida` aqui mesmo."""
        ind = self.indicacoes.obter(self.canal, indicacao_id)
        if ind is None or ind["estado"] != "aberta":
            raise RecusaRegra("indicacao_indisponivel",
                              "Esta indicação não está aberta no quadro deste canal; escolha outra.")
        pedido = ind["pedido_sessao_id"]
        if pedido is not None and pedido != self.sessao_id:
            raise RecusaRegra("indicacao_do_pedido",
                              "Esta indicação é do pedido de vídeo de outra sessão; escolha outra.")
        if not dentro_do_prazo(_instante_de(ind["criada_em"]), self.agora(),
                               self.settings.mente_canal_validade_indicacao_dias):
            self.indicacoes.fechar(self.canal, ind["id"], "vencida", codigo="vencida", motivo=None,
                                   agora=self.agora())
            raise RecusaRegra("indicacao_indisponivel",
                              "Esta indicação venceu no quadro (30 dias sem uso); escolha outra.")
        return ind

    def _evidencia_implicita(self, origem: str, v: Verificacao) -> dict:
        """A evidência da indicação que o próprio `gerar_video` cria: a reserva e a conversa."""
        demanda = None
        if v.demanda is not None:
            demanda = {k: v.demanda[k] for k in ("termo", "estado", "demanda", "concorrencia") if k in v.demanda}
        conversa = self.sessao_id if origem == "criador" and self.tipo_sessao in ("conversa", None) else None
        return {"licoes": [], "videos": [], "dado_canal": None, "ideia_board": None, "demanda": demanda,
                "pedido": None, "conversa": conversa}

    def _indicacao_implicita(self, e: NovaPautaMente, registro: Verificacao) -> tuple[dict, bool]:
        """Cria a indicação da pauta sem indicação, ou usa a aberta do mesmo tema; diz se acabou de criar."""
        for _ in range(2):
            try:
                iid = self._criar_indicacao(
                    origem=e.origem, tema=e.tema, titulo=e.titulo, promessa=e.promessa, angulo="",
                    evidencia=self._evidencia_implicita(e.origem, registro), verificacao=registro,
                    com_teto=False)
            except IndicacaoDuplicada as erro:
                existente = self.indicacoes.obter(self.canal, erro.existente)
                if existente is not None and existente["estado"] == "aberta" and not dentro_do_prazo(
                        _instante_de(existente["criada_em"]), self.agora(),
                        self.settings.mente_canal_validade_indicacao_dias):
                    # A aberta do mesmo tema venceu sem ser varrida: fecha e cria a nova.
                    self.indicacoes.fechar(self.canal, existente["id"], "vencida", codigo="vencida",
                                           motivo=None, agora=self.agora())
                    continue
                return self._indicacao_disponivel(erro.existente), False
            log.info("mente_canal_indicacao_implicita", canal=self.canal, sessao_id=self.sessao_id,
                     indicacao_id=iid, origem=e.origem, agente=self.tipo_sessao)
            return self._indicacao_disponivel(iid), True
        raise RecusaRegra("indicacao_indisponivel", "O tema não pôde ser aberto no quadro; tente de novo.")

    def _rejulgar(self, ind: dict) -> None:
        """Juiz de novidade sobre a indicação verificada em outra execução, fora da transação da run."""
        self._limite_julgamentos()
        historico = self._historico_rotulado()
        veredito = self._julgar_novidade(
            PautaCandidata(tema=ind["tema"], titulo=ind["titulo"], promessa=ind["promessa"]), historico)
        if veredito is None:
            return  # juiz que falha: seguem o eixo e a família gravados
        agora = self.agora()
        v = Verificacao(eixo=veredito.eixo, familia=veredito.familia, autores={}, julgada=True,
                        motivo=veredito.motivo, passagens=[], tema=ind["tema"], julgada_em=agora)
        if veredito.mesmo_assunto_de is not None:
            self._gravar_tema_parecido(ind, v, veredito, "gerar")
            raise self._recusa_tema_parecido(historico, veredito)
        if not self.indicacoes.atualizar_novidade(self.canal, ind["id"], eixo=v.eixo, familia=v.familia,
                                                  novidade=self._novidade_gravavel(v), agora=agora):
            raise RecusaRegra("indicacao_indisponivel", "A indicação saiu do quadro; escolha outra.")
        self._indicacoes_julgadas.add(ind["id"])

    def _indicacao_para_gerar(self, e: NovaPautaMente) -> tuple[dict, Verificacao | None, bool]:
        """A indicação que o vídeo consome, conferida fora da transação da run.

        Devolve a indicação relida (com a verificação desta execução já gravada nela), o registro de
        `verificar_tema` desta execução (ou `None`) e se a novidade foi julgada nesta execução. Sem
        registro, a verificação gravada tem de ter menos de 7 dias e a novidade é julgada de novo.
        """
        indicacao_id = e.indicacao_id
        perdida = False
        if self.indicacao_pedido is not None:
            # O pedido com tema gera pela própria indicação, e só por ela.
            if indicacao_id is None:
                indicacao_id = self.indicacao_pedido
            elif indicacao_id != self.indicacao_pedido:
                raise RecusaRegra("indicacao_do_pedido",
                                  "Este pedido gera pela indicação do tema do criador; não escolha outra.")
        if indicacao_id is not None:
            ind = self._indicacao_disponivel(indicacao_id)
            # Nunca verificada no quadro: só passa se esta execução a verificou e a escrita se perdeu (o tema
            # gravado é o do pedido; a verificação o troca), e então a escrita se refaz abaixo.
            perdida = ind["verificacao"] is None and self._verificados.get(chave_do_tema(e.tema)) is not None
            if ind["verificacao"] is None and not perdida:
                raise RecusaRegra(
                    "tema_nao_verificado",
                    "Esta indicação ainda não foi verificada: chame verificar_tema com indicacao_id antes.")
            if not perdida and chave_do_tema(ind["tema"]) != chave_do_tema(e.tema):
                raise RecusaRegra("tema_diferente_da_indicacao",
                                  f"A indicação é sobre '{ind['tema']}'; gere com esse tema exato.")
            registro = self._verificados.get(chave_do_tema(e.tema if perdida else ind["tema"]))
            criada = False
        else:
            # Compatibilidade: sem indicação, a pauta nasce de uma verificação desta execução.
            registro = self._verificados.get(self._normalizar(e.tema))
            if registro is None:
                raise RecusaRegra(
                    "tema_nao_verificado",
                    "Chame verificar_tema com este tema exato antes de gerar; o acervo precisa sustentá-lo.")
            if e.origem not in origens_implicitas(self.tipo_sessao):
                raise RecusaRegra(
                    "indicacao_obrigatoria",
                    f"A origem '{e.origem}' só gera por uma indicação do quadro: informe indicacao_id "
                    "(listar_indicacoes).")
            ind, criada = self._indicacao_implicita(e, registro)
        if registro is not None:
            if not criada:
                # A verificação desta execução vai para a indicação; título e promessa ficam os dela.
                gravar = registro if perdida else replace(
                    registro, tema=ind["tema"], titulo=ind["titulo"] or registro.titulo,
                    promessa=ind["promessa"] or registro.promessa)
                if not self._gravar_reverificacao(ind, gravar, registro.julgada, self.agora(), proteger=False):
                    raise RecusaRegra("indicacao_indisponivel", "A indicação saiu do quadro; escolha outra.")
        else:
            if not dentro_do_prazo(_instante_de(ind["verificada_em"]), self.agora(),
                                   self.settings.mente_canal_validade_verificacao_dias):
                raise RecusaRegra(
                    "verificacao_vencida",
                    "A verificação desta indicação tem mais de 7 dias: chame verificar_tema com "
                    "indicacao_id e o tema dela antes de gerar.")
            # Sem registro do tema nesta execução, a novidade é sempre julgada de novo: um veredicto
            # anterior desta execução sobre a indicação pode ter sido superado por outro (mesmo assunto).
            self._rejulgar(ind)
        atual = self.indicacoes.obter(self.canal, ind["id"])
        if atual is None or atual["estado"] != "aberta":
            raise RecusaRegra("indicacao_indisponivel", "A indicação saiu do quadro; escolha outra.")
        return atual, registro, atual["id"] in self._indicacoes_julgadas

    def gerar_video(self, e: NovaPautaMente) -> dict:
        try:
            return self._gerar_video(e)
        except RecusaRegra as recusa:
            # Recusa da pauta encerra o pedido; recusa de forma ou de ordem deixa tentar de novo.
            if self.indicacao_pedido is not None and e.indicacao_id in (None, self.indicacao_pedido) \
                    and recusa.codigo in RECUSAS_QUE_FECHAM_O_PEDIDO:
                self.fechar_indicacao_do_pedido(recusa.codigo, str(recusa))
            raise

    def _gerar_video(self, e: NovaPautaMente) -> dict:
        self._conferir_limite()
        fluxo = FluxosGeracaoRepository(self.db).obter(e.fluxo_id, canal_id=self.canal)
        if fluxo is None:
            raise RecusaRegra("fluxo_desconhecido", f"Fluxo '{e.fluxo_id}' não existe neste canal.")
        licoes = list(dict.fromkeys(e.licoes))
        if licoes:
            marcas = ",".join("?" * len(licoes))
            with self.db.connection() as conn:
                achadas = conn.execute(
                    f"SELECT id FROM mente_canal_licoes WHERE canal_id=? AND id IN ({marcas})",
                    [self.canal, *licoes],
                ).fetchall()
            if len(achadas) != len(licoes):
                raise RecusaRegra("licao_desconhecida", "Alguma lição citada não existe neste canal.")
        ind, _registro, julgada = self._indicacao_para_gerar(e)
        iid = ind["id"]
        pauta = e.pauta()
        novidade = "julgada" if julgada else "nao_julgada"
        estudos = EstudosRepository(self.db)
        criada: dict = {}
        validade = self.settings.mente_canal_validade_indicacao_dias

        def criar_run(conn, aprovacao_id: str) -> str:
            # A indicação relida na transação: o criador pode tê-la descartado depois da conferência.
            atual = self.indicacoes.obter(self.canal, iid, conn=conn)
            if atual is None or atual["estado"] != "aberta":
                raise RecusaRegra("indicacao_indisponivel",
                                  "A indicação saiu do quadro antes de o vídeo ser criado; escolha outra.")
            if not dentro_do_prazo(_instante_de(atual["criada_em"]), self.agora(), validade):
                criada["vencida"] = True  # fechada depois da transação, que esta recusa desfaz
                raise RecusaRegra("indicacao_indisponivel", "Esta indicação venceu no quadro; escolha outra.")
            if atual["verificacao"] is None:
                # A trava de uma indicação nunca verificada é `None`: sem verificação não há sementes.
                raise RecusaRegra("tema_nao_verificado",
                                  "Esta indicação ainda não foi verificada: chame verificar_tema com indicacao_id.")
            self._conferir_pedido_unico(conn)
            self._conferir_limite(conn)
            # Rodízio reconferido na transação que cria a run; sem rotular (nada de modelo aqui).
            travas = self._travas(self._historico(conn))
            trava = self.trava_da_indicacao(atual, travas)
            if trava is not None:
                raise _recusa_de_trava(travas, *trava)
            # As sementes são as passagens gravadas sem as de autores travados agora (R9).
            sementes = self._sementes(atual, travas)
            autores = contar_autores(sementes)
            eixo, familia, origem = atual["eixo"] or "sem_eixo", atual["familia"], atual["origem"]
            variedade = {
                "eixo": eixo, "familia": familia, "autores": autores,
                "autores_principais": sorted(autores_principais(autores)), "origem": origem,
                # O motivo só de um juiz desta execução: o de outra execução se passaria por atual.
                "novidade": novidade,
                "motivo": ((atual["novidade"] or {}).get("motivo") or "") if julgada else "",
                "passagens": [p.model_dump() for p in sementes], "indicacao_id": iid,
                # O estado do rodízio no momento da escolha, para "Por que este vídeo".
                "travas": {
                    "eixos_travados": sorted(travas.eixos_travados),
                    "autores_travados": sorted(travas.autores_travados),
                    "familias_recentes": list(travas.familias_recentes),
                },
            }
            _, run = ControlPlaneService.enfileirar(
                conn, tema=pauta.tema, tese=pauta.promessa, priority=50,
                config_snapshot={**snapshot_de_pauta(fluxo, pauta, aprovacao_id, 0), **self._marca(),
                                 "variedade": variedade},
                workflow_version=self.workflow_version, git_commit=self.git_commit, canal_id=self.canal,
            )
            if not IndicacoesRepository.marcar_usada(conn, self.canal, iid, run.id, self.agora()):
                raise RecusaRegra("indicacao_indisponivel", "A indicação saiu do quadro; escolha outra.")
            if familia is not None:
                FamiliasRepository(self.db).gravar(self.canal, {run.id: familia}, conn=conn)
            # As lições da pauta e as da evidência da indicação, sem repetir; a da evidência que
            # sumiu do canal fica de fora (KeyError aqui viraria `sem_acesso`).
            licoes_gravadas = (atual["evidencia"] or {}).get("licoes")
            da_evidencia = [i for i in (licoes_gravadas if isinstance(licoes_gravadas, list) else [])
                            if isinstance(i, int) and not isinstance(i, bool)]
            aplicar = list(dict.fromkeys([*licoes, *da_evidencia]))
            if aplicar:
                existentes = {r[0] for r in conn.execute(
                    f"SELECT id FROM mente_canal_licoes WHERE canal_id=? AND id IN ({','.join('?' * len(aplicar))})",
                    [self.canal, *aplicar]).fetchall()}
                for licao_id in aplicar:
                    if licao_id not in existentes:
                        continue
                    estudos.registrar_aplicacao(self.canal, licao_id, {
                        "tipo": "video", "run_id": run.id, "sessao_id": self.sessao_id,
                        "indicacao_id": iid, "em": self.agora().isoformat(),
                    }, conn=conn)
            criada.update(run_id=run.id, eixo=eixo, familia=familia, origem=origem)
            return run.id

        try:
            aprovacao = aprovar_pela_mente(
                self.db, self.dono, self.canal, pauta, fluxo.id, self.sessao_id, criar_run)
        except KeyError:
            raise RecusaRegra("sem_acesso", "O dono da Mente não tem acesso a este canal.") from None
        except RecusaRegra:
            if criada.get("vencida"):
                self.indicacoes.fechar(self.canal, iid, "vencida", codigo="vencida", motivo=None,
                                       agora=self.agora())
            raise
        linha = ExperimentosRepository(self.db).versao(self.canal, fluxo.id, fluxo.versao)
        estado = linha["estado"] if linha else "experimental"
        log.info("mente_canal_video_gerado", canal=self.canal, run_id=criada["run_id"], fluxo=fluxo.id,
                 versao=fluxo.versao, estado_fluxo=estado, eixo=criada["eixo"], familia=criada["familia"],
                 novidade=novidade, origem=criada["origem"], indicacao_id=iid)
        return {
            "run_id": criada["run_id"], "aprovacao_id": aprovacao["id"], "fluxo_id": fluxo.id,
            "versao": fluxo.versao, "estado_fluxo": estado,
            "publicacao": "automatica" if estado == "aprovado" else "requer_aprovacao",
            "eixo": criada["eixo"], "familia": criada["familia"], "novidade": novidade,
            "indicacao_id": iid, "origem": criada["origem"],
        }

    # --- Shorts derivados -------------------------------------------------------
    def _run_do_canal(self, run_id: str):
        with self.db.connection() as conn:
            run = OperacaoRepository(conn).get_run(run_id)
            linha = conn.execute("SELECT canal_id FROM runs WHERE id=?", (run_id,)).fetchone()
        if run is None or linha["canal_id"] != self.canal:
            raise RecusaRegra("run_desconhecida", "Run desconhecida neste canal.")
        return run

    def _sha(self, run) -> str | None:
        try:
            return sha_roteiro(self._run_dir(run.id)) if elegivel(run) else None
        except OSError:
            return None

    def gerar_shorts_derivados(self, run_id: str) -> dict:
        run = self._run_do_canal(run_id)
        sha = self._sha(run)
        if sha is None:
            raise RecusaRegra("run_inelegivel_shorts", "Só um vídeo longo concluído oferece propostas de Short.")
        try:
            lote_id = ShortsRepository(self.db).reservar_lote(run_id, sha)
        except LoteEmAndamento:
            raise RecusaRegra("lote_em_andamento", "Já existe um lote em geração para este vídeo.") from None
        self.executores.gerar_lote(lote_id, self._run_dir(run_id), sha)
        return {"lote_id": lote_id, "estado": "gerando"}

    def propostas_short(self, run_id: str) -> dict:
        run = self._run_do_canal(run_id)
        sha = self._sha(run)
        return {"lotes": [
            {**lote.model_dump(mode="json"), "desatualizado": sha is None or lote.roteiro_sha256 != sha}
            for lote in ShortsRepository(self.db).listar(run_id)
        ]}

    def aprovar_short(self, proposta_id: str) -> dict:
        with self.db.connection() as conn:
            linha = conn.execute(
                "SELECT l.run_id, r.canal_id FROM shorts_propostas p JOIN shorts_lotes l ON l.id = p.lote_id "
                "JOIN runs r ON r.id = l.run_id WHERE p.id=?", (proposta_id,),
            ).fetchone()
        if linha is None or linha["canal_id"] != self.canal:
            raise RecusaRegra("proposta_desconhecida", "Proposta desconhecida neste canal.")
        try:
            aprovadas = aprovar_propostas(
                self.db, linha["run_id"], [proposta_id], runs_dir=Path(self.settings.studio_runs_dir),
                workflow_version=self.workflow_version, git_commit=self.git_commit,
                extra_snapshot=self._marca(), antes_de_criar=self._conferir_limite_shorts,
            )
        except ErroShorts as erro:
            raise RecusaRegra(erro.codigo, erro.mensagem) from None
        return {"run_id": aprovadas[proposta_id]}

    def trabalho_de_short(self) -> dict:
        """O trabalho do dia do agente Shorts, decidido por código.

        Ordem: teto semanal, Short da Mente já criado hoje e, entre os longos da Mente concluídos
        nos últimos `DIAS_ORIGEM_SHORT` dias, duas passadas do mais novo ao mais antigo. Primeiro,
        o primeiro longo com lote pronto e atual com proposta pendente (aprovar). Só sem nenhum,
        o primeiro longo sem lote `gerando` e sem lote aproveitável (gerar). Assim o longo do dia,
        que ainda não tem lote, não esconde o lote pronto de um longo anterior: sem as duas
        passadas o agente abria lote todo dia e nunca aprovava.
        """
        with self.db.connection() as conn:
            if self.shorts_semana(conn) >= self.settings.mente_canal_max_shorts_semana:
                return {"acao": "nada", "motivo": "teto_semanal"}
            if self._geracoes(conn, short=True, desde=self._inicio_do_dia()) > 0:
                return {"acao": "nada", "motivo": "short_de_hoje"}
            desde = self.agora() - timedelta(days=DIAS_ORIGEM_SHORT)
            linhas = conn.execute(
                "SELECT r.id, r.created_at, r.config_snapshot_json, v.tema FROM runs r "
                "JOIN videos v ON v.id = r.video_id WHERE r.canal_id=? AND r.status='completed' "
                "AND r.created_at >= ? ORDER BY r.created_at DESC, r.id DESC",
                (self.canal, desde.isoformat()),
            ).fetchall()
        repo = ShortsRepository(self.db)
        candidatos: list[tuple] = []
        for linha in linhas:
            try:
                snapshot = json.loads(linha["config_snapshot_json"])
                criada = datetime.fromisoformat(linha["created_at"])
                if criada < desde:
                    continue
            except (ValueError, TypeError):
                log.warning("mente_canal_run_ilegivel", run_id=linha["id"])
                continue
            if MARCA_MENTE not in snapshot or formato_da_run(snapshot) != "longo":
                continue
            try:
                sha = sha_roteiro(self._run_dir(linha["id"]))
            except OSError:
                continue
            candidatos.append((linha, sha, repo.listar(linha["id"])))
        # Passada 1: um lote pronto e atual, com proposta pendente, em qualquer longo da janela.
        for linha, sha, lotes in candidatos:
            for lote in lotes:
                pendentes = sum(1 for p in lote.propostas if p.status == "proposta")
                if lote.status == "pronto" and lote.roteiro_sha256 == sha and pendentes:
                    return {"acao": "aprovar_proposta", "run_id": linha["id"], "tema": linha["tema"],
                            "lote_id": lote.id, "propostas_pendentes": pendentes}
        # Passada 2: sem lote aproveitável em lugar nenhum, um lote novo para o longo mais novo
        # sem lote `gerando` (sem lote, ou só lotes falhos, desatualizados ou esgotados).
        for linha, _sha, lotes in candidatos:
            if any(lote.status == "gerando" for lote in lotes):
                continue
            return {"acao": "gerar_lote", "run_id": linha["id"], "tema": linha["tema"]}
        return {"acao": "nada",
                "motivo": "sem_origem_aproveitavel" if candidatos else "sem_longo_concluido"}

    # --- estado do fluxo e fila de decisões -------------------------------------
    def estado_fluxo(self, snapshot: dict) -> tuple[str, str, EstadoFluxo]:
        fluxo_id, versao = versao_da_run(snapshot)
        linha = ExperimentosRepository(self.db).versao(self.canal, fluxo_id, versao)
        return fluxo_id, versao, linha["estado"] if linha else "experimental"

    def _runs_do_canal(self) -> list[dict]:
        """Runs do canal com o que a fila e o calendário precisam; snapshot ilegível é pulado."""
        with self.db.connection() as conn:
            linhas = conn.execute(
                "SELECT r.id, r.status, r.created_at, r.config_snapshot_json, v.tema FROM runs r "
                "JOIN videos v ON v.id = r.video_id WHERE r.canal_id=? ORDER BY r.created_at, r.id",
                (self.canal,),
            ).fetchall()
        saida = []
        for linha in linhas:
            try:
                snapshot = json.loads(linha["config_snapshot_json"])
            except ValueError:
                log.warning("mente_canal_run_ilegivel", run_id=linha["id"])
                continue
            saida.append({
                "id": linha["id"], "status": linha["status"], "snapshot": snapshot,
                "tema": linha["tema"], "mente": MARCA_MENTE in snapshot, "criada_em": linha["created_at"],
            })
        return saida

    def _publicacao(self, run_id: str):
        try:
            return ler_estado(self._run_dir(run_id))
        except (OSError, ValueError):
            log.warning("mente_canal_publicacao_ilegivel", run_id=run_id)
            return None

    def _embalagem(self, run_id: str) -> Embalagem | None:
        try:
            texto = (self._run_dir(run_id) / "video" / "embalagem.json").read_text(encoding="utf-8")
            return Embalagem.model_validate_json(texto)
        except (OSError, ValueError):
            return None

    def _fluxo_da_run(self, snapshot: dict, nomes: dict) -> dict:
        try:
            fluxo_id, versao, estado = self.estado_fluxo(snapshot)
        except (ValueError, TypeError, AttributeError):
            return {"id": None, "versao": None, "nome": None, "estado": None}
        return {"id": fluxo_id, "versao": versao, "nome": nomes.get((fluxo_id, versao), fluxo_id),
                "estado": estado}

    def sincronizar_decisoes(self) -> int:
        """Cria (idempotente) a fila das runs da Mente: reprovadas e vídeos sem fluxo aprovado."""
        repo = PlanoRepository(self.db)
        criadas = 0
        for run in self._runs_do_canal():
            if not run["mente"]:
                continue
            if run["status"] == "failed":
                _, nova = repo.criar_decisao(
                    self.canal, "run_reprovada", titulo=run["tema"], detalhe={"status": "failed"},
                    quando=self.agora(), run_id=run["id"], sessao_id=self.sessao_id)
                criadas += nova
            elif run["status"] == "completed":
                try:
                    publicacao = ler_estado(self._run_dir(run["id"]))
                    fluxo_id, versao, estado = self.estado_fluxo(run["snapshot"])
                    formato = formato_da_run(run["snapshot"])
                except (OSError, ValueError, TypeError, AttributeError):
                    log.warning("mente_canal_run_ilegivel", run_id=run["id"])
                    continue
                if publicacao is not None and (publicacao.upload_uri or publicacao.video_id):
                    continue
                if estado == "aprovado":
                    continue
                embalagem = self._embalagem(run["id"])
                titulo = embalagem.titulos[0].texto if embalagem and embalagem.titulos else run["tema"]
                _, nova = repo.criar_decisao(
                    self.canal, "video", titulo=titulo, quando=self.agora(), run_id=run["id"],
                    fluxo_id=fluxo_id, versao=versao, sessao_id=self.sessao_id,
                    detalhe={"fluxo_id": fluxo_id, "versao": versao, "estado_fluxo": estado,
                             "formato": formato})
                criadas += nova
        if criadas:
            log.info("mente_canal_decisoes_sincronizadas", canal=self.canal, criadas=criadas)
        return criadas

    def decisoes(self, estado: EstadoDecisao | None = None, limite: int = 50) -> list[dict]:
        return PlanoRepository(self.db).decisoes(self.canal, estado, limite)

    def recusas_recentes(self, limite: int = 10) -> list[dict]:
        return PlanoRepository(self.db).recusas_recentes(self.canal, limite)

    def resolver_decisao(
        self, decisao_id: str, acao: AcaoDecisao, *, conta: str, motivo: str | None
    ) -> dict:
        motivo = (motivo or "").strip() or None
        if motivo is not None and len(motivo) > _MOTIVO_MAX:
            raise ValueError(f"motivo acima de {_MOTIVO_MAX} caracteres")
        if acao == "recusar" and motivo is None:
            raise ValueError("recusar exige motivo")
        repo = PlanoRepository(self.db)
        previa = repo.decisao(self.canal, decisao_id)
        if previa is not None and previa["tipo"] == "promocao" and acao == "aprovar":
            # Confere antes de resolver: versão sumida não deixa a decisão aprovada pela metade.
            versoes = ExperimentosMente(self.db, self.settings, self.canal, agora=self.agora).versoes()
            if not any(v["fluxo_id"] == previa["fluxo_id"] and v["versao"] == previa["versao"]
                       for v in versoes):
                raise KeyError((previa["fluxo_id"], previa["versao"]))
        decisao = repo.resolver(
            self.canal, decisao_id, acao, conta=conta, motivo=motivo, quando=self.agora())
        if decisao["tipo"] == "promocao" and decisao["estado"] == "aprovada":
            try:
                ExperimentosMente(self.db, self.settings, self.canal, agora=self.agora).decidir(
                    decisao["fluxo_id"], decisao["versao"], "aprovar", conta=conta, motivo=None)
            except TransicaoInvalida:
                log.info("mente_canal_promocao_ja_decidida", canal=self.canal,
                         fluxo_id=decisao["fluxo_id"], versao=decisao["versao"])
        return decisao

    # --- promoção ---------------------------------------------------------------
    def propor_promocao(self, e: PropostaPromocao) -> dict:
        placar = ExperimentosMente(self.db, self.settings, self.canal, agora=self.agora).placar_compacto()
        versao = next((v for v in placar if v["fluxo_id"] == e.fluxo_id and v["versao"] == e.versao), None)
        if versao is None:
            raise RecusaRegra("fluxo_desconhecido", "Essa versão de fluxo não existe neste canal.")
        if versao["estado"] == "aprovado":
            raise RecusaRegra("ja_aprovado", "Essa versão já está aprovada.")
        if sum(entrada["d7"]["amostra"] for entrada in versao["placar"]) == 0:
            raise RecusaRegra("sem_amostra", "Nenhum vídeo desta versão tem a janela de 7 dias medida.")
        decisao, nova = PlanoRepository(self.db).criar_decisao(
            self.canal, "promocao", titulo=f"Promover {versao['nome']} ({e.versao})",
            detalhe={"argumento": e.argumento, "placar": versao["placar"]}, quando=self.agora(),
            fluxo_id=e.fluxo_id, versao=e.versao, sessao_id=self.sessao_id)
        if not nova:
            raise RecusaRegra("proposta_pendente", "Já existe uma proposta pendente para essa versão.")
        return {"decisao_id": decisao["id"]}

    # --- publicação ---------------------------------------------------------------
    def publicacoes_de_pe(self, exceto: Collection[str] = ()) -> list[tuple[str, datetime]]:
        """(run, `publicar_em`) das publicações da Mente ainda de pé.

        Fora: agendamento cancelado, envio que falhou sem `upload_uri` nem `video_id` (nada chegou
        ao YouTube) e
        as runs de `exceto` (a linha de uma run que volta a ser candidata é resto de uma tentativa).
        """
        saida = []
        for linha in PlanoRepository(self.db).publicacoes(self.canal):
            if linha["run_id"] in exceto:
                continue
            estado = self._publicacao(linha["run_id"])
            if estado is not None and estado.agendamento_cancelado_em:
                continue
            # Só "nada chegou ao YouTube" sai: com `upload_uri` os bytes podem ter subido todos
            # (upload sem id na resposta), e a retomada publica na data gravada.
            if (estado is not None and estado.etapa == "falhou"
                    and not estado.upload_uri and not estado.video_id):
                continue
            saida.append((linha["run_id"], datetime.fromisoformat(linha["publicar_em"])))
        return saida

    def _datas_publicadas(self, exceto: Collection[str] = ()) -> list[datetime]:
        """`publicar_em` das publicações da Mente ainda de pé (`publicacoes_de_pe`)."""
        return [quando for _, quando in self.publicacoes_de_pe(exceto)]

    def agendar_publicacao(self, e: AgendarPublicacao) -> dict:
        run = self._run_do_canal(e.run_id)
        if MARCA_MENTE not in run.config_snapshot:
            raise RecusaRegra("run_de_outro_autor", "A Mente só agenda runs que ela mesma gerou.")
        if run.status.value != "completed":
            raise RecusaRegra("run_nao_concluida", "Só uma run concluída é agendada.")
        horas = self.settings.mente_canal_antecedencia_horas
        if e.publicar_em < self.agora() + timedelta(hours=horas):
            raise RecusaRegra("antecedencia_minima", f"A publicação precisa ficar a {horas} h ou mais.")
        self.sincronizar_decisoes()
        decisao = PlanoRepository(self.db).decisao_da_run(self.canal, e.run_id, "video")
        if decisao is not None and decisao["estado"] == "recusada":
            raise RecusaRegra(
                "recusada_pelo_criador", f"O criador recusou este vídeo. Motivo: {decisao['motivo']}")
        try:
            estado_fluxo = self.estado_fluxo(run.config_snapshot)[2]
        except (ValueError, TypeError, AttributeError):
            estado_fluxo = "experimental"
        if not liberada_para_publicar(estado_fluxo, decisao["estado"] if decisao else None):
            onde = f" Decisão {decisao['id']} na fila." if decisao else ""
            raise RecusaRegra(
                "requer_aprovacao", f"O fluxo não está aprovado; o criador precisa decidir.{onde}")
        iniciada = self._publicacao(e.run_id)
        if iniciada is not None and (
            iniciada.upload_uri or iniciada.video_id or iniciada.etapa != "falhou"
        ):
            if iniciada.etapa == "concluida":
                raise RecusaRegra("ja_publicado", "Esta run já foi publicada.")
            raise RecusaRegra(
                "publicacao_em_andamento",
                f"O envio já começou com publicar_em {iniciada.publicar_em}; "
                "o criador o retoma na aba Publicação.")
        with _TRAVA_AGENDA:
            limite = self.settings.mente_canal_max_publicacoes_semana
            if not cabe_no_limite_semanal(
                    self._datas_publicadas(exceto={e.run_id}), e.publicar_em, limite):
                raise RecusaRegra(
                    "limite_semanal_publicacoes", f"Limite de {limite} publicações da Mente em 7 dias.")
            embalagem = self._embalagem(e.run_id)
            if embalagem is None:
                raise RecusaRegra("publicacao_recusada", "Run sem embalagem válida.")
            indice = e.titulo or 1
            if indice > len(embalagem.titulos):
                raise RecusaRegra("titulo_invalido", f"A embalagem tem {len(embalagem.titulos)} títulos.")
            titulo = embalagem.titulos[indice - 1].texto
            # A linha entra antes do envio: o `Publicador` sobe a thread do upload dentro de
            # `publicar`, e uma linha gravada depois (banco travado) deixaria um vídeo já a
            # caminho fora do limite semanal. Se a gravação falha, nada foi enviado.
            repo = PlanoRepository(self.db)
            anterior = repo.publicacao(e.run_id)
            repo.registrar_publicacao(
                self.canal, e.run_id, sessao_id=self.sessao_id, publicar_em=e.publicar_em,
                titulo=titulo, quando=self.agora())
            try:
                self._enviar(e.run_id, titulo, e.publicar_em)
            except Exception:
                # Recusa síncrona: o envio não começou, então a linha sai (ou volta a ser a de antes).
                try:
                    repo.desfazer_publicacao(e.run_id, anterior)
                except Exception as erro:  # noqa: BLE001 — linha a mais só deixa o limite mais estrito
                    log.warning("mente_canal_publicacao_nao_desfeita", canal=self.canal, run_id=e.run_id,
                                erro=str(erro))
                raise
        log.info("mente_canal_publicacao_agendada", canal=self.canal, run_id=e.run_id,
                 publicar_em=e.publicar_em.isoformat())
        return {"run_id": e.run_id, "publicar_em": e.publicar_em.isoformat(), "titulo": titulo,
                "estado": "enviando"}

    def _enviar(self, run_id: str, titulo: str, publicar_em: datetime) -> None:
        """Começa o envio; as recusas síncronas do executor viram `RecusaRegra`."""
        try:
            self.executores.publicar(self._run_dir(run_id), titulo, publicar_em)
        except OrdemDoShortRecusada as erro:
            raise RecusaRegra("ordem_do_short", str(erro)) from None
        except JaPublicado as erro:
            raise RecusaRegra("ja_publicado", str(erro)) from None
        except PublicacaoEmAndamento as erro:
            raise RecusaRegra("publicacao_em_andamento", str(erro)) from None
        except PublicacaoRecusada as erro:
            raise RecusaRegra("publicacao_recusada", str(erro)) from None
        except (YouTubeAuthError, CanalDesconhecido) as erro:
            raise RecusaRegra("reconectar", str(erro)) from None
        except YouTubeQuotaError as erro:
            raise RecusaRegra("cota_youtube", str(erro)) from None
        except YouTubeError as erro:
            raise RecusaRegra("youtube_erro", str(erro)) from None

    # --- calendário e cancelamento ---------------------------------------------
    def calendario(self) -> dict:
        nomes = {(v["fluxo_id"], v["versao"]): v["nome"]
                 for v in ExperimentosMente(self.db, self.settings, self.canal).versoes()}
        decisoes = {d["run_id"]: d for d in PlanoRepository(self.db).decisoes(self.canal, limite=1000)
                    if d["tipo"] == "video"}
        agora = self.agora()
        agendados, em_producao, prontos = [], [], []
        for run in self._runs_do_canal():
            snapshot = run["snapshot"]
            try:
                formato = formato_da_run(snapshot)
            except ValueError:
                formato = None
            fluxo = self._fluxo_da_run(snapshot, nomes)
            publicacao = self._publicacao(run["id"])
            if publicacao is not None and publicacao.publicar_em and publicacao.etapa != "falhou":
                quando = _quando(publicacao.publicar_em)
                if quando is None:
                    log.warning("mente_canal_publicacao_ilegivel", run_id=run["id"])
                elif quando > agora:
                    agendados.append({
                        "run_id": run["id"], "titulo": publicacao.titulo, "formato": formato,
                        "publicar_em": publicacao.publicar_em, "video_id": publicacao.video_id,
                        "etapa": publicacao.etapa, "origem": "mente" if run["mente"] else "criador",
                        "fluxo": fluxo,
                        "pode_cancelar": publicacao.etapa == "concluida" and bool(publicacao.video_id),
                        "_quando": quando,
                    })
            if not run["mente"]:
                continue
            if run["status"] in _EM_PRODUCAO:
                em_producao.append({"run_id": run["id"], "titulo": run["tema"], "formato": formato,
                                    "status": run["status"], "fluxo": fluxo})
            elif run["status"] == "completed" and (
                publicacao is None or not (publicacao.upload_uri or publicacao.video_id)
            ):
                decisao = decisoes.get(run["id"])
                prontos.append({
                    "run_id": run["id"], "titulo": run["tema"], "formato": formato, "fluxo": fluxo,
                    "decisao": {"id": decisao["id"], "estado": decisao["estado"]} if decisao else None,
                })
        agendados.sort(key=lambda a: a["_quando"])
        for a in agendados:
            del a["_quando"]
        if em_producao or prontos:
            # Import local: o serviço do porquê importa este módulo (MARCA_MENTE).
            from forge.services.mente_canal_porque import titulos_das_execucoes
            titulos = titulos_das_execucoes(
                self.db, Path(self.settings.studio_runs_dir), self.canal,
                [i["run_id"] for i in (*em_producao, *prontos)])
            for item in (*em_producao, *prontos):
                item["titulo"] = titulos.get(item["run_id"], item["titulo"])
        return {"agendados": agendados, "em_producao": em_producao, "prontos": prontos}

    def cancelar_agendamento(self, run_id: str, *, conta: str) -> dict:
        try:
            self._run_do_canal(run_id)
        except RecusaRegra:
            raise DecisaoInvalida("sem_agendamento") from None
        publicacao = self._publicacao(run_id)
        quando = _quando(publicacao.publicar_em) if publicacao and publicacao.publicar_em else None
        if quando is None and publicacao is not None and publicacao.publicar_em:
            log.warning("mente_canal_publicacao_ilegivel", run_id=run_id)
        if (
            publicacao is None or publicacao.etapa != "concluida" or not publicacao.video_id
            or quando is None or quando <= self.agora()
        ):
            raise DecisaoInvalida("sem_agendamento")
        try:
            self.executores.cancelar_agendamento(publicacao.video_id)
        except VideoJaPublico:
            raise DecisaoInvalida("ja_publico") from None
        marcar_agendamento_cancelado(self._run_dir(run_id), self.agora())
        detalhe = {"run_id": run_id, "video_id": publicacao.video_id, "publicar_em": publicacao.publicar_em}
        evento_id = MenteRepository(self.db).registrar_evento(
            self.canal, conta, "agendamento_cancelado", json.dumps(detalhe, ensure_ascii=False))
        registrar_marco(self.db, lambda: marco_agendamento_cancelado(
            str(evento_id), run_id, self.canal, publicacao.video_id, publicacao.titulo,
            publicacao.publicar_em, self.agora(), conta))
        log.info("mente_canal_agendamento_cancelado", canal=self.canal, **detalhe)
        return detalhe

    def uso_semana(self) -> dict:
        agora = self.agora()
        return {
            "geracoes": self.geracoes_semana(),
            "max_geracoes": self.settings.mente_canal_max_geracoes_semana,
            "geracoes_hoje": self.geracoes_hoje(),
            "meta_dia": self.settings.mente_canal_videos_por_dia,
            "shorts": self.shorts_semana(),
            "max_shorts": self.settings.mente_canal_max_shorts_semana,
            "publicacoes_7_dias": sum(1 for d in self._datas_publicadas() if agora <= d < agora + SEMANA),
            "max_publicacoes": self.settings.mente_canal_max_publicacoes_semana,
        }
