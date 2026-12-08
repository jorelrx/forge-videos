"""Plano e execução da Mente: fila de decisões, limites semanais e entradas das ferramentas."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from forge.domain.board_criativo import Curto, Obrigatorio, Pauta, Texto
from forge.domain.fluxo_geracao import FluxoId
from forge.domain.mente_canal_indicacoes import FinalidadeVerificacao, IdIndicacao
from forge.domain.mente_canal_variedade import EixoPauta, OrigemPauta

TipoDecisao = Literal["video", "promocao", "run_reprovada"]
EstadoDecisao = Literal["pendente", "aprovada", "recusada", "dispensada"]
AcaoDecisao = Literal["aprovar", "recusar", "dispensar"]

_TRANSICOES: dict[tuple[TipoDecisao, AcaoDecisao], EstadoDecisao] = {
    ("video", "aprovar"): "aprovada",
    ("video", "recusar"): "recusada",
    ("promocao", "aprovar"): "aprovada",
    ("promocao", "recusar"): "recusada",
    ("run_reprovada", "dispensar"): "dispensada",
}

SEMANA = timedelta(days=7)
# Origens de Short derivado: longos da Mente concluídos nos últimos dias.
DIAS_ORIGEM_SHORT = 14


class DecisaoInvalida(ValueError):
    """Ação que a decisão não aceita no estado ou no tipo em que está."""


def resolver(tipo: TipoDecisao, atual: EstadoDecisao, acao: AcaoDecisao) -> EstadoDecisao:
    if atual != "pendente":
        raise DecisaoInvalida(f"decisão já resolvida ({atual})")
    try:
        return _TRANSICOES[(tipo, acao)]
    except KeyError:
        raise DecisaoInvalida(f"ação '{acao}' não vale para '{tipo}'") from None


def cabe_no_limite_semanal(datas: list[datetime], nova: datetime, limite: int) -> bool:
    """Nenhuma janela de 7 dias que contém `nova` pode passar de `limite` datas, contando-a."""
    if limite <= 0:
        return False
    # Em instantes UTC: com o mesmo `ZoneInfo` dos dois lados, Python compara e subtrai pelo
    # relógio de parede, e a janela erraria uma hora na troca de horário.
    nova = nova.astimezone(UTC)
    datas = [d.astimezone(UTC) for d in datas]
    inicios = [nova] + [d for d in datas if nova - SEMANA < d <= nova]
    for inicio in inicios:
        fim = inicio + SEMANA
        dentro = sum(1 for d in datas if inicio <= d < fim) + 1
        if dentro > limite:
            return False
    return True


class NovaPautaMente(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fluxo_id: FluxoId
    titulo: Curto = ""
    tema: Obrigatorio
    pergunta: Texto = ""
    recorte: Texto = ""
    promessa: Obrigatorio
    abertura: Texto = ""
    blocos: list[Obrigatorio] = Field(min_length=1, max_length=12)
    desfecho: Texto = ""
    perguntas_pesquisa: list[Curto] = Field(default_factory=list, max_length=8)
    referencias: list[Curto] = Field(default_factory=list, max_length=10)
    justificativa: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    licoes: list[int] = Field(default_factory=list, max_length=10)
    # A indicação do quadro que este vídeo consome; a origem passa a ser a dela.
    indicacao_id: IdIndicacao | None = None
    # De onde veio a pauta quando não há indicação (a reserva, ou o criador na conversa); fica no
    # snapshot da run (`variedade.origem`), não na pauta.
    origem: OrigemPauta | None = None

    @model_validator(mode="after")
    def _indicacao_ou_origem(self) -> NovaPautaMente:
        if self.indicacao_id is None and self.origem is None:
            raise ValueError("informe indicacao_id (a pauta do quadro) ou origem")
        return self

    def pauta(self) -> Pauta:
        return Pauta(**self.model_dump(exclude={"fluxo_id", "justificativa", "licoes", "origem", "indicacao_id"}))


class AgendarPublicacao(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")]
    publicar_em: AwareDatetime
    titulo: int | None = Field(default=None, ge=1, le=10)


class PropostaPromocao(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fluxo_id: FluxoId
    versao: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{12}$")]
    argumento: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class VerificarTema(BaseModel):
    """Consulta ao acervo que a Mente faz antes de gerar um vídeo sobre `tema`."""

    model_config = ConfigDict(extra="forbid")

    tema: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    # O eixo que a Mente acha que é; só vale quando o juiz de novidade falha.
    eixo: EixoPauta
    titulo: Curto = ""
    promessa: Texto = ""
    consultas: list[
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]
    ] = Field(min_length=1, max_length=5)
    # "indicar": só o mesmo assunto recusa (rodízio e família viram informação); o Estudos e o
    # Analista sempre indicam, seja qual for este campo.
    finalidade: FinalidadeVerificacao = "gerar"
    # Reverifica uma indicação aberta do quadro: o resultado fica gravado nela.
    indicacao_id: IdIndicacao | None = None
