from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI

from forge.infrastructure.config import Settings
from forge.infrastructure.logging import get_logger
from forge.llms.mente_canal_claude import ClaudeMenteChatModel

logger = get_logger(__name__)

BETA_FALLBACK = "server-side-fallback-2026-07-01"


def build_mente_canal_model(settings: Settings) -> BaseChatModel:
    """Modelo da Mente do canal: provider e chave próprios, nunca os do escritor."""
    modelo = settings.resolved_mente_canal_model
    provider = settings.mente_canal_provider
    logger.info("Building mente_canal model", provider=provider, model=modelo)
    if provider == "claude":
        return ClaudeMenteChatModel(settings=settings, model=modelo)
    chave = settings.resolved_mente_canal_api_key
    if provider == "openai":
        return ChatOpenAI(
            model=modelo,
            api_key=chave,
            timeout=settings.llm_timeout,
            max_retries=settings.llm_max_retries,
        )
    return ChatAnthropic(
        model=modelo,
        api_key=chave,
        max_tokens=16000,
        thinking={"type": "between_tools"},
        output_config={"effort": "medium"},
        betas=[BETA_FALLBACK],
        model_kwargs={"fallbacks": "default"},
        timeout=settings.llm_timeout,
        max_retries=settings.llm_max_retries,
    )
