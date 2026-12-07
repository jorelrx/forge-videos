from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from forge.domain.mente_canal import EstadoMente
from forge.infrastructure.config import Settings
from forge.repositories.mente_canal import MenteRepository
from forge.services.agenda_mente_canal import (
    AgendadorMente,
    ciclos_devidos,
    proximo_ciclo,
    tipo_do_ciclo,
)

SP = ZoneInfo("America/Sao_Paulo")


def _estado(**kw) -> EstadoMente:
    base = dict(canal_id="UC1", dono="p", ativa=True, pausada=False, ultimo_ciclo_diario=None)
    base.update(kw)
    return EstadoMente(**base)


@pytest.fixture
def settings():
    return Settings(_env_file=None, anthropic_api_key="k-teste", mente_canal_hora_ciclo=6)


def test_devido_depois_da_hora_e_uma_vez_por_dia():
    e = _estado()
    assert ciclos_devidos([e], datetime(2026, 11, 26, 8, 59, tzinfo=UTC), hora=6, fuso=SP) == []
    assert ciclos_devidos([e], datetime(2026, 11, 26, 9, 0, tzinfo=UTC), hora=6, fuso=SP) == ["UC1"]
    feito = e.model_copy(update={"ultimo_ciclo_diario": date(2026, 11, 26)})
    assert ciclos_devidos([feito], datetime(2026, 11, 26, 20, 0, tzinfo=UTC), hora=6, fuso=SP) == []


def test_dia_perdido_nao_e_recuperado():
    e = _estado(ultimo_ciclo_diario=date(2026, 11, 24))
    agora = datetime(2026, 11, 26, 13, 0, tzinfo=UTC)  # 10:00 local
    assert ciclos_devidos([e], agora, hora=6, fuso=SP) == ["UC1"]


def test_inativa_ou_pausada_nao_devida():
    agora = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)
    assert ciclos_devidos([_estado(ativa=False)], agora, hora=6, fuso=SP) == []
    assert ciclos_devidos([_estado(pausada=True)], agora, hora=6, fuso=SP) == []
    assert proximo_ciclo(_estado(ativa=False), agora, hora=6, fuso=SP) is None
    assert proximo_ciclo(_estado(pausada=True), agora, hora=6, fuso=SP) is None


def test_proximo_ciclo():
    agora = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)  # 09:00 local
    feito = _estado(ultimo_ciclo_diario=date(2026, 11, 26))
    assert proximo_ciclo(feito, agora, hora=6, fuso=SP) == datetime(2026, 11, 27, 6, 0, tzinfo=SP)
    cedo = datetime(2026, 11, 26, 5, 0, tzinfo=UTC)  # 02:00 local
    assert proximo_ciclo(_estado(), cedo, hora=6, fuso=SP) == datetime(2026, 11, 26, 6, 0, tzinfo=SP)


def test_fuso_invalido_falha_na_construcao(db):
    s = Settings(_env_file=None, anthropic_api_key="k", mente_canal_fuso="Nao/Existe")
    with pytest.raises(Exception):
        AgendadorMente(s, db=db)


def test_rodar_uma_vez_marca_antes_e_nao_repete(db, settings):
    repo = MenteRepository(db)
    repo.ativar("UC1", "p")
    chamadas = []

    def executar(db_, s, canal, sessao_id, **kw):
        chamadas.append((canal, sessao_id))
        raise RuntimeError("falhou")

    ag = AgendadorMente(settings, db=db, executar=executar)
    agora = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)
    assert ag.rodar_uma_vez(agora) == ["UC1"]
    assert repo.estado("UC1").ultimo_ciclo_diario == date(2026, 11, 26)
    assert ag.rodar_uma_vez(agora) == []
    assert len(chamadas) == 1


def test_agendador_usa_as_settings_efetivas(db, settings):
    from types import SimpleNamespace

    repo = MenteRepository(db)
    repo.ativar("UC1", "p")
    efetivas = settings.model_copy(update={"mente_canal_provider": "openai", "mente_canal_model": "gpt-x",
                                           "openai_api_key": "k", "mente_canal_preco_entrada_usd_mtok": 1.0,
                                           "mente_canal_preco_saida_usd_mtok": 2.0})
    vistas = []

    def executar(db_, s, canal, sessao_id, **kw):
        vistas.append(s.mente_canal_provider)

    modelos = SimpleNamespace(settings=lambda: efetivas)
    ag = AgendadorMente(settings, db=db, executar=executar, modelos=modelos)
    assert ag.rodar_uma_vez(datetime(2026, 11, 26, 12, 0, tzinfo=UTC)) == ["UC1"]
    assert vistas == ["openai"]


def test_recusas_nao_interrompem_os_demais(db, settings):
    repo = MenteRepository(db)
    repo.ativar("UC1", "p")
    repo.ativar("UC2", "p")
    # UC1 ocupada: sessão em andamento
    repo.abrir_sessao("UC1", "ciclo_manual", None, "m")
    chamadas = []
    ag = AgendadorMente(
        settings, db=db, executar=lambda d, s, canal, sid, **kw: chamadas.append(canal)
    )
    disparados = ag.rodar_uma_vez(datetime(2026, 11, 26, 12, 0, tzinfo=UTC))
    assert chamadas == ["UC2"]
    assert disparados == ["UC2"]
    assert repo.estado("UC1").ultimo_ciclo_diario == date(2026, 11, 26)


def test_parar_encerra_a_thread(db, settings):
    ag = AgendadorMente(settings, db=db, intervalo=0.01)
    assert ag.daemon
    ag.start()
    ag.parar()
    ag.join(timeout=2)
    assert not ag.is_alive()


def _dois_canais(db):
    repo = MenteRepository(db)
    repo.ativar("UC1", "p")
    repo.ativar("UC2", "p")
    return repo


AGORA = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


def test_excecao_inesperada_no_preparo_nao_aborta_o_tick(db, settings, monkeypatch):
    _dois_canais(db)
    from forge.services import agenda_mente_canal as mod

    original = mod.preparar_ciclo

    def preparar(repo, s, canal, tipo, conta):
        if canal == "UC1":
            raise RuntimeError("banco travado")
        return original(repo, s, canal, tipo, conta)

    monkeypatch.setattr(mod, "preparar_ciclo", preparar)
    chamadas = []
    ag = AgendadorMente(settings, db=db, executar=lambda d, s, c, sid, **kw: chamadas.append(c))
    assert ag.rodar_uma_vez(AGORA) == ["UC2"]
    assert chamadas == ["UC2"]


def test_excecao_ao_marcar_nao_aborta_o_tick(db, settings, monkeypatch):
    repo = _dois_canais(db)
    original = MenteRepository.marcar_ciclo_diario

    def marcar(self, canal, dia):
        if canal == "UC1":
            raise RuntimeError("locked")
        return original(self, canal, dia)

    monkeypatch.setattr(MenteRepository, "marcar_ciclo_diario", marcar)
    chamadas = []
    ag = AgendadorMente(settings, db=db, executar=lambda d, s, c, sid, **kw: chamadas.append(c))
    assert ag.rodar_uma_vez(AGORA) == ["UC2"]
    assert chamadas == ["UC2"]
    assert repo.estado("UC2").ultimo_ciclo_diario == date(2026, 11, 26)


def test_value_error_do_preparo_segue_para_o_proximo(db, settings, monkeypatch):
    _dois_canais(db)
    from forge.services import agenda_mente_canal as mod

    original = mod.preparar_ciclo

    def preparar(repo, s, canal, tipo, conta):
        if canal == "UC1":
            raise ValueError("modelo mal configurado")
        return original(repo, s, canal, tipo, conta)

    monkeypatch.setattr(mod, "preparar_ciclo", preparar)
    chamadas = []
    ag = AgendadorMente(settings, db=db, executar=lambda d, s, c, sid, **kw: chamadas.append(c))
    assert ag.rodar_uma_vez(AGORA) == ["UC2"]


def test_domingo_roda_semanal_e_resto_diario():
    assert tipo_do_ciclo(date(2026, 11, 29), dia_semanal=6) == "ciclo_semanal"
    assert tipo_do_ciclo(date(2026, 11, 30), dia_semanal=6) == "ciclo_diario"


def test_agendador_abre_sessao_semanal_no_dia(db, settings):
    repo = MenteRepository(db)
    repo.ativar("UC1", "p")
    chamadas = []
    ag = AgendadorMente(
        settings,
        db=db,
        executar=lambda d, s, canal, sid, **kw: chamadas.append((canal, sid)),
    )
    agora = datetime(2026, 11, 29, 9, 5, tzinfo=UTC)  # domingo 06:05 local
    assert ag.rodar_uma_vez(agora) == ["UC1"]
    sessao = repo.sessao("UC1", chamadas[0][1])
    assert sessao["tipo"] == "ciclo_semanal"
    assert repo.estado("UC1").ultimo_ciclo_diario == date(2026, 11, 29)
    assert ag.rodar_uma_vez(agora) == []
    assert len(chamadas) == 1


def test_prompt_semanal_existe():
    from forge.prompts.loader import load_prompt

    assert load_prompt("mente_canal_ciclo_semanal").strip()


def test_sistema_trata_json_do_ciclo_como_dado():
    from forge.prompts.loader import load_prompt

    assert "bloco JSON anexado ao pedido do ciclo" in load_prompt("mente_canal_sistema")
