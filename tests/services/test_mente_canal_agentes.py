from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from langchain_core.messages import HumanMessage

from forge.infrastructure.config import Settings
from forge.repositories.mente_canal import MenteRepository
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.services.mente_canal import PEDIDO_COM_TEMA, PROMPT_CICLO, _mensagens
from forge.services.mente_canal_agentes import contexto_da_sessao
from forge.services.mente_canal_estudos import EstudosMente
from forge.services.mente_canal_plano import PlanoMente

CANAL = "UC1"
FUSO = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 12, 7, 15, 0, tzinfo=UTC)  # segunda-feira
HOJE = AGORA.astimezone(FUSO).date()


@pytest.fixture
def repo(db):
    return MenteRepository(db)


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, studio_runs_dir=tmp_path / "runs")


def _sessao(repo, tipo, *, estado=None, resultado=None, erro=None):
    sid, _ = repo.enfileirar_sessao(CANAL, tipo, "dono", "m", agora=AGORA)
    if estado:
        with repo.db.transaction(immediate=True) as conn:
            conn.execute(
                "UPDATE mente_canal_sessoes SET estado=?, resultado=?, erro_codigo=?, terminada_em=? "
                "WHERE id=?", (estado, resultado, erro, AGORA.isoformat(), sid))
    return sid


def _contexto(db, repo, settings, tipo, sid, **kw):
    plano = PlanoMente(db, settings, CANAL, dono="dono", sessao_id=sid, agora=lambda: AGORA)
    return contexto_da_sessao(
        tipo, repo=repo, estudos_repo=EstudosRepository(db), canal=CANAL, sessao_id=sid,
        hoje=HOJE, fuso=FUSO, plano=kw.pop("plano", plano), agora=AGORA, **kw)


def test_produtor_nao_recebe_experimentos_nem_referencias(db, repo, settings):
    sid = _sessao(repo, "produtor")
    c = _contexto(db, repo, settings, "produtor", sid)
    assert {"hoje", "notas", "ultimo_relatorio", "licoes", "decisoes_pendentes",
            "recusas_recentes", "uso_semana"} <= set(c)
    assert not {"experimentos", "rebaixamentos_recentes", "referencias", "fatia",
                "trabalho_de_short", "resultados_do_dia", "pedido"} & set(c)


def test_shorts_nao_recebe_licoes(db, repo, settings):
    sid = _sessao(repo, "shorts")
    c = _contexto(db, repo, settings, "shorts", sid)
    assert c["trabalho_de_short"] == {"acao": "nada", "motivo": "sem_longo_concluido"}
    assert "uso_semana" in c
    assert not {"licoes", "ultimo_relatorio", "referencias", "experimentos"} & set(c)


def test_estudos_recebe_fatia(db, repo, settings):
    sid = _sessao(repo, "estudos")
    EstudosRepository(db).salvar_referencia(
        CANAL, "UC" + "a" * 22, titulo="Ref", handle=None, estado="lista", origem="criador",
        origem_detalhe=None, conta=None)
    estudos = EstudosMente(
        EstudosRepository(db), None, CANAL, sessao_id=sid, orcamento=None, settings=settings,
        agora=lambda: AGORA)
    c = _contexto(db, repo, settings, "estudos", sid, estudos=estudos)
    assert c["fatia"]["tipo"] == "canal" and c["fatia"]["titulo"] == "Ref"
    assert "licoes" in c and "referencias" in c
    assert not {"experimentos", "decisoes_pendentes", "uso_semana"} & set(c)


def test_experimentos_recebe_experimentos_e_rebaixamentos(db, repo, settings):
    sid = _sessao(repo, "experimentos")
    c = _contexto(db, repo, settings, "experimentos", sid)
    assert {"experimentos", "rebaixamentos_recentes", "licoes"} <= set(c)
    assert not {"referencias", "uso_semana", "ultimo_relatorio"} & set(c)


def test_analista_recebe_resultados_do_dia_e_todas_as_notas(db, repo, settings):
    produtor = _sessao(repo, "produtor", estado="concluida", resultado="Gerei o vídeo.")
    estudos = _sessao(repo, "estudos")
    repo.gravar_nota(CANAL, produtor, "nota do produtor")
    repo.gravar_nota(CANAL, estudos, "nota dos estudos")
    analista = _sessao(repo, "analista")
    c = _contexto(db, repo, settings, "analista", analista)
    assert {n["texto"] for n in c["notas"]} == {"nota do produtor", "nota dos estudos"}
    assert {n["agente"] for n in c["notas"]} == {"produtor", "estudos"}
    por_agente = {r["agente"]: r for r in c["resultados_do_dia"]}
    assert por_agente["produtor"]["resultado"] == "Gerei o vídeo."
    assert por_agente["produtor"]["estado"] == "concluida"
    assert "analista" not in por_agente  # a própria sessão não aparece
    assert c["dia_de_experimentos"] is False
    assert {"ultimo_relatorio", "experimentos", "uso_semana"} <= set(c)
    assert "rebaixamentos_recentes" not in c and "licoes" not in c


def test_dia_de_experimentos_no_domingo(db, repo, settings):
    sid = _sessao(repo, "analista")
    plano = PlanoMente(db, settings, CANAL, dono="dono", sessao_id=sid, agora=lambda: AGORA)
    c = contexto_da_sessao(
        "analista", repo=repo, estudos_repo=EstudosRepository(db), canal=CANAL, sessao_id=sid,
        hoje=datetime(2026, 12, 6).date(), fuso=FUSO, plano=plano, agora=AGORA)
    assert c["dia_de_experimentos"] is True


def test_agentes_leem_so_as_proprias_notas(db, repo, settings):
    produtor = _sessao(repo, "produtor", estado="concluida")
    estudos = _sessao(repo, "estudos", estado="concluida")
    repo.gravar_nota(CANAL, produtor, "do produtor")
    repo.gravar_nota(CANAL, estudos, "dos estudos")
    novo = _sessao(repo, "shorts")
    assert _contexto(db, repo, settings, "shorts", novo)["notas"] == []
    pedido = _sessao(repo, "pedido_video")
    textos = [n["texto"] for n in _contexto(db, repo, settings, "pedido_video", pedido)["notas"]]
    assert textos == ["do produtor"]


def test_pedido_recebe_o_tema(db, repo, settings):
    sid, _ = repo.enfileirar_sessao(CANAL, "pedido_video", "dono", "m", agora=AGORA,
                                    mensagem=PEDIDO_COM_TEMA + "o sol")
    c = _contexto(db, repo, settings, "pedido_video", sid)
    assert c["pedido"] == {"tema": "o sol"}
    assert "ultimo_relatorio" in c and "experimentos" not in c


@pytest.mark.parametrize("tipo", ["ciclo_diario", "ciclo_semanal", "ciclo_manual"])
def test_tipo_legado_recebe_o_contexto_antigo(db, repo, settings, tipo):
    sid = _sessao(repo, "produtor")  # uma sessão qualquer: o tipo passado é o que decide
    c = _contexto(db, repo, settings, tipo, sid)
    assert set(c) == {
        "hoje", "notas", "ultimo_relatorio", "licoes", "referencias", "experimentos",
        "rebaixamentos_recentes", "decisoes_pendentes", "recusas_recentes", "uso_semana",
    }


def test_mensagens_delega_o_contexto(db, repo, settings, monkeypatch):
    # Os prompts dos agentes chegam depois; aqui só importa o contexto.
    monkeypatch.setitem(PROMPT_CICLO, "shorts", "mente_canal_ciclo_manual")
    sid = _sessao(repo, "shorts")
    plano = PlanoMente(db, settings, CANAL, dono="dono", sessao_id=sid, agora=lambda: AGORA)
    msgs = _mensagens(repo, EstudosRepository(db), CANAL, "dono", sid, "shorts", HOJE, None, plano,
                      None, AGORA, FUSO)
    humana = next(m for m in msgs if isinstance(m, HumanMessage))
    assert "trabalho_de_short" in humana.content and "licoes" not in humana.content
