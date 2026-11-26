import pytest
from langchain_core.messages import HumanMessage

from forge.infrastructure.config import Settings
from forge.llms.mente_canal import build_mente_canal_model


def test_padrao_e_sonnet_sem_thinking_com_fallback():
    s = Settings(_env_file=None, anthropic_api_key="k")
    assert s.mente_canal_provider == "anthropic"
    assert s.resolved_mente_canal_model == "claude-sonnet-5-5"
    m = build_mente_canal_model(s)
    payload = m._get_request_payload([HumanMessage("oi")])
    assert payload["thinking"] == {"type": "between_tools"}
    assert payload["output_config"] == {"effort": "medium"}
    assert payload["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in payload.get("betas", [])


def test_chave_nao_cruza_provider():
    s = Settings(_env_file=None, mente_canal_provider="openai", mente_canal_model="x", anthropic_api_key="k")
    with pytest.raises(ValueError, match="API key ausente para o provider 'openai'"):
        build_mente_canal_model(s)


def test_openai_exige_modelo():
    with pytest.raises(ValueError, match="FORGE_MENTE_CANAL_MODEL"):
        Settings(_env_file=None, mente_canal_provider="openai", openai_api_key="k").resolved_mente_canal_model


def test_mente_model_nao_vaza_para_o_escritor():
    s = Settings(_env_file=None, anthropic_api_key="k", mente_canal_model="claude-opus-5-5")
    assert s.resolved_model != "claude-opus-5-5"


def test_preco_sobrescrito_exige_os_dois_e_positivo():
    s = Settings(
        _env_file=None,
        mente_canal_preco_entrada_usd_mtok=1.5,
        mente_canal_preco_saida_usd_mtok=6.0,
    )
    assert s.mente_canal_preco_usd_mtok == (1.5, 6.0)
    assert Settings(_env_file=None).mente_canal_preco_usd_mtok is None
    with pytest.raises(ValueError, match="FORGE_MENTE_CANAL_PRECO_SAIDA_USD_MTOK"):
        Settings(_env_file=None, mente_canal_preco_entrada_usd_mtok=1.5)
    with pytest.raises(ValueError):
        Settings(
            _env_file=None,
            mente_canal_preco_entrada_usd_mtok=0,
            mente_canal_preco_saida_usd_mtok=1.0,
        )
