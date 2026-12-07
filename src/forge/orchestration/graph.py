from langgraph.graph import END, StateGraph
from langgraph.types import Command

from forge.infrastructure.logging import get_logger

logger = get_logger(__name__)

from forge.orchestration.state import RoteiroState
from forge.agents import plan as plan_stage
from forge.agents import research as research_stage
from forge.agents import review as review_stage
from forge.agents import tema as tema_stage
from forge.agents import write as write_stage
from forge.agents.research import PassageEvidence
from forge.domain.formato import PERFIL_LONGO, PerfilFormato
from forge.domain.fluxo_geracao import (
    FLUXO_PADRAO,
    FluxoGeracao,
    instrucoes_do_fluxo,
    promessa_do_titulo,
)
from forge.domain.editorial import PropostaEditorial
from forge.domain.pauta import PautaEpisodio
from forge.domain.shorts import PropostaShort
from forge.domain.models import Fonte
from forge.services.acervo import Acervo
from forge.orchestration.resumo_no import resumir_no
from forge.services.artefatos import gravar_artefato, gravar_bruto
from forge.services.chamadas_modelo import emitir_progresso, no_do_grafo

def com_wrapper(nome, fn, le, *, max_passos: int | None = None):
    """Estreita o state pelo LE do agente, grava o artefato, conta o passo.

    O nó recebe só as chaves do `LE` — o contrato dos agentes. Quem decide o
    orçamento é este wrapper, que enxerga o state inteiro: dentro do nó,
    `passos` nem existe, e um handoff pedido por ele (`write -> research`)
    seguiria para sempre sem passar por `rotear`.
    """
    def concluir(state, atualizacao, destino, rodada):
        try:
            mensagem, payload = resumir_no(nome, state, atualizacao, destino)
        except Exception as e:  # resumo é cosmético, nunca derruba o nó
            logger.warning("resumo_no_falhou", no=nome, erro=str(e))
            mensagem, payload = f"{nome} · concluído", {}
        emitir_progresso(mensagem, no=nome, fase="fim", rodada=rodada, **payload)

    def wrapped(state):
        entrada = {k: state[k] for k in le if k in state}
        rodada = state.get("rounds", 0) + 1
        emitir_progresso(
            f"{nome} · início", no=nome, fase="inicio", rodada=rodada,
            passos=state.get("passos", 0),
        )
        with no_do_grafo(nome, rodada):
            resultado = fn(entrada)
        if isinstance(resultado, Command):
            atualizacao = dict(resultado.update or {})
            bruto = atualizacao.pop("_raw", None)
            gravar_artefato(state["run_dir"], nome, atualizacao)
            if bruto is not None:
                gravar_bruto(state["run_dir"], nome, bruto)
            destino = resultado.goto
            if (
                max_passos is not None
                and destino == "research"
                and orcamento_estourado(state, max_passos)
            ):
                # O pedido é registrado no artefato e ignorado: reabrir a
                # pesquisa com o orçamento estourado rodava até o prazo do
                # subprocesso da etapa, muito além do teto.
                logger.warning(
                    "Handoff ignorado: orçamento estourado",
                    de=nome,
                    para=destino,
                    passos=state.get("passos", 0),
                    max=max_passos,
                )
                destino = "review"
                atualizacao["pedido"] = None
            concluir(state, atualizacao, destino, rodada)
            return Command(
                graph=resultado.graph,
                resume=resultado.resume,
                goto=destino,
                update={**atualizacao, "passos": state.get("passos", 0) + 1},
            )
        bruto = resultado.pop("_raw", None)
        gravar_artefato(state["run_dir"], nome, resultado)
        if bruto is not None:
            gravar_bruto(state["run_dir"], nome, bruto)
        concluir(state, resultado, None, rodada)
        return {**resultado, "passos": state.get("passos", 0) + 1}
    return wrapped

def orcamento_estourado(state: dict, max_passos: int) -> bool:
    """`max_passos` vale para QUALQUER nó, não só para o roteador.

    O handoff `write -> research` (`falta_pesquisa`) não passa por `rotear`:
    um modelo que sempre pede pesquisa seguia rodando já com o orçamento
    estourado, até o prazo do subprocesso da etapa matar a run muito depois.
    """
    return state.get("passos", 0) >= max_passos


def _rota(destino: str, motivo: str) -> str:
    legivel = "fim" if destino == END else destino
    emitir_progresso(f"rotear → {legivel}", no="rotear", destino=legivel, motivo=motivo)
    return destino


def rotear(state: dict, max_rounds: int, max_passos: int) -> str:
    if orcamento_estourado(state, max_passos):
        logger.warning(
            "Budget exhausted - stopping",
            passos=state.get("passos", 0),
            max=max_passos,
        )
        return _rota(END, "orcamento")

    review = state.get("review")
    rounds = state.get("rounds", 0)
    if review is None:
        return _rota("write", "sem_review")

    if review.verificar:
        logger.info("Handoff to research", alegacoes=len(review.verificar))
        return _rota("research", "verificar")

    if review.aprovado:
        logger.info("Review approved - stopping", round=rounds)
        return _rota(END, "aprovado")

    if rounds >= max_rounds:
        logger.warning("Max review rounds reached", round=rounds, max=max_rounds)
        return _rota(END, "max_rodadas")

    logger.debug("Continuing to write phase", round=rounds)
    return _rota("write", "revisar")

def _diretrizes_do_short_derivado(proposta: PropostaShort, origem_tema: str | None) -> str:
    return "\n".join([
        f'Este Short nasce de uma proposta aprovada a partir do vídeo longo "{origem_tema}".'
        if origem_tema else "Este Short nasce de uma proposta aprovada a partir de um vídeo longo.",
        f"Gancho proposto: {proposta.gancho}",
        f"Ideia que o Short entrega sozinho: {proposta.ideia}",
        f"Trecho de origem ({proposta.trecho_base.secao}): {proposta.trecho_base.trecho}",
        f"Fontes prioritárias: {', '.join(proposta.fontes)}",
        "Use o gancho proposto como primeira frase, ajustando só o necessário para o ritmo.",
        "No Fecho, e somente nele, inclua uma frase calma convidando para o vídeo completo no canal. "
        "Em nenhuma outra seção mencione o vídeo longo.",
    ])


def montar_diretrizes(
    fluxo_geracao: FluxoGeracao | None = None,
    proposta_editorial: PropostaEditorial | None = None,
    tese_editorial: str | None = None,
    pauta_episodio: PautaEpisodio | None = None,
    perfil: PerfilFormato = PERFIL_LONGO,
    proposta_short: PropostaShort | None = None,
    origem_tema: str | None = None,
) -> str:
    """Diretrizes do fluxo, da pauta e da proposta, no vocabulário do perfil."""
    instrucoes = [
        instrucoes_do_fluxo(fluxo_geracao, perfil),
        pauta_episodio.diretrizes() if pauta_episodio else None,
        proposta_editorial.diretrizes(com_thumbnail=perfil.thumbnail) if proposta_editorial else None,
        f"Tese fornecida na criação: {tese_editorial}" if tese_editorial else None,
        _diretrizes_do_short_derivado(proposta_short, origem_tema) if proposta_short else None,
    ]
    if (proposta_editorial or pauta_episodio) and fluxo_geracao and fluxo_geracao.id == "gancho-inicial":
        instrucoes.append(promessa_do_titulo(perfil))
    return "\n\n".join(texto for texto in instrucoes if texto)


def build_graph(
    model, settings, inicio: str = "tema", *,
    fluxo_geracao: FluxoGeracao | None = None,
    proposta_editorial: PropostaEditorial | None = None,
    tese_editorial: str | None = None,
    pauta_episodio: PautaEpisodio | None = None,
    perfil: PerfilFormato = PERFIL_LONGO,
    proposta_short: PropostaShort | None = None,
    origem_tema: str | None = None,
    eixo_fixo: str | None = None,
):
    logger.info(
        "Building graph", stages=["tema", "research", "plan", "write", "review"],
        fluxo_geracao=fluxo_geracao.id if fluxo_geracao else FLUXO_PADRAO,
    )
    texto_diretrizes = montar_diretrizes(
        fluxo_geracao, proposta_editorial, tese_editorial, pauta_episodio, perfil=perfil,
        proposta_short=proposta_short, origem_tema=origem_tema,
    )
    diretrizes = {"diretrizes": texto_diretrizes} if texto_diretrizes else {}

    # Um cliente por grafo: `research` é reentrado pelo reviewer e pelo write,
    # e abrir conexão nova a cada passagem não paga nada.
    acervo = Acervo(settings.acervo_url, timeout=settings.acervo_timeout)

    def node_tema(state):
        logger.debug("Running tema generation", tema=state.get("tema"))
        result = {"tema": tema_stage.gerar_tema(
            model, state.get("tema"), acervo=acervo, settings=settings,
        )}
        logger.info("Tema generated", tema=result["tema"])
        return result

    def node_research(state):
        pedido = state.get("pedido")
        run_dir = state.get("run_dir")
        logger.debug("Starting research phase", tema=state["tema"], reentrada=bool(pedido))
        bundle = research_stage.pesquisar(
            model, state["tema"], acervo, pedido, top=settings.acervo_top, settings=settings,
            run_dir=run_dir,
        )
        brief, fontes, raw = bundle
        anterior = state.get("research_notes", "")
        combinado = f"{anterior}\n\n## Verificação dirigida\n\n{brief}".strip() if anterior else brief
        anteriores = list(state.get("research_passages", []))
        por_caminho = {
            evidencia.path: evidencia
            for evidencia in anteriores
            if getattr(evidencia, "path", None)
        }
        for evidencia in bundle.passages:
            por_caminho[evidencia.path] = evidencia
        combinadas = list(por_caminho.values())
        # Evidence without canonical path is retained too; it cannot anchor a
        # citation, but dropping it would make the typed research artifact lie
        # about what the acervo returned.
        combinadas.extend(
            evidencia for evidencia in [*anteriores, *bundle.passages]
            if not getattr(evidencia, "path", None)
        )
        fontes_combinadas = [
            Fonte(titulo=p.title, autor=", ".join(p.authors) or None,
                  frase=p.text, path=p.path, book_id=p.book_id,
                  url=getattr(p, "url", "") or None)
            for p in combinadas if getattr(p, "path", None)
        ]
        logger.info("Research completed", num_fontes=len(fontes), reentrada=bool(pedido))
        return {
            "research_notes": combinado,
            "fontes": fontes_combinadas or fontes,
            "research_passages": combinadas,
            "pedido": None,
            "_raw": raw,
        }

    def node_plan(state):
        logger.debug("Starting planning phase")
        plano = plan_stage.planejar(
            model, state["tema"], state["research_notes"], run_dir=state.get("run_dir"),
            perfil=perfil, **diretrizes,
        )
        eixo = plano.eixo
        if eixo_fixo is not None:
            # O eixo já foi decidido na verificação da pauta; o modelo não o troca.
            eixo = None if eixo_fixo == "sem_eixo" else eixo_fixo
        result = {"tese": plano.tese, "esboco": plano.esboco, "eixo": eixo}
        logger.info("Planning completed", eixo=eixo)
        return result

    def node_write(state):
        review = state.get("review")
        notas = review.notas if review is not None else None
        logger.debug("Starting write phase", tema=state["tema"])
        roteiro, falta = write_stage.escrever(
            model,
            state["tema"],
            state["tese"],
            state["esboco"],
            state["research_notes"],
            state["fontes"],
            notas,
            research_passages=state.get("research_passages", []),
            run_dir=state.get("run_dir"),
            anterior=state.get("roteiro"),
            eixo=state.get("eixo"),
            perfil=perfil, **diretrizes,
        )
        if falta:
            logger.info("Handoff to research from write", motivo=falta[:120])
            return Command(goto="research", update={"roteiro": roteiro, "pedido": falta})
        logger.debug("Write phase completed", secoes_count=len(roteiro.secoes))
        return Command(goto="review", update={"roteiro": roteiro})

    def node_review(state):
        logger.debug("Starting review phase")
        result = review_stage.revisar(
            model, state["roteiro"], run_dir=state.get("run_dir"),
            research_notes=state.get("research_notes", ""),
            research_passages=state.get("research_passages", []),
            eixo=state.get("eixo"),
            perfil=perfil, **diretrizes,
        )
        rounds = state.get("rounds", 0) + 1
        pedido = "\n".join(result.verificar) if result.verificar else None
        logger.info(
            "Review completed", aprovado=result.aprovado, round=rounds,
            revisor_provider=settings.provider,
            revisor_model=getattr(model, "model", None),
        )
        return {"review": result, "rounds": rounds, "pedido": pedido}

    g = StateGraph(RoteiroState)
    g.add_node("tema",     com_wrapper("tema",     node_tema,     tema_stage.LE))
    g.add_node("research", com_wrapper("research", node_research, research_stage.LE))
    g.add_node("plan",     com_wrapper("plan",     node_plan,     plan_stage.LE))
    g.add_node("write", com_wrapper("write", node_write, write_stage.LE,
                                    max_passos=settings.max_passos),
               destinations=("research", "review"))
    g.add_node("review",   com_wrapper("review",   node_review,   review_stage.LE))

    g.set_entry_point(inicio)
    g.add_edge("tema", "research")
    g.add_edge("research", "plan")
    g.add_edge("plan", "write")
    g.add_conditional_edges(
        "review",
        lambda s: rotear(s, settings.max_review_rounds, settings.max_passos),
        {"write": "write", "research": "research", END: END},
    )
    logger.info("Graph compiled successfully")
    return g.compile()
