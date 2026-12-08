"""Mente do canal, plano e execução: fila de decisões do criador e calendário de publicações.

Toda rota passa primeiro por `exigir_canal`. Resolver decisão e cancelar agendamento são
ações do criador, gravadas com a conta de quem clicou.
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from forge.api.routes.mente_canal import _erro, _repo, _settings
from forge.api.routes.sessao import conta_atual, exigir_canal
from forge.domain.mente_canal_plano import DecisaoInvalida
from forge.infrastructure.logging import get_logger
from forge.domain.mente_canal_indicacoes import EstadoIndicacao
from forge.repositories.mente_canal_indicacoes import IndicacaoNaoAberta, IndicacoesRepository
from forge.repositories.mente_canal_agenda import AgendaRepository
from forge.repositories.mente_canal_plano import PlanoRepository
from forge.services.mente_canal_agenda import AgendaMente
from forge.services.mente_canal_indicacoes import indicacoes_para_tela
from forge.services.mente_canal_plano import PlanoMente, executores_reais
from forge.services.publicacao import CanalDesconhecido
from forge.services.youtube import YouTubeAuthError, YouTubeError, YouTubeQuotaError, YouTubeSessaoExpirada

log = get_logger(__name__)

mente_canal_plano_router = APIRouter(prefix="/canais/{canal_id}/mente")

_RECONECTAR = "Reconecte o canal ao YouTube para cancelar o agendamento."


class Resolucao(BaseModel):
    model_config = ConfigDict(extra="forbid")
    motivo: str | None = Field(default=None, max_length=500)


def _erro_http(status: int, codigo: str, mensagem: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": codigo, "message": mensagem}})


def _com_nomes(db, decisoes: list[dict]) -> list[dict]:
    """Acrescenta `decidido_por_nome` (nome da conta; sem cadastro, o próprio id)."""
    ids = {d["decidido_por"] for d in decisoes if d.get("decidido_por")}
    nomes: dict[str, str] = {}
    if ids:
        with db.connection() as conn:
            marcas = ",".join("?" * len(ids))
            for linha in conn.execute(f"SELECT id, nome FROM contas WHERE id IN ({marcas})", tuple(ids)):
                if linha["nome"]:
                    nomes[linha["id"]] = linha["nome"]
    return [{**d, "decidido_por_nome": nomes.get(d["decidido_por"], d["decidido_por"])
             if d.get("decidido_por") else None} for d in decisoes]


def plano_do_canal(request: Request, canal_id: str, conta: str) -> PlanoMente:
    services = request.app.state.services
    db = services.commands.db
    settings = _settings(request)
    estado = _repo(request).estado(canal_id)
    dono = estado.dono if estado is not None and estado.dono else conta
    executores = getattr(request.app.state, "executores_mente", None) \
        or executores_reais(db, settings, canal_id, conta)
    return PlanoMente(
        db, settings, canal_id, dono=dono, executores=executores,
        workflow_version=services.workflow_version, git_commit=services.git_commit)


def agenda_do_canal(request: Request, canal_id: str) -> AgendaMente:
    """A Agenda do canal com a credencial do dono da Mente (`KeyError` sem Mente: 404)."""
    services = request.app.state.services
    db = services.commands.db
    settings = _settings(request)
    estado = _repo(request).estado(canal_id)
    if estado is None:
        raise KeyError(canal_id)
    publicador = services.publicador or getattr(request.app.state, "publicador_padrao", None)
    executores = getattr(request.app.state, "executores_mente", None)
    if executores is None:
        executores = executores_reais(db, settings, canal_id, estado.dono, publicador=publicador)
    return AgendaMente(db, settings, canal_id, dono=estado.dono, executores=executores,
                       publicador=publicador)


def suspensa_da_agenda(estado, settings) -> str | None:
    """Por que a Agenda não anda, sem mexer no interruptor (`None`: anda)."""
    if estado is None or not estado.ativa:
        return "inativa"
    if estado.pausada:
        return "pausada"
    if not settings.mente_canal_agendador:
        return "sem_agendador"
    return None


class LigarAgenda(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ligada: bool


def _visao_vazia(settings, *, ligada: bool, suspensa: str | None) -> dict:
    return {"ligada": ligada, "suspensa": suspensa, "hora_publicacao": settings.mente_canal_hora_publicacao,
            "fuso": settings.mente_canal_fuso, "itens": [], "pendencias": []}


def _visao_da_agenda(request: Request, canal_id: str) -> dict:
    estado = _repo(request).estado(canal_id)
    if estado is None:
        return _visao_vazia(_settings(request), ligada=False, suspensa="inativa")
    agenda = agenda_do_canal(request, canal_id)
    return agenda.visao(ligada=estado.agenda_ligada, suspensa=suspensa_da_agenda(estado, _settings(request)))


@mente_canal_plano_router.get("/agenda")
def ler_agenda(request: Request, canal_id: str) -> dict:
    exigir_canal(request, canal_id)
    return _visao_da_agenda(request, canal_id)


@mente_canal_plano_router.put("/agenda")
def ligar_agenda(request: Request, canal_id: str, corpo: LigarAgenda) -> dict:
    exigir_canal(request, canal_id)
    conta = conta_atual(request)
    # Desligar não depende do plano: o interruptor de quem publica sozinho tem de funcionar
    # mesmo com a prévia quebrada. A prévia só vai no evento de ligar.
    previa = None
    if corpo.ligada:
        agenda = agenda_do_canal(request, canal_id)  # KeyError sem Mente: 404
        previa = [i["run_id"] for i in agenda.plano() if i["publicar_em"]]
    AgendaRepository(request.app.state.services.commands.db).ligar(  # KeyError sem Mente: 404
        canal_id, corpo.ligada, conta, previa=previa)
    if corpo.ligada:
        thread = getattr(request.app.state, "agenda_publicacao", None)
        if thread is not None:
            thread.acordar()
    try:
        return _visao_da_agenda(request, canal_id)
    except Exception:  # noqa: BLE001 — o interruptor já mudou; a tela recebe o valor novo
        log.warning("mente_canal_agenda_visao_falhou", canal=canal_id, exc_info=True)
        settings = _settings(request)
        return _visao_vazia(settings, ligada=corpo.ligada,
                            suspensa=suspensa_da_agenda(_repo(request).estado(canal_id), settings))


@mente_canal_plano_router.get("/decisoes")
def listar_decisoes(request: Request, canal_id: str,
                    estado: Literal["pendente", "aprovada", "recusada", "dispensada"] | None = None) -> dict:
    exigir_canal(request, canal_id)
    plano = plano_do_canal(request, canal_id, conta_atual(request))
    try:
        plano.sincronizar_decisoes()
    except Exception as exc:  # a fila antiga continua legível mesmo com a sincronização falhando
        log.warning("mente_canal_sincronizacao_falhou", canal=canal_id, erro=str(exc))
    repo = PlanoRepository(plano.db)
    return {"decisoes": _com_nomes(plano.db, repo.painel(canal_id, estado)),
            "pendentes": repo.pendentes(canal_id)}


def _resolver(request: Request, canal_id: str, decisao_id: str, acao, corpo: Resolucao | None):
    exigir_canal(request, canal_id)
    conta = conta_atual(request)
    plano = plano_do_canal(request, canal_id, conta)
    previa = PlanoRepository(plano.db).decisao(canal_id, decisao_id)
    if previa is None:
        return _erro_http(404, "decisao_desconhecida", "Decisão não encontrada neste canal.")
    try:
        resolvida = plano.resolver_decisao(decisao_id, acao, conta=conta, motivo=corpo.motivo if corpo else None)
        return _com_nomes(plano.db, [resolvida])[0]
    except KeyError:
        if PlanoRepository(plano.db).decisao(canal_id, decisao_id) is None:
            return _erro_http(404, "decisao_desconhecida", "Decisão não encontrada neste canal.")
        return _erro_http(409, "versao_inexistente",
                          "A versão do fluxo desta promoção não existe mais.")
    except DecisaoInvalida as exc:
        return _erro_http(409, "decisao_invalida", str(exc))
    except ValueError as exc:
        return _erro_http(422, "motivo_invalido", str(exc))


@mente_canal_plano_router.post("/decisoes/{decisao_id}/aprovar")
def aprovar_decisao(request: Request, canal_id: str, decisao_id: str, corpo: Resolucao | None = None):
    return _resolver(request, canal_id, decisao_id, "aprovar", corpo)


@mente_canal_plano_router.post("/decisoes/{decisao_id}/recusar")
def recusar_decisao(request: Request, canal_id: str, decisao_id: str, corpo: Resolucao | None = None):
    return _resolver(request, canal_id, decisao_id, "recusar", corpo)


@mente_canal_plano_router.post("/decisoes/{decisao_id}/dispensar")
def dispensar_decisao(request: Request, canal_id: str, decisao_id: str, corpo: Resolucao | None = None):
    return _resolver(request, canal_id, decisao_id, "dispensar", corpo)


@mente_canal_plano_router.get("/calendario")
def calendario(request: Request, canal_id: str) -> dict:
    exigir_canal(request, canal_id)
    plano = plano_do_canal(request, canal_id, conta_atual(request))
    return {**plano.calendario(), "uso_semana": plano.uso_semana()}


@mente_canal_plano_router.post("/calendario/{run_id}/cancelar")
def cancelar(request: Request, canal_id: str, run_id: str):
    exigir_canal(request, canal_id)
    conta = conta_atual(request)
    plano = plano_do_canal(request, canal_id, conta)
    with plano.db.connection() as conn:
        linha = conn.execute("SELECT canal_id FROM runs WHERE id=?", (run_id,)).fetchone()
    if linha is None or linha["canal_id"] != canal_id:
        return _erro_http(404, "run_desconhecida", "Run desconhecida neste canal.")
    try:
        plano.cancelar_agendamento(run_id, conta=conta)
    except DecisaoInvalida as exc:
        if str(exc) == "ja_publico":
            return _erro_http(409, "ja_publico",
                              "O vídeo já foi publicado no YouTube; não há agendamento para cancelar.")
        return _erro_http(409, str(exc), "Esta run não tem agendamento futuro para cancelar.")
    except (YouTubeAuthError, YouTubeSessaoExpirada, CanalDesconhecido, KeyError):
        return _erro("reconectar", _RECONECTAR)
    except YouTubeQuotaError:
        return _erro_http(429, "cota_youtube",
                          "Cota diária da YouTube Data API esgotada; tente de novo amanhã.")
    except YouTubeError as exc:
        log.warning("mente_canal_cancelamento_falhou", canal=canal_id, run_id=run_id, erro=str(exc))
        return _erro_http(502, "youtube_erro", str(exc))
    return {**plano.calendario(), "uso_semana": plano.uso_semana()}


@mente_canal_plano_router.get("/indicacoes")
def listar_indicacoes(request: Request, canal_id: str, estado: EstadoIndicacao | None = None,
                      limite: int = Query(default=50, ge=1, le=200)) -> dict:
    exigir_canal(request, canal_id)
    plano = plano_do_canal(request, canal_id, conta_atual(request))
    try:
        plano.manter_quadro()
    except Exception as exc:  # a lista continua legível mesmo com a varredura falhando
        log.warning("mente_canal_quadro_falhou", canal=canal_id, erro=str(exc))
    repo = IndicacoesRepository(plano.db)
    linhas = repo.listar(canal_id, estados=[estado] if estado else None, limite=limite)
    travas = plano.travas_agora() if any(i["estado"] == "aberta" for i in linhas) else None
    itens = indicacoes_para_tela(
        plano.db, Path(plano.settings.studio_runs_dir), canal_id, linhas,
        trava=(lambda ind: plano.trava_da_indicacao(ind, travas)) if travas is not None else None)
    # A indicação do pedido do criador é do pedido, não do quadro: fica fora da contagem.
    abertas = sum(1 for i in repo.abertas(canal_id) if i["pedido_sessao_id"] is None)
    return {"indicacoes": itens, "abertas": abertas}


@mente_canal_plano_router.post("/indicacoes/{indicacao_id}/descartar")
def descartar_indicacao(request: Request, canal_id: str, indicacao_id: str, corpo: Resolucao | None = None):
    exigir_canal(request, canal_id)
    conta = conta_atual(request)
    plano = plano_do_canal(request, canal_id, conta)
    try:
        linha = IndicacoesRepository(plano.db).descartar(
            canal_id, indicacao_id, conta, corpo.motivo if corpo else None, plano.agora())
    except KeyError:
        return _erro_http(404, "indicacao_desconhecida", "Indicação não encontrada neste canal.")
    except IndicacaoNaoAberta:
        return _erro_http(409, "indicacao_nao_aberta", "Só uma indicação aberta pode ser descartada.")
    return indicacoes_para_tela(plano.db, Path(plano.settings.studio_runs_dir), canal_id, [linha], trava=None)[0]
