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


class _FilaFalsa:
    """Executor da fila falso: só registra quem foi acordado."""

    def __init__(self, erro: Exception | None = None) -> None:
        self.acordados: list[str] = []
        self.erro = erro

    def acordar(self, canal: str) -> None:
        self.acordados.append(canal)
        if self.erro is not None:
            raise self.erro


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
    fila = _FilaFalsa(erro=RuntimeError("falhou"))
    ag = AgendadorMente(settings, db=db, fila=fila)
    agora = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)
    assert ag.rodar_uma_vez(agora) == ["UC1"]
    assert repo.estado("UC1").ultimo_ciclo_diario == date(2026, 11, 26)
    assert ag.rodar_uma_vez(agora) == []
    assert fila.acordados == ["UC1"]


def test_tique_nao_executa_sessao(db, settings):
    repo = _dois_canais(db)
    fila = _FilaFalsa()
    ag = AgendadorMente(settings, db=db, fila=fila)
    assert ag.rodar_uma_vez(AGORA) == ["UC1", "UC2"]
    assert fila.acordados == ["UC1", "UC2"]
    for canal in ("UC1", "UC2"):
        [sessao] = repo.fila(canal)["na_fila"]
        linha = repo.sessao(canal, sessao["id"])
        assert linha["estado"] == "na_fila" and linha["tipo"] == "ciclo_diario"
        # Um relógio só: a entrada na fila é o instante do tique.
        assert linha["enfileirada_em"] == AGORA.isoformat(timespec="microseconds")


def test_sem_executor_so_enfileira(db, settings):
    repo = _dois_canais(db)
    ag = AgendadorMente(settings, db=db)
    assert ag.rodar_uma_vez(AGORA) == ["UC1", "UC2"]
    assert len(repo.fila("UC1")["na_fila"]) == 1


def test_agendador_usa_as_settings_efetivas(db, settings):
    from types import SimpleNamespace

    repo = MenteRepository(db)
    repo.ativar("UC1", "p")
    efetivas = settings.model_copy(update={"mente_canal_provider": "openai", "mente_canal_model": "gpt-x",
                                           "openai_api_key": "k", "mente_canal_preco_entrada_usd_mtok": 1.0,
                                           "mente_canal_preco_saida_usd_mtok": 2.0})
    modelos = SimpleNamespace(settings=lambda: efetivas)
    ag = AgendadorMente(settings, db=db, fila=_FilaFalsa(), modelos=modelos)
    assert ag.rodar_uma_vez(datetime(2026, 11, 26, 12, 0, tzinfo=UTC)) == ["UC1"]
    [sessao] = repo.fila("UC1")["na_fila"]
    linha = repo.sessao("UC1", sessao["id"])
    assert (linha["provider"], linha["modelo"]) == ("openai", "gpt-x")


def test_canal_ocupado_enfileira_o_ciclo(db, settings):
    repo = MenteRepository(db)
    repo.ativar("UC1", "p")
    repo.ativar("UC2", "p")
    # UC1 ocupada: o ciclo do dia entra na fila atrás da sessão em andamento.
    rodando = repo.abrir_sessao("UC1", "ciclo_manual", None, "m")
    fila = _FilaFalsa()
    ag = AgendadorMente(settings, db=db, fila=fila)
    disparados = ag.rodar_uma_vez(datetime(2026, 11, 26, 12, 0, tzinfo=UTC))
    assert disparados == ["UC1", "UC2"]
    assert fila.acordados == ["UC1", "UC2"]
    assert repo.fila("UC1")["rodando"] == {"id": rodando, "tipo": "ciclo_manual"}
    assert [s["tipo"] for s in repo.fila("UC1")["na_fila"]] == ["ciclo_diario"]
    assert repo.estado("UC1").ultimo_ciclo_diario == date(2026, 11, 26)


def test_pausada_entre_a_lista_e_o_preparo_nao_acorda(db, settings, monkeypatch):
    repo = _dois_canais(db)
    from forge.services import agenda_mente_canal as mod

    original = mod.preparar_ciclo

    def preparar(repo_, s, canal, tipo, conta, **kw):
        if canal == "UC1":
            repo_.pausar(canal, "p")
        return original(repo_, s, canal, tipo, conta, **kw)

    monkeypatch.setattr(mod, "preparar_ciclo", preparar)
    fila = _FilaFalsa()
    ag = AgendadorMente(settings, db=db, fila=fila)
    assert ag.rodar_uma_vez(AGORA) == ["UC2"]
    assert fila.acordados == ["UC2"]
    assert repo.fila("UC1")["na_fila"] == []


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

    def preparar(repo, s, canal, tipo, conta, **kw):
        if canal == "UC1":
            raise RuntimeError("banco travado")
        return original(repo, s, canal, tipo, conta, **kw)

    monkeypatch.setattr(mod, "preparar_ciclo", preparar)
    fila = _FilaFalsa()
    ag = AgendadorMente(settings, db=db, fila=fila)
    assert ag.rodar_uma_vez(AGORA) == ["UC2"]
    assert fila.acordados == ["UC2"]


def test_excecao_ao_marcar_nao_aborta_o_tick(db, settings, monkeypatch):
    repo = _dois_canais(db)
    original = MenteRepository.marcar_ciclo_diario

    def marcar(self, canal, dia):
        if canal == "UC1":
            raise RuntimeError("locked")
        return original(self, canal, dia)

    monkeypatch.setattr(MenteRepository, "marcar_ciclo_diario", marcar)
    fila = _FilaFalsa()
    ag = AgendadorMente(settings, db=db, fila=fila)
    assert ag.rodar_uma_vez(AGORA) == ["UC2"]
    assert fila.acordados == ["UC2"]
    assert repo.estado("UC2").ultimo_ciclo_diario == date(2026, 11, 26)


def test_value_error_do_preparo_segue_para_o_proximo(db, settings, monkeypatch):
    _dois_canais(db)
    from forge.services import agenda_mente_canal as mod

    original = mod.preparar_ciclo

    def preparar(repo, s, canal, tipo, conta, **kw):
        if canal == "UC1":
            raise ValueError("modelo mal configurado")
        return original(repo, s, canal, tipo, conta, **kw)

    monkeypatch.setattr(mod, "preparar_ciclo", preparar)
    fila = _FilaFalsa()
    ag = AgendadorMente(settings, db=db, fila=fila)
    assert ag.rodar_uma_vez(AGORA) == ["UC2"]
    assert fila.acordados == ["UC2"]


def test_domingo_roda_semanal_e_resto_diario():
    assert tipo_do_ciclo(date(2026, 11, 29), dia_semanal=6) == "ciclo_semanal"
    assert tipo_do_ciclo(date(2026, 11, 30), dia_semanal=6) == "ciclo_diario"


def test_agendador_abre_sessao_semanal_no_dia(db, settings):
    repo = MenteRepository(db)
    repo.ativar("UC1", "p")
    fila = _FilaFalsa()
    ag = AgendadorMente(settings, db=db, fila=fila)
    agora = datetime(2026, 11, 29, 9, 5, tzinfo=UTC)  # domingo 06:05 local
    assert ag.rodar_uma_vez(agora) == ["UC1"]
    [sessao] = repo.fila("UC1")["na_fila"]
    assert sessao["tipo"] == "ciclo_semanal"
    assert repo.estado("UC1").ultimo_ciclo_diario == date(2026, 11, 29)
    assert ag.rodar_uma_vez(agora) == []
    assert fila.acordados == ["UC1"]


def test_prompt_semanal_existe():
    from forge.prompts.loader import load_prompt

    assert load_prompt("mente_canal_ciclo_semanal").strip()


def test_sistema_trata_json_do_ciclo_como_dado():
    from forge.prompts.loader import load_prompt

    assert "bloco JSON anexado ao pedido do ciclo" in load_prompt("mente_canal_sistema")
