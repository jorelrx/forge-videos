"""Regras puras de rodízio e família dos vídeos longos da Mente (sem I/O)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, get_args

from forge.domain.models import Eixo

EixoPauta = Literal[get_args(Eixo) + ("sem_eixo",)]  # type: ignore[valid-type]
OrigemPauta = Literal["estudo", "analise", "reserva_acervo", "criador"]


@dataclass(frozen=True)
class ItemHistorico:
    chave: str  # run id, ou "yt:<video_id>" para vídeo do catálogo sem run
    tema: str
    titulo: str
    eixo: str | None
    familia: str | None
    autores: dict[str, int]
    quando: datetime
    conta_no_rodizio: bool  # falso para run falha recente
    run_id: str | None


@dataclass(frozen=True)
class Travas:
    eixos_travados: frozenset[str]
    autores_travados: frozenset[str]
    familias_recentes: tuple[str, ...]  # do mais novo ao mais antigo


def normalizar_familia(rotulo: str) -> str:
    return " ".join(rotulo.split()).casefold()


def autores_principais(contagem: dict[str, int]) -> frozenset[str]:
    """Os autores de contagem máxima; empate conta todos."""
    if not contagem:
        return frozenset()
    maximo = max(contagem.values())
    return frozenset(a for a, n in contagem.items() if n == maximo)


def calcular_travas(
    historico: list[ItemHistorico],
    *,
    max_eixo_seguidos: int,
    max_autor: int,
    janela_autor: int,
    janela_familia: int,
) -> Travas:
    """`historico` vem do mais novo ao mais antigo; só conta quem está no rodízio."""
    itens = [i for i in historico if i.conta_no_rodizio]

    eixos = [i.eixo for i in itens if i.eixo is not None]
    primeiros = eixos[:max_eixo_seguidos]
    eixos_travados: frozenset[str] = frozenset()
    if len(primeiros) == max_eixo_seguidos and len(set(primeiros)) == 1:
        eixos_travados = frozenset(primeiros[:1])

    com_autores = [i for i in itens if i.autores][:janela_autor]
    vezes: dict[str, int] = {}
    for item in com_autores:
        for autor in autores_principais(item.autores):
            vezes[autor] = vezes.get(autor, 0) + 1
    autores_travados = frozenset(a for a, n in vezes.items() if n >= max_autor)

    familias = tuple(
        normalizar_familia(i.familia) for i in itens[:janela_familia] if i.familia is not None
    )
    return Travas(eixos_travados, autores_travados, familias)


def conferir_travas(
    travas: Travas,
    *,
    eixo: str,
    autores: dict[str, int],
    familia: str | None,
) -> tuple[str, str] | None:
    """`(codigo, mensagem)` da primeira trava violada, ou `None` se liberada."""
    if eixo in travas.eixos_travados:
        return "eixo_repetido", f"O eixo '{eixo}' já abriu os últimos vídeos; escolha outro eixo."
    if familia is not None and normalizar_familia(familia) in travas.familias_recentes:
        return (
            "familia_repetida",
            f"A família '{familia}' apareceu nos vídeos recentes; escolha outra família de tema.",
        )
    repetidos = sorted(autores_principais(autores) & travas.autores_travados)
    if repetidos:
        return (
            "autor_repetido",
            f"O autor '{repetidos[0]}' já é a base de vídeos recentes; escolha outro autor.",
        )
    return None
