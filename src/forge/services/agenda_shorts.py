"""Data sugerida para o Short derivado: depois do longo e dos irmãos."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from forge.domain.mente_canal_agenda import ESPACAMENTO_SHORTS as _ESPACAMENTO
from forge.services.origem_short import LongoVinculado
from forge.services.publicacao import ler_estado

if TYPE_CHECKING:
    from forge.repositories.shorts import ShortsRepository

_FORMATO = "%Y-%m-%dT%H:%M:%SZ"


def _utc(texto: str) -> datetime:
    data = datetime.fromisoformat(texto)
    if data.tzinfo is None:
        return data.replace(tzinfo=timezone.utc)
    return data.astimezone(timezone.utc)


def sugerir_data(longo: LongoVinculado, irmaos: list[str], agora: datetime) -> str:
    """Dois dias depois do último entre o longo, os irmãos e `agora`.

    Sempre sugere: o dono costuma liberar o longo à mão e o forge não fica
    sabendo; quem decide é a conferência no YouTube, na hora do envio. Mantém o
    horário do longo só quando isso não fica a menos de dois dias da base.
    """
    agora_utc = _utc(agora.isoformat())
    data_longo = _utc(longo.publicar_em) if longo.publicar_em else None
    base = max([agora_utc, *([data_longo] if data_longo else []), *(_utc(i) for i in irmaos)])
    minimo = (base + _ESPACAMENTO).replace(microsecond=0)
    sugestao = minimo
    if data_longo is not None:
        com_horario = minimo.replace(
            hour=data_longo.hour, minute=data_longo.minute, second=data_longo.second)
        sugestao = com_horario if com_horario >= minimo else minimo
    return sugestao.strftime(_FORMATO)


def irmaos_publicados(shorts: ShortsRepository, run_dir: Path, origem_run_id: str) -> list[str]:
    """`publicar_em` já gravado dos outros Shorts aprovados da mesma origem."""
    run_dir = Path(run_dir)
    raiz = run_dir.parent
    datas: list[str] = []
    for lote in shorts.listar(origem_run_id):
        for proposta in lote.propostas:
            if proposta.status != "aprovada" or not proposta.short_run_id:
                continue
            if proposta.short_run_id == run_dir.name:
                continue
            irmao = ler_estado(raiz / proposta.short_run_id)
            if irmao is not None and irmao.video_id and irmao.publicar_em:
                datas.append(irmao.publicar_em)
    return datas
