from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

if TYPE_CHECKING:
    from forge.domain.formato import PerfilFormato

FluxoId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{1,64}$")]
NomeFluxo = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
DescricaoFluxo = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
InstrucoesFluxo = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]

FLUXO_PADRAO = "padrao"


def versao_fluxo(instrucoes: str | None) -> str:
    """Identidade de uma versão do fluxo: hash das instruções sem as bordas em branco."""
    return hashlib.sha256((instrucoes or "").strip().encode("utf-8")).hexdigest()[:12]


class NovoFluxoGeracao(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nome: NomeFluxo
    descricao: DescricaoFluxo
    instrucoes: InstrucoesFluxo


class FluxoGeracao(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: FluxoId
    nome: NomeFluxo
    descricao: DescricaoFluxo
    instrucoes: InstrucoesFluxo | None = None

    # Propriedade comum, não campo: snapshots de runs validam com extra="forbid".
    @property
    def versao(self) -> str:
        return versao_fluxo(self.instrucoes)


FLUXOS_INICIAIS = (
    FluxoGeracao(
        id=FLUXO_PADRAO,
        nome="Padrão",
        descricao="Roteiro atual com tese, evidências do acervo e fechamento reflexivo.",
    ),
    FluxoGeracao(
        id="comentarios",
        nome="Comentários",
        descricao="Apresenta um dilema e convida o público a compartilhar uma escolha ou experiência.",
        instrucoes=(
            "Planeje um dilema concreto com duas reações plausíveis e explore o que está em jogo. "
            "No Espelho, termine com uma pergunta específica sobre a decisão ou a experiência do público. "
            "No Fecho, resolva o gancho e convide o público uma única vez a responder nos comentários. "
            "Evite perguntas genéricas, pedidos de palavras-chave e polêmica fabricada. "
            "Na revisão, confira se o convite decorre da tese e se a pergunta pode ser respondida "
            "com um exemplo ou uma escolha justificada."
        ),
    ),
    FluxoGeracao(
        id="gancho-inicial",
        nome="Gancho inicial",
        descricao="Começa com tensão na primeira frase e cumpre a promessa da abertura no Fecho.",
        instrucoes=(
            "Planeje uma cena em andamento, uma decisão difícil ou uma contradição específica "
            "que exponha a tensão na primeira frase falada. No Gancho, corte saudações e preâmbulos "
            "e deixe clara a pergunta que o vídeo vai responder. No Estake, mostre logo a consequência "
            "concreta. No Fecho, cumpra a promessa com uma resposta sustentada pela pesquisa. "
            "Na revisão, confira a primeira frase, a relação da abertura com a tese e a resolução "
            "no Fecho. Evite promessas exageradas e suspense artificial."
        ),
    ),
)


# As instruções dos fluxos foram escritas para as nove seções do longo. Um
# formato com outra arquitetura traz aqui o próprio texto de cada fluxo
# embutido e o aviso que adapta um fluxo personalizado. Formato ausente da
# tabela recebe as instruções como estão (o longo: prompts byte a byte iguais).
@dataclass(frozen=True)
class _InstrucoesFormato:
    adaptar: str
    promessa_do_titulo: str | None
    fluxos: dict[str, str] = field(default_factory=dict)


PROMESSA_DO_TITULO = (
    "Confirme a promessa do título nos primeiros 30 segundos estimados "
    "de narração. O espectador já deve reconhecer a tensão e a pergunta central."
)

_POR_FORMATO: dict[str, _InstrucoesFormato] = {
    "short": _InstrucoesFormato(
        adaptar=(
            "Adapte estas diretrizes às três partes do Short (Gancho, Nucleo, Fecho); "
            "ignore menções a seções que não existem nele."
        ),
        promessa_do_titulo=(
            "Confirme a promessa do título já no Gancho: na primeira frase o espectador "
            "deve reconhecer a tensão e a pergunta central."
        ),
        fluxos={
            "comentarios": (
                "Planeje um dilema concreto com duas reações plausíveis, numa ideia só. "
                "No Gancho, exponha o dilema logo na primeira frase. No Nucleo, mostre o que "
                "está em jogo em cada reação, sustentado pela passagem. O Fecho termina com uma "
                "única pergunta específica, que o espectador possa responder com uma escolha ou "
                "um exemplo; nada de convite genérico como \"comente\". Evite pedidos de "
                "palavras-chave e polêmica fabricada. Na revisão, confira se a pergunta do Fecho "
                "decorre da tese e se pode ser respondida com uma escolha ou um exemplo."
            ),
            "gancho-inicial": (
                "Planeje uma cena em andamento, uma decisão difícil ou uma contradição específica. "
                "No Gancho, a primeira frase falada já expõe a tensão, sem saudação nem preâmbulo, "
                "e deixa clara a pergunta que o Short responde. No Nucleo, entregue a resposta "
                "sustentada pela pesquisa. O Fecho cumpre a promessa do Gancho. Na revisão, confira "
                "a primeira frase, a relação do Gancho com a tese e se o Fecho cumpre a promessa. "
                "Evite promessas exageradas e suspense artificial."
            ),
        },
    ),
}


def instrucoes_do_fluxo(fluxo: FluxoGeracao | None, perfil: PerfilFormato) -> str | None:
    """Instruções do fluxo escritas para a arquitetura do perfil.

    Longo: `fluxo.instrucoes` como está. Outro formato: o texto próprio do
    fluxo embutido, ou o fluxo personalizado com o aviso de adaptação na frente.
    """
    if fluxo is None or not fluxo.instrucoes:
        return None
    formato = _POR_FORMATO.get(perfil.formato)
    if formato is None:
        return fluxo.instrucoes
    proprio = formato.fluxos.get(fluxo.id)
    if proprio is not None:
        return proprio
    return f"{formato.adaptar}\n\n{fluxo.instrucoes}"


def promessa_do_titulo(perfil: PerfilFormato) -> str | None:
    """Lembrete do fluxo `gancho-inicial` quando há título já decidido."""
    formato = _POR_FORMATO.get(perfil.formato)
    return PROMESSA_DO_TITULO if formato is None else formato.promessa_do_titulo
