"""Marcos do diário de atividades do canal: o que o sistema fez, por canal."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

Categoria = Literal["producao", "publicacao", "mente", "decisao", "fluxo", "estudo"]
Ator = Literal["criador", "mente", "sistema"]
EstadoMarco = Literal["ok", "falha", "atencao"]
Origem = Literal["ao_vivo", "retroativo"]

# Conjunto fechado: tipo desconhecido levanta na construção do marco.
TIPOS: dict[str, Categoria] = {
    "video.criado": "producao",
    "video.concluido": "producao",
    "video.falhou": "producao",
    "video.cancelado": "producao",
    "video.editado": "producao",
    "etapa.refeita": "producao",
    "publicacao.enviada": "publicacao",
    "publicacao.agendada": "publicacao",
    "publicacao.falhou": "publicacao",
    "publicacao.agendamento_cancelado": "publicacao",
    "desempenho.registrado": "publicacao",
    "shorts.lote_gerado": "producao",
    "shorts.lote_falhou": "producao",
    "shorts.proposta_aprovada": "producao",
    "shorts.proposta_descartada": "producao",
    "pauta.aprovada": "producao",
    "mente.ativada": "mente",
    "mente.pausada": "mente",
    "mente.retomada": "mente",
    "mente.sessao_concluida": "mente",
    "mente.sessao_falhou": "mente",
    "mente.orcamento_esgotado": "mente",
    "decisao.criada": "decisao",
    "decisao.aprovada": "decisao",
    "decisao.recusada": "decisao",
    "decisao.dispensada": "decisao",
    "fluxo.criado": "fluxo",
    "fluxo.aprovado": "fluxo",
    "fluxo.rebaixado": "fluxo",
    "referencia.adicionada": "estudo",
    "referencia.aceita": "estudo",
    "referencia.descartada": "estudo",
    "referencia.removida": "estudo",
    "licao.registrada": "estudo",
}


def instante(quando: datetime) -> str:
    """UTC com microssegundos sempre presentes: a ordem do texto é a ordem do tempo."""
    if quando.tzinfo is None:
        raise ValueError("instante exige data com fuso")
    return quando.astimezone(UTC).isoformat(timespec="microseconds")


def ler_instante(texto: str) -> datetime:
    """Lê texto ISO (sufixo `Z` ou offset, com ou sem microssegundos) como UTC."""
    lido = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    if lido.tzinfo is None:
        return lido.replace(tzinfo=UTC)
    return lido.astimezone(UTC)


@dataclass(frozen=True)
class Marco:
    tipo: str
    identificador: str
    canal_id: str | None
    titulo: str
    ocorrido_em: datetime
    ator: Ator | None = None
    conta_id: str | None = None
    run_id: str | None = None
    sessao_id: str | None = None
    fluxo_id: str | None = None
    versao: str | None = None
    detalhe: dict[str, Any] = field(default_factory=dict)
    estado: EstadoMarco | None = None
    origem: Origem = "ao_vivo"

    def __post_init__(self) -> None:
        if self.tipo not in TIPOS:
            raise ValueError(f"tipo de marco desconhecido: {self.tipo!r}")
        if not self.titulo.strip():
            raise ValueError("marco sem título")
        if self.ocorrido_em.tzinfo is None:
            raise ValueError("ocorrido_em exige fuso")

    @property
    def chave(self) -> str:
        return f"{self.tipo}:{self.identificador}"

    @property
    def categoria(self) -> Categoria:
        return TIPOS[self.tipo]
