"""Experimentos da Mente: estado das versões de fluxo e placar contra a mediana do canal."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from forge.domain.fluxo_geracao import DescricaoFluxo, FluxoId, InstrucoesFluxo, NomeFluxo
from forge.domain.mente_canal import limitar_confianca
from forge.domain.mente_canal_estudos import mediana

EstadoFluxo = Literal["experimental", "aprovado", "rebaixado"]
OrigemFluxo = Literal["embutido", "criador", "mente"]
AcaoFluxo = Literal["aprovar", "rebaixar"]

MetricaAlvo = Literal[
    "views_d7", "percentual_assistido", "retencao_abertura", "comentarios_mil", "inscritos_mil"
]
# Ordem fixa, usada em todo seletor de métrica de público.
METRICAS_PUBLICO: tuple[str, ...] = (
    "views_d7", "percentual_assistido", "retencao_abertura",
    "comentarios_mil", "curtidas_mil", "inscritos_mil",
)
# Alvo dos fluxos embutidos; não é campo de `FluxoGeracao` (os snapshots validam com extra=forbid).
ALVO_EMBUTIDO: dict[str, MetricaAlvo] = {
    "comentarios": "comentarios_mil",
    "gancho-inicial": "retencao_abertura",
}

AMOSTRA_MINIMA_CANAL = 3

def alvo_efetivo(fluxo_id: str, gravado: str | None) -> str | None:
    """O alvo gravado na versão; sem ele, o do código para o fluxo embutido."""
    return gravado if gravado is not None else ALVO_EMBUTIDO.get(fluxo_id)


_TRANSICOES: dict[tuple[EstadoFluxo, AcaoFluxo], EstadoFluxo] = {
    ("experimental", "aprovar"): "aprovado",
    ("rebaixado", "aprovar"): "aprovado",
    ("experimental", "rebaixar"): "rebaixado",
    ("aprovado", "rebaixar"): "rebaixado",
}


class TransicaoInvalida(ValueError):
    pass


def proximo_estado(atual: EstadoFluxo, acao: AcaoFluxo) -> EstadoFluxo:
    try:
        return _TRANSICOES[(atual, acao)]
    except KeyError:
        raise TransicaoInvalida(f"{acao} não se aplica a fluxo {atual}") from None


class NovoFluxoMente(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nome: NomeFluxo
    descricao: DescricaoFluxo
    instrucoes: InstrucoesFluxo
    raciocinio: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    licoes: list[int] = Field(default_factory=list, max_length=10)
    base_fluxo_id: FluxoId | None = None
    metrica_alvo: MetricaAlvo | None = None


class VideoJanelas(BaseModel):
    video_id: str
    formato: Literal["longo", "short"]
    d7_views: int | None = None
    d7_pct: float | None = None
    d28_views: int | None = None
    d28_pct: float | None = None


def _bloco(grupo: list[VideoJanelas], canal: list[VideoJanelas], formato: str, janela: str) -> dict:
    def views(v: VideoJanelas) -> int | None:
        return getattr(v, f"{janela}_views")

    do_grupo = [views(v) for v in grupo if views(v) is not None]
    base = [views(v) for v in canal if v.formato == formato and views(v) is not None]
    med = mediana([float(x) for x in do_grupo])
    med_canal = mediana([float(x) for x in base]) if len(base) >= AMOSTRA_MINIMA_CANAL else None
    pcts = [getattr(v, f"{janela}_pct") for v in grupo if getattr(v, f"{janela}_pct") is not None]
    return {
        "amostra": len(do_grupo),
        "mediana": med,
        "mediana_canal": med_canal,
        "razao": round(med / med_canal, 2) if med is not None and med_canal else None,
        "pct_mediana": mediana([float(p) for p in pcts]),
    }


def calcular_placar(
    canal: list[VideoJanelas], por_versao: dict[tuple[str, str], list[str]]
) -> list[dict]:
    """Uma entrada por (fluxo, versão, formato); cada vídeo só se compara com o formato dele."""
    conhecidos = {v.video_id: v for v in canal}
    placar: list[dict] = []
    for (fluxo_id, versao), ids in por_versao.items():
        for formato in ("longo", "short"):
            grupo = [conhecidos[i] for i in ids if i in conhecidos and conhecidos[i].formato == formato]
            if not grupo:
                continue
            d7 = _bloco(grupo, canal, formato, "d7")
            d28 = _bloco(grupo, canal, formato, "d28")
            placar.append({
                "fluxo_id": fluxo_id,
                "versao": versao,
                "formato": formato,
                "videos": [v.video_id for v in grupo],
                "d7": d7,
                "d28": d28,
                "confianca_maxima": limitar_confianca("alta", d7["amostra"]),
            })
    return placar
