"""Agenda de publicação da Mente: o plano de datas, quem está liberado e o código de cada falha. Puro, sem I/O."""
from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from forge.domain.mente_canal_plano import EstadoDecisao, cabe_no_limite_semanal

HORIZONTE_DIAS = 60
# Distância mínima entre Shorts da mesma origem (e do longo), a mesma de `sugerir_data`.
ESPACAMENTO_SHORTS = timedelta(days=2)

# Falhas que só o criador resolve: vão para "Precisa de você". As demais esperam em silêncio ou se repetem.
CODIGOS_DO_CRIADOR: frozenset[str] = frozenset({
    "reconectar", "cota_youtube", "titulo_invalido", "publicacao_recusada", "ordem_do_short", "retomar_envio",
})

_FALHAS: dict[str, str] = {
    "youtube_auth": "reconectar",
    "youtube_channel_unknown": "reconectar",
    "youtube_quota": "cota_youtube",
    "publication_refused": "publicacao_recusada",
}


@dataclass(frozen=True)
class CandidatoAgenda:
    run_id: str
    formato: Literal["longo", "short"]
    criada_em: datetime
    titulo: str
    derivado: bool = False
    sugestao: datetime | None = None
    # Longo de origem do Short derivado: irmãos planejados na mesma passada ficam espaçados.
    origem_run_id: str | None = None


@dataclass(frozen=True)
class ItemAgenda:
    run_id: str
    formato: str
    titulo: str
    publicar_em: datetime | None
    motivo: str | None = None


def _no_dia(dia: date, hora: int, fuso: ZoneInfo) -> datetime:
    return datetime.combine(dia, time(hora), tzinfo=fuso)


def planejar_agenda(
    candidatos: Sequence[CandidatoAgenda], *, dias_com_longo: Collection[date], datas: Sequence[datetime],
    agora: datetime, hora: int, fuso: ZoneInfo, antecedencia: timedelta, limite: int,
) -> list[ItemAgenda]:
    """Uma data por candidato: longos um por dia a partir da `hora` local, depois os Shorts derivados.

    Cada data escolhida entra nas datas contadas pelo limite semanal antes da próxima candidata.
    """
    cedo = agora + antecedencia
    ocupados = set(dias_com_longo)
    usadas = list(datas)
    chave = lambda c: (c.criada_em, c.run_id)  # noqa: E731
    longos = sorted((c for c in candidatos if c.formato == "longo"), key=chave)
    shorts = sorted((c for c in candidatos if c.formato != "longo"), key=chave)
    itens: list[ItemAgenda] = []

    def sem_vaga(c: CandidatoAgenda) -> ItemAgenda:
        return ItemAgenda(c.run_id, c.formato, c.titulo, None, "sem_vaga")

    for c in longos:
        escolhida = None
        primeiro = agora.astimezone(fuso).date()
        for i in range(HORIZONTE_DIAS + 1):
            dia = primeiro + timedelta(days=i)
            quando = _no_dia(dia, hora, fuso)
            if quando < cedo or dia in ocupados:
                continue
            if cabe_no_limite_semanal(usadas, quando, limite):
                escolhida = (dia, quando)
                break
        if escolhida is None:
            itens.append(sem_vaga(c))
            continue
        ocupados.add(escolhida[0])
        usadas.append(escolhida[1].astimezone(UTC))
        itens.append(ItemAgenda(c.run_id, c.formato, c.titulo, escolhida[1]))

    # Última data planejada por origem: a sugestão de cada Short só conhece os irmãos já
    # publicados, então os liberados juntos sairiam todos na mesma hora.
    irmaos: dict[str, datetime] = {}
    for c in shorts:
        if not c.derivado:
            itens.append(ItemAgenda(c.run_id, c.formato, c.titulo, None, "short_sem_origem"))
            continue
        if c.sugestao is None:
            itens.append(ItemAgenda(c.run_id, c.formato, c.titulo, None, "video_do_longo"))
            continue
        inicio = max(c.sugestao, cedo)
        if c.origem_run_id is not None and c.origem_run_id in irmaos:
            inicio = max(inicio, irmaos[c.origem_run_id] + ESPACAMENTO_SHORTS)
        inicio = inicio.astimezone(fuso)
        escolhida = None
        for i in range(HORIZONTE_DIAS + 1):
            quando = datetime.combine(inicio.date() + timedelta(days=i), inicio.timetz().replace(tzinfo=None),
                                      tzinfo=fuso)
            if cabe_no_limite_semanal(usadas, quando, limite):
                escolhida = quando
                break
        if escolhida is None:
            itens.append(sem_vaga(c))
            continue
        usadas.append(escolhida.astimezone(UTC))
        if c.origem_run_id is not None:
            irmaos[c.origem_run_id] = max(escolhida, irmaos.get(c.origem_run_id, escolhida))
        itens.append(ItemAgenda(c.run_id, c.formato, c.titulo, escolhida))
    return itens


def liberada_para_publicar(estado_fluxo: str, estado_decisao: EstadoDecisao | None) -> bool:
    """Decisão `video` recusada barra; fluxo aprovado ou decisão aprovada libera."""
    if estado_decisao == "recusada":
        return False
    return estado_fluxo == "aprovado" or estado_decisao == "aprovada"


def codigo_da_falha(erro_codigo: str | None, *, com_upload: bool) -> str:
    """O código de recusa de uma publicação que falhou; com upload iniciado só se retoma."""
    if com_upload:
        return "retomar_envio"
    return _FALHAS.get(erro_codigo or "", "youtube_erro")


def em_espera(tentada_em: datetime | None, agora: datetime, espera: timedelta) -> bool:
    return tentada_em is not None and agora - tentada_em < espera
