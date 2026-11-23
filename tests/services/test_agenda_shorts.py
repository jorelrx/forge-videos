from datetime import datetime, timezone

from forge.services.agenda_shorts import sugerir_data
from forge.services.origem_short import LongoVinculado

AGORA = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)


def _longo(publicar_em=None, fonte="forge"):
    return LongoVinculado(video_id="abcdefghijk", fonte=fonte, publicar_em=publicar_em)


def test_sugestao_dois_dias_depois_do_longo():
    longo = _longo("2026-11-25T18:00:00Z")
    assert sugerir_data(longo, [], AGORA) == "2026-11-27T18:00:00Z"


def test_sugestao_depois_do_ultimo_irmao():
    longo = _longo("2026-11-25T18:00:00Z")
    irmaos = ["2026-11-27T18:00:00Z", "2026-11-29T18:00:00Z"]
    sugestao = sugerir_data(longo, irmaos, AGORA)
    assert sugestao == "2026-12-01T18:00:00Z"
    assert sugestao[:10] not in {i[:10] for i in irmaos}


def test_sugestao_longo_privado_sem_data_parte_de_agora():
    assert sugerir_data(_longo(None), [], AGORA) == "2026-11-22T12:00:00Z"


def test_sugestao_nao_fica_a_menos_de_dois_dias_do_longo():
    longo = _longo("2026-12-05T23:00:00Z")
    irmaos = ["2026-12-05T23:00:00Z"]
    assert sugerir_data(longo, [], AGORA) == "2026-12-07T23:00:00Z"
    longo = _longo("2026-12-05T08:00:00Z")
    # horário do longo (08:00) cairia antes de base+2d só se a base tivesse hora maior
    assert sugerir_data(longo, ["2026-12-05T20:00:00Z"], AGORA) == "2026-12-07T20:00:00Z"
    assert irmaos


def test_sugestao_longo_manual_sem_data_parte_de_agora():
    assert sugerir_data(_longo(None, fonte="manual"), [], AGORA) == "2026-11-22T12:00:00Z"


def test_sugestao_nunca_antes_de_agora():
    longo = _longo("2026-11-01T18:00:00Z")
    assert sugerir_data(longo, [], AGORA) == "2026-11-22T18:00:00Z"


def test_sugestao_aceita_offset_e_devolve_utc():
    longo = _longo("2026-11-25T15:00:00-03:00")
    assert sugerir_data(longo, [], AGORA) == "2026-11-27T18:00:00Z"
