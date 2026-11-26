"""Modelo de chat falso e roteirizado, para os testes da Mente do canal.

Fica fora do arquivo de teste para outros testes reaproveitarem: dentro do
pacote `tests/agents` use `from .modelo_roteirizado import ModeloRoteirizado`;
de outro pacote de teste, `from agents.modelo_roteirizado import ModeloRoteirizado`.
"""

from __future__ import annotations

from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field


class ModeloRoteirizado(BaseChatModel):
    """Devolve as respostas da lista em ordem; registra o que recebeu e as tools ligadas.

    Um item da lista que for exceção é levantado em vez de devolvido.
    """

    respostas: list[Any] = Field(default_factory=list)
    recebidas: list[list[BaseMessage]] = Field(default_factory=list)
    ferramentas_ligadas: list[Any] = Field(default_factory=list)

    def bind_tools(self, tools, **kw):  # noqa: ANN001, ANN003 - assinatura do BaseChatModel
        self.ferramentas_ligadas = list(tools)
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kw):  # noqa: ANN001, ANN003
        self.recebidas.append(list(messages))
        if not self.respostas:
            raise AssertionError("modelo roteirizado sem resposta para esta chamada")
        item = self.respostas.pop(0)
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, str):
            item = AIMessage(content=item)
        return ChatResult(generations=[ChatGeneration(message=item)])

    @property
    def _llm_type(self) -> str:
        return "roteirizado"
