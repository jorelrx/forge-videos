"""Propostas de Short derivado: elegibilidade, geração do lote e snapshot da run nova."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path

from forge.agents.propostas_short import SemPropostaValida, propor_shorts
from forge.domain.atividade import ator_da_execucao
from forge.domain.formato import formato_da_run
from forge.domain.models import Roteiro
from forge.domain.operacao import Run, RunStatus, Video
from forge.domain.shorts import PropostaShort
from forge.executors.roteiro import carregar_pesquisa
from forge.gpu.liberadores import montar_broker
from forge.infrastructure.logging import get_logger
from forge.llms.model import build_chat_model
from forge.repositories.operacao import OperacaoRepository
from forge.repositories.shorts import ShortsRepository
from forge.services.control_plane import ControlPlaneService

log = get_logger(__name__)


def sha_roteiro(run_dir: Path) -> str:
    return hashlib.sha256((run_dir / "video" / "roteiro.json").read_bytes()).hexdigest()


def elegivel(run: Run) -> bool:
    return run.status == RunStatus.COMPLETED and formato_da_run(run.config_snapshot) == "longo"


def gerar_lote(
    repo: ShortsRepository, lote_id: str, run_dir: Path, settings, modelo=None,
    sha_esperado: str | None = None,
) -> None:
    """Corpo da tarefa de fundo: nenhuma saída escapa, o lote sempre sai de `gerando`.

    `sha_esperado` é o sha com que o lote foi reservado; o roteiro é lido uma
    vez e, se já mudou no disco, o lote falha em vez de gravar propostas de
    um texto que não é mais o que a tela mostra.
    """
    try:
        bytes_roteiro = (run_dir / "video" / "roteiro.json").read_bytes()
        if sha_esperado and hashlib.sha256(bytes_roteiro).hexdigest() != sha_esperado:
            log.warning("lote_shorts_roteiro_mudou", lote=lote_id)
            repo.falhar_lote(lote_id, "roteiro_mudou")
            return
        roteiro = Roteiro(**json.loads(bytes_roteiro.decode("utf-8")))
        bundle = carregar_pesquisa(run_dir)
        slot = (
            montar_broker(settings).exclusivo("llm")
            if not modelo and settings.provider == "lm-studio" else nullcontext()
        )
        with slot:
            model = modelo() if modelo else build_chat_model(settings)
            resultado = propor_shorts(model, roteiro, bundle, run_dir=run_dir)
    except SemPropostaValida as erro:
        log.warning("lote_shorts_sem_proposta_valida", lote=lote_id, descartes=len(erro.descartes))
        repo.falhar_lote(lote_id, str(erro), erro.descartes)
        return
    except Exception as erro:
        log.warning("lote_shorts_falhou", lote=lote_id, erro=type(erro).__name__)
        repo.falhar_lote(lote_id, "geracao_indisponivel")
        return
    try:
        repo.concluir_lote(lote_id, resultado.propostas, resultado.descartes)
    except Exception as erro:
        log.warning("lote_shorts_gravacao_falhou", lote=lote_id, erro=type(erro).__name__)
        repo.falhar_lote(lote_id, "geracao_indisponivel")


def snapshot_do_short(run_longo: Run, video_longo: Video, proposta: PropostaShort) -> dict:
    snapshot = {
        "preset": run_longo.config_snapshot.get("preset"),
        "formato": "short",
        "origem_run_id": run_longo.id,
        "origem_tema": video_longo.tema,
        "proposta_short": proposta.model_dump(mode="json"),
    }
    if "fluxo_geracao" in run_longo.config_snapshot:
        snapshot["fluxo_geracao"] = run_longo.config_snapshot["fluxo_geracao"]
    return snapshot


class ErroShorts(Exception):
    """Recusa de uma operação de Shorts, com o status HTTP que a rota devolve."""

    def __init__(self, status: int, codigo: str, mensagem: str) -> None:
        super().__init__(mensagem)
        self.status = status
        self.codigo = codigo
        self.mensagem = mensagem


def aprovar_propostas(
    db, run_id: str, proposta_ids: list[str], *, runs_dir: Path, workflow_version: int,
    git_commit: str, extra_snapshot: dict | None = None, conta_id: str | None = None,
    antes_de_criar: Callable[[sqlite3.Connection], None] | None = None,
) -> dict[str, str]:
    """Aprova propostas de um lote do longo, criando uma run de Short por proposta.

    Devolve `{proposta_id: run_id}`; proposta já aprovada devolve a run que tem.
    `extra_snapshot` é mesclado no snapshot de cada run nova. `antes_de_criar(conn)` roda na
    transação que cria a run, só para proposta ainda sem run, e pode recusar levantando.
    """
    with db.connection() as conn:
        operacao = OperacaoRepository(conn)
        run = operacao.get_run(run_id)
        video = operacao.get_video(run.video_id) if run else None
        linha = conn.execute("SELECT canal_id FROM runs WHERE id = ?", (run_id,)).fetchone()
    if run is None or not elegivel(run):
        raise ErroShorts(409, "run_inelegivel_shorts",
                         "Só um vídeo longo concluído oferece propostas de Short.")
    canal = linha["canal_id"]
    try:
        sha = sha_roteiro(Path(runs_dir) / run_id)
    except OSError:
        sha = None
    repo = ShortsRepository(db)

    def criar_run(conn, proposta: PropostaShort) -> str:
        if antes_de_criar:
            antes_de_criar(conn)
        snapshot = snapshot_do_short(run, video, proposta)
        if extra_snapshot:
            snapshot.update(extra_snapshot)
        _, nova = ControlPlaneService.enfileirar(
            # O tema é o rótulo da run nas listas do Studio; o gancho cabe numa linha.
            # A ideia chega ao roteiro pelas diretrizes do derivado.
            conn, tema=proposta.gancho, tese=None, priority=run.priority,
            config_snapshot=snapshot, workflow_version=workflow_version, git_commit=git_commit,
            canal_id=canal, conta_id=conta_id,
        )
        return nova.id

    with db.transaction(immediate=True) as conn:
        for proposta_id in proposta_ids:
            linha = conn.execute(
                "SELECT p.status, l.run_id, l.roteiro_sha256 FROM shorts_propostas p "
                "JOIN shorts_lotes l ON l.id = p.lote_id WHERE p.id = ?",
                (proposta_id,),
            ).fetchone()
            if linha is None or linha["run_id"] != run_id:
                raise ErroShorts(422, "proposta_desconhecida",
                                 f"Proposta desconhecida para este vídeo: {proposta_id}")
            if linha["status"] == "descartada":
                raise ErroShorts(409, "proposta_descartada", f"A proposta {proposta_id} foi descartada.")
            if linha["status"] == "proposta" and linha["roteiro_sha256"] != sha:
                raise ErroShorts(409, "lote_desatualizado",
                                 "O roteiro mudou depois deste lote; gere um novo lote de propostas.")
        return repo.aprovar(
            conn, proposta_ids, lambda proposta: criar_run(conn, proposta),
            ator=ator_da_execucao(extra_snapshot or {}), conta_id=conta_id,
        )
