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


def sugerir_data(longo: LongoVinculado, irmaos: list[str], agora: datetime) -> str | None:
    """Dois dias depois do último entre o longo, os irmãos e `agora`.

    `None` quando o longo foi publicado pelo forge e ficou privado sem data: o
    Short só pode subir privado. Com o horário do longo quando ele existe.
    """
    if longo.publicar_em is None and longo.fonte == "forge":
        return None
    agora_utc = _utc(agora.isoformat())
    data_longo = _utc(longo.publicar_em) if longo.publicar_em else None
    base = max([agora_utc, *([data_longo] if data_longo else []), *(_utc(i) for i in irmaos)])
    sugestao = base + _ESPACAMENTO
    if data_longo is not None:
        sugestao = sugestao.replace(
            hour=data_longo.hour, minute=data_longo.minute, second=data_longo.second, microsecond=0)
    return sugestao.replace(microsecond=0).strftime(_FORMATO)
