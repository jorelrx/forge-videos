from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from forge.domain.mente_canal import EstadoMente
from forge.domain.mente_canal_agenda import (
    CODIGOS_DO_CRIADOR, HORIZONTE_DIAS, CandidatoAgenda, codigo_da_falha, em_espera, liberada_para_publicar,
    planejar_agenda,
)
from forge.infrastructure.config import Settings

FUSO = ZoneInfo("America/Sao_Paulo")
ANT = timedelta(hours=12)


def _longo(n, dia=1):
    return CandidatoAgenda(f"r{n}", "longo", datetime(2026, 12, dia, n, tzinfo=UTC), f"T{n}")


def test_longos_um_por_dia_do_mais_antigo_as_18():
    agora = datetime(2026, 12, 7, 9, 0, tzinfo=FUSO)  # 21:00 já passou da antecedência para hoje
    itens = planejar_agenda([_longo(2), _longo(1)], dias_com_longo=set(), datas=[], agora=agora,
                            hora=18, fuso=FUSO, antecedencia=ANT, limite=14)
    assert [(i.run_id, i.publicar_em) for i in itens] == [
        ("r1", datetime(2026, 12, 8, 18, tzinfo=FUSO)), ("r2", datetime(2026, 12, 9, 18, tzinfo=FUSO))]


def test_fronteira_da_antecedencia():
    kw = dict(dias_com_longo=set(), datas=[], hora=18, fuso=FUSO, antecedencia=ANT, limite=14)
    assert planejar_agenda([_longo(1)], agora=datetime(2026, 12, 7, 6, 0, tzinfo=FUSO), **kw)[0].publicar_em \
        == datetime(2026, 12, 7, 18, tzinfo=FUSO)
    assert planejar_agenda([_longo(1)], agora=datetime(2026, 12, 7, 6, 1, tzinfo=FUSO), **kw)[0].publicar_em \
        == datetime(2026, 12, 8, 18, tzinfo=FUSO)


def test_pula_dia_com_longo_e_dia_sem_vaga_no_limite():
    agora = datetime(2026, 12, 7, 0, 0, tzinfo=FUSO)
    datas = [datetime(2026, 12, 9, 10, tzinfo=FUSO)]  # limite 1: nenhuma data a menos de 7 dias dela cabe
    itens = planejar_agenda([_longo(1)], dias_com_longo={date(2026, 12, 7)}, datas=datas, agora=agora,
                            hora=18, fuso=FUSO, antecedencia=ANT, limite=1)
    assert itens[0].publicar_em == datetime(2026, 12, 16, 18, tzinfo=FUSO)


def test_limite_zero_e_horizonte_dao_sem_vaga():
    itens = planejar_agenda([_longo(1)], dias_com_longo=set(), datas=[], agora=datetime(2026, 12, 7, tzinfo=FUSO),
                            hora=18, fuso=FUSO, antecedencia=ANT, limite=0)
    assert itens[0].publicar_em is None and itens[0].motivo == "sem_vaga"
    ocupados = {date(2026, 12, 7) + timedelta(days=i) for i in range(HORIZONTE_DIAS + 2)}
    itens = planejar_agenda([_longo(1)], dias_com_longo=ocupados, datas=[], agora=datetime(2026, 12, 7, tzinfo=FUSO),
                            hora=18, fuso=FUSO, antecedencia=ANT, limite=14)
    assert itens[0].publicar_em is None and itens[0].motivo == "sem_vaga"


def test_short_usa_a_sugestao_e_espera_o_longo():
    sug = datetime(2026, 12, 10, 21, 0, tzinfo=UTC)
    com = CandidatoAgenda("s1", "short", datetime(2026, 12, 2, tzinfo=UTC), "S", derivado=True, sugestao=sug)
    sem = CandidatoAgenda("s2", "short", datetime(2026, 12, 3, tzinfo=UTC), "S", derivado=True)
    itens = planejar_agenda([sem, com, _longo(1)], dias_com_longo=set(), datas=[],
                            agora=datetime(2026, 12, 7, tzinfo=FUSO), hora=18, fuso=FUSO, antecedencia=ANT, limite=14)
    assert [i.run_id for i in itens] == ["r1", "s1", "s2"]
    assert itens[1].publicar_em == sug
    assert itens[2].publicar_em is None and itens[2].motivo == "video_do_longo"


def test_short_avanca_um_dia_quando_o_limite_nao_deixa():
    sug = datetime(2026, 12, 10, 21, 0, tzinfo=UTC)
    c = CandidatoAgenda("s1", "short", datetime(2026, 12, 2, tzinfo=UTC), "S", derivado=True, sugestao=sug)
    itens = planejar_agenda([c], dias_com_longo=set(), datas=[sug - timedelta(hours=1)],
                            agora=datetime(2026, 12, 7, tzinfo=FUSO), hora=18, fuso=FUSO, antecedencia=ANT, limite=1)
    assert itens[0].publicar_em == datetime(2026, 12, 17, 21, 0, tzinfo=UTC)


def test_short_sem_origem_nao_e_agendado_e_sugestao_vencida_parte_da_antecedencia():
    agora = datetime(2026, 12, 7, 9, tzinfo=FUSO)
    kw = dict(dias_com_longo=set(), datas=[], agora=agora, hora=18, fuso=FUSO, antecedencia=ANT, limite=14)
    solto = CandidatoAgenda("s1", "short", datetime(2026, 12, 2, tzinfo=UTC), "S")
    velho = CandidatoAgenda("s2", "short", datetime(2026, 12, 3, tzinfo=UTC), "S", derivado=True,
                            sugestao=datetime(2026, 12, 1, tzinfo=UTC))
    a, b = planejar_agenda([solto, velho], **kw)
    assert a.publicar_em is None and a.motivo == "short_sem_origem"
    assert b.publicar_em == agora + ANT


def test_shorts_irmaos_ficam_dois_dias_separados():
    sug = datetime(2026, 12, 10, 21, 0, tzinfo=UTC)
    a = CandidatoAgenda("s1", "short", datetime(2026, 12, 2, tzinfo=UTC), "S", derivado=True, sugestao=sug,
                        origem_run_id="L")
    b = CandidatoAgenda("s2", "short", datetime(2026, 12, 3, tzinfo=UTC), "S", derivado=True, sugestao=sug,
                        origem_run_id="L")
    c = CandidatoAgenda("s3", "short", datetime(2026, 12, 4, tzinfo=UTC), "S", derivado=True, sugestao=sug,
                        origem_run_id="L")
    outro = CandidatoAgenda("o1", "short", datetime(2026, 12, 5, tzinfo=UTC), "S", derivado=True, sugestao=sug,
                            origem_run_id="M")
    itens = planejar_agenda([c, outro, b, a], dias_com_longo=set(), datas=[],
                            agora=datetime(2026, 12, 7, tzinfo=FUSO), hora=18, fuso=FUSO, antecedencia=ANT, limite=14)
    quando = {i.run_id: i.publicar_em for i in itens}
    assert quando["s1"] == sug
    assert quando["s2"] == sug + timedelta(days=2)
    assert quando["s3"] == sug + timedelta(days=4)
    assert quando["o1"] == sug  # outra origem não espera


def test_limite_compara_instantes_na_troca_de_horario():
    ny = ZoneInfo("America/New_York")  # 01/11/2026: os relógios atrasam uma hora
    datas = [datetime(2026, 10, 28, 18, 30, tzinfo=ny)]  # limite 1: a próxima só 7 dias depois, em instantes
    itens = planejar_agenda([_longo(1)], dias_com_longo={date(2026, 10, 28)}, datas=datas,
                            agora=datetime(2026, 10, 28, 1, tzinfo=ny), hora=18, fuso=ny,
                            antecedencia=timedelta(hours=1), limite=1)
    assert itens[0].publicar_em == datetime(2026, 11, 4, 18, tzinfo=ny)


def test_horario_local_no_dia_de_troca_de_horario():
    ny = ZoneInfo("America/New_York")  # 14/03/2027: os relógios adiantam às 02:00
    itens = planejar_agenda([_longo(1)], dias_com_longo=set(), datas=[], agora=datetime(2027, 3, 14, 12, tzinfo=ny),
                            hora=18, fuso=ny, antecedencia=timedelta(hours=1), limite=14)
    quando = itens[0].publicar_em.astimezone(ny)
    assert (quando.date(), quando.hour) == (date(2027, 3, 14), 18) and quando.utcoffset() == timedelta(hours=-4)


def test_liberada():
    assert liberada_para_publicar("aprovado", None) and liberada_para_publicar("experimental", "aprovada")
    assert not liberada_para_publicar("experimental", "pendente")
    assert not liberada_para_publicar("aprovado", "recusada")


def test_codigo_da_falha():
    assert codigo_da_falha("youtube_auth", com_upload=False) == "reconectar"
    assert codigo_da_falha("youtube_quota", com_upload=False) == "cota_youtube"
    assert codigo_da_falha("publication_refused", com_upload=False) == "publicacao_recusada"
    assert codigo_da_falha("algo", com_upload=False) == "youtube_erro"
    assert codigo_da_falha(None, com_upload=False) == "youtube_erro"
    assert codigo_da_falha("youtube_quota", com_upload=True) == "retomar_envio"
    assert "retomar_envio" in CODIGOS_DO_CRIADOR and "youtube_erro" not in CODIGOS_DO_CRIADOR


def test_em_espera():
    agora = datetime(2026, 12, 7, 12, tzinfo=UTC)
    h = timedelta(hours=1)
    assert not em_espera(None, agora, h)
    assert em_espera(agora - timedelta(minutes=59), agora, h)
    assert not em_espera(agora - h, agora, h)


def test_configuracao_padrao():
    s = Settings(_env_file=None)
    assert s.mente_canal_hora_publicacao == 18 and s.mente_canal_agenda_espera_min == 60
    with pytest.raises(ValidationError):
        Settings(_env_file=None, mente_canal_hora_publicacao=24)


def test_estado_da_mente_nasce_com_a_agenda_desligada():
    assert EstadoMente(canal_id="c", dono="d", ativa=True, pausada=False).agenda_ligada is False
