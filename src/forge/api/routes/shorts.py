"""Propostas de Short derivadas de um vídeo longo concluído."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from forge.api.acesso import autorizar_producao
from forge.api.errors import not_found, validation_error
from forge.domain.operacao import Run, Video
from forge.domain.shorts import PropostaShort
from forge.repositories.operacao import OperacaoRepository
from forge.repositories.shorts import LoteEmAndamento, ShortsRepository
from forge.services.control_plane import ControlPlaneService
from forge.services.shorts import elegivel, gerar_lote, sha_roteiro, snapshot_do_short

shorts_router = APIRouter(dependencies=[Depends(autorizar_producao)])


class PropostasIds(BaseModel):
    proposta_ids: list[str] = Field(min_length=1, max_length=5)


def _erro(status: int, codigo: str, mensagem: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"error": {"code": codigo, "message": mensagem}})


def _inelegivel() -> HTTPException:
    return _erro(409, "run_inelegivel_shorts",
                 "Só um vídeo longo concluído oferece propostas de Short.")


def _run_dir(request: Request, run_id: str) -> Path:
    return Path(request.app.state.services.settings.studio_runs_dir) / run_id


def _run_e_video(request: Request, run_id: str) -> tuple[Run, Video, str | None]:
    db = request.app.state.services.commands.db
    with db.connection() as conn:
        operacao = OperacaoRepository(conn)
        run = operacao.get_run(run_id)
        if run is None:
            not_found("run", run_id)
        video = operacao.get_video(run.video_id)
        canal = conn.execute("SELECT canal_id FROM runs WHERE id = ?", (run_id,)).fetchone()["canal_id"]
    return run, video, canal


def _sha_atual(run_dir: Path) -> str | None:
    try:
        return sha_roteiro(run_dir)
    except OSError:
        return None


def _corpo(request: Request, run: Run) -> dict:
    repo = ShortsRepository(request.app.state.services.commands.db)
    ok = elegivel(run)
    sha = _sha_atual(_run_dir(request, run.id)) if ok else None
    lotes = [
        {**lote.model_dump(mode="json"), "desatualizado": sha is None or lote.roteiro_sha256 != sha}
        for lote in repo.listar(run.id)
    ]
    return {"elegivel": ok, "roteiro_sha256": sha, "lotes": lotes}


@shorts_router.get("/runs/{run_id}/shorts")
def listar_shorts(run_id: str, request: Request) -> dict:
    run, _, _ = _run_e_video(request, run_id)
    return _corpo(request, run)


@shorts_router.post("/runs/{run_id}/shorts/lotes", status_code=202)
def gerar_propostas(run_id: str, request: Request, tarefas: BackgroundTasks) -> dict:
    run, _, _ = _run_e_video(request, run_id)
    run_dir = _run_dir(request, run_id)
    sha = _sha_atual(run_dir) if elegivel(run) else None
    if sha is None:
        raise _inelegivel()
    repo = ShortsRepository(request.app.state.services.commands.db)
    try:
        lote_id = repo.reservar_lote(run_id, sha)
    except LoteEmAndamento:
        raise _erro(409, "lote_em_andamento", "Já existe um lote de propostas em geração para este vídeo.")
    tarefas.add_task(
        gerar_lote, repo, lote_id, run_dir, request.app.state.services.settings,
        getattr(request.app.state, "modelo_shorts", None), sha,
    )
    return _corpo(request, run)


@shorts_router.post("/runs/{run_id}/shorts/propostas/aprovar")
def aprovar_propostas(run_id: str, payload: PropostasIds, request: Request) -> dict:
    run, video, canal = _run_e_video(request, run_id)
    if not elegivel(run):
        raise _inelegivel()
    services = request.app.state.services
    sha = _sha_atual(_run_dir(request, run_id))
    repo = ShortsRepository(services.commands.db)

    def criar_run(conn, proposta: PropostaShort) -> str:
        _, nova = ControlPlaneService.enfileirar(
            # O tema é o rótulo da run nas listas do Studio; o gancho cabe numa linha.
            # A ideia chega ao roteiro pelas diretrizes do derivado.
            conn, tema=proposta.gancho, tese=None, priority=run.priority,
            config_snapshot=snapshot_do_short(run, video, proposta),
            workflow_version=services.workflow_version, git_commit=services.git_commit,
            canal_id=canal,
        )
        return nova.id

    with services.commands.db.transaction(immediate=True) as conn:
        for proposta_id in payload.proposta_ids:
            linha = conn.execute(
                "SELECT p.status, l.run_id, l.roteiro_sha256 FROM shorts_propostas p "
                "JOIN shorts_lotes l ON l.id = p.lote_id WHERE p.id = ?",
                (proposta_id,),
            ).fetchone()
            if linha is None or linha["run_id"] != run_id:
                validation_error(f"Proposta desconhecida para este vídeo: {proposta_id}")
            if linha["status"] == "descartada":
                raise _erro(409, "proposta_descartada", f"A proposta {proposta_id} foi descartada.")
            if linha["status"] == "proposta" and linha["roteiro_sha256"] != sha:
                raise _erro(409, "lote_desatualizado",
                            "O roteiro mudou depois deste lote; gere um novo lote de propostas.")
        aprovadas = repo.aprovar(
            conn, payload.proposta_ids,
            lambda proposta: criar_run(conn, proposta),
        )
    return {"aprovadas": aprovadas}


@shorts_router.post("/runs/{run_id}/shorts/propostas/descartar")
def descartar_propostas(run_id: str, payload: PropostasIds, request: Request) -> dict:
    run, _, _ = _run_e_video(request, run_id)
    repo = ShortsRepository(request.app.state.services.commands.db)
    with request.app.state.services.commands.db.connection() as conn:
        marcas = ",".join("?" * len(payload.proposta_ids))
        validas = conn.execute(
            f"SELECT p.id FROM shorts_propostas p JOIN shorts_lotes l ON l.id = p.lote_id "
            f"WHERE l.run_id = ? AND p.id IN ({marcas})",
            [run_id, *payload.proposta_ids],
        ).fetchall()
    if len(validas) != len(set(payload.proposta_ids)):
        validation_error("Proposta desconhecida para este vídeo.")
    repo.descartar(payload.proposta_ids)
    return _corpo(request, run)
