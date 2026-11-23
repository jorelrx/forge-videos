"""Propostas de Short derivado: elegibilidade, geração do lote e snapshot da run nova."""
from __future__ import annotations

import hashlib
import json
from contextlib import nullcontext
from pathlib import Path

from forge.agents.propostas_short import SemPropostaValida, propor_shorts
from forge.domain.formato import formato_da_run
from forge.domain.models import Roteiro
from forge.domain.operacao import Run, RunStatus, Video
from forge.domain.shorts import PropostaShort
from forge.executors.roteiro import carregar_pesquisa
from forge.gpu.liberadores import montar_broker
from forge.infrastructure.logging import get_logger
from forge.llms.model import build_chat_model
from forge.repositories.shorts import ShortsRepository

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
