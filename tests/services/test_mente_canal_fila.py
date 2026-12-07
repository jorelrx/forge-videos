"""Fila da Mente: o dreno de um canal e o executor que mantém um dreno por canal."""
from __future__ import annotations

import threading
from datetime import UTC, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from agents.modelo_roteirizado import ModeloRoteirizado
from structlog.testing import capture_logs

from forge.domain.mente_canal import Uso
from forge.infrastructure.config import Settings
from forge.repositories.mente_canal import MenteRepository, liberar_sessoes_orfas
from forge.services.mente_canal import preparar_conversa
from forge.services.mente_canal_ferramentas import LeitoresMente
from forge.services.mente_canal_fila import ExecutorFilaMente, drenar

CANAL = "UC1"
DONO = "pessoa"
SP = ZoneInfo("America/Sao_Paulo")
AGORA = datetime.now(UTC)
ESPERA = 2.0  # teto de cada espera por outra thread; nada aqui dorme


@pytest.fixture
def settings():
    return Settings(_env_file=None, anthropic_api_key="k-teste", mente_canal_videos_por_dia=0)


@pytest.fixture
def repo(db):
    r = MenteRepository(db)
    r.ativar(CANAL, DONO)
    return r


def _leitores() -> LeitoresMente:
    return LeitoresMente(
        conexao=lambda: "ok",
        resumo_canal=lambda inicio, fim: {"views": 10},
        listar_videos=lambda ordem, limite: {"videos": []},
        detalhe_video=lambda video_id, inicio, fim: {"video": {"video_id": video_id}},
        listar_execucoes=lambda limite: [],
        publicacoes=lambda: [],
        fluxos=lambda: [],
        board=lambda: {"posicionamento": "", "pauta": None, "ideias": [], "aprovacoes": []},
    )


def _fila(repo, tipo, canal=CANAL):
    return repo.enfileirar_sessao(canal, tipo, DONO, "claude-sonnet-5-5", agora=AGORA)[0]


def _rodar_e_fechar(db, canal, sid):
    repo = MenteRepository(db)
    assert repo.iniciar_sessao(canal, sid, hoje=AGORA.astimezone(SP).date(), fuso=SP, agora=AGORA) == "iniciada"
    repo.fechar_sessao(sid, "concluida", Uso())


# --- drenar ---------------------------------------------------------------
def test_drenar_roda_em_ordem_e_esvazia(db, repo, settings):
    p = _fila(repo, "produtor")
    e = _fila(repo, "estudos")
    c = _fila(repo, "conversa")
    relogio = lambda: AGORA  # noqa: E731
    vistos = []

    def executar(db_, s, canal, sid, **kw):
        vistos.append((sid, kw))
        _rodar_e_fechar(db_, canal, sid)

    assert drenar(db, settings, CANAL, executar=executar, agora=relogio, extra=1) == [c, p, e]
    assert [sid for sid, _ in vistos] == [c, p, e]
    assert all(kw == {"agora": relogio, "extra": 1} for _, kw in vistos)
    assert repo.fila(CANAL) == {"rodando": None, "na_fila": []}
    assert drenar(db, settings, CANAL, executar=executar) == []


def test_drenar_segue_quando_executar_levanta(db, repo, settings):
    a = _fila(repo, "conversa")
    b = _fila(repo, "conversa")

    def executar(db_, s, canal, sid, **kw):
        _rodar_e_fechar(db_, canal, sid)
        if sid == a:
            raise RuntimeError("bug")

    with capture_logs() as logs:
        assert drenar(db, settings, CANAL, executar=executar) == [a, b]
    assert [x["sessao_id"] for x in logs if x["event"] == "mente_canal_fila_execucao_falhou"] == [a]


def test_drenar_para_se_a_sessao_nao_fecha(db, repo, settings):
    a = _fila(repo, "conversa")
    _fila(repo, "conversa")
    chamadas = []

    def nao_roda(db_, s, canal, sid, **kw):
        chamadas.append(sid)

    with capture_logs() as logs:
        assert drenar(db, settings, CANAL, executar=nao_roda) == [a]
    assert chamadas == [a]
    assert [x["sessao_id"] for x in logs if x["event"] == "mente_canal_fila_presa"] == [a]



def test_drenar_fecha_a_sessao_deixada_em_andamento_e_segue(db, repo, settings):
    # Promovida e deixada em andamento (o fecho falhou): o dreno a fecha `interrompida`
    # e roda a próxima, em vez de deixar o canal ocupado até a próxima subida da API.
    a = _fila(repo, "conversa")
    b = _fila(repo, "conversa")
    chamadas = []

    def nao_fecha(db_, s, canal, sid, **kw):
        chamadas.append(sid)
        MenteRepository(db_).iniciar_sessao(
            canal, sid, hoje=AGORA.astimezone(SP).date(), fuso=SP, agora=AGORA
        )
        if sid == b:
            MenteRepository(db_).fechar_sessao(sid, "concluida", Uso())

    with capture_logs() as logs:
        assert drenar(db, settings, CANAL, executar=nao_fecha, agora=lambda: AGORA) == [a, b]
    assert chamadas == [a, b]
    assert (repo.sessao(CANAL, a)["estado"], repo.sessao(CANAL, a)["erro_codigo"]) == ("falhou", "interrompida")
    assert repo.sessao(CANAL, b)["estado"] == "concluida"
    assert [x["sessao_id"] for x in logs if x["event"] == "mente_canal_fila_sessao_nao_fechada"] == [a]


def test_drenar_tenta_de_novo_o_fecho_com_o_banco_travado(db, repo, settings, monkeypatch):
    import sqlite3

    from forge.services import mente_canal_fila

    monkeypatch.setattr(mente_canal_fila, "ESPERA_NOVA_TENTATIVA_S", 0.0)
    a = _fila(repo, "conversa")
    original = MenteRepository.fechar_sessao
    tentativas = []

    def travado_uma_vez(self, *args, **kw):
        tentativas.append(args[0])
        if len(tentativas) == 1:
            raise sqlite3.OperationalError("database is locked")
        return original(self, *args, **kw)

    def nao_fecha(db_, s, canal, sid, **kw):
        MenteRepository(db_).iniciar_sessao(
            canal, sid, hoje=AGORA.astimezone(SP).date(), fuso=SP, agora=AGORA
        )

    monkeypatch.setattr(MenteRepository, "fechar_sessao", travado_uma_vez)
    assert drenar(db, settings, CANAL, executar=nao_fecha, agora=lambda: AGORA) == [a]
    assert tentativas == [a, a]
    assert repo.sessao(CANAL, a)["erro_codigo"] == "interrompida"


def test_drenar_para_se_nao_consegue_fechar_a_sessao_em_andamento(db, repo, settings, monkeypatch):
    import sqlite3

    from forge.services import mente_canal_fila

    monkeypatch.setattr(mente_canal_fila, "ESPERA_NOVA_TENTATIVA_S", 0.0)
    a = _fila(repo, "conversa")
    _fila(repo, "conversa")

    def sempre_travado(self, *args, **kw):
        raise sqlite3.OperationalError("database is locked")

    def nao_fecha(db_, s, canal, sid, **kw):
        MenteRepository(db_).iniciar_sessao(
            canal, sid, hoje=AGORA.astimezone(SP).date(), fuso=SP, agora=AGORA
        )

    monkeypatch.setattr(MenteRepository, "fechar_sessao", sempre_travado)
    with capture_logs() as logs:
        # Nunca levanta; o canal segue ocupado e o dreno para (a subida da API libera a órfã).
        assert drenar(db, settings, CANAL, executar=nao_fecha, agora=lambda: AGORA) == [a]
    assert any(x["event"] == "mente_canal_fila_fecho_falhou" for x in logs)


def test_drenar_nunca_levanta(db, repo, settings, monkeypatch):
    _fila(repo, "conversa")

    def travado(self, canal, *, hoje, fuso, agora=None):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(MenteRepository, "proxima_da_fila", travado)
    with capture_logs() as logs:
        assert drenar(db, settings, CANAL, executar=lambda *a, **k: None) == []
    assert "mente_canal_fila_leitura_falhou" in [x["event"] for x in logs]


def test_falha_de_uma_sessao_nao_esvazia_a_fila(db, repo, settings):
    a = preparar_conversa(repo, settings, CANAL, DONO, "Primeira?", None)
    b = preparar_conversa(repo, settings, CANAL, DONO, "Segunda?", None)
    modelo = ModeloRoteirizado(respostas=[RuntimeError("provider caiu"), "Olá."])
    assert drenar(db, settings, CANAL, modelo=modelo, leitores=_leitores()) == [a, b]
    assert repo.sessao(CANAL, a)["estado"] == "falhou"
    assert repo.sessao(CANAL, b)["estado"] == "concluida"


def test_pausa_com_fila_mista_roda_so_a_conversa(db, repo, settings):
    p = _fila(repo, "produtor")
    e = _fila(repo, "estudos")
    c = preparar_conversa(repo, settings, CANAL, DONO, "Oi?", None)
    repo.pausar(CANAL, DONO)
    modelo = ModeloRoteirizado(respostas=["Olá."])
    assert drenar(db, settings, CANAL, modelo=modelo, leitores=_leitores()) == [c]
    for sid in (p, e):
        s = repo.sessao(CANAL, sid)
        assert (s["estado"], s["erro_codigo"]) == ("expirada", "mente_pausada")
    assert repo.sessao(CANAL, c)["estado"] == "concluida"
    assert len(modelo.recebidas) == 1


# --- executor ---------------------------------------------------------------
def _threads(nome):
    return [t for t in threading.enumerate() if t.name == nome]


def _esperar_fim(nome):
    for t in _threads(nome):
        t.join(ESPERA)
    assert _threads(nome) == []


def test_executor_um_dreno_por_canal(db, settings):
    libera = threading.Event()
    entrou = threading.Event()
    outro = threading.Event()
    segunda = threading.Event()
    chamadas = []

    def drenar_falso(db_, s, canal, **kw):
        chamadas.append((canal, threading.current_thread().name))
        if canal == "UCa":
            if sum(c == "UCa" for c, _ in chamadas) == 1:
                entrou.set()
                assert libera.wait(ESPERA)
            else:
                segunda.set()
        else:
            outro.set()
        return []

    ex = ExecutorFilaMente(settings, db=db, intervalo=3600, drenar=drenar_falso)
    assert ex.daemon and ex.name == "fila-mente-canal"
    ex.acordar("UCa")
    assert entrou.wait(ESPERA)
    ex.acordar("UCb")
    assert outro.wait(ESPERA)  # o outro canal não espera o dreno preso do primeiro
    ex.acordar("UCa")
    assert len(_threads("fila-mente-UCa")) == 1
    assert [c for c in chamadas if c[0] == "UCa"] == [("UCa", "fila-mente-UCa")]
    libera.set()
    assert segunda.wait(ESPERA)  # a marca nova vira uma segunda volta na mesma thread
    _esperar_fim("fila-mente-UCa")
    _esperar_fim("fila-mente-UCb")
    assert ("UCb", "fila-mente-UCb") in chamadas


def test_acordar_durante_a_saida_do_dreno_nao_perde_a_sessao(db, settings):
    entrou = threading.Event()
    pode_sair = threading.Event()
    segunda = threading.Event()
    voltas = []

    def drenar_falso(db_, s, canal, **kw):
        voltas.append(canal)
        if len(voltas) == 1:
            entrou.set()
            assert pode_sair.wait(ESPERA)
        else:
            segunda.set()
        return []

    # Intervalo enorme e sem `start()`: só o `acordar` explica a segunda volta.
    ex = ExecutorFilaMente(settings, db=db, intervalo=3600, drenar=drenar_falso)
    ex.acordar("UCc")
    assert entrou.wait(ESPERA)
    ex.acordar("UCc")
    pode_sair.set()
    assert segunda.wait(ESPERA)
    _esperar_fim("fila-mente-UCc")
    assert voltas == ["UCc", "UCc"]


def test_dreno_que_levanta_nao_prende_o_canal(db, settings):
    voltas = []
    feito = threading.Event()

    def drenar_falso(db_, s, canal, **kw):
        voltas.append(canal)
        if len(voltas) == 1:
            raise RuntimeError("bug")
        feito.set()
        return []

    ex = ExecutorFilaMente(settings, db=db, intervalo=3600, drenar=drenar_falso)
    ex.acordar("UCd")
    _esperar_fim("fila-mente-UCd")
    ex.acordar("UCd")
    assert feito.wait(ESPERA)
    _esperar_fim("fila-mente-UCd")


def test_executor_usa_as_settings_efetivas_e_repassa_a_versao(db, settings):
    efetivas = settings.model_copy(update={"mente_canal_fuso": "UTC"})
    vistas = []
    feito = threading.Event()

    def drenar_falso(db_, s, canal, **kw):
        vistas.append((s, kw))
        feito.set()
        return []

    ex = ExecutorFilaMente(
        settings, db=db, modelos=SimpleNamespace(settings=lambda: efetivas),
        workflow_version=7, git_commit="abc", intervalo=3600, drenar=drenar_falso,
    )
    ex.acordar("UCe")
    assert feito.wait(ESPERA)
    _esperar_fim("fila-mente-UCe")
    assert vistas == [(efetivas, {"workflow_version": 7, "git_commit": "abc"})]


def test_subida_varre_orfa_e_drena_a_fila(db, repo, settings):
    legada = repo.abrir_sessao(CANAL, "ciclo_diario", None, "claude-sonnet-5-5")
    conversa = preparar_conversa(repo, settings, CANAL, DONO, "Oi?", None)
    assert liberar_sessoes_orfas(db) == 1
    modelo = ModeloRoteirizado(respostas=["Olá."])
    feito = threading.Event()
    rodadas = []

    def drenar_real(db_, s, canal, **kw):
        rodadas.extend(drenar(db_, s, canal, modelo=modelo, leitores=_leitores(), **kw))
        feito.set()
        return rodadas

    ex = ExecutorFilaMente(settings, db=db, intervalo=3600, drenar=drenar_real)
    ex.parar()
    ex.run()  # uma volta: a varredura acorda os canais com fila e sai
    assert feito.wait(ESPERA)
    _esperar_fim(f"fila-mente-{CANAL}")
    assert rodadas == [conversa]
    s = repo.sessao(CANAL, legada)
    assert (s["estado"], s["erro_codigo"]) == ("falhou", "interrompida")
    assert repo.sessao(CANAL, conversa)["estado"] == "concluida"


def test_parar_encerra_a_varredura(db, settings):
    ex = ExecutorFilaMente(settings, db=db, intervalo=0.01, drenar=lambda *a, **k: [])
    ex.start()
    ex.parar()
    ex.join(ESPERA)
    assert not ex.is_alive()


def test_drenar_expira_com_o_proprio_relogio(db, repo, settings):
    ontem = datetime(2026, 12, 6, 13, 0, tzinfo=UTC)
    velha = repo.enfileirar_sessao(CANAL, "produtor", DONO, "claude-sonnet-5-5", agora=ontem)[0]
    hoje = datetime(2026, 12, 7, 13, 0, tzinfo=UTC)
    assert drenar(db, settings, CANAL, executar=lambda *a, **k: None, agora=lambda: hoje) == []
    v = repo.sessao(CANAL, velha)
    assert (v["estado"], v["terminada_em"]) == ("expirada", "2026-12-07T13:00:00.000000+00:00")


class _Fatal(BaseException):
    """Escapa do `except Exception` do dreno: simula a saída anormal da thread."""


def test_dreno_que_morre_solta_o_canal_e_nao_perde_o_acordar(db, settings, monkeypatch):
    escapadas = []
    monkeypatch.setattr(threading, "excepthook", lambda args: escapadas.append(args.exc_type))
    voltas = []
    segunda = threading.Event()

    def drenar_falso(db_, s, canal, **kw):
        voltas.append(canal)
        if len(voltas) == 1:
            ex.acordar(canal)  # chega enquanto o dreno roda: fica pendente
            raise _Fatal()
        segunda.set()
        return []

    ex = ExecutorFilaMente(settings, db=db, intervalo=3600, drenar=drenar_falso)
    ex.acordar("UCf")
    assert segunda.wait(ESPERA)  # o acordar pendente virou um dreno novo
    _esperar_fim("fila-mente-UCf")
    assert voltas == ["UCf", "UCf"] and escapadas == [_Fatal]
    assert "UCf" not in ex._drenos


def test_varredura_sobrevive_a_um_canal_que_falha(db, repo, settings, monkeypatch):
    _fila(repo, "conversa", canal="UCg")
    _fila(repo, "conversa", canal="UCh")
    acordados = []
    ex = ExecutorFilaMente(settings, db=db, intervalo=3600, drenar=lambda *a, **k: [])

    def acordar(canal):
        if canal == "UCg":
            raise RuntimeError("can't start new thread")
        acordados.append(canal)

    monkeypatch.setattr(ex, "acordar", acordar)
    with capture_logs() as logs:
        ex._varrer()
    assert acordados == ["UCh"]
    assert [x["canal"] for x in logs if x["event"] == "mente_canal_fila_acordar_falhou"] == ["UCg"]


def test_laco_da_varredura_sobrevive_a_uma_volta_que_falha(db, settings, monkeypatch):
    ex = ExecutorFilaMente(settings, db=db, intervalo=0, drenar=lambda *a, **k: [])
    voltas = []

    def varrer():
        voltas.append(1)
        if len(voltas) == 1:
            raise RuntimeError("bug")
        ex.parar()

    monkeypatch.setattr(ex, "_varrer", varrer)
    with capture_logs() as logs:
        ex.run()
    assert len(voltas) == 2
    assert any(x["event"] == "mente_canal_fila_varredura_falhou" for x in logs)
