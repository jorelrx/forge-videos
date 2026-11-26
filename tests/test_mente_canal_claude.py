import json
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from pydantic import BaseModel

from forge.agents.mente_canal import ResultadoLoop, executar_loop
from forge.infrastructure.config import Settings
from forge.llms.mente_canal import build_mente_canal_model
from forge.llms.mente_canal_claude import ClaudeMenteChatModel
from forge.repositories.connection import Database
from forge.repositories.mente_canal import MenteRepository
from forge.repositories.schema import init_db
from forge.services.claude_cli import ClaudeResponse
from forge.services.mente_canal_execucao import Ferramenta, LimitesOrcamento, Orcamento


class FakeCLI:
    def __init__(self, *respostas):
        self.respostas = list(respostas)
        self.chamadas = []

    def run(self, prompt, *, system, model, timeout, schema=None):
        self.chamadas.append({"prompt": prompt, "system": system, "model": model, "schema": schema})
        return self.respostas.pop(0)


def _resposta(structured=None, text="", stop_reason="end_turn", usage=None):
    return ClaudeResponse(
        text=text,
        structured=structured,
        work_dir=Path("call-1"),
        stop_reason=stop_reason,
        usage=usage or {"input_tokens": 10, "output_tokens": 4},
    )


def _passo(texto="", *chamadas):
    return _resposta(
        {
            "texto": texto,
            "chamadas": [
                {"ferramenta": nome, "argumentos_json": json.dumps(args)} for nome, args in chamadas
            ],
        }
    )


def _settings(**kw):
    return Settings(_env_file=None, mente_canal_provider="claude", **kw)


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "resumo_canal",
            "description": "Resumo do canal.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "metricas_video",
            "description": "Métricas de um vídeo.",
            "parameters": {
                "type": "object",
                "properties": {"video_id": {"type": "string"}},
                "required": ["video_id"],
            },
        },
    },
]


def test_provider_claude_dispensa_chave_e_usa_sonnet():
    s = _settings()
    assert s.resolved_mente_canal_model == "claude-sonnet-5-5"
    assert isinstance(build_mente_canal_model(s), ClaudeMenteChatModel)


def test_padrao_da_mente_e_a_assinatura():
    assert Settings(_env_file=None).mente_canal_provider == "claude"


def test_bind_tools_pede_json_com_as_ferramentas_e_devolve_tool_calls():
    cli = FakeCLI(_passo("olhando", ("metricas_video", {"video_id": "v1"}), ("resumo_canal", {})))
    modelo = ClaudeMenteChatModel(settings=_settings(), cli=cli)
    msg = modelo.bind_tools(TOOLS).invoke([SystemMessage("sou a Mente"), HumanMessage("ciclo")])

    assert msg.content == "olhando"
    assert [(c["name"], c["args"]) for c in msg.tool_calls] == [
        ("metricas_video", {"video_id": "v1"}),
        ("resumo_canal", {}),
    ]
    assert len({c["id"] for c in msg.tool_calls}) == 2
    chamada = cli.chamadas[0]
    assert chamada["model"] == "claude-sonnet-5-5"
    enum = chamada["schema"]["properties"]["chamadas"]["items"]["properties"]["ferramenta"]["enum"]
    assert enum == ["resumo_canal", "metricas_video"]
    assert chamada["system"].startswith("sou a Mente")
    assert "### metricas_video" in chamada["system"]
    assert '"video_id"' in chamada["system"]


def test_argumentos_quebrados_viram_chamada_invalida():
    cli = FakeCLI(
        _resposta({"texto": "", "chamadas": [{"ferramenta": "metricas_video", "argumentos_json": "{v1"}]})
    )
    msg = ClaudeMenteChatModel(settings=_settings(), cli=cli).bind_tools(TOOLS).invoke([HumanMessage("x")])
    assert msg.tool_calls == []
    assert msg.invalid_tool_calls[0]["name"] == "metricas_video"
    assert msg.invalid_tool_calls[0]["args"] == "{v1"
    assert msg.invalid_tool_calls[0]["id"]


def test_argumentos_que_nao_sao_objeto_viram_chamada_invalida():
    cli = FakeCLI(
        _resposta({"texto": "", "chamadas": [{"ferramenta": "resumo_canal", "argumentos_json": "[1]"}]})
    )
    msg = ClaudeMenteChatModel(settings=_settings(), cli=cli).bind_tools(TOOLS).invoke([HumanMessage("x")])
    assert msg.tool_calls == []
    assert len(msg.invalid_tool_calls) == 1


def test_historico_com_ferramentas_vai_no_prompt():
    cli = FakeCLI(_passo("fim"))
    modelo = ClaudeMenteChatModel(settings=_settings(), cli=cli).bind_tools(TOOLS)
    modelo.invoke(
        [
            SystemMessage("s"),
            HumanMessage("ciclo"),
            AIMessage(
                content="vou olhar",
                tool_calls=[{"name": "metricas_video", "args": {"video_id": "v1"}, "id": "t1"}],
            ),
            ToolMessage(content='{"views": 5}', tool_call_id="t1", name="metricas_video"),
        ]
    )
    prompt = cli.chamadas[0]["prompt"]
    assert "[user]\nciclo" in prompt
    assert '"ferramenta": "metricas_video"' in prompt
    assert "vou olhar" in prompt
    assert "[resultado de metricas_video]\n{\"views\": 5}" in prompt


def test_tokens_de_cache_contam_na_entrada():
    cli = FakeCLI(
        _resposta(
            {"texto": "ok", "chamadas": []},
            usage={
                "input_tokens": 10,
                "cache_creation_input_tokens": 200,
                "cache_read_input_tokens": 3000,
                "output_tokens": 7,
            },
        )
    )
    msg = ClaudeMenteChatModel(settings=_settings(), cli=cli).bind_tools(TOOLS).invoke([HumanMessage("x")])
    assert msg.usage_metadata["input_tokens"] == 3210
    assert msg.usage_metadata["output_tokens"] == 7


def test_resposta_truncada_sinaliza_max_tokens():
    cli = FakeCLI(_resposta(None, text="{\"texto\": \"meio", stop_reason="max_tokens"))
    msg = ClaudeMenteChatModel(settings=_settings(), cli=cli).bind_tools(TOOLS).invoke([HumanMessage("x")])
    assert msg.response_metadata["stop_reason"] == "max_tokens"
    assert msg.tool_calls == []


def test_resposta_sem_json_falha():
    cli = FakeCLI(_resposta(None, text="oi"))
    with pytest.raises(RuntimeError, match="JSON"):
        ClaudeMenteChatModel(settings=_settings(), cli=cli).bind_tools(TOOLS).invoke([HumanMessage("x")])


def test_sem_ferramentas_responde_texto():
    cli = FakeCLI(_resposta(None, text="resposta livre"))
    msg = ClaudeMenteChatModel(settings=_settings(), cli=cli).invoke([HumanMessage("x")])
    assert msg.content == "resposta livre"
    assert cli.chamadas[0]["schema"] is None


class _Vazio(BaseModel):
    pass


class _PorVideo(BaseModel):
    video_id: str


def test_loop_da_mente_roda_pela_assinatura(tmp_path):
    db = Database(tmp_path / "f.db")
    init_db(db)
    repo = MenteRepository(db)
    repo.ativar("UC1", "pessoa")
    sid = repo.abrir_sessao("UC1", "ciclo_manual", "pessoa", "claude-sonnet-5-5")
    vistos = []
    ferramentas = {
        "resumo_canal": Ferramenta(
            nome="resumo_canal", descricao="Resumo.", entrada=_Vazio,
            executar=lambda e: {"inscritos": 10},
        ),
        "metricas_video": Ferramenta(
            nome="metricas_video", descricao="Métricas.", entrada=_PorVideo,
            executar=lambda e: vistos.append(e.video_id) or {"views": 5},
        ),
    }
    cli = FakeCLI(_passo("", ("metricas_video", {"video_id": "v9"})), _passo("pronto"))
    orcamento = Orcamento(
        LimitesOrcamento(max_ferramentas=40, max_tokens=400_000, max_custo_usd=1.0, custo_dia_restante_usd=5.0,
                         max_cota=1500),
        "claude-sonnet-5-5",
    )
    r = executar_loop(
        ClaudeMenteChatModel(settings=_settings(), cli=cli),
        ferramentas,
        [SystemMessage("s"), HumanMessage("ciclo")],
        repo=repo,
        sessao_id=sid,
        orcamento=orcamento,
        pausada=lambda: False,
    )
    assert r == ResultadoLoop("concluida", None, None)
    assert vistos == ["v9"]
    assert '"views": 5' in cli.chamadas[1]["prompt"]
