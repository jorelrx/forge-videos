"""Data sugerida para o Short derivado: depois do longo e dos irmãos."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from forge.services.origem_short import LongoVinculado

_FORMATO = "%Y-%m-%dT%H:%M:%SZ"
_ESPACAMENTO = timedelta(days=2)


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
