"""Subida da API: executor da fila e agendador da Mente só ligam depois do app (e da varredura de órfãs)."""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest

from forge.api import __main__ as entrada
from forge.api.routes import publication
from forge.repositories.mente_canal import MenteRepository


class _AgendadorFalso:
    criados: list["_AgendadorFalso"] = []

    def __init__(self, settings, *, db=None, **kw) -> None:
        self.settings = settings
        self.db = db
        self.fila = kw.get("fila")
        self.agenda = kw.get("agenda")
        self.iniciado = False
        self.estados_na_partida: list[tuple[str, str | None]] | None = None
        _AgendadorFalso.criados.append(self)

    def start(self) -> None:
        self.iniciado = True
        with self.db.connection() as conn:
            self.estados_na_partida = [
                (r["estado"], r["erro_codigo"])
                for r in conn.execute("SELECT estado, erro_codigo FROM mente_canal_sessoes")
            ]


class _ExecutorFalso(_AgendadorFalso):
    criados: list["_ExecutorFalso"] = []

    def __init__(self, settings, *, db=None, **kw) -> None:
        self.kw = kw
        super().__init__(settings, db=db)
        _AgendadorFalso.criados.remove(self)
        _ExecutorFalso.criados.append(self)


class _AgendaFalsa(_AgendadorFalso):
    criados: list["_AgendaFalsa"] = []

    def __init__(self, settings, *, db=None, **kw) -> None:
        self.kw = kw
        super().__init__(settings, db=db)
        _AgendadorFalso.criados.remove(self)
        _AgendaFalsa.criados.append(self)


@pytest.fixture(autouse=True)
def _limpar(monkeypatch):
    _AgendadorFalso.criados = []
    _ExecutorFalso.criados = []
    _AgendaFalsa.criados = []
    # Nenhum teste da fábrica sobe uma thread real.
    monkeypatch.setattr(entrada, "ExecutorFilaMente", _ExecutorFalso)
    monkeypatch.setattr(entrada, "AgendaPublicacaoMente", _AgendaFalsa)


def test_main_nao_liga_o_agendador_antes_do_app(monkeypatch, settings):
    chamadas = {}

    def uvicorn_run(app, **kw):
        chamadas["app"] = app
        chamadas["kw"] = kw

    import uvicorn

    monkeypatch.setattr(uvicorn, "run", uvicorn_run)
    monkeypatch.setattr(entrada, "get_settings", lambda: settings)
    monkeypatch.setattr(entrada, "AgendadorMente", _AgendadorFalso)
    entrada.main()
    assert _AgendadorFalso.criados == []
    assert chamadas["app"] is entrada.criar_app
    assert chamadas["kw"]["factory"] is True


def test_fabrica_varre_orfas_antes_de_ligar_o_agendador(monkeypatch, services, api_factory):
    repo = MenteRepository(services.commands.db)
    repo.ativar("UC1", "pessoa")
    repo.abrir_sessao("UC1", "ciclo_diario", None, "claude-sonnet-5-5")
    monkeypatch.setattr(entrada, "create_app", lambda: api_factory(services))
    monkeypatch.setattr(entrada, "AgendadorMente", _AgendadorFalso)

    app = entrada.criar_app()

    assert app.state.services is services
    [agendador] = _AgendadorFalso.criados
    assert agendador.iniciado
    assert agendador.db is services.commands.db
    # A órfã já estava liberada quando o agendador partiu: nenhum tick a vê viva.
    assert agendador.estados_na_partida == [("falhou", "interrompida")]


def test_fabrica_liga_o_executor_da_fila(monkeypatch, services, api_factory):
    repo = MenteRepository(services.commands.db)
    repo.ativar("UC1", "pessoa")
    repo.abrir_sessao("UC1", "ciclo_diario", None, "claude-sonnet-5-5")
    services.settings.mente_canal_agendador = False
    monkeypatch.setattr(entrada, "create_app", lambda: api_factory(services))
    monkeypatch.setattr(entrada, "AgendadorMente", _AgendadorFalso)

    app = entrada.criar_app()

    [executor] = _ExecutorFalso.criados
    assert app.state.fila_mente is executor
    assert executor.iniciado and executor.db is services.commands.db
    assert executor.kw == {
        "modelos": services.modelos, "workflow_version": services.workflow_version,
        "git_commit": services.git_commit,
    }
    # Liga depois da varredura: a primeira passada não vê a órfã viva.
    assert executor.estados_na_partida == [("falhou", "interrompida")]
    # Sem agendador o executor liga do mesmo jeito (conversa e pedido do criador).
    assert _AgendadorFalso.criados == []


def test_fabrica_passa_o_executor_ao_agendador(monkeypatch, services, api_factory):
    monkeypatch.setattr(entrada, "create_app", lambda: api_factory(services))
    monkeypatch.setattr(entrada, "AgendadorMente", _AgendadorFalso)
    app = entrada.criar_app()
    [agendador] = _AgendadorFalso.criados
    assert agendador.fila is app.state.fila_mente


def test_fabrica_sem_agendador_nao_o_liga(monkeypatch, services, api_factory):
    services.settings.mente_canal_agendador = False
    monkeypatch.setattr(entrada, "create_app", lambda: api_factory(services))
    monkeypatch.setattr(entrada, "AgendadorMente", _AgendadorFalso)
    entrada.criar_app()
    assert _AgendadorFalso.criados == []


def test_fabrica_liga_a_agenda_com_o_agendador(monkeypatch, services, api_factory):
    monkeypatch.setattr(entrada, "create_app", lambda: api_factory(services))
    monkeypatch.setattr(entrada, "AgendadorMente", _AgendadorFalso)
    app = entrada.criar_app()

    [agenda] = _AgendaFalsa.criados
    [agendador] = _AgendadorFalso.criados
    assert app.state.agenda_publicacao is agenda and agenda.iniciado
    assert agendador.agenda is agenda
    assert agenda.db is services.commands.db and agenda.kw["modelos"] is services.modelos
    # O publicador da Agenda é o mesmo que a rota de publicação usa para o criador:
    # `em_andamento` vale para os dois e a mesma run nunca sobe duas vezes em paralelo.
    assert agenda.kw["publicador"] is app.state.publicador_padrao
    assert publication._publicador(SimpleNamespace(app=app)) is agenda.kw["publicador"]


def test_fabrica_usa_o_publicador_dos_servicos(monkeypatch, services, api_factory):
    proprio = object()
    services = replace(services, publicador=proprio)
    monkeypatch.setattr(entrada, "create_app", lambda: api_factory(services))
    monkeypatch.setattr(entrada, "AgendadorMente", _AgendadorFalso)
    app = entrada.criar_app()
    [agenda] = _AgendaFalsa.criados
    assert agenda.kw["publicador"] is proprio
    assert publication._publicador(SimpleNamespace(app=app)) is proprio


def test_fabrica_sem_agendador_sem_agenda(monkeypatch, services, api_factory):
    services.settings.mente_canal_agendador = False
    monkeypatch.setattr(entrada, "create_app", lambda: api_factory(services))
    monkeypatch.setattr(entrada, "AgendadorMente", _AgendadorFalso)
    app = entrada.criar_app()
    assert _AgendaFalsa.criados == []
    assert not hasattr(app.state, "agenda_publicacao")
