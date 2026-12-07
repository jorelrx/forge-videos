"""Escolha de provider e modelo (Produção e Mente) pela tela.

A chave de API nunca sai daqui: a resposta só diz se ela existe (`chave_presente`).
"""
from __future__ import annotations

from datetime import UTC, datetime

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, field_validator, model_validator

from forge.api.routes.sessao import conta_atual
from forge.domain.atividade import instante
from forge.domain.configuracao_modelos import (
    MODELO_MAX,
    MODELO_PADRAO_MENTE,
    PROVIDERS_MENTE,
    PROVIDERS_PRODUCAO,
    EscopoModelo,
    LinhaModelo,
)
from forge.domain.mente_canal import PRECOS_USD_POR_MTOK
from forge.infrastructure.config import MODELO_PADRAO, Settings
from forge.infrastructure.logging import get_logger
from forge.repositories.configuracao_modelos import ConfiguracaoModelosRepository

log = get_logger(__name__)

configuracao_modelos_router = APIRouter(prefix="/configuracao/modelos")

_PROVIDERS = {"producao": PROVIDERS_PRODUCAO, "mente": PROVIDERS_MENTE}


class CorpoModelo(BaseModel):
    provider: str
    modelo: str | None = None
    preco_entrada_usd_mtok: float | None = None
    preco_saida_usd_mtok: float | None = None

    @field_validator("modelo")
    @classmethod
    def _modelo(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not v or len(v) > MODELO_MAX:
            raise ValueError(f"modelo deve ter de 1 a {MODELO_MAX} caracteres")
        return v

    @model_validator(mode="after")
    def _precos(self) -> "CorpoModelo":
        e, s = self.preco_entrada_usd_mtok, self.preco_saida_usd_mtok
        if (e is None) != (s is None):
            raise ValueError("informe os dois preços ou nenhum")
        if e is not None and (e <= 0 or s <= 0):
            raise ValueError("preço deve ser maior que zero")
        return self


def _erro(codigo: str, mensagem: str) -> JSONResponse:
    return JSONResponse(status_code=409, content={"error": {"code": codigo, "message": mensagem}})


def _services(request: Request):
    return request.app.state.services


def _nome(db, conta: str | None) -> str | None:
    if not conta:
        return None
    with db.connection() as conn:
        row = conn.execute("SELECT nome FROM contas WHERE id=?", (conta,)).fetchone()
    return (row["nome"] if row and row["nome"] else None) or conta


def _preco_da_tabela(modelo: str | None, eff: Settings) -> bool:
    return modelo in PRECOS_USD_POR_MTOK and eff.mente_canal_preco_usd_mtok is None


def _escopo(escopo: str, linha: LinhaModelo | None, eff: Settings, db) -> dict:
    if escopo == "producao":
        base = {"provider": eff.provider, "modelo": eff.resolved_model}
    else:
        try:
            modelo = eff.resolved_mente_canal_model
        except ValueError:
            modelo = None
        base = {"provider": eff.mente_canal_provider, "modelo": modelo}
    base |= {
        "modelo_salvo": linha.modelo if linha else None,
        "origem": "tela" if linha else "env",
        "atualizado_por_nome": _nome(db, linha.atualizado_por) if linha else None,
        "atualizado_em": linha.atualizado_em if linha else None,
    }
    if escopo == "mente":
        base |= {
            "preco_entrada_usd_mtok": eff.mente_canal_preco_entrada_usd_mtok,
            "preco_saida_usd_mtok": eff.mente_canal_preco_saida_usd_mtok,
            "preco_da_tabela": _preco_da_tabela(base["modelo"], eff),
        }
    return base


def _modelos_lm_studio(url: str) -> list[str]:
    try:
        r = httpx.get(f"{url.rstrip('/')}/models", timeout=2.0)
        r.raise_for_status()
        return [m["id"] for m in r.json()["data"] if isinstance(m.get("id"), str)]
    except Exception:  # noqa: BLE001 — LM Studio fora do ar só tira a sugestão
        return []


def _sugestoes(escopo: str, eff: Settings) -> dict[str, list[str]]:
    saida: dict[str, list[str]] = {}
    for p in _PROVIDERS[escopo]:
        if escopo == "mente":
            padrao = MODELO_PADRAO_MENTE if p in ("claude", "anthropic") else None
        else:
            padrao = MODELO_PADRAO[p]
        itens = [padrao] if padrao else []
        if p in ("claude", "anthropic"):
            itens += [m for m in PRECOS_USD_POR_MTOK if m not in itens]
        if escopo == "producao" and p == "lm-studio":
            itens += [m for m in _modelos_lm_studio(eff.lm_studio_base_url) if m not in itens]
        saida[p] = itens
    return saida


def _chaves(escopo: str, eff: Settings, base: Settings) -> dict[str, bool]:
    generica = escopo == "producao" and bool(base.api_key)
    return {
        "anthropic": bool(eff.anthropic_api_key) or (generica and base.provider == "anthropic"),
        "openai": bool(eff.openai_api_key) or (generica and base.provider == "openai"),
    }


def _opcoes(escopo: str, eff: Settings, base: Settings) -> dict:
    return {
        "providers": list(_PROVIDERS[escopo]),
        "sugestoes": _sugestoes(escopo, eff),
        "chave_presente": _chaves(escopo, eff, base),
    }


def _resposta(request: Request, escopo: str) -> dict:
    s = _services(request)
    linha = ConfiguracaoModelosRepository(s.commands.db).ler().get(escopo)
    return _escopo(escopo, linha, s.modelos.settings(), s.commands.db)


@configuracao_modelos_router.get("")
def obter(request: Request) -> dict:
    conta_atual(request)
    s = _services(request)
    eff = s.modelos.settings()
    base = s.modelos.base_env()
    linhas = ConfiguracaoModelosRepository(s.commands.db).ler()
    return {
        "producao": _escopo("producao", linhas.get("producao"), eff, s.commands.db),
        "mente": _escopo("mente", linhas.get("mente"), eff, s.commands.db),
        "opcoes": {"producao": _opcoes("producao", eff, base), "mente": _opcoes("mente", eff, base)},
    }


@configuracao_modelos_router.put("/{escopo}")
def gravar(escopo: EscopoModelo, corpo: CorpoModelo, request: Request):
    conta = conta_atual(request)
    if corpo.provider not in _PROVIDERS[escopo]:
        raise HTTPException(422, f"provider '{corpo.provider}' não vale para {escopo}")
    if escopo == "producao" and corpo.preco_entrada_usd_mtok is not None:
        raise HTTPException(422, "preço só vale para a Mente")
    s = _services(request)
    base = s.modelos.base_env()
    p = corpo.provider
    if p in ("anthropic", "openai"):
        var = f"FORGE_{p.upper()}_API_KEY"
        tem = bool(getattr(base, f"{p}_api_key"))
        if escopo == "producao" and base.api_key and base.provider == p:
            tem = True
        if not tem:
            return _erro("chave_ausente", f"Defina {var} no .env")
    if escopo == "mente":
        modelo = corpo.modelo or (MODELO_PADRAO_MENTE if p in ("claude", "anthropic") else None)
        if modelo is None:
            return _erro("modelo_obrigatorio", "Informe o modelo: este provider não tem padrão")
        if modelo not in PRECOS_USD_POR_MTOK and corpo.preco_entrada_usd_mtok is None:
            return _erro("preco_obrigatorio", f"Informe os preços de '{modelo}': não há preço na tabela")
    ConfiguracaoModelosRepository(s.commands.db).gravar(LinhaModelo(
        escopo, p, corpo.modelo, corpo.preco_entrada_usd_mtok, corpo.preco_saida_usd_mtok,
        conta, instante(datetime.now(UTC)),
    ))
    log.info("configuracao_modelo_alterada", escopo=escopo, provider=p, modelo=corpo.modelo, conta=conta)
    return _resposta(request, escopo)


@configuracao_modelos_router.delete("/{escopo}", status_code=204)
def apagar(escopo: EscopoModelo, request: Request) -> Response:
    conta = conta_atual(request)
    ConfiguracaoModelosRepository(_services(request).commands.db).apagar(escopo)
    log.info("configuracao_modelo_alterada", escopo=escopo, provider=None, modelo=None, conta=conta)
    return Response(status_code=204)
