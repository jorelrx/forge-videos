"""Propõe Shorts derivados de um vídeo longo aprovado.

O modelo sugere ideias; o código decide quais ficam (`validar_propostas`).
A pesquisa é a da própria run longa: nenhuma busca nova no acervo, e uma fonte
que não esteja nela é descartada.
"""

from __future__ import annotations

from pathlib import Path

from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field

from forge.agents.research import ResearchBundle
from forge.agents.write import _fmt_passagens
from forge.domain.models import Roteiro
from forge.domain.shorts import (
    MAX_PROPOSTAS, Descarte, PropostaShort, PropostasShortDraft, validar_propostas,
)
from forge.infrastructure.logging import get_logger
from forge.llms.model import invoke_structured
from forge.prompts.loader import load_prompt

logger = get_logger(__name__)


class ResultadoPropostas(BaseModel):
    propostas: list[PropostaShort]
    descartes: list[Descarte] = Field(default_factory=list)


class SemPropostaValida(RuntimeError):
    """Nenhuma proposta passou na validação, nem depois da segunda tentativa."""

    def __init__(self, descartes: list[Descarte]) -> None:
        self.descartes = descartes
        codigos = ", ".join(sorted({d.codigo for d in descartes})) or "nenhuma proposta"
        super().__init__(f"nenhuma proposta de Short válida: {codigos}")


def _fmt_roteiro(roteiro: Roteiro) -> str:
    return "\n\n".join(f"## {secao.nome}\n{secao.conteudo}" for secao in roteiro.secoes)


def _fmt_achados(descartes: list[Descarte]) -> str:
    if not descartes:
        return "(nenhum — primeira tentativa)"
    return "\n".join(f"- proposta {d.indice}: {d.codigo} — {d.motivo}" for d in descartes)


def _pedir(
    model, roteiro: Roteiro, bundle: ResearchBundle, *, quantidade: int,
    descartes: list[Descarte], usados: list[PropostaShort], tentativa: int,
    run_dir: Path | None,
) -> list[PropostaShort]:
    pedido = f"Proponha {quantidade} ideias de Short."
    if usados:
        trechos = "\n".join(
            f"- {p.trecho_base.secao}: {p.trecho_base.trecho}" for p in usados
        )
        pedido += (
            f" Já há {len(usados)} aceitas; não repita os trechos já usados:\n{trechos}"
        )
    prompt = load_prompt("propostas_short").format(
        roteiro=_fmt_roteiro(roteiro),
        brief=bundle.brief,
        passagens=_fmt_passagens(bundle.passages),
        pedido=pedido,
        achados=_fmt_achados(descartes),
    )
    # A segunda chamada leva sufixo para não sobrescrever a saída bruta da primeira.
    subfase = "propostas_short" if tentativa == 1 else "propostas_short_retry"
    draft = invoke_structured(
        model, PropostasShortDraft, [HumanMessage(content=prompt)],
        run_dir=run_dir, etapa="propostas_short", subfase=subfase,
    )
    return list(draft.propostas)


def propor_shorts(
    model, roteiro: Roteiro, bundle: ResearchBundle, *, run_dir: Path | None = None,
) -> ResultadoPropostas:
    """Pede cinco ideias; se sobrarem menos, uma segunda chamada pede só as que faltam.

    Uma só repetição, como na embalagem: cada tentativa gasta cota. A segunda
    resposta é validada junto das já aceitas, para que repetição de trecho e
    limite de cinco continuem valendo.
    """
    caminhos = {p.path for p in bundle.passages}
    primeira = _pedir(
        model, roteiro, bundle, quantidade=MAX_PROPOSTAS, descartes=[], usados=[],
        tentativa=1, run_dir=run_dir,
    )
    aceitas, descartes = validar_propostas(primeira, roteiro, caminhos)
    if len(aceitas) < MAX_PROPOSTAS:
        logger.warning(
            "Propostas de Short insuficientes", validas=len(aceitas),
            descartes=sorted({d.codigo for d in descartes}),
        )
        try:
            novas = _pedir(
                model, roteiro, bundle, quantidade=MAX_PROPOSTAS - len(aceitas),
                descartes=descartes, usados=aceitas, tentativa=2, run_dir=run_dir,
            )
            total, descartes2 = validar_propostas(aceitas + novas, roteiro, caminhos)
        except Exception as exc:
            # Cada tentativa gasta cota: a repetição que falha não pode jogar fora
            # as propostas já válidas. Só sem nenhuma o erro original sobe.
            logger.warning(
                "Repetição de propostas de Short falhou", erro=type(exc).__name__,
                mantidas=len(aceitas),
            )
            if not aceitas:
                raise
        else:
            # As já aceitas ocupam os primeiros índices e passam de novo; todo
            # descarte da segunda rodada é, portanto, de uma proposta nova. O índice
            # continua a contagem da primeira para ficar único.
            deslocamento = len(primeira) - len(aceitas)
            descartes += [
                d.model_copy(update={"indice": d.indice + deslocamento})
                for d in descartes2
            ]
            aceitas = total
    if not aceitas:
        raise SemPropostaValida(descartes)
    logger.info("Propostas de Short validadas", validas=len(aceitas), descartes=len(descartes))
    return ResultadoPropostas(propostas=aceitas, descartes=descartes)


__all__ = ["ResultadoPropostas", "SemPropostaValida", "propor_shorts"]
