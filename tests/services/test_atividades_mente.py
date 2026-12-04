"""Marcos da Mente e das decisões no diário (Tarefa 6)."""
from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from forge.domain.mente_canal import Uso
from forge.repositories.connection import Database
from forge.repositories.mente_canal import MenteRepository, liberar_sessoes_orfas
from forge.repositories.mente_canal_plano import PlanoRepository
from forge.repositories.schema import init_db
from forge.services.control_plane import ControlPlaneService

CANAL = "UC1"
CONTA = "pessoa"
AGORA = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


@pytest.fixture
def db(tmp_path):
    banco = Database(tmp_path / "f.db")
    init_db(banco)
    return banco


@pytest.fixture
def repo(db):
    return MenteRepository(db)


@pytest.fixture
def plano(db):
    return PlanoRepository(db)


def _run(db) -> str:
    return ControlPlaneService(db, now=lambda: AGORA).enqueue_video(
        tema="Tema", tese=None, priority=50, config_snapshot={}, workflow_version=1,
        git_commit="x", canal_id=CANAL,
    )[1].id


def _marcos(db, prefixo: str = "") -> list[dict]:
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT * FROM atividades WHERE tipo LIKE ? ORDER BY id", (prefixo + "%",)
        ).fetchall()
    return [dict(r) for r in rows]


def _ultimo_evento(db) -> int:
    with db.connection() as conn:
        return conn.execute("SELECT MAX(id) FROM mente_canal_eventos").fetchone()[0]


def test_ativar_pausar_retomar_gravam_um_marco_cada(db, repo):
    repo.ativar(CANAL, CONTA)
    id_ativar = _ultimo_evento(db)
    repo.pausar(CANAL, CONTA)
    id_pausar = _ultimo_evento(db)
    repo.retomar(CANAL, CONTA)
    id_retomar = _ultimo_evento(db)

    marcos = _marcos(db, "mente.")
    assert [m["tipo"] for m in marcos] == ["mente.ativada", "mente.pausada", "mente.retomada"]
    assert [m["chave"] for m in marcos] == [
        f"mente.ativada:{id_ativar}", f"mente.pausada:{id_pausar}", f"mente.retomada:{id_retomar}",
    ]
    assert all(m["ator"] == "criador" and m["conta_id"] == CONTA and m["canal_id"] == CANAL for m in marcos)


def test_ativar_de_novo_grava_outro_marco(db, repo):
    repo.ativar(CANAL, CONTA)
    repo.ativar(CANAL, CONTA)
    assert len(_marcos(db, "mente.ativada")) == 2


@pytest.mark.parametrize(
    ("estado", "tipo"),
    [
        ("concluida", "mente.sessao_concluida"),
        ("falhou", "mente.sessao_falhou"),
        ("orcamento_esgotado", "mente.orcamento_esgotado"),
    ],
)
def test_fechar_ciclo_grava_o_tipo_certo_com_as_notas(db, repo, estado, tipo):
    repo.ativar(CANAL, CONTA)
    sid = repo.abrir_sessao(CANAL, "ciclo_diario", CONTA, "m")
    assert repo.fechar_sessao(sid, estado, Uso(ferramentas=1, custo_usd=0.5))
    assert repo.fechar_sessao(sid, "concluida", Uso()) is False  # segunda vez: nada

    marcos = _marcos(db, "mente.sessao_") + _marcos(db, "mente.orcamento")
    assert len(marcos) == 1
    m = marcos[0]
    assert m["tipo"] == tipo
    assert m["chave"] == f"{tipo}:{sid}"
    assert m["sessao_id"] == sid
    assert m["ator"] == "mente"
    assert m["conta_id"] == CONTA
    notas = json.loads(m["detalhe_json"])["notas"]
    assert "1 ferramenta usada" in notas
    assert "US$ 0,50" in notas


def test_totais_do_marco_somam_o_que_ja_estava_gravado(db, repo):
    repo.ativar(CANAL, CONTA)
    sid = repo.abrir_sessao(CANAL, "ciclo_diario", CONTA, "m")
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "UPDATE mente_canal_sessoes SET ferramentas=3, custo_usd=0.25 WHERE id=?", (sid,)
        )
    repo.fechar_sessao(sid, "concluida", Uso(ferramentas=2, custo_usd=0.25))
    notas = json.loads(_marcos(db, "mente.sessao_concluida")[0]["detalhe_json"])["notas"]
    assert "5 ferramentas usadas" in notas
    assert "US$ 0,50" in notas


def test_fechar_conversa_nao_grava(db, repo):
    repo.ativar(CANAL, CONTA)
    sid = repo.abrir_sessao(CANAL, "conversa", CONTA, "m")
    assert repo.fechar_sessao(sid, "concluida", Uso())
    assert _marcos(db, "mente.sessao") == []


def test_liberar_orfas_grava_so_o_ciclo(db, repo):
    repo.ativar(CANAL, CONTA)
    ciclo = repo.abrir_sessao(CANAL, "ciclo_diario", CONTA, "m")
    repo.fechar_sessao(ciclo, "concluida", Uso())
    # só uma sessão em andamento por canal: a conversa fica em outro canal
    repo.ativar("UC2", CONTA)
    ciclo2 = repo.abrir_sessao(CANAL, "ciclo_diario", CONTA, "m")
    conversa = repo.abrir_sessao("UC2", "conversa", CONTA, "m")

    assert liberar_sessoes_orfas(db) == 2
    falhas = _marcos(db, "mente.sessao_falhou")
    assert [m["chave"] for m in falhas] == [f"mente.sessao_falhou:{ciclo2}"]
    assert falhas[0]["estado"] == "falha"
    assert json.loads(falhas[0]["detalhe_json"])["erro_codigo"] == "interrompida"
    assert conversa not in [m["sessao_id"] for m in _marcos(db, "mente.")]


def test_criar_decisao_repetida_grava_um_marco(db, plano):
    run = _run(db)
    kw = dict(titulo="Vídeo X", detalhe={}, quando=AGORA, run_id=run)
    _, nova = plano.criar_decisao(CANAL, "video", **kw)
    _, repetida = plano.criar_decisao(CANAL, "video", **kw)
    assert nova and not repetida
    marcos = _marcos(db, "decisao.criada")
    assert len(marcos) == 1
    assert marcos[0]["titulo"] == "Vídeo aguarda aprovação para publicar"
    assert marcos[0]["run_id"] == run


@pytest.mark.parametrize(
    ("tipo", "acao", "tipo_marco", "titulo", "extra"),
    [
        ("video", "aprovar", "decisao.aprovada", "Vídeo aprovado para publicação", {"run_id": "RUN"}),
        ("promocao", "recusar", "decisao.recusada", "Promoção de fluxo recusada",
         {"fluxo_id": "f", "versao": "v1"}),
        ("run_reprovada", "dispensar", "decisao.dispensada", "Aviso de vídeo reprovado dispensado",
         {"run_id": "RUN"}),
    ],
)
def test_resolver_decisao_grava_titulo_e_conta(db, plano, tipo, acao, tipo_marco, titulo, extra):
    if extra.get("run_id") == "RUN":
        extra = {"run_id": _run(db)}
    d, _ = plano.criar_decisao(CANAL, tipo, titulo="T", detalhe={}, quando=AGORA, **extra)
    plano.resolver(CANAL, d["id"], acao, conta=CONTA, motivo="porque", quando=AGORA)
    marcos = _marcos(db, "decisao.")
    resolvida = [m for m in marcos if m["tipo"] == tipo_marco]
    assert len(resolvida) == 1
    assert resolvida[0]["titulo"] == titulo
    assert resolvida[0]["conta_id"] == CONTA
    assert resolvida[0]["ator"] == "criador"
    assert resolvida[0]["chave"] == f"{tipo_marco}:{d['id']}"


def test_sem_tabela_de_atividades_acoes_seguem(db, repo, plano):
    with db.transaction(immediate=True) as conn:
        conn.execute("DROP TABLE atividades")
    repo.ativar(CANAL, CONTA)
    sid = repo.abrir_sessao(CANAL, "ciclo_diario", CONTA, "m")
    assert repo.fechar_sessao(sid, "concluida", Uso())
    d, nova = plano.criar_decisao(CANAL, "video", titulo="T", detalhe={}, quando=AGORA, run_id=_run(db))
    assert nova
    assert plano.resolver(CANAL, d["id"], "aprovar", conta=CONTA, motivo=None, quando=AGORA)["estado"] == "aprovada"
