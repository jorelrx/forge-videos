from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from forge.repositories.connection import Database
from forge.repositories.mente_canal_indicacoes import (
    IndicacaoDuplicada,
    IndicacaoNaoAberta,
    IndicacoesRepository,
)
from forge.repositories.migrations import LATEST_SCHEMA_VERSION
from forge.repositories.schema import init_db

AGORA = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
VERIF = {"consultas": ["q"], "autores": {"Seneca": 2}, "passagens": [], "verificada_em": "2026-12-07T11:00:00+00:00"}
NOVID = {"julgada": True, "mesmo_assunto_de": None, "julgada_em": "2026-12-07T11:30:00+00:00"}


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "i.db")
    init_db(db)
    return db


@pytest.fixture
def repo(db):
    return IndicacoesRepository(db)


def _criar(repo, tema="Tema", canal="UC1", **kw):
    base = dict(
        origem="reserva_acervo", tema=tema, evidencia={"licoes": [1]}, verificacao=VERIF, novidade=NOVID,
        eixo=None, familia=None, sessao_id=None, agente=None, agora=AGORA,
    )
    base.update(kw)
    return repo.criar(canal, **base)


def test_migracao_v24_cria_indicacoes(db):
    assert LATEST_SCHEMA_VERSION == 25
    with db.connection() as conn:
        tabelas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        indices = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert "mente_canal_indicacoes" in tabelas
    assert {f"idx_mente_canal_indicacoes_{n}" for n in ("estado", "tema", "pedido", "run")} <= indices


def test_criar_e_obter_decodifica_json(repo):
    iid = _criar(repo, tema="  Tema ")
    ind = repo.obter("UC1", iid)
    assert ind["evidencia"]["licoes"] == [1]
    assert ind["verificacao"]["autores"] == {"Seneca": 2}
    assert ind["tema_chave"] == "tema"
    assert ind["verificada_em"] == VERIF["verificada_em"]
    assert ind["julgada_em"] == NOVID["julgada_em"]
    assert ind["estado"] == "aberta"
    assert repo.obter("UC2", iid) is None


def test_json_ilegivel_vira_vazio(db, repo):
    iid = _criar(repo)
    with db.transaction(immediate=True) as c:
        c.execute("UPDATE mente_canal_indicacoes SET evidencia_json='{x', verificacao_json='{x'")
    ind = repo.obter("UC1", iid)
    assert ind["evidencia"] == {} and ind["verificacao"] is None


def test_mesmo_tema_aberto_levanta_duplicada(repo, db):
    primeira = _criar(repo)
    with pytest.raises(IndicacaoDuplicada) as e:
        _criar(repo, tema="TEMA")
    assert e.value.existente == primeira
    pedido = _criar(repo, origem="criador", pedido_sessao_id="s1", verificacao=None, novidade=None)
    assert pedido != primeira
    assert repo.fechar("UC1", primeira, "vencida", codigo="vencida", motivo=None, agora=AGORA)
    assert _criar(repo)


def test_marcar_usada_so_de_aberta(repo, db):
    iid = _criar(repo)
    with db.transaction(immediate=True) as c:
        assert repo.marcar_usada(c, "UC1", iid, "run1", AGORA) is True
        assert repo.marcar_usada(c, "UC1", iid, "run2", AGORA) is False
    ind = repo.obter("UC1", iid)
    assert ind["estado"] == "usada" and ind["run_id"] == "run1" and ind["fechada_em"]


def test_fechar_so_de_aberta(repo):
    iid = _criar(repo)
    assert repo.fechar("UC1", iid, "reprovada", codigo="tema_parecido", motivo="m", agora=AGORA) is True
    assert repo.fechar("UC1", iid, "vencida", codigo="vencida", motivo=None, agora=AGORA) is False
    ind = repo.obter("UC1", iid)
    assert ind["estado"] == "reprovada" and ind["motivo_codigo"] == "tema_parecido"


def test_descartar_grava_evento_e_recusa_o_resto(repo, db):
    iid = _criar(repo)
    ind = repo.descartar("UC1", iid, "dono", "não quero", AGORA)
    assert ind["estado"] == "descartada" and ind["decidida_por"] == "dono" and ind["motivo"] == "não quero"
    with db.connection() as c:
        ev = c.execute("SELECT * FROM mente_canal_eventos WHERE acao='indicacao_descartada'").fetchall()
    assert len(ev) == 1 and ev[0]["detalhe"] == iid and ev[0]["conta_id"] == "dono"
    with pytest.raises(IndicacaoNaoAberta):
        repo.descartar("UC1", iid, "dono", None, AGORA)
    with pytest.raises(KeyError):
        repo.descartar("UC2", iid, "dono", None, AGORA)


def test_vencer_trinta_dias_sem_tocar_pedido_nem_fechadas(repo):
    a29 = _criar(repo, tema="a", agora=AGORA - timedelta(days=29))
    a30 = _criar(repo, tema="b", agora=AGORA - timedelta(days=30))
    ped = _criar(repo, tema="c", origem="criador", pedido_sessao_id="s1", agora=AGORA - timedelta(days=40))
    fech = _criar(repo, tema="d", agora=AGORA - timedelta(days=50))
    repo.fechar("UC1", fech, "reprovada", codigo="x", motivo=None, agora=AGORA)
    assert repo.vencer("UC1", agora=AGORA, dias=30) == 1
    assert repo.obter("UC1", a29)["estado"] == "aberta"
    v = repo.obter("UC1", a30)
    assert v["estado"] == "vencida" and v["motivo_codigo"] == "vencida"
    assert repo.obter("UC1", ped)["estado"] == "aberta"
    assert repo.obter("UC1", fech)["estado"] == "reprovada"


def _sessao(db, sid, estado):
    with db.transaction(immediate=True) as c:
        c.execute(
            "INSERT INTO mente_canal_sessoes (id, canal_id, tipo, estado, modelo, iniciada_em) "
            "VALUES (?, 'UC1', 'pedido_video', ?, 'm', '2026-12-07T10:00:00+00:00')", (sid, estado),
        )


def test_fechar_pedidos_orfaos(repo, db):
    _sessao(db, "s1", "concluida")
    _sessao(db, "s2", "em_andamento")
    a = _criar(repo, tema="a", origem="criador", pedido_sessao_id="s1")
    b = _criar(repo, tema="b", origem="criador", pedido_sessao_id="s2")
    assert repo.fechar_pedidos_orfaos("UC1", agora=AGORA) == 1
    ia = repo.obter("UC1", a)
    assert ia["estado"] == "reprovada" and ia["motivo_codigo"] == "pedido_encerrado"
    assert repo.obter("UC1", b)["estado"] == "aberta"


def test_fechar_pedidos_orfaos_mantem_na_fila_e_fecha_sessao_inexistente(repo, db):
    _sessao(db, "s3", "na_fila")
    fila = _criar(repo, tema="fila", origem="criador", pedido_sessao_id="s3")
    sumida = _criar(repo, tema="sumida", origem="criador", pedido_sessao_id="nao-existe")
    assert repo.fechar_pedidos_orfaos("UC1", agora=AGORA) == 1
    assert repo.obter("UC1", fila)["estado"] == "aberta"
    s = repo.obter("UC1", sumida)
    assert s["estado"] == "reprovada" and s["motivo_codigo"] == "pedido_encerrado"


def test_listar_filtra_estados_e_ordena(repo):
    a = _criar(repo, tema="a", agora=AGORA - timedelta(hours=2))
    b = _criar(repo, tema="b", agora=AGORA - timedelta(hours=1))
    c = _criar(repo, tema="c", agora=AGORA)
    repo.fechar("UC1", b, "vencida", codigo="vencida", motivo=None, agora=AGORA)
    assert [i["id"] for i in repo.listar("UC1")] == [c, b, a]
    assert [i["id"] for i in repo.listar("UC1", estados=["aberta"])] == [c, a]
    assert [i["id"] for i in repo.abertas("UC1")] == [c, a]
    assert [i["id"] for i in repo.listar("UC1", limite=1)] == [c]
    assert repo.listar("UC1", estados=[]) == []
    assert repo.por_tema("UC1", "a", estados=["aberta"])["id"] == a
    assert repo.por_tema("UC1", "a", estados=["vencida"]) is None


def test_contar_abertas_por_origem(repo, db):
    _criar(repo, tema="a", origem="estudo")
    _criar(repo, tema="b", origem="analise")
    _criar(repo, tema="c", origem="reserva_acervo")
    _criar(repo, tema="d", origem="estudo", pedido_sessao_id="s9")
    with db.connection() as conn:
        assert repo.contar_abertas("UC1", ["estudo", "analise"], conn=conn) == 2
        assert repo.contar_abertas("UC1", [], conn=conn) == 0


def test_do_pedido_e_atualizacoes(repo):
    iid = _criar(repo, origem="criador", pedido_sessao_id="s1", verificacao=None, novidade=None)
    assert repo.do_pedido("s1")["id"] == iid and repo.do_pedido("zz") is None
    assert repo.atualizar_verificacao(
        "UC1", iid, tema="Novo", titulo="T", promessa="P", eixo="e", familia="f",
        verificacao=VERIF, novidade=NOVID, agora=AGORA,
    )
    ind = repo.obter("UC1", iid)
    assert ind["tema_chave"] == "novo" and ind["titulo"] == "T" and ind["verificada_em"] == VERIF["verificada_em"]
    assert repo.atualizar_novidade("UC1", iid, eixo="e2", familia="f2", novidade=NOVID, agora=AGORA)
    assert repo.obter("UC1", iid)["eixo"] == "e2"
    repo.fechar("UC1", iid, "vencida", codigo="vencida", motivo=None, agora=AGORA)
    assert not repo.atualizar_novidade("UC1", iid, eixo="e3", familia="f3", novidade=NOVID, agora=AGORA)


def test_por_tema_filtra_o_motivo(repo):
    nao = _criar(repo, tema="a", agora=AGORA - timedelta(hours=1))
    repo.fechar("UC1", nao, "reprovada", codigo="nao_sustentado", motivo=None, agora=AGORA)
    assert repo.por_tema("UC1", "a", estados=["reprovada"], motivo_codigo="tema_parecido") is None
    parecido = _criar(repo, tema="a", agora=AGORA - timedelta(hours=2))
    repo.fechar("UC1", parecido, "reprovada", codigo="tema_parecido", motivo=None, agora=AGORA)
    # a mais nova reprovada é a do acervo; o filtro acha a do assunto, mais antiga
    assert repo.por_tema("UC1", "a", estados=["reprovada"])["id"] == nao
    assert repo.por_tema("UC1", "a", estados=["reprovada"], motivo_codigo="tema_parecido")["id"] == parecido
