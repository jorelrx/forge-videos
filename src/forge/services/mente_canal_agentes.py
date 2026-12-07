"""O que cada agente da Mente lê: os blocos de contexto de cada tipo de sessão.

Sessão legada (`ciclo_*`) recebe o contexto de antes dos agentes, sem mudança. Cada agente
recebe só os blocos do seu trabalho (tabela `BLOCOS`) e as notas que ele mesmo escreveu.
"""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from forge.domain.mente_canal_agentes import agente_da_sessao
from forge.infrastructure.logging import get_logger
from forge.repositories.mente_canal import MenteRepository
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.repositories.mente_canal_experimentos import ExperimentosRepository
from forge.services.mente_canal_estudos import EstudosMente
from forge.services.mente_canal_experimentos import ExperimentosMente
from forge.services.mente_canal_plano import PlanoMente

log = get_logger(__name__)

# Primeira mensagem do criador numa sessão `pedido_video`; o tema volta ao contexto a partir dela.
PEDIDO_COM_TEMA = "Pedido de vídeo: "
PEDIDO_TEMA_LIVRE = "Pedido de vídeo, tema livre"

# Blocos por agente, além de `hoje` e `notas`, que todos recebem.
BLOCOS: dict[str, frozenset[str]] = {
    "produtor": frozenset({"ultimo_relatorio", "licoes", "plano", "coleta_aberta"}),
    "shorts": frozenset({"plano", "trabalho_de_short"}),
    "estudos": frozenset({"licoes", "referencias", "coleta_aberta", "fatia"}),
    "experimentos": frozenset({"licoes", "experimentos", "rebaixamentos_recentes"}),
    "analista": frozenset({"ultimo_relatorio", "experimentos", "plano", "resultados_do_dia",
                           "dia_de_experimentos"}),
}
# Tipos de sessão cujas notas pertencem ao agente (o pedido é o Produtor sob demanda).
_TIPOS_DAS_NOTAS = {"produtor": ("produtor", "pedido_video")}


def _tema_do_pedido(repo: MenteRepository, sessao_id: str) -> str | None:
    for m in repo.mensagens(sessao_id):
        if m["papel"] == "criador" and m["texto"].startswith(PEDIDO_COM_TEMA):
            return m["texto"][len(PEDIDO_COM_TEMA):]
        if m["papel"] == "criador":
            return None
    return None


def resumo_experimentos(experimentos: ExperimentosMente | None) -> list[dict]:
    """Versões atuais ou com run, no mesmo formato enxuto da ferramenta `placar_experimentos`."""
    if experimentos is None:
        return []
    return [v for v in experimentos.placar_compacto() if v["atual"] or v["runs"]]


def contexto_da_coleta_aberta(estudos: EstudosMente | None, agora: datetime) -> dict:
    """Linha de contexto só quando o coletor aberto está bloqueado; falha vira log."""
    aberto = getattr(estudos, "aberto", None)
    if aberto is None:
        return {}
    try:
        ate = aberto.estado().get("bloqueado_ate")
        if ate and datetime.fromisoformat(ate) > agora:
            return {"coleta_aberta": f"bloqueada até {ate}"}
    except Exception as e:  # noqa: BLE001 - o contexto nunca derruba a sessão
        log.warning("mente_canal_contexto_coleta_falhou", tipo_erro=type(e).__name__)
    return {}


def contexto_do_plano(plano: PlanoMente | None) -> dict:
    """Fila, recusas e uso da semana; qualquer falha vira log e a sessão segue sem esse bloco."""
    if plano is None:
        return {}
    try:
        pendentes = [
            {k: d.get(k) for k in ("id", "tipo", "titulo", "run_id", "fluxo_id", "versao")}
            for d in plano.decisoes("pendente", 50)
        ]
        return {
            "decisoes_pendentes": pendentes,
            "recusas_recentes": plano.recusas_recentes(10),
            "uso_semana": plano.uso_semana(),
        }
    except Exception as e:  # noqa: BLE001 - o contexto do plano nunca derruba a sessão
        log.warning("mente_canal_contexto_plano_falhou", canal=plano.canal, tipo_erro=type(e).__name__)
        return {}


def resultados_do_dia(
    repo: MenteRepository, canal: str, hoje, fuso: ZoneInfo, *, exceto: str,
) -> list[dict]:
    """O que os agentes (e os pedidos de vídeo) fizeram hoje, sem a sessão `exceto`."""
    saida = []
    for s in repo.sessoes_do_dia(canal, hoje, fuso):
        agente = agente_da_sessao(s["tipo"])
        if agente is None or s["id"] == exceto:
            continue
        saida.append({
            "agente": agente, "tipo": s["tipo"], "estado": s["estado"],
            "erro_codigo": s["erro_codigo"], "resultado": s["resultado"],
            "terminada_em": s["terminada_em"],
        })
    return saida


def _configuracao(plano, experimentos, estudos):
    for fonte in (plano, experimentos, estudos):
        settings = getattr(fonte, "settings", None)
        if settings is not None:
            return settings
    return None


def _contexto_legado(repo, estudos_repo, canal, hoje, experimentos, plano, estudos, agora) -> dict:
    return {
        "hoje": hoje.isoformat(),
        "notas": repo.notas(canal),
        "ultimo_relatorio": repo.ultimo_relatorio(canal),
        "licoes": estudos_repo.licoes(canal, 20),
        "referencias": estudos_repo.referencias(canal, "lista"),
        "experimentos": resumo_experimentos(experimentos),
        "rebaixamentos_recentes": ExperimentosRepository(estudos_repo.db).rebaixamentos(canal, 10),
        **contexto_do_plano(plano),
        **contexto_da_coleta_aberta(estudos, agora),
    }


def _bloco_guardado(nome: str, canal: str, produzir) -> dict:
    """Bloco calculado por código: falha vira log e a sessão segue sem ele."""
    try:
        return {nome: produzir()}
    except Exception as e:  # noqa: BLE001 - o contexto nunca derruba a sessão
        log.warning("mente_canal_contexto_bloco_falhou", canal=canal, bloco=nome, tipo_erro=type(e).__name__)
        return {}


def contexto_da_sessao(
    tipo: str,
    *,
    repo: MenteRepository,
    estudos_repo: EstudosRepository,
    canal: str,
    sessao_id: str,
    hoje,
    fuso: ZoneInfo,
    experimentos: ExperimentosMente | None = None,
    plano: PlanoMente | None = None,
    estudos: EstudosMente | None = None,
    agora: datetime | None = None,
) -> dict:
    """Blocos de contexto da sessão."""
    agora = agora or datetime.now(UTC)
    agente = agente_da_sessao(tipo)
    if agente is None:
        return _contexto_legado(repo, estudos_repo, canal, hoje, experimentos, plano, estudos, agora)

    blocos = BLOCOS[agente]
    notas = (
        repo.notas(canal, com_agente=True) if agente == "analista"
        else repo.notas(canal, tipos=_TIPOS_DAS_NOTAS.get(agente, (agente,)))
    )
    contexto: dict = {"hoje": hoje.isoformat(), "notas": notas}
    if "ultimo_relatorio" in blocos:
        contexto["ultimo_relatorio"] = repo.ultimo_relatorio(canal)
    if "licoes" in blocos:
        contexto["licoes"] = estudos_repo.licoes(canal, 20)
    if "referencias" in blocos:
        contexto["referencias"] = estudos_repo.referencias(canal, "lista")
    if "experimentos" in blocos:
        contexto["experimentos"] = resumo_experimentos(experimentos)
    if "rebaixamentos_recentes" in blocos:
        contexto["rebaixamentos_recentes"] = ExperimentosRepository(estudos_repo.db).rebaixamentos(canal, 10)
    if "plano" in blocos:
        contexto.update(contexto_do_plano(plano))
    if "coleta_aberta" in blocos:
        contexto.update(contexto_da_coleta_aberta(estudos, agora))
    if "fatia" in blocos and estudos is not None:
        contexto.update(_bloco_guardado("fatia", canal, estudos.fatia_do_dia))
    if "trabalho_de_short" in blocos and plano is not None:
        contexto.update(_bloco_guardado("trabalho_de_short", canal, plano.trabalho_de_short))
    if "resultados_do_dia" in blocos:
        contexto.update(_bloco_guardado(
            "resultados_do_dia", canal,
            lambda: resultados_do_dia(repo, canal, hoje, fuso, exceto=sessao_id)))
    if "dia_de_experimentos" in blocos:
        settings = _configuracao(plano, experimentos, estudos)
        dia = settings.mente_canal_dia_ciclo_semanal if settings is not None else None
        contexto["dia_de_experimentos"] = dia is not None and hoje.weekday() == dia
    if tipo == "pedido_video":
        # O tema é do criador (o pedido dele), não texto de terceiros.
        contexto["pedido"] = {"tema": _tema_do_pedido(repo, sessao_id)}
    return contexto
