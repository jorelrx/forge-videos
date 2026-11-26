"""Modelo da Mente do canal pela assinatura Claude (`claude -p`).

O `claude -p` do forge roda sem ferramentas (`--tools=`): a assinatura só pode
ser usada pelas ferramentas oficiais da Anthropic, e o laço da Mente continua
sendo o LangGraph próprio. Por isso as ferramentas viajam no JSON estruturado
(`--json-schema`): o modelo responde `texto` + `chamadas`, este adaptador
converte as chamadas em `tool_calls` do LangChain e o laço as executa como
faria com o provider por chave. Chamada vazia encerra a sessão.

Os argumentos vão como texto JSON (`argumentos_json`), não como objeto: o
schema de cada ferramenta é diferente e um objeto livre no `--json-schema`
não é aceito em todo modelo. Argumento que não vira objeto entra como
`invalid_tool_calls`, que o laço devolve ao modelo como erro.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage, convert_to_messages
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import Field, PrivateAttr

from forge.infrastructure.config import Settings
from forge.llms.claude import SYSTEM_NEUTRO, _texto
from forge.services.claude_cli import ClaudeCLI

INSTRUCOES_FERRAMENTAS = """\
## Como usar as ferramentas

Você não chama ferramentas diretamente. Cada resposta sua é um JSON com dois campos:

- `texto`: o que o criador lê. Pode ficar vazio enquanto você ainda está trabalhando.
- `chamadas`: as ferramentas a executar agora, em ordem. Cada item tem `ferramenta`
  (o nome) e `argumentos_json` (um objeto JSON escrito como texto, seguindo o schema
  da ferramenta; `"{}"` quando ela não tem argumentos).

Os resultados voltam na mensagem seguinte, marcados como `[resultado de <ferramenta>]`.
Uma lista `chamadas` vazia encerra a sessão: só então `texto` é a sua resposta final.

## Ferramentas disponíveis
"""


def _funcao(tool: Any) -> dict:
    """Ferramenta no formato OpenAI (`{"type": "function", "function": {...}}`)."""
    if isinstance(tool, dict) and "function" in tool:
        return tool["function"]
    if isinstance(tool, dict):
        return tool
    raise TypeError(f"Ferramenta em formato não suportado: {type(tool).__name__}")


def _catalogo(funcoes: list[dict]) -> str:
    partes = [INSTRUCOES_FERRAMENTAS]
    for f in funcoes:
        schema = json.dumps(f.get("parameters") or {}, ensure_ascii=False)
        partes.append(f"### {f['name']}\n{f.get('description') or ''}\nSchema dos argumentos: {schema}\n")
    return "\n".join(partes)


def _schema_resposta(nomes: list[str]) -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "texto": {"type": "string"},
            "chamadas": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "ferramenta": {"type": "string", "enum": nomes},
                        "argumentos_json": {"type": "string"},
                    },
                    "required": ["ferramenta", "argumentos_json"],
                },
            },
        },
        "required": ["texto", "chamadas"],
    }


def _render(m: BaseMessage) -> str:
    if isinstance(m, ToolMessage):
        return f"[resultado de {m.name or 'ferramenta'}]\n{_texto(m.content)}"
    if isinstance(m, AIMessage):
        if not m.tool_calls:
            return f"[assistant]\n{_texto(m.content)}"
        passo = {
            "texto": _texto(m.content),
            "chamadas": [
                {"ferramenta": c["name"], "argumentos_json": json.dumps(c.get("args") or {}, ensure_ascii=False)}
                for c in m.tool_calls
            ],
        }
        return f"[assistant]\n{json.dumps(passo, ensure_ascii=False)}"
    papel = {"human": "user"}.get(m.type, m.type)
    return f"[{papel}]\n{_texto(m.content)}"


def _uso(usage: dict) -> dict:
    # O teto de tokens da Mente mede o contexto inteiro: no `claude -p` a maior
    # parte da entrada chega como cache, fora de `input_tokens`.
    entrada = sum(
        int(usage.get(k, 0) or 0)
        for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    )
    saida = int(usage.get("output_tokens", 0) or 0)
    return {"input_tokens": entrada, "output_tokens": saida, "total_tokens": entrada + saida}


class ClaudeMenteChatModel(BaseChatModel):
    settings: Settings = Field(exclude=True)
    model: str
    _cli: Any = PrivateAttr(default=None)

    def __init__(self, *, settings: Settings, cli=None, **kwargs):
        modelo = kwargs.pop("model", None) or settings.resolved_mente_canal_model
        super().__init__(settings=settings, model=modelo, **kwargs)
        self._cli = cli or ClaudeCLI(settings)

    @property
    def _llm_type(self) -> str:
        return "claude-cli-mente"

    def _passo(self, messages, funcoes: list[dict]) -> AIMessage:
        messages = convert_to_messages(messages)
        system = "\n\n".join(_texto(m.content) for m in messages if m.type == "system") or SYSTEM_NEUTRO
        if funcoes:
            system = f"{system}\n\n{_catalogo(funcoes)}"
        conversa = [m for m in messages if m.type != "system"]
        prompt = "\n\n".join(_render(m) for m in conversa)
        schema = _schema_resposta([f["name"] for f in funcoes]) if funcoes else None
        resposta = self._cli.run(
            prompt, system=system, model=self.model,
            timeout=self.settings.llm_timeout, schema=schema,
        )
        meta = {"stop_reason": resposta.stop_reason, "model_name": self.model, "provider": "claude"}
        uso = _uso(resposta.usage)
        if not funcoes:
            return AIMessage(content=resposta.text, response_metadata=meta, usage_metadata=uso)
        if resposta.stop_reason == "max_tokens":
            # O laço fecha a sessão como `resposta_truncada`.
            return AIMessage(content="", response_metadata=meta, usage_metadata=uso)
        dados = resposta.structured
        if not isinstance(dados, dict) or not isinstance(dados.get("chamadas"), list):
            raise RuntimeError(f"Claude respondeu sem o JSON da Mente; logs: {resposta.work_dir}")

        validas, invalidas = [], []
        for item in dados["chamadas"]:
            nome = str(item.get("ferramenta") or "")
            bruto = str(item.get("argumentos_json") or "{}")
            cid = f"chamada_{uuid.uuid4().hex[:12]}"
            try:
                args = json.loads(bruto)
            except ValueError as e:
                invalidas.append({"name": nome, "args": bruto, "id": cid, "error": str(e), "type": "invalid_tool_call"})
                continue
            if not isinstance(args, dict):
                invalidas.append({
                    "name": nome, "args": bruto, "id": cid,
                    "error": "argumentos_json precisa ser um objeto JSON", "type": "invalid_tool_call",
                })
                continue
            validas.append({"name": nome, "args": args, "id": cid, "type": "tool_call"})
        return AIMessage(
            content=str(dados.get("texto") or ""),
            tool_calls=validas,
            invalid_tool_calls=invalidas,
            response_metadata=meta,
            usage_metadata=uso,
        )

    def _generate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs) -> ChatResult:
        if stop:
            raise ValueError("Claude CLI não suporta stop sequences")
        return ChatResult(generations=[ChatGeneration(message=self._passo(messages, []))])

    def bind_tools(self, tools: Sequence[Any], **kwargs) -> Runnable:
        funcoes = [_funcao(t) for t in tools]
        return RunnableLambda(lambda messages: self._passo(messages, funcoes))
