"""Mente do canal no Studio: estado, agentes, conversas, sessões e eventos.

Toda rota passa primeiro por `exigir_canal`. Pôr a sessão na fila
(`preparar_*`) roda na requisição, para as recusas chegarem a quem pediu; a
resposta diz o lugar dela na fila. Quem roda é o executor da fila
(`app.state.fila_mente`), que a rota só acorda; sem ele (testes, `create_app`
puro) o dreno do canal vai para uma `BackgroundTask`.
"""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, BackgroundTasks, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from forge.api.errors import not_found
from forge.api.routes.sessao import conta_atual, exigir_canal
from forge.domain.mente_canal import EstadoMente, TipoSessao
from forge.domain.mente_canal_agentes import AGENTES, Agente, agentes_do_dia
from forge.infrastructure.logging import get_logger
from forge.repositories.mente_canal import MenteOcupada, MenteRepository
from forge.services.agenda_mente_canal import proximo_do_agente
from forge.services.mente_canal import (
    MenteInativa,
    MentePausada,
    enfileirar_agente,
    preparar_conversa,
    preparar_pedido_video,
)
from forge.services.mente_canal_fila import drenar
from forge.services.mente_canal_porque import (
    MAX_REFERENCIAS,
    porque_da_execucao,
    video_recente,
    resolver_referencias,
    videos_das_sessoes,
)

log = get_logger(__name__)

mente_canal_router = APIRouter(prefix="/canais/{canal_id}/mente")


class Pergunta(BaseModel):
    pergunta: str = Field(min_length=1, max_length=4000)


class LigarAgente(BaseModel):
    ligado: bool


class PedidoVideo(BaseModel):
    tema: str | None = Field(default=None, max_length=500)

    @field_validator("tema")
    @classmethod
    def _aparar(cls, v: str | None) -> str | None:
        return (v or "").strip() or None


def _erro(codigo: str, mensagem: str) -> JSONResponse:
    return JSONResponse(status_code=409, content={"error": {"code": codigo, "message": mensagem}})


def _recusa(exc: Exception) -> JSONResponse:
    # `MenteOcupada` é um `ValueError`: precisa ser testada antes do caso genérico.
    if isinstance(exc, MenteInativa):
        return _erro("mente_inativa", "A Mente não está ativa neste canal.")
    if isinstance(exc, MentePausada):
        return _erro("mente_pausada", "A Mente está pausada neste canal.")
    if isinstance(exc, MenteOcupada):
        return _erro("mente_ocupada", "Esta conversa ainda está em andamento.")
    return _erro("configuracao", str(exc))


def _agora() -> datetime:
    """Relógio das rotas; um só por requisição, para o dia e a entrada na fila coincidirem."""
    return datetime.now(UTC)


def _repo(request: Request) -> MenteRepository:
    return MenteRepository(request.app.state.services.commands.db)


def _settings(request: Request):
    """Settings efetivas: o `.env` com a escolha de modelo feita na tela."""
    return request.app.state.services.modelos.settings()


def _modelo(settings) -> str | None:
    try:
        return settings.resolved_mente_canal_model
    except ValueError:
        return None


def _rodadas(repo: MenteRepository, canal_id: str, hoje, fuso: ZoneInfo) -> dict[str, dict]:
    """A sessão mais recente de cada agente no dia local, ou a que ainda está na fila ou rodando.

    Sem `repo.sessao()`: o estado é consultado a todo instante e não lê mensagens nem passos.
    """
    fila = repo.fila(canal_id)
    posicoes = {s["id"]: s["posicao"] for s in fila["na_fila"]}
    vivas = {s["tipo"]: s["id"] for s in fila["na_fila"]}
    if fila["rodando"] is not None:
        vivas[fila["rodando"]["tipo"]] = fila["rodando"]["id"]
    ultimas: dict[str, dict] = {}
    for s in repo.sessoes_do_dia(canal_id, hoje, fuso):  # da mais antiga à mais nova
        if s["tipo"] in AGENTES:
            ultimas[s["tipo"]] = s
    for tipo, sid in vivas.items():
        # Rodada de outro dia ainda na fila (ou rodando depois da meia-noite): o índice único a
        # faz a única viva do agente, logo a mais recente.
        if tipo in AGENTES and ultimas.get(tipo, {}).get("id") != sid:
            linha = next((x for x in repo.sessoes(canal_id, tipo, 5, None) if x["id"] == sid), None)
            if linha is not None:
                ultimas[tipo] = linha
    return {
        tipo: {
            "sessao_id": s["id"], "estado": s["estado"], "iniciada_em": s["iniciada_em"],
            "terminada_em": s["terminada_em"], "resultado": s["resultado"],
            "erro_codigo": s["erro_codigo"], "posicao": posicoes.get(s["id"]),
        }
        for tipo, s in ultimas.items()
    }


def _agentes(
    repo: MenteRepository, settings, canal_id: str, estado: EstadoMente | None, agora: datetime,
) -> list[dict]:
    """Cada agente na ordem do dia: ligado, próxima rodada agendada e a rodada de hoje."""
    fuso = ZoneInfo(settings.mente_canal_fuso)
    marcas = repo.agentes(canal_id)
    rodadas = _rodadas(repo, canal_id, agora.astimezone(fuso).date(), fuso) if estado else {}
    saida = []
    for agente in AGENTES:
        # Agendador desligado: nenhuma rodada agendada vai acontecer, então nada a prometer.
        proximo = (
            proximo_do_agente(agente, marcas[agente], estado, agora, settings=settings, fuso=fuso)
            if estado is not None and settings.mente_canal_agendador
            else None
        )
        saida.append({
            "agente": agente,
            "ligado": marcas[agente]["ligado"],
            "proximo": proximo.isoformat() if proximo else None,
            "rodada": rodadas.get(agente),
        })
    return saida


def _corpo(request: Request, canal_id: str) -> dict:
    settings = _settings(request)
    repo = _repo(request)
    estado = repo.estado(canal_id)
    agora = _agora()
    agentes = _agentes(repo, settings, canal_id, estado, agora)
    base = {
        "ativa": False,
        "pausada": False,
        "dono": None,
        "modelo": _modelo(settings),
        "proximo_ciclo": None,
        "custo_hoje_usd": 0.0,
        "limite_dia_usd": settings.mente_canal_max_custo_dia_usd,
        "sessao_em_andamento": None,
        "ultimo_relatorio": None,
        "uso_semana": None,
        "decisoes_pendentes": 0,
        "conexao_dono": None,
        "video_recente": None,
        "fila": repo.fila(canal_id),
        "agentes": agentes,
        "agenda": {"ligada": False, "suspensa": "inativa", "pendencias": []},
    }
    from forge.repositories.mente_canal_plano import PlanoRepository
    from forge.services.mente_canal_plano import PlanoMente

    db = request.app.state.services.commands.db
    base["decisoes_pendentes"] = PlanoRepository(db).pendentes(canal_id)
    base["uso_semana"] = PlanoMente(db, settings, canal_id, dono=estado.dono if estado else "").uso_semana()
    try:
        base["video_recente"] = video_recente(db, settings.studio_runs_dir, canal_id, agora)
    except (sqlite3.Error, OSError, ValueError):
        log.warning("mente_canal_video_recente_falhou", canal=canal_id, exc_info=True)
    if estado is None:
        return base
    base["agenda"] = _agenda_do_estado(request, canal_id, estado, settings)
    fuso = ZoneInfo(settings.mente_canal_fuso)
    # O próximo ciclo é a rodada agendada mais próxima entre os agentes.
    proximos = [datetime.fromisoformat(a["proximo"]) for a in agentes if a["proximo"]]
    proximo = min(proximos) if proximos else None
    return {
        **base,
        "ativa": estado.ativa,
        "pausada": estado.pausada,
        "dono": estado.dono,
        "proximo_ciclo": proximo.isoformat() if proximo else None,
        "custo_hoje_usd": repo.custo_do_dia(canal_id, agora.astimezone(fuso).date(), fuso),
        "sessao_em_andamento": repo.sessao_em_andamento(canal_id),
        "ultimo_relatorio": repo.ultimo_relatorio(canal_id),
        "conexao_dono": _conexao_dono(db, settings, estado.dono, canal_id),
    }


def _agenda_do_estado(request: Request, canal_id: str, estado, settings) -> dict | None:
    """Interruptor, suspensão e pendências da Agenda (sem o plano: a página relê a cada 5 s)."""
    from forge.api.routes.mente_canal_plano import agenda_do_canal, suspensa_da_agenda

    try:
        suspensa = suspensa_da_agenda(estado, settings)
        pendencias = agenda_do_canal(request, canal_id).pendencias(
            ligada=estado.agenda_ligada, suspensa=suspensa)
        return {"ligada": estado.agenda_ligada, "suspensa": suspensa, "pendencias": pendencias}
    except Exception:  # noqa: BLE001 — a Agenda nunca derruba o estado da Mente
        log.warning("mente_canal_agenda_estado_falhou", canal=canal_id, exc_info=True)
        return None


def _conexao_dono(db, settings, dono: str | None, canal_id: str) -> str | None:
    """Estado atual do vínculo que os ciclos usam (o do dono), sem rede.

    O aviso de conexão da Mente vem do erro da última sessão; sem isto ele ficava
    na tela depois da reconexão, até o próximo ciclo rodar.
    """
    from forge.repositories.acesso_canais import conectado

    if not dono:
        return None
    with db.connection() as conn:
        row = conn.execute("SELECT credencial, escopos FROM acesso_canais WHERE conta_id=? AND canal_id=?",
                           (dono, canal_id)).fetchone()
    if row is None:
        return "sem_vinculo"
    return "ok" if conectado(row["credencial"], row["escopos"], settings) else "reconectar"


def _acionar_fila(request: Request, tarefas: BackgroundTasks, canal_id: str) -> None:
    """Acorda o executor da fila; sem ele, drena o canal numa `BackgroundTask`.

    Falha ao acordar não desfaz o que já entrou na fila nem vira 500: a varredura de segurança
    do executor acorda o canal depois.
    """
    fila = getattr(request.app.state, "fila_mente", None)
    if fila is not None:
        try:
            fila.acordar(canal_id)
        except Exception as e:  # noqa: BLE001 - a sessão já está na fila
            log.exception("mente_canal_fila_acordar_falhou", canal=canal_id, tipo_erro=type(e).__name__)
        return
    services = request.app.state.services
    tarefas.add_task(
        drenar,
        services.commands.db,
        _settings(request),
        canal_id,
        modelo=getattr(request.app.state, "modelo_mente", None),
        leitores=getattr(request.app.state, "leitores_mente", None),
        executores=getattr(request.app.state, "executores_mente", None),
        workflow_version=services.workflow_version,
        git_commit=services.git_commit,
    )


def _enfileirada(request: Request, tarefas: BackgroundTasks, canal_id: str, sessao_id: str) -> dict:
    """Resposta 202: o lugar na fila é lido antes de acionar, que pode já promover a sessão."""
    lugar = _repo(request).lugar_na_fila(canal_id, sessao_id)
    _acionar_fila(request, tarefas, canal_id)
    return {"sessao_id": sessao_id, **lugar}


@mente_canal_router.get("")
def estado(request: Request, canal_id: str) -> dict:
    exigir_canal(request, canal_id)
    return _corpo(request, canal_id)


@mente_canal_router.post("/ativar")
def ativar(request: Request, canal_id: str) -> dict:
    exigir_canal(request, canal_id)
    _repo(request).ativar(canal_id, conta_atual(request))
    return _corpo(request, canal_id)


@mente_canal_router.post("/pausar")
def pausar(request: Request, canal_id: str) -> dict:
    exigir_canal(request, canal_id)
    _repo(request).pausar(canal_id, conta_atual(request))  # sem Mente: KeyError -> 404
    return _corpo(request, canal_id)


@mente_canal_router.post("/retomar")
def retomar(request: Request, canal_id: str) -> dict:
    exigir_canal(request, canal_id)
    _repo(request).retomar(canal_id, conta_atual(request))  # sem Mente: KeyError -> 404
    return _corpo(request, canal_id)


@mente_canal_router.post("/agentes/{agente}/rodar", status_code=202)
def rodar_agente(request: Request, canal_id: str, agente: Agente, tarefas: BackgroundTasks):
    """"Rodar agora": põe o agente na fila, ligado ou não, sem marcar o dia (a marca é do agendador).

    Prioridade de agente: espera os agentes que chegaram antes. A rodada que já está na fila ou
    rodando é devolvida com `existente: true`.
    """
    exigir_canal(request, canal_id)
    try:
        sid, nova = enfileirar_agente(
            _repo(request), _settings(request), canal_id, agente, conta_atual(request), agora=_agora(),
        )
    except (MenteInativa, MentePausada, ValueError) as exc:
        return _recusa(exc)
    return {**_enfileirada(request, tarefas, canal_id, sid), "existente": not nova}


@mente_canal_router.put("/agentes/{agente}")
def ligar_agente(request: Request, canal_id: str, agente: Agente, corpo: LigarAgente) -> dict:
    """Liga ou desliga o agente no agendamento; desligar expira a rodada dele na fila."""
    exigir_canal(request, canal_id)
    repo = _repo(request)
    repo.ligar_agente(canal_id, agente, corpo.ligado, conta_atual(request))  # sem Mente: KeyError -> 404
    itens = _agentes(repo, _settings(request), canal_id, repo.estado(canal_id), _agora())
    return next(item for item in itens if item["agente"] == agente)


@mente_canal_router.post("/ciclos", status_code=202)
def ciclo(request: Request, canal_id: str, tarefas: BackgroundTasks):
    """Compatibilidade: enfileira, em ordem, os agentes ligados do dia, como "Rodar agora".

    Experimentos só no dia dele. Não marca o dia. `sessao_id` é a primeira sessão (nula se
    nenhum agente do dia está ligado); `sessoes` traz todas, na ordem.
    """
    exigir_canal(request, canal_id)
    repo = _repo(request)
    settings = _settings(request)
    conta = conta_atual(request)
    agora = _agora()
    estado = repo.estado(canal_id)
    try:
        # Antes de filtrar os ligados: com todos desligados, a Mente pausada ainda é recusada.
        if estado is None or not estado.ativa:
            raise MenteInativa(canal_id)
        if estado.pausada:
            raise MentePausada(canal_id)
        hoje = agora.astimezone(ZoneInfo(settings.mente_canal_fuso)).date()
        marcas = repo.agentes(canal_id)
        do_dia = [
            a for a in agentes_do_dia(hoje, dia_experimentos=settings.mente_canal_dia_ciclo_semanal)
            if marcas[a]["ligado"]
        ]
    except (MenteInativa, MentePausada, ValueError) as exc:
        return _recusa(exc)
    ids: list[tuple[str, str, bool]] = []
    try:
        for agente in do_dia:
            ids.append((agente, *enfileirar_agente(repo, settings, canal_id, agente, conta, agora=agora)))
    except (MenteInativa, MentePausada, ValueError) as exc:
        if ids:  # o que já entrou na fila roda; a recusa vale para o resto
            _acionar_fila(request, tarefas, canal_id)
        return _recusa(exc)
    # Os lugares são lidos antes de acionar a fila, que pode já promover a primeira.
    sessoes = [
        {"sessao_id": sid, "tipo": agente, "existente": not nova, **repo.lugar_na_fila(canal_id, sid)}
        for agente, sid, nova in ids
    ]
    if not sessoes:
        return {"sessao_id": None, "sessoes": [], "estado": None, "posicao": None,
                "rodando": repo.fila(canal_id)["rodando"]}
    _acionar_fila(request, tarefas, canal_id)
    primeira = sessoes[0]
    return {
        "sessao_id": primeira["sessao_id"],
        "sessoes": sessoes,
        "estado": primeira["estado"],
        "posicao": primeira["posicao"],
        "rodando": primeira["rodando"],
    }


@mente_canal_router.post("/pedidos-video", status_code=202)
def pedido_video(request: Request, canal_id: str, corpo: PedidoVideo, tarefas: BackgroundTasks):
    exigir_canal(request, canal_id)
    try:
        sid = preparar_pedido_video(
            _repo(request), _settings(request), canal_id, conta_atual(request), corpo.tema
        )
    except (MenteInativa, MentePausada, ValueError) as exc:
        return _recusa(exc)
    return _enfileirada(request, tarefas, canal_id, sid)


def _conversar(
    request: Request, canal_id: str, tarefas: BackgroundTasks, pergunta: str,
    sessao_id: str | None,
) -> dict | JSONResponse:
    repo = _repo(request)
    if sessao_id is not None:
        sessao = repo.sessao(canal_id, sessao_id)
        if sessao is None or sessao["tipo"] != "conversa":
            not_found("conversa", sessao_id)
    try:
        sid = preparar_conversa(
            repo, _settings(request), canal_id, conta_atual(request), pergunta, sessao_id
        )
    except (MenteInativa, ValueError) as exc:
        return _recusa(exc)
    return _enfileirada(request, tarefas, canal_id, sid)


@mente_canal_router.post("/conversas", status_code=202)
def nova_conversa(request: Request, canal_id: str, corpo: Pergunta,
                  tarefas: BackgroundTasks):
    exigir_canal(request, canal_id)
    return _conversar(request, canal_id, tarefas, corpo.pergunta, None)


@mente_canal_router.post("/conversas/{sessao_id}", status_code=202)
def continuar_conversa(request: Request, canal_id: str, sessao_id: str, corpo: Pergunta,
                       tarefas: BackgroundTasks):
    exigir_canal(request, canal_id)
    return _conversar(request, canal_id, tarefas, corpo.pergunta, sessao_id)


@mente_canal_router.get("/titulos")
def titulos(request: Request, canal_id: str, ids: list[str] = Query(default=[])):
    """Títulos dos ids de execução e de vídeo citados no texto da Mente."""
    exigir_canal(request, canal_id)
    if len(ids) > MAX_REFERENCIAS:
        return JSONResponse(status_code=422, content={"error": {
            "code": "muitas_referencias",
            "message": f"No máximo {MAX_REFERENCIAS} referências por pedido."}})
    services = request.app.state.services
    return {"referencias": resolver_referencias(
        services.commands.db, services.settings.studio_runs_dir, canal_id, ids)}


@mente_canal_router.get("/execucoes/{run_id}/porque")
def porque(request: Request, canal_id: str, run_id: str):
    """O que está gravado sobre por que a Mente escolheu esta execução."""
    exigir_canal(request, canal_id)
    services = request.app.state.services
    resultado = porque_da_execucao(
        services.commands.db, services.settings.studio_runs_dir, canal_id, run_id)
    if resultado is None:
        return JSONResponse(status_code=404, content={"error": {
            "code": "run_desconhecida", "message": "Execução desconhecida neste canal."}})
    return resultado


@mente_canal_router.get("/sessoes")
def sessoes(request: Request, canal_id: str,
            tipo: TipoSessao | None = None,
            limite: int = Query(default=20, ge=1, le=100), antes: str | None = None) -> dict:
    exigir_canal(request, canal_id)
    # Uma linha a mais diz se há página seguinte sem segunda consulta.
    linhas = _repo(request).sessoes(canal_id, tipo, limite + 1, antes)
    pagina = linhas[:limite]
    proximo = pagina[-1]["iniciada_em"] if len(linhas) > limite else None
    services = request.app.state.services
    videos = videos_das_sessoes(
        services.commands.db, services.settings.studio_runs_dir, canal_id, [s["id"] for s in pagina])
    return {"sessoes": [{**s, "videos": videos[s["id"]]} for s in pagina], "proximo": proximo}


@mente_canal_router.get("/sessoes/{sessao_id}")
def sessao(request: Request, canal_id: str, sessao_id: str) -> dict:
    exigir_canal(request, canal_id)
    repo = _repo(request)
    encontrada = repo.sessao(canal_id, sessao_id)
    if encontrada is None:
        not_found("sessão", sessao_id)
    fila = None
    if encontrada["estado"] == "na_fila":
        lugar = repo.lugar_na_fila(canal_id, sessao_id)
        fila = {"posicao": lugar["posicao"], "rodando": lugar["rodando"]}
    return {**encontrada, "fila": fila}


@mente_canal_router.get("/eventos")
def eventos(request: Request, canal_id: str) -> dict:
    exigir_canal(request, canal_id)
    return {"eventos": _repo(request).eventos(canal_id)}
