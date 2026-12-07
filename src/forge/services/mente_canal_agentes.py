"""O que cada agente da Mente lê e quando a sessão dele cumpriu a tarefa.

Cada agente recebe só os blocos do seu trabalho (tabela `BLOCOS`) e as notas que ele mesmo
escreveu. `regra_de_termino` decide, por código, se uma sessão que o modelo encerrou fez o que
devia. Os tipos legados (`ciclo_*`) ficam só legíveis no Histórico: nada os cria nem os roda.
"""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from forge.domain.mente_canal import EstadoSessao
from forge.domain.mente_canal_agentes import agente_da_sessao, filtro_de_notas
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
    "produtor": frozenset({"ultimo_relatorio", "licoes", "plano", "coleta_aberta", "indicacoes"}),
    "shorts": frozenset({"plano", "trabalho_de_short"}),
    "estudos": frozenset({"licoes", "referencias", "coleta_aberta", "fatia", "indicacoes"}),
    "experimentos": frozenset({"licoes", "experimentos", "rebaixamentos_recentes"}),
    "analista": frozenset({"ultimo_relatorio", "experimentos", "plano", "resultados_do_dia",
                           "dia_de_experimentos", "indicacoes"}),
}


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
    """Blocos de contexto da sessão de um agente (ou do pedido); outro tipo não tem contexto."""
    agora = agora or datetime.now(UTC)
    agente = agente_da_sessao(tipo)
    if agente is None:
        raise ValueError(f"sessão do tipo {tipo} não tem contexto de agente")

    blocos = BLOCOS[agente]
    contexto: dict = {"hoje": hoje.isoformat(), "notas": repo.notas(canal, **filtro_de_notas(tipo))}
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
    if "indicacoes" in blocos and plano is not None:
        # O Produtor (e o pedido) vê só as que pode gerar agora; o Estudos e o Analista veem todas,
        # com a trava, para não indicar de novo o que já está no quadro.
        produtor = agente == "produtor"
        contexto.update(_bloco_guardado(
            "indicacoes", canal,
            lambda: plano.quadro_de_indicacoes(liberadas=produtor, limite=10 if produtor else 20)))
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
        pedido = None
        if plano is not None and _tema_do_pedido(repo, sessao_id) is not None:
            pedido = plano.indicacao_pedido
        contexto["pedido"] = {"tema": _tema_do_pedido(repo, sessao_id), "indicacao_id": pedido}
    return contexto


# --- término ------------------------------------------------------------------

CAUSAS_DA_FALTA_DE_VIDEO = frozenset({
    "acervo_indisponivel", "tema_nao_verificado", "eixo_repetido", "autor_repetido", "tema_parecido",
    "familia_repetida", "limite_julgamentos", "limite_verificacoes",
    # Quadro de indicações (Fase 3).
    "verificacao_vencida", "indicacao_indisponivel", "indicacao_obrigatoria", "indicacao_do_pedido",
    "tema_diferente_da_indicacao", "indicacao_descartada",
})
# Recusas e travas do rodízio e da novidade: a causa de fundo quando a execução bate num limite.
_CAUSAS_DE_VARIEDADE = frozenset({"eixo_repetido", "autor_repetido", "tema_parecido", "familia_repetida"})
_LIMITES_DA_EXECUCAO = frozenset({"limite_verificacoes", "limite_julgamentos"})
_FERRAMENTAS_DO_VIDEO = frozenset({"verificar_tema", "gerar_video"})
_FERRAMENTAS_DO_SHORT = frozenset({"aprovar_short", "gerar_shorts_derivados"})
_FERRAMENTAS_DO_ESTUDO = frozenset({"estudar_canal", "registrar_analise"})
# A causa do estudo que faltou olha também `estudar_video`: a fatia de vídeos passa por ele.
_CAUSA_DO_ESTUDO = _FERRAMENTAS_DO_ESTUDO | {"estudar_video"}


def _barra_do_passo(passo: dict, codigos: frozenset[str] | None) -> tuple[str, str] | None:
    """Código da regra que barrou o passo e como barrou, ou `None`.

    Barrado é recusado ou, num `verificar_tema` ok: sustentado mas travado pelo rodízio, ou não
    sustentado porque as passagens de autor travado saíram da conta (`autor_repetido`).
    """
    saida = passo["saida"] if isinstance(passo["saida"], dict) else {}
    barra: tuple[str, str] | None = None
    if passo["estado"] == "recusado":
        codigo = saida.get("recusado")
        if isinstance(codigo, str):
            barra = (codigo, "recusado")
    elif passo["estado"] == "ok" and passo["ferramenta"] == "verificar_tema":
        variedade = saida.get("variedade")
        trava = variedade.get("trava") if isinstance(variedade, dict) else None
        descartadas = saida.get("descartadas_por_autor")
        if trava in _CAUSAS_DE_VARIEDADE:
            barra = (trava, "travado pelo rodízio")
        elif saida.get("sustentado") is False and isinstance(descartadas, int) and descartadas > 0:
            barra = ("autor_repetido", "não sustentado")
    if barra is None or (codigos is not None and barra[0] not in codigos):
        return None
    return barra


def _ultima_barra(
    repo: MenteRepository, canal: str, sessao_id: str, ferramentas: frozenset[str],
    codigos: frozenset[str] | None,
) -> tuple[list[dict], dict, tuple[str, str]] | None:
    """Os passos dessas ferramentas, o último e a barra dele, quando uma regra o barrou."""
    sessao = repo.sessao(canal, sessao_id) or {}
    passos = [p for p in sessao.get("passos", []) if p["ferramenta"] in ferramentas]
    if not passos:
        return None
    barra = _barra_do_passo(passos[-1], codigos)
    return (passos, passos[-1], barra) if barra is not None else None


def codigo_da_falta(
    repo: MenteRepository, canal: str, sessao_id: str, ferramentas: frozenset[str],
    codigos: frozenset[str] | None,
) -> str | None:
    """O código da regra que barrou o último passo dessas ferramentas, ou `None`."""
    achada = _ultima_barra(repo, canal, sessao_id, ferramentas, codigos)
    return achada[2][0] if achada is not None else None


def _causa_da_falta(
    repo: MenteRepository, canal: str, sessao_id: str, ferramentas: frozenset[str],
    codigos: frozenset[str] | None,
) -> str:
    """Por que a tarefa não saiu, quando o último passo dessas ferramentas foi barrado por regra.

    `codigos=None` aceita qualquer código de recusa. Quando o último é um limite da execução, diz
    também a última recusa de variedade que veio antes dele.
    """
    achada = _ultima_barra(repo, canal, sessao_id, ferramentas, codigos)
    if achada is None:
        return ""
    passos, ultimo, (codigo, como) = achada
    if codigo in _LIMITES_DA_EXECUCAO:
        anterior = next(
            (b[0] for b in (_barra_do_passo(p, codigos) for p in reversed(passos[:-1]))
             if b is not None and b[0] in _CAUSAS_DE_VARIEDADE),
            None,
        )
        if anterior is not None:
            codigo = f"{codigo} depois de {anterior}"
    elif como == "não sustentado":
        codigo = f"{codigo} (passagens de autor travado descartadas)"
    return f" Último passo ({ultimo['ferramenta']}) {como}: {codigo}."


def _causa_da_falta_de_video(repo: MenteRepository, canal: str, sessao_id: str) -> str:
    return _causa_da_falta(repo, canal, sessao_id, _FERRAMENTAS_DO_VIDEO, CAUSAS_DA_FALTA_DE_VIDEO)


def _algum_ok(repo: MenteRepository, canal: str, sessao_id: str, ferramentas: frozenset[str]) -> bool:
    sessao = repo.sessao(canal, sessao_id) or {}
    return any(p["ferramenta"] in ferramentas and p["estado"] == "ok" for p in sessao.get("passos", []))


def _sem_relatorio(repo: MenteRepository, canal: str, sessao_id: str) -> bool:
    relatorio = repo.ultimo_relatorio(canal)
    return relatorio is None or relatorio["sessao_id"] != sessao_id


def _trabalho_da_sessao(
    nome: str, canal: str, sessao_id: str, contexto: dict | None, produzir,
) -> dict | None:
    """O trabalho do dia que a sessão viu no início (bloco `nome` do contexto), senão recalculado.

    A regra julga contra o que a sessão recebeu: trabalho que aparece no meio (o longo do Produtor
    concluído) não reprova a sessão que viu `nada`. Só sem o bloco (falhou ao calcular no início)
    o fim recalcula; falha então vira log e não cobra nada.
    """
    if contexto is not None and isinstance(contexto.get(nome), dict):
        return contexto[nome]
    try:
        return produzir()
    except Exception as e:  # noqa: BLE001 - a regra de término nunca derruba a sessão
        log.warning(
            "mente_canal_regra_de_termino_falhou", canal=canal, sessao_id=sessao_id, regra=nome,
            tipo_erro=type(e).__name__, erro=str(e),
        )
        return None


def regra_de_termino(
    tipo: str,
    *,
    repo: MenteRepository,
    canal: str,
    sessao_id: str,
    plano: PlanoMente | None,
    estudos: EstudosMente | None,
    contexto: dict | None = None,
) -> tuple[EstadoSessao, str, str | None] | None:
    """Desfecho de uma sessão que o modelo encerrou sem cumprir a tarefa; `None` = cumpriu.

    Só vale para o loop que terminou `concluida`. Pedido e conversa terminam com uma mensagem.
    `contexto` é o que a sessão recebeu no início: Shorts e Estudos são julgados pelo trabalho
    que viram ali (`trabalho_de_short`, `fatia`), não pelo de agora.
    """
    if tipo == "produtor":
        if plano is not None and plano.video_do_dia_pendente():
            return ("falhou", "sem_video_do_dia",
                    "O Produtor terminou sem gerar o vídeo longo do dia."
                    + _causa_da_falta_de_video(repo, canal, sessao_id))
        return None
    if tipo == "shorts":
        if plano is None or _algum_ok(repo, canal, sessao_id, _FERRAMENTAS_DO_SHORT):
            return None
        trabalho = _trabalho_da_sessao(
            "trabalho_de_short", canal, sessao_id, contexto, plano.trabalho_de_short)
        if trabalho is None or trabalho.get("acao") == "nada":
            return None
        return ("falhou", "sem_short",
                f"O Shorts terminou sem aprovar Short nem abrir lote, com trabalho pendente "
                f"({trabalho.get('acao')})." + _causa_da_falta(repo, canal, sessao_id, _FERRAMENTAS_DO_SHORT, None))
    if tipo == "estudos":
        if estudos is None or _algum_ok(repo, canal, sessao_id, _FERRAMENTAS_DO_ESTUDO):
            return None
        fatia = _trabalho_da_sessao("fatia", canal, sessao_id, contexto, estudos.fatia_do_dia)
        if fatia is None or fatia.get("tipo") == "nada":
            return None
        return ("falhou", "sem_estudo",
                f"O Estudos terminou sem estudar a fatia do dia ({fatia.get('tipo')})."
                + _causa_da_falta(repo, canal, sessao_id, _CAUSA_DO_ESTUDO, None))
    if tipo == "experimentos":
        if _algum_ok(repo, canal, sessao_id, frozenset({"placar_experimentos"})):
            return None
        return ("falhou", "sem_placar", "O Experimentos terminou sem ler o placar.")
    if tipo == "analista":
        if _sem_relatorio(repo, canal, sessao_id):
            return ("falhou", "sem_relatorio", "O Analista terminou sem emitir o relatório.")
        return None
    return None
