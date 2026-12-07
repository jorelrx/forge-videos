"""Cálculos e modelos puros dos estudos da Mente do canal (sem I/O)."""

import math
import re
import statistics
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from forge.domain.mente_canal import Confianca

LIMITE_SHORT_SEGUNDOS = 180
IDADE_MINIMA_MEDIANA_DIAS = 7
AMOSTRA_MINIMA_CALCULO = 3
JANELA_FREQUENCIA = 20
# Canal da lista volta a ser devido para estudo neste número de dias depois do último estudo.
DIAS_REESTUDO = 7

# Unidades de cota da YouTube Data API por método.
CUSTO_COTA: dict[str, int] = {
    "channels": 1,
    "playlistItems": 1,
    "videos": 1,
    "channelSections": 1,
    "search": 100,
}

_DURACAO = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")
_ID_CANAL = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
_HANDLE = re.compile(r"^[A-Za-z0-9._-]{3,30}$")
_URL = re.compile(
    r"^(?:https?://)?(?:www\.|m\.)?youtube\.com/(?P<caminho>[^?#]*)", re.IGNORECASE
)


def duracao_segundos(iso: str | None) -> int | None:
    if not iso:
        return None
    m = _DURACAO.match(iso.strip())
    if not m:
        return None
    dias, horas, minutos, segundos = (int(g) if g else 0 for g in m.groups())
    return dias * 86400 + horas * 3600 + minutos * 60 + segundos


def formato_por_duracao(segundos: int | None) -> Literal["longo", "short"] | None:
    if segundos is None:
        return None
    return "short" if segundos <= LIMITE_SHORT_SEGUNDOS else "longo"


def mediana(valores: list[float]) -> float | None:
    return float(statistics.median(valores)) if valores else None


def _data(iso: str) -> datetime:
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _idade_dias(publicado_em: str, agora: datetime) -> float:
    return (agora - _data(publicado_em)).total_seconds() / 86400


def mediana_views(videos: list[dict], agora: datetime) -> float | None:
    """Mediana de views do canal.

    Só os longos quando há 3+ longos com views (Shorts têm outra escala e
    puxariam a mediana); senão todos. Dentro desse conjunto, vídeos com 7+
    dias; com menos de 3 deles, todos.
    """
    com_views = [v for v in videos if v.get("views") is not None]
    longos = [v for v in com_views if v.get("formato") == "longo"]
    if len(longos) >= AMOSTRA_MINIMA_CALCULO:
        com_views = longos
    maduros = [
        v["views"]
        for v in com_views
        if _idade_dias(v["publicado_em"], agora) >= IDADE_MINIMA_MEDIANA_DIAS
    ]
    if len(maduros) >= AMOSTRA_MINIMA_CALCULO:
        return mediana([float(x) for x in maduros])
    return mediana([float(v["views"]) for v in com_views])


def frequencia_dias(publicacoes: list[datetime]) -> float | None:
    """Média de dias entre publicações consecutivas das 20 mais recentes."""
    recentes = sorted(publicacoes, reverse=True)[:JANELA_FREQUENCIA]
    if len(recentes) < 2:
        return None
    intervalo = (recentes[0] - recentes[-1]).total_seconds() / 86400
    return intervalo / (len(recentes) - 1)


def pontuacoes_outlier(videos: list[dict], agora: datetime) -> dict[str, float | None]:
    """views/sqrt(idade) de cada vídeo dividido pela mediana dessa taxa no canal.

    A mediana é por formato: longo se compara com longo e Short com Short, senão
    todo Short viraria outlier só pela escala. Formato com menos de 3 vídeos com
    views fica sem pontuação.
    """
    taxas: dict[str, float] = {}
    grupos: dict[str | None, list[float]] = {}
    for v in videos:
        if v.get("views") is None:
            continue
        idade = max(1.0, _idade_dias(v["publicado_em"], agora))
        taxa = v["views"] / math.sqrt(idade)
        taxas[v["video_id"]] = taxa
        grupos.setdefault(v.get("formato"), []).append(taxa)
    bases = {
        formato: mediana(valores) if len(valores) >= AMOSTRA_MINIMA_CALCULO else None
        for formato, valores in grupos.items()
    }
    resultado: dict[str, float | None] = {}
    for v in videos:
        taxa = taxas.get(v["video_id"])
        base = bases.get(v.get("formato"))
        resultado[v["video_id"]] = taxa / base if taxa is not None and base else None
    return resultado


def interpretar_referencia(texto: str) -> tuple[Literal["id", "handle"], str]:
    """Reconhece id de canal, @handle ou URL do YouTube; senão ValueError."""
    bruto = (texto or "").strip()
    m = _URL.match(bruto)
    if m:
        partes = [p for p in m.group("caminho").split("/") if p]
        if len(partes) >= 2 and partes[0] == "channel" and _ID_CANAL.match(partes[1]):
            return "id", partes[1]
        if partes and partes[0].startswith("@") and _HANDLE.match(partes[0][1:]):
            return "handle", partes[0][1:]
        raise ValueError("referencia_invalida")
    if _ID_CANAL.match(bruto):
        return "id", bruto
    if bruto.startswith("@") and _HANDLE.match(bruto[1:]):
        return "handle", bruto[1:]
    raise ValueError("referencia_invalida")


_Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]


class Analise(BaseModel):
    model_config = ConfigDict(extra="forbid")

    video_id: str
    abertura: _Texto
    estrutura: _Texto
    padrao_titulo: _Texto
    por_que_funcionou: _Texto
    elementos_thumbnail: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=600)] | None
    ) = None


class Licao(BaseModel):
    model_config = ConfigDict(extra="forbid")

    regra: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
    confianca: Confianca
    videos: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]] = Field(
        min_length=1, max_length=20
    )
