from forge.domain.configuracao_modelos import (
    LinhaModelo,
    aplicar_modelos,
    aplicar_sessao_mente,
    modelo_producao_de,
)
from forge.infrastructure.config import Settings


def _linha(escopo, provider, modelo, pe=None, ps=None):
    return LinhaModelo(escopo, provider, modelo, pe, ps, "conta", "2026-12-07T00:00:00+00:00")


def test_producao_com_modelo_nulo_nao_herda_forge_model():
    base = Settings(_env_file=None, provider="codex", model="gpt-6.1-sol")
    s = aplicar_modelos(base, {"producao": _linha("producao", "claude", None)})
    assert (s.provider, s.resolved_model) == ("claude", "claude-opus-5-5")


def test_chave_generica_nao_atravessa_provider():
    base = Settings(_env_file=None, provider="openai", api_key="sk-x")
    s = aplicar_modelos(base, {"producao": _linha("producao", "anthropic", "claude-opus-4-8")})
    assert s.api_key is None


def test_mesmo_provider_mantem_chave_generica():
    base = Settings(_env_file=None, provider="openai", api_key="sk-x")
    s = aplicar_modelos(base, {"producao": _linha("producao", "openai", "gpt-5-nano")})
    assert s.api_key == "sk-x"


def test_mente_com_preco():
    s = aplicar_modelos(Settings(_env_file=None), {"mente": _linha("mente", "openai", "gpt-x", 1.0, 4.0)})
    assert (s.mente_canal_provider, s.resolved_mente_canal_model, s.mente_canal_preco_usd_mtok) == (
        "openai", "gpt-x", (1.0, 4.0))


def test_mente_sem_preco_mantem_o_do_settings():
    base = Settings(_env_file=None, mente_canal_preco_entrada_usd_mtok=2.0, mente_canal_preco_saida_usd_mtok=8.0)
    s = aplicar_modelos(base, {"mente": _linha("mente", "claude", None)})
    assert s.mente_canal_model is None
    assert s.mente_canal_preco_usd_mtok == (2.0, 8.0)


def test_sem_linhas_devolve_igual():
    base = Settings(_env_file=None, provider="codex")
    assert aplicar_modelos(base, {}) == base


def test_modelo_producao_de_resolve_padrao():
    m = modelo_producao_de(_linha("producao", "codex", None))
    assert (m.provider, m.modelo) == ("codex", "gpt-6.1-sol")


def test_sessao_antiga_sem_provider_fica_igual():
    base = Settings(_env_file=None)
    assert aplicar_sessao_mente(base, None, "claude-opus-5-5", None) is base


def test_sessao_grava_provider_modelo_e_preco():
    s = aplicar_sessao_mente(Settings(_env_file=None), "openai", "gpt-x", (1.0, 4.0))
    assert (s.mente_canal_provider, s.mente_canal_model, s.mente_canal_preco_usd_mtok) == (
        "openai", "gpt-x", (1.0, 4.0))


def test_sessao_sem_preco_limpa():
    base = Settings(_env_file=None, mente_canal_preco_entrada_usd_mtok=2.0, mente_canal_preco_saida_usd_mtok=8.0)
    s = aplicar_sessao_mente(base, "claude", None, None)
    assert s.mente_canal_preco_usd_mtok is None
