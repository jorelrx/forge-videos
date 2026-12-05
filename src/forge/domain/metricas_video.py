"""Derivados puros das métricas por vídeo do Analytics (sem I/O)."""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta

ABERTURA_SEGUNDOS = {"longo": 30, "short": 3}
PISO_VIEWS_TAXA = 100

ROTULO_ORIGEM: dict[str, str] = {
    "YT_SEARCH": "Busca do YouTube",
    "SHORTS": "Feed de Shorts",
    "SUGGESTED_VIDEO": "Vídeos sugeridos",
    "BROWSE": "Página inicial e inscrições",
    "YT_OTHER_PAGE": "Outras páginas do YouTube",
    "EXT_URL": "Sites externos",
    "NO_LINK_OTHER": "Direto ou desconhecido",
    "PLAYLIST": "Playlists",
    "YT_CHANNEL": "Página do canal",
    "NOTIFICATION": "Notificações",
    "END_SCREEN": "Tela final",
    "HASHTAGS": "Hashtags",
    "SOUND_PAGE": "Página de som",
    "ANNOTATION": "Anotações",
    "SUBSCRIBER": "Inscritos",
    "ADVERTISING": "Anúncios",
    "CAMPAIGN_CARD": "Cards de campanha",
    "LIVE_REDIRECT": "Redirecionamento de live",
    "RELATED_VIDEO": "Vídeos relacionados",
}

_CONTAGENS = (
    "views", "views_engajadas", "minutos", "curtidas", "comentarios", "compartilhamentos",
    "inscritos_ganhos", "inscritos_perdidos",
)
_MEDIAS = ("duracao_media", "percentual_assistido")


def rotulo_origem(codigo: str) -> str:
    return ROTULO_ORIGEM.get(codigo, codigo)


def retencao_abertura(
    curva: Sequence[tuple[float, float]], duracao_s: float | None, formato: str
) -> float | None:
    """Proporção da curva no ponto da abertura (30 s longo, 3 s Short), guardada como veio."""
    segundos = ABERTURA_SEGUNDOS.get(formato)
    if segundos is None or not curva or not duracao_s or duracao_s <= 0:
        return None
    alvo = segundos / duracao_s
    if alvo > 1.0:
        return None
    pontos = sorted(curva)
    if alvo <= pontos[0][0]:
        return pontos[0][1]
    for (x0, y0), (x1, y1) in zip(pontos, pontos[1:]):
        if alvo <= x1:
            if x1 == x0:
                return y1
            return y0 + (y1 - y0) * (alvo - x0) / (x1 - x0)
    return pontos[-1][1]


def taxa_por_mil(valor: int | None, views: int | None, piso: int = PISO_VIEWS_TAXA) -> float | None:
    if valor is None or views is None or views < piso:
        return None
    return valor * 1000 / views


def _como_data(dia: date | str) -> date:
    return dia if isinstance(dia, date) else date.fromisoformat(dia)


def linhas_diarias(linhas: Sequence[dict], inicio: date, fim: date) -> list[dict]:
    """Um dict por dia de inicio a fim: contagens zeradas e médias nulas onde o Analytics omitiu o dia."""
    por_dia = {_como_data(linha["dia"]): linha for linha in linhas}
    saida: list[dict] = []
    dia = inicio
    while dia <= fim:
        linha = por_dia.get(dia, {})
        item: dict = {"dia": dia.isoformat()}
        for c in _CONTAGENS:
            valor = linha.get(c)
            item[c] = 0 if valor is None else valor
        for c in _MEDIAS:
            item[c] = linha.get(c)
        saida.append(item)
        dia += timedelta(days=1)
    return saida


def intervalo_de_leitura(
    publicado: date, dias_lidos_ate: date | None, hoje: date, atraso: int = 3
) -> tuple[date, date] | None:
    ate = hoje - timedelta(days=atraso)
    de = publicado if dias_lidos_ate is None else max(publicado, dias_lidos_ate - timedelta(days=atraso))
    return None if de > ate else (de, ate)
