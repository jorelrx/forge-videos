from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from forge.domain.mente_canal import EstadoMente
from forge.domain.mente_canal_agentes import AGENTES
from forge.infrastructure.config import Settings
from forge.repositories.mente_canal import MenteRepository
from forge.services.agenda_mente_canal import (
    AgendadorMente,
    agentes_devidos,
    hora_do_agente,
    proximo_do_agente,
)

SP = ZoneInfo("America/Sao_Paulo")
# Quinta 26/11/2026, 09:00 local; o domingo (dia do Experimentos por padrão) é 29/11.
AGORA = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)
DOMINGO = datetime(2026, 11, 29, 9, 5, tzinfo=UTC)  # 06:05 local
SEM_EXPERIMENTOS = tuple(a for a in AGENTES if a != "experimentos")


def _estado(**kw) -> EstadoMente:
    base = dict(canal_id="UC1", dono="p", ativa=True, pausada=False)
    base.update(kw)
    return EstadoMente(**base)


def _marcas(**por_agente) -> dict:
    """Marcas de um canal: todo agente ligado e nunca rodado, salvo o que vier em `por_agente`."""
    saida = {a: {"ligado": True, "ultimo_dia": None} for a in AGENTES}
    for agente, marca in por_agente.items():
        saida[agente] = {**saida[agente], **marca}
    return saida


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


def _dois_canais(db):
    repo = MenteRepository(db)
    repo.ativar("UC1", "p")
    repo.ativar("UC2", "p")
    return repo


# --- funções puras --------------------------------------------------------------


def test_hora_propria_do_agente(settings):
    s = settings.model_copy(update={"mente_canal_horas_agentes": {"analista": 22, "shorts": 9}})
    assert hora_do_agente("analista", s) == 22
    assert hora_do_agente("shorts", s) == 9
    assert hora_do_agente("produtor", s) == 6  # fora do dicionário: a hora do ciclo
    mentes = [_estado()]
    marcas = {"UC1": _marcas()}
    # 10:00 local: o Shorts (9h) e os de 6h já devem; o Analista (22h) ainda não.
    dez = datetime(2026, 11, 26, 13, 0, tzinfo=UTC)
    assert agentes_devidos(mentes, marcas, dez, settings=s, fuso=SP) == [
        ("UC1", "produtor"), ("UC1", "shorts"), ("UC1", "estudos"),
    ]
    oito = datetime(2026, 11, 26, 11, 0, tzinfo=UTC)
    assert agentes_devidos(mentes, marcas, oito, settings=s, fuso=SP) == [
        ("UC1", "produtor"), ("UC1", "estudos"),
    ]
    noite = datetime(2026, 11, 27, 1, 0, tzinfo=UTC)  # 22:00 local do dia 26
    assert ("UC1", "analista") in agentes_devidos(mentes, marcas, noite, settings=s, fuso=SP)


def test_devidos_na_ordem_do_dia_e_uma_vez_por_agente(settings):
    mentes = [_estado(), _estado(canal_id="UC2")]
    marcas = {"UC1": _marcas(), "UC2": _marcas()}
    cedo = datetime(2026, 11, 26, 8, 59, tzinfo=UTC)  # 05:59 local
    assert agentes_devidos(mentes, marcas, cedo, settings=settings, fuso=SP) == []
    devidos = agentes_devidos(mentes, marcas, AGORA, settings=settings, fuso=SP)
    assert devidos == [("UC1", a) for a in SEM_EXPERIMENTOS] + [("UC2", a) for a in SEM_EXPERIMENTOS]
    # Marcado hoje, o agente não volta no mesmo dia; os demais seguem devidos.
    hoje = date(2026, 11, 26)
    marcas["UC1"] = _marcas(produtor={"ultimo_dia": hoje}, shorts={"ultimo_dia": hoje})
    assert agentes_devidos(mentes[:1], marcas, AGORA, settings=settings, fuso=SP) == [
        ("UC1", "estudos"), ("UC1", "analista"),
    ]


def test_inativa_ou_pausada_nao_devida(settings):
    marcas = {"UC1": _marcas()}
    assert agentes_devidos([_estado(ativa=False)], marcas, AGORA, settings=settings, fuso=SP) == []
    assert agentes_devidos([_estado(pausada=True)], marcas, AGORA, settings=settings, fuso=SP) == []
    for estado in (_estado(ativa=False), _estado(pausada=True)):
        assert proximo_do_agente("produtor", marcas["UC1"]["produtor"], estado, AGORA,
                                 settings=settings, fuso=SP) is None


def test_experimentos_so_no_dia_dele(settings):
    mentes = [_estado()]
    marcas = {"UC1": _marcas()}
    assert ("UC1", "experimentos") not in agentes_devidos(mentes, marcas, AGORA, settings=settings, fuso=SP)
    assert agentes_devidos(mentes, marcas, DOMINGO, settings=settings, fuso=SP) == [
        ("UC1", a) for a in AGENTES
    ]
    # O dia do Experimentos é o do ciclo semanal configurado.
    quinta = settings.model_copy(update={"mente_canal_dia_ciclo_semanal": 3})
    assert ("UC1", "experimentos") in agentes_devidos(mentes, marcas, AGORA, settings=quinta, fuso=SP)


def test_agente_desligado_nao_e_agendado(settings):
    marcas = {"UC1": _marcas(estudos={"ligado": False})}
    devidos = agentes_devidos([_estado()], marcas, AGORA, settings=settings, fuso=SP)
    assert ("UC1", "estudos") not in devidos and ("UC1", "produtor") in devidos
    assert proximo_do_agente("estudos", marcas["UC1"]["estudos"], _estado(), AGORA,
                             settings=settings, fuso=SP) is None


def test_dia_perdido_nao_e_recuperado(settings):
    # Último dia antigo: só o de hoje é devido, uma vez; os dias perdidos não viram rodadas.
    marcas = {"UC1": _marcas(produtor={"ultimo_dia": date(2026, 11, 20)})}
    assert agentes_devidos([_estado()], marcas, AGORA, settings=settings, fuso=SP).count(("UC1", "produtor")) == 1
    # Perdido o horário de ontem, o próximo é hoje (já passou: o tique o pega), não ontem.
    assert proximo_do_agente("produtor", marcas["UC1"]["produtor"], _estado(), AGORA,
                             settings=settings, fuso=SP) == datetime(2026, 11, 26, 6, 0, tzinfo=SP)


def test_proximo_do_agente(settings):
    feito = {"ligado": True, "ultimo_dia": date(2026, 11, 26)}
    assert proximo_do_agente("produtor", feito, _estado(), AGORA, settings=settings, fuso=SP) == datetime(
        2026, 11, 27, 6, 0, tzinfo=SP)
    cedo = datetime(2026, 11, 26, 5, 0, tzinfo=UTC)  # 02:00 local
    nunca = {"ligado": True, "ultimo_dia": None}
    assert proximo_do_agente("produtor", nunca, _estado(), cedo, settings=settings, fuso=SP) == datetime(
        2026, 11, 26, 6, 0, tzinfo=SP)
    s = settings.model_copy(update={"mente_canal_horas_agentes": {"analista": 22}})
    assert proximo_do_agente("analista", nunca, _estado(), cedo, settings=s, fuso=SP) == datetime(
        2026, 11, 26, 22, 0, tzinfo=SP)


def test_proximo_do_experimentos_e_o_dia_dele(settings):
    nunca = {"ligado": True, "ultimo_dia": None}
    # Quinta: o próximo Experimentos é o domingo.
    assert proximo_do_agente("experimentos", nunca, _estado(), AGORA, settings=settings, fuso=SP) == datetime(
        2026, 11, 29, 6, 0, tzinfo=SP)
    # No domingo já rodado, o próximo é o domingo seguinte.
    feito = {"ligado": True, "ultimo_dia": date(2026, 11, 29)}
    assert proximo_do_agente("experimentos", feito, _estado(), DOMINGO, settings=settings, fuso=SP) == datetime(
        2026, 12, 6, 6, 0, tzinfo=SP)


# --- agendador -------------------------------------------------------------------


def test_fuso_invalido_falha_na_construcao(db):
    s = Settings(_env_file=None, anthropic_api_key="k", mente_canal_fuso="Nao/Existe")
    with pytest.raises(Exception):
        AgendadorMente(s, db=db)


def test_rodar_uma_vez_enfileira_os_agentes_do_dia_e_acorda_uma_vez(db, settings):
    repo = _dois_canais(db)
    fila = _FilaFalsa()
    ag = AgendadorMente(settings, db=db, fila=fila)
    disparados = ag.rodar_uma_vez(AGORA)
    assert disparados == [("UC1", a) for a in SEM_EXPERIMENTOS] + [("UC2", a) for a in SEM_EXPERIMENTOS]
    assert fila.acordados == ["UC1", "UC2"]  # um acordar por canal, não por agente
    for canal in ("UC1", "UC2"):
        na_fila = repo.fila(canal)["na_fila"]
        assert [s["tipo"] for s in na_fila] == list(SEM_EXPERIMENTOS)
        linha = repo.sessao(canal, na_fila[0]["id"])
        # Um relógio só: a entrada na fila é o instante do tique.
        assert linha["enfileirada_em"] == AGORA.isoformat(timespec="microseconds")
        assert {a: m["ultimo_dia"] for a, m in repo.agentes(canal).items()} == {
            a: (date(2026, 11, 26) if a != "experimentos" else None) for a in AGENTES
        }
    # Segunda volta no mesmo dia: nada.
    assert ag.rodar_uma_vez(AGORA) == []
    assert fila.acordados == ["UC1", "UC2"]


class _AgendaFalsa:
    """Thread da Agenda falsa: registra os acordares e qualquer passada pedida a ela."""

    def __init__(self, erro: Exception | None = None) -> None:
        self.acordares = 0
        self.passadas: list = []
        self.erro = erro

    def acordar(self) -> None:
        self.acordares += 1
        if self.erro is not None:
            raise self.erro

    def varrer(self, agora):  # pragma: no cover - o tique nunca a chama
        self.passadas.append(agora)
        return []


def test_tique_acorda_a_agenda_mesmo_sem_agentes_devidos(db, settings):
    agenda = _AgendaFalsa()
    ag = AgendadorMente(settings, db=db, fila=_FilaFalsa(), agenda=agenda)
    assert ag.rodar_uma_vez(AGORA) == []  # nenhuma Mente ativa
    assert agenda.acordares == 1


def test_falha_ao_acordar_a_agenda_nao_aborta_o_tique(db, settings):
    _dois_canais(db)
    fila = _FilaFalsa()
    agenda = _AgendaFalsa(erro=RuntimeError("thread"))
    ag = AgendadorMente(settings, db=db, fila=fila, agenda=agenda)
    assert ag.rodar_uma_vez(AGORA)  # os agentes do dia saem do mesmo jeito
    assert agenda.acordares == 1 and fila.acordados == ["UC1", "UC2"]


def test_tique_nao_envia_nada(db, settings, monkeypatch):
    from forge.repositories.mente_canal_agenda import AgendaRepository
    from forge.services import mente_canal_agenda, mente_canal_plano

    envios = []
    monkeypatch.setattr(mente_canal_plano.PlanoMente, "agendar_publicacao",
                        lambda self, *a, **kw: envios.append(a))
    monkeypatch.setattr(mente_canal_agenda.AgendaMente, "passo", lambda self: envios.append(self.canal))
    repo = _dois_canais(db)
    AgendaRepository(db).ligar("UC1", True, "p")
    agenda = _AgendaFalsa()
    ag = AgendadorMente(settings, db=db, fila=_FilaFalsa(), agenda=agenda)
    ag.rodar_uma_vez(AGORA)
    ag.rodar_uma_vez(AGORA)
    assert agenda.acordares == 2  # um por tique, também no tique sem agentes devidos
    assert agenda.passadas == [] and envios == []  # o envio é da thread da Agenda, nunca do tique
    assert repo.estado("UC1").agenda_ligada


def test_marca_antes_de_preparar(db, settings, monkeypatch):
    repo = _dois_canais(db)
    from forge.services import agenda_mente_canal as mod

    original = mod.preparar_agente
    chamadas = []

    def preparar(repo_, s, canal, agente, conta, **kw):
        chamadas.append((canal, agente))
        if (canal, agente) == ("UC1", "produtor"):
            raise RuntimeError("banco travado")
        return original(repo_, s, canal, agente, conta, **kw)

    monkeypatch.setattr(mod, "preparar_agente", preparar)
    fila = _FilaFalsa()
    ag = AgendadorMente(settings, db=db, fila=fila)
    disparados = ag.rodar_uma_vez(AGORA)
    # O preparo que levantou não derruba o tique: os outros agentes e o outro canal seguem.
    assert ("UC1", "produtor") not in disparados and ("UC1", "shorts") in disparados
    assert fila.acordados == ["UC1", "UC2"]
    # Marcado antes: a falha não se repete a cada minuto no mesmo dia.
    assert repo.agentes("UC1")["produtor"]["ultimo_dia"] == date(2026, 11, 26)
    chamadas.clear()
    assert ag.rodar_uma_vez(AGORA) == []
    assert chamadas == []


def test_excecao_ao_marcar_nao_aborta_o_tick(db, settings, monkeypatch):
    repo = _dois_canais(db)
    original = MenteRepository.marcar_agente

    def marcar(self, canal, agente, dia):
        if canal == "UC1":
            raise RuntimeError("locked")
        return original(self, canal, agente, dia)

    monkeypatch.setattr(MenteRepository, "marcar_agente", marcar)
    fila = _FilaFalsa()
    ag = AgendadorMente(settings, db=db, fila=fila)
    assert ag.rodar_uma_vez(AGORA) == [("UC2", a) for a in SEM_EXPERIMENTOS]
    assert fila.acordados == ["UC2"]
    assert repo.fila("UC1")["na_fila"] == []  # sem marca, nada enfileirado


def test_value_error_e_recusa_do_preparo_so_logam(db, settings, monkeypatch):
    _dois_canais(db)
    from forge.services import agenda_mente_canal as mod

    original = mod.preparar_agente

    def preparar(repo_, s, canal, agente, conta, **kw):
        if canal == "UC1":
            raise ValueError("modelo mal configurado")
        if agente == "shorts":
            raise mod.MentePausada(canal)
        return original(repo_, s, canal, agente, conta, **kw)

    monkeypatch.setattr(mod, "preparar_agente", preparar)
    fila = _FilaFalsa()
    ag = AgendadorMente(settings, db=db, fila=fila)
    assert ag.rodar_uma_vez(AGORA) == [("UC2", a) for a in SEM_EXPERIMENTOS if a != "shorts"]
    assert fila.acordados == ["UC2"]


def test_falha_ao_acordar_nao_aborta_o_tick(db, settings):
    repo = _dois_canais(db)
    fila = _FilaFalsa(erro=RuntimeError("falhou"))
    ag = AgendadorMente(settings, db=db, fila=fila)
    assert len(ag.rodar_uma_vez(AGORA)) == 2 * len(SEM_EXPERIMENTOS)
    assert fila.acordados == ["UC1", "UC2"]
    assert len(repo.fila("UC2")["na_fila"]) == len(SEM_EXPERIMENTOS)


def test_sem_executor_so_enfileira(db, settings):
    repo = _dois_canais(db)
    ag = AgendadorMente(settings, db=db)
    assert len(ag.rodar_uma_vez(AGORA)) == 2 * len(SEM_EXPERIMENTOS)
    assert len(repo.fila("UC1")["na_fila"]) == len(SEM_EXPERIMENTOS)


def test_agendador_usa_as_settings_efetivas(db, settings):
    repo = MenteRepository(db)
    repo.ativar("UC1", "p")
    efetivas = settings.model_copy(update={"mente_canal_provider": "openai", "mente_canal_model": "gpt-x",
                                           "openai_api_key": "k", "mente_canal_preco_entrada_usd_mtok": 1.0,
                                           "mente_canal_preco_saida_usd_mtok": 2.0})
    modelos = SimpleNamespace(settings=lambda: efetivas)
    ag = AgendadorMente(settings, db=db, fila=_FilaFalsa(), modelos=modelos)
    assert ag.rodar_uma_vez(AGORA)
    for sessao in repo.fila("UC1")["na_fila"]:
        linha = repo.sessao("UC1", sessao["id"])
        assert (linha["provider"], linha["modelo"]) == ("openai", "gpt-x")
        assert (linha["preco_entrada_usd_mtok"], linha["preco_saida_usd_mtok"]) == (1.0, 2.0)


def test_settings_efetivas_que_falham_marcam_e_nao_abortam_o_tique(db, settings):
    repo = _dois_canais(db)

    def quebra():
        raise RuntimeError("configuração ilegível")

    fila = _FilaFalsa()
    ag = AgendadorMente(settings, db=db, fila=fila, modelos=SimpleNamespace(settings=quebra))
    assert ag.rodar_uma_vez(AGORA) == []
    assert fila.acordados == []
    # Marcado antes de ler o modelo: a falha não se repete no mesmo dia.
    assert all(m["ultimo_dia"] == date(2026, 11, 26) for a, m in repo.agentes("UC2").items()
               if a != "experimentos")
    assert ag.rodar_uma_vez(AGORA) == []


def test_canal_ocupado_enfileira_os_agentes(db, settings):
    repo = _dois_canais(db)
    # UC1 ocupada: os agentes do dia entram na fila atrás da sessão em andamento.
    rodando = repo.abrir_sessao("UC1", "conversa", "p", "m")
    fila = _FilaFalsa()
    ag = AgendadorMente(settings, db=db, fila=fila)
    ag.rodar_uma_vez(AGORA)
    assert fila.acordados == ["UC1", "UC2"]
    assert repo.fila("UC1")["rodando"] == {"id": rodando, "tipo": "conversa"}
    assert [s["tipo"] for s in repo.fila("UC1")["na_fila"]] == list(SEM_EXPERIMENTOS)


def test_rodada_ja_na_fila_nao_duplica(db, settings):
    repo = MenteRepository(db)
    repo.ativar("UC1", "p")
    from forge.services.mente_canal import preparar_agente

    # "Rodar agora" antes do horário não marca o dia: o tique devolve a mesma sessão (índice único).
    antes = preparar_agente(repo, settings, "UC1", "produtor", "p", agora=AGORA)
    AgendadorMente(settings, db=db, fila=_FilaFalsa()).rodar_uma_vez(AGORA)
    produtores = [s for s in repo.fila("UC1")["na_fila"] if s["tipo"] == "produtor"]
    assert [s["id"] for s in produtores] == [antes]


def test_pausada_entre_a_lista_e_o_preparo_nao_acorda(db, settings, monkeypatch):
    repo = _dois_canais(db)
    from forge.services import agenda_mente_canal as mod

    original = mod.preparar_agente

    def preparar(repo_, s, canal, agente, conta, **kw):
        if canal == "UC1":
            repo_.pausar(canal, "p")
        return original(repo_, s, canal, agente, conta, **kw)

    monkeypatch.setattr(mod, "preparar_agente", preparar)
    fila = _FilaFalsa()
    ag = AgendadorMente(settings, db=db, fila=fila)
    assert ag.rodar_uma_vez(AGORA) == [("UC2", a) for a in SEM_EXPERIMENTOS]
    assert fila.acordados == ["UC2"]
    assert repo.fila("UC1")["na_fila"] == []


def test_domingo_enfileira_o_experimentos(db, settings):
    repo = MenteRepository(db)
    repo.ativar("UC1", "p")
    ag = AgendadorMente(settings, db=db, fila=_FilaFalsa())
    assert ag.rodar_uma_vez(DOMINGO) == [("UC1", a) for a in AGENTES]
    assert [s["tipo"] for s in repo.fila("UC1")["na_fila"]] == list(AGENTES)


def test_parar_encerra_a_thread(db, settings):
    ag = AgendadorMente(settings, db=db, intervalo=0.01)
    assert ag.daemon
    ag.start()
    ag.parar()
    ag.join(timeout=2)
    assert not ag.is_alive()


def test_sistema_trata_json_do_pedido_como_dado():
    from forge.prompts.loader import load_prompt

    assert "bloco JSON anexado ao pedido do ciclo" in load_prompt("mente_canal_sistema")
