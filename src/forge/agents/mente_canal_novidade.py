"""Juiz de novidade e rotulador de famílias dos vídeos longos da Mente."""

from __future__ import annotations

from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field, field_validator

from forge.domain.mente_canal_variedade import EixoPauta, ItemHistorico, normalizar_familia
from forge.infrastructure.logging import get_logger
from forge.llms.model import invoke_structured
from forge.prompts.loader import load_prompt
from forge.skills.loader import resumo_eixos

logger = get_logger(__name__)

_CORTE_TEXTO = 120
_MAX_FAMILIA = 80
_MAX_MOTIVO = 500


def _cortar(texto: str, n: int = _CORTE_TEXTO) -> str:
    texto = " ".join((texto or "").split())
    return texto[:n]


def _familia(rotulo: str) -> str:
    return normalizar_familia(rotulo)[:_MAX_FAMILIA].strip()


class PautaCandidata(BaseModel):
    tema: str
    titulo: str = ""
    promessa: str = ""


class VereditoNovidade(BaseModel):
    eixo: EixoPauta
    familia: str = Field(min_length=1, max_length=_MAX_FAMILIA)
    mesmo_assunto_de: str | None = None
    motivo: str = Field(default="", max_length=_MAX_MOTIVO)

    @field_validator("familia", mode="before")
    @classmethod
    def _normalizar_familia(cls, v):
        return _familia(v) if isinstance(v, str) else v

    @field_validator("motivo", mode="before")
    @classmethod
    def _cortar_motivo(cls, v):
        return v[:_MAX_MOTIVO] if isinstance(v, str) else v


class RotuloFamilia(BaseModel):
    chave: str
    familia: str


class RotulosFamilia(BaseModel):
    rotulos: list[RotuloFamilia]


def _limpar_chave(chave: str | None) -> str | None:
    if chave is None:
        return None
    return chave.strip().strip("[]").strip()


def _familias_distintas(historico: list[ItemHistorico]) -> list[str]:
    vistas: dict[str, None] = {}
    for item in historico:
        if item.familia:
            vistas.setdefault(normalizar_familia(item.familia), None)
    return list(vistas)


def _fmt_familias(familias: list[str]) -> str:
    return "\n".join(f"- {f}" for f in familias) or "(nenhuma ainda)"


def _fmt_historico(historico: list[ItemHistorico], janela_familia: int) -> str:
    # Recentes são os da janela de família de `calcular_travas`: só quem conta no rodízio.
    recentes = {id(i) for i in [i for i in historico if i.conta_no_rodizio][:janela_familia]}
    linhas = []
    for item in historico:
        base = f"chave: {item.chave} | tema: {_cortar(item.tema)} | título: {_cortar(item.titulo)}"
        if id(item) in recentes:
            fam = normalizar_familia(item.familia) if item.familia else "(sem família)"
            base = f"[RECENTE] {base} | família: {fam}"
        linhas.append(f"- {base}")
    return "\n".join(linhas) or "(vazio)"


def julgar_novidade(
    model,
    candidata: PautaCandidata,
    historico: list[ItemHistorico],
    *,
    janela_familia: int,
) -> VereditoNovidade:
    prompt = load_prompt("mente_canal_novidade").format(
        eixos=resumo_eixos(),
        tema=_cortar(candidata.tema, 500),
        titulo=_cortar(candidata.titulo, 500) or "(ainda sem título)",
        promessa=_cortar(candidata.promessa, 500) or "(ainda sem promessa)",
        familias=_fmt_familias(_familias_distintas(historico)),
        janela=janela_familia,
        historico=_fmt_historico(historico, janela_familia),
    )
    veredicto = invoke_structured(
        model, VereditoNovidade, [HumanMessage(content=prompt)],
        etapa="mente_canal", subfase="novidade",
    )
    chaves = {i.chave for i in historico}
    parecido = _limpar_chave(veredicto.mesmo_assunto_de)
    if parecido is not None and parecido not in chaves:
        logger.info("Juiz apontou vídeo desconhecido", chave=parecido)
        parecido = None
    return veredicto.model_copy(
        update={
            "mesmo_assunto_de": parecido,
            "familia": _familia(veredicto.familia),
            "motivo": veredicto.motivo[:_MAX_MOTIVO],
        }
    )


def rotular_familias(
    model,
    itens: list[ItemHistorico],
    familias_existentes: list[str],
) -> dict[str, str]:
    if not itens:
        return {}
    prompt = load_prompt("mente_canal_familias").format(
        familias=_fmt_familias([normalizar_familia(f) for f in familias_existentes]),
        itens="\n".join(
            f"- chave: {i.chave} | tema: {_cortar(i.tema)} | título: {_cortar(i.titulo)}" for i in itens
        ),
    )
    resposta = invoke_structured(
        model, RotulosFamilia, [HumanMessage(content=prompt)],
        etapa="mente_canal", subfase="familias",
    )
    pedidos = {i.chave for i in itens}
    saida: dict[str, str] = {}
    for r in resposta.rotulos:
        chave = _limpar_chave(r.chave)
        familia = _familia(r.familia)
        if chave in pedidos and familia:
            saida[chave] = familia
    return saida
