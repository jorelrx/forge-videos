from types import SimpleNamespace

from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI

from forge.domain.models import Plano
from forge.infrastructure.config import Settings
from forge.llms.model import build_chat_model, extract_thinking, invoke_structured


def test_builds_chat_model():
    s = Settings(_env_file=None, anthropic_api_key="sk-test")
    m = build_chat_model(s)
    assert isinstance(m, BaseChatModel)
    assert s.resolved_model in m.model


def test_builds_lm_studio_chat_model():
    s = Settings(_env_file=None, provider="lm-studio")
    m = build_chat_model(s)
    assert isinstance(m, ChatOpenAI)
    assert m.model_name == s.resolved_model
    assert str(m.openai_api_base) == s.lm_studio_base_url


def test_openai_usa_a_propria_chave_e_modelo():
    s = Settings(_env_file=None, provider="openai",
                 anthropic_api_key="sk-ant", openai_api_key="sk-oai")
    m = build_chat_model(s)
    assert isinstance(m, ChatOpenAI)
    assert m.model_name == "gpt-5-nano"
    assert m.openai_api_key.get_secret_value() == "sk-oai"


def test_openai_respeita_override_de_modelo():
    s = Settings(_env_file=None, provider="openai", model="gpt-5", openai_api_key="sk-oai")
    assert build_chat_model(s).model_name == "gpt-5"


def test_modelo_local_recebe_prazo():
    """Sem prazo, uma chamada que pendura trava o pipeline inteiro — foi o que
    aconteceu no primeiro run real, duas vezes."""
    s = Settings(_env_file=None, provider="lm-studio", llm_timeout=30.0)
    model = build_chat_model(s)

    assert model.request_timeout == 30.0
    assert model.max_retries == 1


def test_reasoning_content_survives_string_content_in_additional_kwargs(tmp_path):
    raw = SimpleNamespace(
        content="resposta visível",
        additional_kwargs={"reasoning_content": "raciocínio separado"},
        response_metadata={"finish_reason": "stop"},
    )
    assert extract_thinking(raw) == "raciocínio separado"

    class Structured:
        def invoke(self, messages):
            return {"parsed": Plano(tese="T", esboco="E"), "raw": raw, "parsing_error": None}

    class Model:
        def with_structured_output(self, schema, include_raw=True):
            return Structured()

    invoke_structured(
        Model(), Plano, ["mensagem"], run_dir=tmp_path, etapa="plan", subfase="structured"
    )
    lines = (tmp_path / "progresso.jsonl").read_text(encoding="utf-8").splitlines()
    assert '"thinking": "raciocínio separado"' in lines[-1]


import json

import pytest
from langchain_core.messages import HumanMessage

from forge.services.chamadas_modelo import RegistradorChamadas, instalar_registrador
from forge.services.redacao import Redactor


def _registrador(tmp_path):
    return RegistradorChamadas(
        run_dir=tmp_path, etapa="plan", tentativa_etapa=1, emit=None,
        redactor=Redactor([]),
    )


def _modelo_com_respostas(respostas):
    fila = list(respostas)

    class Structured:
        def invoke(self, messages):
            return fila.pop(0)

    class Model:
        def bind(self, **kwargs):
            return self

        def with_structured_output(self, schema, include_raw=True):
            return Structured()

    return Model()


def _raw(finish):
    return SimpleNamespace(
        content="x", additional_kwargs={}, response_metadata={"finish_reason": finish},
    )


def _arquivos(tmp_path):
    return sorted((tmp_path / "chamadas").glob("*.json"))


def test_invoke_structured_registra_tentativas(tmp_path):
    plano = Plano(tese="T", esboco="E")
    model = _modelo_com_respostas([
        {"parsed": None, "raw": _raw("length"), "parsing_error": None},
        {"parsed": plano, "raw": _raw("stop"), "parsing_error": None},
    ])
    with instalar_registrador(_registrador(tmp_path)):
        invoke_structured(model, Plano, [HumanMessage(content="oi")], etapa="plan")

    arquivos = _arquivos(tmp_path)
    assert len(arquivos) == 1
    entrada = json.loads(arquivos[0].read_text(encoding="utf-8"))
    assert [t["max_tokens"] for t in entrada["tentativas"]] == [4000, 8000]
    assert entrada["estruturado"] == plano.model_dump(mode="json")


def test_invoke_structured_truncado_registra_erro(tmp_path):
    model = _modelo_com_respostas(
        [{"parsed": None, "raw": _raw("length"), "parsing_error": None}]
    )
    with instalar_registrador(_registrador(tmp_path)):
        with pytest.raises(RuntimeError, match="llm_output_truncated"):
            invoke_structured(
                model, Plano, [HumanMessage(content="oi")], ceiling_max_tokens=4000
            )

    arquivos = _arquivos(tmp_path)
    assert len(arquivos) == 1
    assert json.loads(arquivos[0].read_text(encoding="utf-8"))["desfecho"] == "erro"


def test_invoke_structured_sem_registrador_igual_a_antes(tmp_path):
    model = _modelo_com_respostas(
        [{"parsed": Plano(tese="T", esboco="E"), "raw": _raw("stop"), "parsing_error": None}]
    )
    assert invoke_structured(model, Plano, ["oi"]).tese == "T"
    assert list(tmp_path.iterdir()) == []
