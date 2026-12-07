from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

TipoSessao = Literal[
    "ciclo_diario",
    "ciclo_manual",
    "ciclo_semanal",
    "pedido_video",
    "conversa",
    "produtor",
    "shorts",
    "estudos",
    "experimentos",
    "analista",
]
EstadoSessao = Literal["em_andamento", "concluida", "falhou", "pausada", "orcamento_esgotado", "na_fila", "expirada"]
Confianca = Literal["baixa", "media", "alta"]
# Ações gravadas em `mente_canal_eventos`; a tabela não tem CHECK, a validação é este tipo.
AcaoEvento = Literal[
    "ativar",
    "pausar",
    "retomar",
    "referencia_adicionada",
    "referencia_aceita",
    "referencia_descartada",
    "referencia_removida",
    "fluxo_aprovado",
    "fluxo_rebaixado",
    "fluxo_alvo_definido",
    "decisao_aprovada",
    "decisao_recusada",
    "decisao_dispensada",
    "agendamento_cancelado",
    "agente_ligado",
    "agente_desligado",
    "indicacao_descartada",
    "agenda_ligada",
    "agenda_desligada",
]

TituloAchado = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
EvidenciaAchado = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]
ResumoRelatorio = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Recomendacao = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]

AMOSTRA_MINIMA_MEDIA = 3
AMOSTRA_MINIMA_ALTA = 6


class Achado(BaseModel):
    model_config = ConfigDict(extra="forbid")

    titulo: TituloAchado
    evidencia: EvidenciaAchado
    confianca: Confianca
    amostra: int = Field(ge=0)
    videos: list[str] = Field(default_factory=list, max_length=20)


class Relatorio(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resumo: ResumoRelatorio
    achados: list[Achado] = Field(max_length=12)
    recomendacoes: list[Recomendacao] = Field(default_factory=list, max_length=8)


def limitar_confianca(confianca: Confianca, amostra: int) -> Confianca:
    """Amostra < 3 => baixa; 3-5 => no máximo media; alta só com amostra >= 6."""
    if amostra < AMOSTRA_MINIMA_MEDIA:
        return "baixa"
    if amostra < AMOSTRA_MINIMA_ALTA and confianca == "alta":
        return "media"
    return confianca


def relatorio_limitado(relatorio: Relatorio) -> Relatorio:
    achados = [
        a.model_copy(update={"confianca": limitar_confianca(a.confianca, a.amostra)})
        for a in relatorio.achados
    ]
    return relatorio.model_copy(update={"achados": achados})


# (entrada, saída) em US$ por milhão de tokens.
PRECOS_USD_POR_MTOK: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-haiku-5-5": (0.10, 0.50),
}


def preco_usd_por_mtok(
    modelo: str, sobrescrito: tuple[float, float] | None = None
) -> tuple[float, float] | None:
    """Preço configurado pelo operador, se houver; senão o da tabela; senão `None`."""
    if sobrescrito is not None:
        return sobrescrito
    return PRECOS_USD_POR_MTOK.get(modelo)


def custo_usd(
    modelo: str, entrada: int, saida: int, sobrescrito: tuple[float, float] | None = None
) -> float | None:
    preco = preco_usd_por_mtok(modelo, sobrescrito)
    if preco is None:
        return None
    return (entrada * preco[0] + saida * preco[1]) / 1_000_000


class Uso(BaseModel):
    tokens_entrada: int = 0
    tokens_saida: int = 0
    custo_usd: float | None = 0.0
    ferramentas: int = 0
    cota: int = 0  # unidades da YouTube Data API


class EstadoMente(BaseModel):
    canal_id: str
    dono: str
    ativa: bool
    pausada: bool
    agenda_ligada: bool = False
