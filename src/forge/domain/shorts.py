"""Proposta de Short derivado de um vídeo longo aprovado.

O modelo propõe; o código decide o que fica. Cada regra aqui é verificável
sem modelo: o trecho existe no roteiro, a fonte existe na pesquisa da run, o
gancho não tem saudação nem remete ao vídeo.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from forge.domain.models import Roteiro
from forge.domain.roteiro import canonizar_nome
from forge.services.qualidade_roteiro import PREAMBULO, REFERENCIA_LONGO

MAX_PROPOSTAS = 5


class TrechoBase(BaseModel):
    secao: str
    trecho: str


class PropostaShort(BaseModel):
    gancho: str
    ideia: str
    trecho_base: TrechoBase
    fontes: list[str] = Field(min_length=1)


class PropostasShortDraft(BaseModel):
    """Saída estruturada do modelo."""

    propostas: list[PropostaShort]


class Descarte(BaseModel):
    indice: int
    codigo: str
    motivo: str


def _normalizar(texto: str) -> str:
    return re.sub(r"\s+", " ", texto).strip()


MIN_PALAVRAS_TRECHO = 8


def validar_propostas(
    propostas: list[PropostaShort], roteiro: Roteiro, caminhos: set[str]
) -> tuple[list[PropostaShort], list[Descarte]]:
    """Separa as propostas que o código aceita das que descarta, com motivo.

    `indice` é a posição na lista recebida. Passam no máximo `MAX_PROPOSTAS`.
    """
    conteudos = {
        canonizar_nome(s.nome): _normalizar(s.conteudo) for s in roteiro.secoes
    }
    validas: list[PropostaShort] = []
    descartes: list[Descarte] = []
    vistos: set[tuple[str, str]] = set()

    for indice, p in enumerate(propostas):
        secao = canonizar_nome(p.trecho_base.secao)
        trecho = _normalizar(p.trecho_base.trecho)

        def descartar(codigo: str, motivo: str) -> None:
            descartes.append(Descarte(indice=indice, codigo=codigo, motivo=motivo))

        if not trecho or trecho not in conteudos.get(secao, ""):
            descartar("trecho_inexistente", f"trecho não está literal na seção {secao}")
        elif len(trecho.split()) < MIN_PALAVRAS_TRECHO:
            descartar(
                "trecho_curto",
                f"trecho com menos de {MIN_PALAVRAS_TRECHO} palavras não ancora o Short",
            )
        elif (ausentes := [f for f in p.fontes if f not in caminhos]):
            descartar("fonte_inexistente", f"fonte fora da pesquisa: {', '.join(ausentes)}")
        elif PREAMBULO.search(p.gancho) or REFERENCIA_LONGO.search(p.gancho):
            descartar("gancho_invalido", "gancho com saudação ou referência ao vídeo")
        elif (secao, trecho) in vistos:
            descartar("trecho_repetido", "mesmo trecho de uma proposta anterior")
        else:
            vistos.add((secao, trecho))
            if len(validas) >= MAX_PROPOSTAS:
                descartar("excedente", f"já há {MAX_PROPOSTAS} propostas válidas")
            else:
                validas.append(p)
    return validas, descartes
