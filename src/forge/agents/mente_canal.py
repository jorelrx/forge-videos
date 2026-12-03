"""Loop de ferramentas da Mente do canal.

Um `StateGraph` de dois nós: `modelo` chama o modelo com as ferramentas ligadas;
se a resposta pede ferramentas, `ferramentas` executa todas, em ordem, e devolve
um `ToolMessage` por `tool_call_id`; senão o loop termina. Pausa e orçamento são
conferidos antes de cada chamada de modelo e de cada ferramenta, para a sessão
parar no próximo passo e não no fim do ciclo.
"""

from __future__ import annotations

import operator
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, StateGraph

from forge.domain.mente_canal import EstadoSessao
from forge.infrastructure.logging import get_logger
from forge.repositories.mente_canal import MenteRepository
from forge.services.mente_canal_execucao import (
    FERRAMENTAS_DE_FECHO,
    Ferramenta,
    Orcamento,
    executar_ferramenta,
    registrar_chamada_invalida,
)

log = get_logger(__name__)

# O orçamento é quem encerra o loop (cada volta gasta ao menos uma ferramenta);
# este teto do LangGraph é só a rede de segurança, alto para nunca vir antes dele.
LIMITE_PASSOS_GRAFO = 1000

PARADAS_FALHA = {"refusal": "recusa_modelo", "max_tokens": "resposta_truncada"}


@dataclass(frozen=True)
class ResultadoLoop:
    estado: EstadoSessao
    erro_codigo: str | None
    erro: str | None


class _Estado(TypedDict):
    mensagens: Annotated[list[BaseMessage], operator.add]
    fim: ResultadoLoop | None


def _schema_ferramenta(f: Ferramenta) -> dict:
    return {
        "type": "function",
        "function": {
            "name": f.nome,
            "description": f.descricao,
            "parameters": f.entrada.model_json_schema(),
        },
    }


def _texto_visivel(msg: AIMessage) -> str:
    """Só o texto que o criador lê: blocos `text`, nunca raciocínio nem tool_use."""
    conteudo = msg.content
    if isinstance(conteudo, str):
        return conteudo.strip()
    partes: list[str] = []
    for bloco in conteudo:
        if isinstance(bloco, str):
            partes.append(bloco)
        elif isinstance(bloco, dict) and bloco.get("type") == "text":
            partes.append(str(bloco.get("text") or ""))
    return "".join(partes).strip()


def executar_loop(
    modelo: BaseChatModel,
    ferramentas: dict[str, Ferramenta],
    mensagens: list[BaseMessage],
    *,
    repo: MenteRepository,
    sessao_id: str,
    orcamento: Orcamento,
    pausada: Callable[[], bool],
    sessao_viva: Callable[[], bool] = lambda: True,
) -> ResultadoLoop:
    """Roda o loop até o modelo parar de pedir ferramentas ou algo interromper.

    `sessao_viva` diz se a sessão ainda está `em_andamento`: se ela foi fechada
    por fora (varrida como órfã na subida da API), o loop para sem nova chamada,
    porque o canal já pode ter outra sessão gastando o mesmo teto diário.
    """
    ligado = (
        modelo.bind_tools([_schema_ferramenta(f) for f in ferramentas.values()])
        if ferramentas
        else modelo
    )

    def interromper() -> ResultadoLoop | None:
        if not sessao_viva():
            log.warning("mente_canal_sessao_fechada_por_fora", sessao_id=sessao_id)
            return ResultadoLoop("falhou", "interrompida", None)
        if pausada():
            log.info("mente_canal_pausada", sessao_id=sessao_id)
            return ResultadoLoop("pausada", None, None)
        limite = orcamento.esgotado()
        if limite is not None:
            log.info("mente_canal_orcamento_esgotado", sessao_id=sessao_id, limite=limite)
            return ResultadoLoop("orcamento_esgotado", limite, None)
        return None

    def no_modelo(estado: _Estado) -> dict:
        fim = interromper()
        if fim is not None:
            return {"fim": fim}
        try:
            resposta = ligado.invoke(estado["mensagens"])
        except Exception as e:  # noqa: BLE001 - qualquer falha do provider fecha a sessão
            log.warning(
                "mente_canal_modelo_falhou",
                sessao_id=sessao_id,
                tipo=type(e).__name__,
                erro=str(e),
            )
            return {"fim": ResultadoLoop("falhou", "erro_modelo", str(e))}

        uso = getattr(resposta, "usage_metadata", None) or {}
        entrada, saida = uso.get("input_tokens", 0), uso.get("output_tokens", 0)
        custo = orcamento.registrar_modelo(entrada, saida)
        # Gravado já, não no fechamento: sessão que cai no meio ainda conta no teto do dia.
        repo.registrar_gasto(sessao_id, entrada, saida, custo)

        texto = _texto_visivel(resposta)
        if texto:
            repo.adicionar_mensagem(sessao_id, "mente", texto)

        parada = (getattr(resposta, "response_metadata", None) or {}).get("stop_reason")
        codigo = PARADAS_FALHA.get(parada)
        if codigo is not None:
            log.warning("mente_canal_resposta_recusada", sessao_id=sessao_id, codigo=codigo)
            return {"mensagens": [resposta], "fim": ResultadoLoop("falhou", codigo, None)}
        return {"mensagens": [resposta]}

    def no_ferramentas(estado: _Estado) -> dict:
        ultima = estado["mensagens"][-1]
        devolvidas: list[ToolMessage] = []
        esgotado: ResultadoLoop | None = None
        for chamada in ultima.tool_calls:
            fim = interromper()
            if fim is not None:
                # Pausa e sessão fechada por fora barram tudo. Orçamento esgotado
                # ainda deixa rodar o fecho desta resposta, já paga (FERRAMENTAS_DE_FECHO).
                if fim.estado != "orcamento_esgotado":
                    return {"mensagens": devolvidas, "fim": fim}
                esgotado = fim
                if chamada["name"] not in FERRAMENTAS_DE_FECHO:
                    continue
            texto = executar_ferramenta(
                repo, sessao_id, ferramentas, chamada["name"], chamada.get("args") or {}
            )
            orcamento.registrar_ferramenta()
            devolvidas.append(
                ToolMessage(content=texto, tool_call_id=chamada["id"], name=chamada["name"])
            )
        if esgotado is not None:
            return {"mensagens": devolvidas, "fim": esgotado}
        # Argumentos que o provider não conseguiu ler (JSON quebrado): erro de volta
        # ao modelo, como argumento inválido, e conta no orçamento de ferramentas.
        for chamada in getattr(ultima, "invalid_tool_calls", None) or []:
            fim = interromper()
            if fim is not None:
                return {"mensagens": devolvidas, "fim": fim}
            nome = chamada.get("name")
            texto = registrar_chamada_invalida(
                repo, sessao_id, nome, chamada.get("args"), chamada.get("error")
            )
            orcamento.registrar_ferramenta()
            devolvidas.append(
                ToolMessage(
                    content=texto,
                    tool_call_id=chamada.get("id") or "",
                    name=nome or "desconhecida",
                    status="error",
                )
            )
        return {"mensagens": devolvidas}

    def depois_do_modelo(estado: _Estado) -> str:
        if estado.get("fim") is not None:
            return END
        ultima = estado["mensagens"][-1]
        if isinstance(ultima, AIMessage) and (ultima.tool_calls or ultima.invalid_tool_calls):
            return "ferramentas"
        return END

    def depois_das_ferramentas(estado: _Estado) -> str:
        return END if estado.get("fim") is not None else "modelo"

    g = StateGraph(_Estado)
    g.add_node("modelo", no_modelo)
    g.add_node("ferramentas", no_ferramentas)
    g.set_entry_point("modelo")
    g.add_conditional_edges("modelo", depois_do_modelo, {"ferramentas": "ferramentas", END: END})
    g.add_conditional_edges("ferramentas", depois_das_ferramentas, {"modelo": "modelo", END: END})
    grafo = g.compile()

    try:
        final = grafo.invoke(
            {"mensagens": list(mensagens), "fim": None},
            config={"recursion_limit": LIMITE_PASSOS_GRAFO},
        )
    except GraphRecursionError as e:
        log.warning("mente_canal_limite_passos", sessao_id=sessao_id)
        return ResultadoLoop("falhou", "limite_passos", str(e))

    fim = final.get("fim")
    if fim is not None:
        return fim
    log.info("mente_canal_loop_concluido", sessao_id=sessao_id)
    return ResultadoLoop("concluida", None, None)
