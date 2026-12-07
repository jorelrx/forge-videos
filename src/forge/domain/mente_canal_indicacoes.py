"""Quadro de indicações de pauta da Mente: regras puras (sem I/O)."""
from __future__ import annotations

from collections.abc import Collection, Sequence
from datetime import datetime, timedelta
from typing import Annotated, Literal, Protocol, TypeVar

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from forge.domain.board_criativo import Curto, Texto
from forge.domain.mente_canal_variedade import EixoPauta, OrigemPauta  # noqa: F401

EstadoIndicacao = Literal["aberta", "usada", "reprovada", "descartada", "vencida"]
FinalidadeVerificacao = Literal["gerar", "indicar"]

IdIndicacao = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
VideoId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{11}$")]

TIPOS_QUE_INDICAM = frozenset({"estudos", "analista"})
ORIGEM_DO_AGENTE: dict[str, OrigemPauta] = {"estudos": "estudo", "analista": "analise"}
# Só as origens que o modelo escolhe sozinho têm teto: reserva e criador nunca tiram o vídeo do dia.
ORIGENS_COM_TETO = frozenset({"estudo", "analise"})

# Recusas da pauta (não de forma ou ordem) que encerram a indicação do pedido do criador.
RECUSAS_QUE_FECHAM_O_PEDIDO = frozenset({
    "tema_parecido", "familia_repetida", "eixo_repetido", "autor_repetido",
    "nao_sustentado", "limite_semanal_geracoes", "sem_acesso",
})

LIMITE_JSON_INDICACOES = 7000

_TODAS: frozenset[OrigemPauta] = frozenset({"estudo", "analise", "reserva_acervo", "criador"})
_DO_PRODUTOR: frozenset[OrigemPauta] = frozenset({"reserva_acervo", "criador"})


def chave_do_tema(tema: str) -> str:
    return tema.strip().casefold()


def origens_da_sessao(tipo: str | None) -> frozenset[OrigemPauta]:
    """Origens que `indicar_pauta` aceita na sessão."""
    if tipo in ORIGEM_DO_AGENTE:
        return frozenset({ORIGEM_DO_AGENTE[tipo]})
    if tipo in ("produtor", "pedido_video"):
        return _DO_PRODUTOR
    return _TODAS


def origens_implicitas(tipo: str | None) -> frozenset[OrigemPauta]:
    """Origens que `gerar_video` aceita criar sozinho, sem indicação prévia."""
    if tipo in ("conversa", None):
        return _DO_PRODUTOR
    return frozenset({"reserva_acervo"})


class DadoCanal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    video_id: VideoId | None = None
    medida: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    periodo: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    amostra: int = Field(ge=1, le=100_000)
    valor: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] = ""


class IndicarPauta(BaseModel):
    """Pauta que a Mente deixa no quadro para o Produtor usar depois."""

    model_config = ConfigDict(extra="forbid")

    tema: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    titulo: Curto = ""
    promessa: Texto = ""
    angulo: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    origem: OrigemPauta
    licoes: list[int] = Field(default_factory=list, max_length=10)
    videos: list[VideoId] = Field(default_factory=list, max_length=10)
    dado_canal: DadoCanal | None = None
    ideia_board: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)] | None = None


def evidencia_faltante(e: IndicarPauta, *, tipo_sessao: str | None) -> bool:
    if e.origem == "estudo":
        return not (e.licoes or e.videos)
    if e.origem == "analise":
        return e.dado_canal is None
    if e.origem == "criador":
        # Na conversa a evidência é a própria conversa.
        return e.ideia_board is None and tipo_sessao not in ("conversa", None)
    return False


class _ComAutores(Protocol):
    authors: Sequence[str]


P = TypeVar("P", bound=_ComAutores)


def sem_autores_travados(passagens: Sequence[P], travados: Collection[str]) -> tuple[list[P], int]:
    """Tira a passagem cujos autores (não vazios) estão todos travados; sem autor ou com coautor livre fica."""
    ficam: list[P] = []
    sairam = 0
    for p in passagens:
        nomes = {a.strip() for a in p.authors if a.strip()}
        if nomes and nomes <= set(travados):
            sairam += 1
        else:
            ficam.append(p)
    return ficam, sairam


def contar_autores(passagens: Sequence[_ComAutores]) -> dict[str, int]:
    contagem: dict[str, int] = {}
    for p in passagens:
        for a in p.authors:
            nome = a.strip()
            if nome:
                contagem[nome] = contagem.get(nome, 0) + 1
    return contagem


def dentro_do_prazo(desde: datetime | None, agora: datetime, dias: int) -> bool:
    return desde is not None and agora - desde < timedelta(days=dias)
