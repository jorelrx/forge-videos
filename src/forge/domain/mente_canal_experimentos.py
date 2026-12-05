"""Experimentos da Mente: estado das versões de fluxo e placar contra a mediana do canal."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from forge.domain.fluxo_geracao import DescricaoFluxo, FluxoId, InstrucoesFluxo, NomeFluxo
from forge.domain.mente_canal import limitar_confianca
from forge.domain.mente_canal_estudos import mediana
from forge.domain.metricas_video import taxa_por_mil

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
    d7_comentarios: int | None = None
    d7_curtidas: int | None = None
    d7_inscritos: int | None = None
    d28_comentarios: int | None = None
    d28_curtidas: int | None = None
    d28_inscritos: int | None = None
    abertura: float | None = None


# A abertura é uma proporção (62,3% = 0,623): com 2 casas a tela mostraria 62,0%.
CASAS_ABERTURA = 4


def _estatistica(do_grupo: list[float], base: list[float], casas: int = 2) -> dict:
    """Mediana do grupo contra a do canal no mesmo formato (só com 3 ou mais no canal)."""
    med = mediana(do_grupo)
    med_canal = mediana(base) if len(base) >= AMOSTRA_MINIMA_CANAL else None
    return {
        "amostra": len(do_grupo),
        "mediana": round(med, casas) if med is not None else None,
        "mediana_canal": round(med_canal, casas) if med_canal is not None else None,
        "razao": round(med / med_canal, 2) if med is not None and med_canal else None,
    }


def _valores(videos: list[VideoJanelas], leitor) -> list[float]:
    return [float(x) for x in map(leitor, videos) if x is not None]


def _taxa(janela: str, campo: str):
    def ler(v: VideoJanelas) -> float | None:
        return taxa_por_mil(getattr(v, f"{janela}_{campo}"), getattr(v, f"{janela}_views"))

    return ler


# Como cada métrica de público sai de um vídeo (D+7); a tela Fluxos e as medianas do canal leem daqui.
# O placar usa leitores próprios por janela (D+7 e D+28) em `_metricas`.
LEITORES_PUBLICO = {
    "views_d7": lambda v: v.d7_views,
    "percentual_assistido": lambda v: v.d7_pct,
    "retencao_abertura": lambda v: v.abertura,
    "comentarios_mil": _taxa("d7", "comentarios"),
    "curtidas_mil": _taxa("d7", "curtidas"),
    "inscritos_mil": _taxa("d7", "inscritos"),
}


def valores_publico(video: VideoJanelas) -> dict[str, float | None]:
    """Os seis valores de público de um vídeo, na ordem de `METRICAS_PUBLICO`."""
    return {nome: LEITORES_PUBLICO[nome](video) for nome in METRICAS_PUBLICO}


def medianas_do_canal(do_formato: list[VideoJanelas]) -> dict[str, dict]:
    """Mediana do canal por métrica de público, pela mesma regra e arredondamento do placar."""
    saida = {}
    for nome in METRICAS_PUBLICO:
        base = _valores(do_formato, LEITORES_PUBLICO[nome])
        casas = CASAS_ABERTURA if nome == "retencao_abertura" else 2
        saida[nome] = {"mediana": _estatistica([], base, casas)["mediana_canal"], "n": len(base)}
    return saida


def mediana_views_do_canal(canal: list[VideoJanelas], formato: str, janela: str) -> dict:
    """Mediana das views da janela (`d7`/`d28`) do canal no formato, só com 3 ou mais: a do placar."""
    base = [
        float(x) for v in canal
        if v.formato == formato and (x := getattr(v, f"{janela}_views")) is not None
    ]
    med = mediana(base) if len(base) >= AMOSTRA_MINIMA_CANAL else None
    return {"mediana": med, "n": len(base)}


def _bloco(grupo: list[VideoJanelas], canal: list[VideoJanelas], formato: str, janela: str) -> dict:
    def views(v: VideoJanelas) -> int | None:
        return getattr(v, f"{janela}_views")

    do_grupo = [views(v) for v in grupo if views(v) is not None]
    med = mediana([float(x) for x in do_grupo])
    med_canal = mediana_views_do_canal(canal, formato, janela)["mediana"]
    pcts = [getattr(v, f"{janela}_pct") for v in grupo if getattr(v, f"{janela}_pct") is not None]
    return {
        "amostra": len(do_grupo),
        "mediana": med,
        "mediana_canal": med_canal,
        "razao": round(med / med_canal, 2) if med is not None and med_canal else None,
        "pct_mediana": mediana([float(p) for p in pcts]),
        "metricas": _metricas(grupo, canal, formato, janela),
    }


def _metricas(grupo: list[VideoJanelas], canal: list[VideoJanelas], formato: str, janela: str) -> dict:
    do_formato = [v for v in canal if v.formato == formato]
    leitores = {
        "percentual_assistido": lambda v: getattr(v, f"{janela}_pct"),
        "comentarios_mil": _taxa(janela, "comentarios"),
        "curtidas_mil": _taxa(janela, "curtidas"),
        "inscritos_mil": _taxa(janela, "inscritos"),
    }
    return {
        nome: _estatistica(_valores(grupo, ler), _valores(do_formato, ler))
        for nome, ler in leitores.items()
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
                "abertura": _estatistica(
                    _valores(grupo, lambda v: v.abertura),
                    _valores([v for v in canal if v.formato == formato], lambda v: v.abertura),
                    CASAS_ABERTURA,
                ),
                "confianca_maxima": limitar_confianca("alta", d7["amostra"]),
            })
    return placar
