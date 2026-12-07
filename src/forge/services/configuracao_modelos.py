"""Settings efetivas: o `.env` com o provider e o modelo escolhidos na tela por cima."""
from __future__ import annotations

import sqlite3
from collections.abc import Callable

from forge.domain.configuracao_modelos import ModeloProducao, aplicar_modelos, modelo_producao_de
from forge.infrastructure.config import Settings
from forge.infrastructure.logging import get_logger
from forge.repositories.configuracao_modelos import ConfiguracaoModelosRepository
from forge.repositories.connection import Database

log = get_logger(__name__)

# Só estes campos acompanham edição do .env sem reiniciar a API. Inclui a chave genérica
# (`api_key`) e as específicas por provider: quem segue o aviso "Defina FORGE_..._API_KEY"
# não precisa reiniciar. O Redactor da API, montado na subida, não conhece uma chave
# acrescentada depois (aceito).
CAMPOS_RELIDOS = (
    "provider", "model", "api_key", "anthropic_api_key", "openai_api_key", "mente_canal_provider", "mente_canal_model",
    "mente_canal_preco_entrada_usd_mtok", "mente_canal_preco_saida_usd_mtok",
)


class ModelosEfetivos:
    def __init__(
        self, db: Database, base: Settings, *, reler_env: Callable[[], Settings] | None = None,
    ) -> None:
        self.db = db
        self.base = base
        self.reler_env = reler_env
        self._repo = ConfiguracaoModelosRepository(db)

    def _base_atual(self) -> Settings:
        if self.reler_env is None:
            return self.base
        try:
            fresco = self.reler_env()
        except Exception as erro:  # noqa: BLE001 — .env quebrado não derruba quem só quer ler
            log.warning("configuracao_modelos_env_ilegivel", erro=str(erro))
            return self.base
        return self.base.model_copy(update={c: getattr(fresco, c) for c in CAMPOS_RELIDOS})

    def base_env(self) -> Settings:
        """Settings do `.env` (relido), sem as linhas da tela."""
        return self._base_atual()

    def _linhas(self) -> dict:
        try:
            return self._repo.ler()
        except sqlite3.Error as erro:
            log.warning("configuracao_modelos_ilegivel", erro=str(erro))
            return {}

    def settings(self) -> Settings:
        base = self._base_atual()
        try:
            return aplicar_modelos(base, self._linhas())
        except (KeyError, ValueError) as erro:  # linha editada à mão com provider desconhecido
            log.warning("configuracao_modelos_ilegivel", erro=repr(erro))
            return base

    def producao(self) -> ModeloProducao | None:
        linha = self._linhas().get("producao")
        if linha is None:
            return None
        try:
            return modelo_producao_de(linha)
        except (KeyError, ValueError) as erro:
            log.warning("configuracao_modelos_ilegivel", erro=repr(erro))
            return None
