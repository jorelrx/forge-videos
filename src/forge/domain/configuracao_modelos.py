"""Provider e modelo de Produção e Mente escolhidos pela tela, aplicados sobre as `Settings`.

Funções puras: as linhas vêm do banco já validadas na escrita, então aqui só se confia nelas.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict

from forge.infrastructure.config import MODELO_PADRAO, Settings

EscopoModelo = Literal["producao", "mente"]

PROVIDERS_PRODUCAO = ("anthropic", "lm-studio", "openai", "codex", "claude")
PROVIDERS_MENTE = ("claude", "anthropic", "openai")
MODELO_MAX = 200
MODELO_PADRAO_MENTE = "claude-sonnet-5-5"


@dataclass(frozen=True)
class LinhaModelo:
    escopo: EscopoModelo
    provider: str
    modelo: str | None
    preco_entrada_usd_mtok: float | None
    preco_saida_usd_mtok: float | None
    atualizado_por: str
    atualizado_em: str


class ModeloProducao(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: Literal["anthropic", "lm-studio", "openai", "codex", "claude"]
    modelo: str


def modelo_producao_de(linha: LinhaModelo) -> ModeloProducao:
    return ModeloProducao(provider=linha.provider, modelo=linha.modelo or MODELO_PADRAO[linha.provider])


def aplicar_modelos(settings: Settings, linhas: Mapping[str, LinhaModelo]) -> Settings:
    """Sobrepõe as escolhas da tela ao `.env`. Sem linha, o `.env` vale."""
    mudancas: dict[str, object] = {}
    producao = linhas.get("producao")
    if producao is not None:
        mudancas["provider"] = producao.provider
        mudancas["model"] = producao.modelo or MODELO_PADRAO[producao.provider]
        if producao.provider != settings.provider:
            # A chave genérica é do provider do .env; não atravessa para outro.
            mudancas["api_key"] = None
    mente = linhas.get("mente")
    if mente is not None:
        mudancas["mente_canal_provider"] = mente.provider
        mudancas["mente_canal_model"] = mente.modelo
        if mente.preco_entrada_usd_mtok is not None and mente.preco_saida_usd_mtok is not None:
            mudancas["mente_canal_preco_entrada_usd_mtok"] = mente.preco_entrada_usd_mtok
            mudancas["mente_canal_preco_saida_usd_mtok"] = mente.preco_saida_usd_mtok
    return settings.model_copy(update=mudancas) if mudancas else settings


def aplicar_sessao_mente(
    settings: Settings,
    provider: str | None,
    modelo: str | None,
    preco: tuple[float, float] | None,
) -> Settings:
    """Reaplica o que a sessão gravou ao ser preparada. Sessão antiga (sem provider) fica como está."""
    if provider is None:
        return settings
    return settings.model_copy(update={
        "mente_canal_provider": provider,
        "mente_canal_model": modelo,
        "mente_canal_preco_entrada_usd_mtok": preco[0] if preco else None,
        "mente_canal_preco_saida_usd_mtok": preco[1] if preco else None,
    })
