"""Marcos de fluxo e de lição no diário do canal, gravados pelos repositórios."""
from __future__ import annotations

from datetime import UTC, datetime

from forge.domain.fluxo_geracao import FluxoGeracao, NovoFluxoGeracao
from forge.repositories.fluxos_geracao import FluxosGeracaoRepository
from forge.repositories.mente_canal import MenteRepository
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.repositories.mente_canal_experimentos import ExperimentosRepository

C = "UC1"
AGORA = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


def _linhas(db, prefixo):
    with db.connection() as conn:
        return conn.execute(
            "SELECT * FROM atividades WHERE chave LIKE ? ORDER BY id", (prefixo + "%",)
        ).fetchall()


def _sessao(db):
    return MenteRepository(db).abrir_sessao(C, "ciclo_manual", "pessoa", "modelo")


def _fluxo(n="1"):
    return FluxoGeracao(id=f"personalizado-{n}", nome="Dilema", descricao="D", instrucoes=f"instr {n}")


def test_fluxo_do_criador_grava_marco_com_a_conta(db):
    fluxo = FluxosGeracaoRepository(db).criar(
        NovoFluxoGeracao(nome="Dilema", descricao="D", instrucoes="instr"), canal_id=C, conta_id="pessoa",
    )
    [linha] = _linhas(db, "fluxo.criado")
    assert linha["chave"] == f"fluxo.criado:{C}:{fluxo.id}"
    assert linha["tipo"] == "fluxo.criado" and linha["titulo"] == "Fluxo criado"
    assert linha["ator"] == "criador" and linha["conta_id"] == "pessoa" and linha["sessao_id"] is None
    assert linha["fluxo_id"] == fluxo.id and linha["versao"] == fluxo.versao


def test_fluxo_sem_canal_nao_grava_marco(db):
    FluxosGeracaoRepository(db).criar(
        NovoFluxoGeracao(nome="Dilema", descricao="D", instrucoes="instr"), conta_id="pessoa",
    )
    assert _linhas(db, "fluxo.criado") == []


def test_fluxo_da_mente_grava_marco_com_a_sessao(db):
    sid = _sessao(db)
    fluxo = _fluxo()
    ExperimentosRepository(db).criar_fluxo_mente(
        C, fluxo, sessao_id=sid, raciocinio="r", licoes=[], base_fluxo_id=None, quando=AGORA,
    )
    [linha] = _linhas(db, "fluxo.criado")
    assert linha["chave"] == f"fluxo.criado:{C}:{fluxo.id}"
    assert linha["ator"] == "mente" and linha["sessao_id"] == sid and linha["conta_id"] is None
    assert linha["fluxo_id"] == fluxo.id and linha["versao"] == fluxo.versao
    assert linha["ocorrido_em"] == "2026-11-27T12:00:00.000000+00:00"


def test_fluxo_da_mente_que_falha_nao_deixa_marco(db):
    sid = _sessao(db)
    import pytest

    licao_de_outro_canal = EstudosRepository(db).gravar_licao("UC2", None, "regra", "baixa", 1, ["v1"])
    with pytest.raises(KeyError):
        ExperimentosRepository(db).criar_fluxo_mente(
            C, _fluxo(), sessao_id=sid, raciocinio="r", licoes=[licao_de_outro_canal],
            base_fluxo_id=None, quando=AGORA,
        )
    assert _linhas(db, "fluxo.criado") == []


def test_aprovar_rebaixar_e_aprovar_de_novo_gravam_tres_marcos(db):
    sid = _sessao(db)
    repo = ExperimentosRepository(db)
    fluxo = _fluxo()
    repo.criar_fluxo_mente(C, fluxo, sessao_id=sid, raciocinio="r", licoes=[], base_fluxo_id=None, quando=AGORA)
    kw = dict(conta="pessoa", origem_padrao="mente", quando=AGORA)
    repo.decidir(C, fluxo.id, fluxo.versao, "aprovar", motivo=None, **kw)
    repo.decidir(C, fluxo.id, fluxo.versao, "rebaixar", motivo="caiu", **kw)
    repo.decidir(C, fluxo.id, fluxo.versao, "aprovar", motivo=None, **kw)
    with db.connection() as conn:
        eventos = conn.execute(
            "SELECT id FROM mente_canal_eventos WHERE acao IN ('fluxo_aprovado','fluxo_rebaixado') ORDER BY id"
        ).fetchall()
    assert len(eventos) == 3
    with db.connection() as conn:
        linhas = conn.execute("SELECT * FROM atividades WHERE categoria='fluxo' AND tipo!='fluxo.criado' ORDER BY id").fetchall()
    assert [l["tipo"] for l in linhas] == ["fluxo.aprovado", "fluxo.rebaixado", "fluxo.aprovado"]
    assert [l["chave"] for l in linhas] == [f"{l['tipo']}:{e['id']}" for l, e in zip(linhas, eventos)]
    assert all(l["ator"] == "criador" and l["conta_id"] == "pessoa" for l in linhas)
    assert all(l["fluxo_id"] == fluxo.id and l["versao"] == fluxo.versao for l in linhas)
    assert "Dilema" in linhas[0]["detalhe_json"] and "caiu" in linhas[1]["detalhe_json"]


def test_decidir_fluxo_embutido_sem_linha_usa_o_id(db):
    ExperimentosRepository(db).decidir(
        C, "padrao", "abc", "aprovar", conta="pessoa", motivo=None, origem_padrao="embutido", quando=AGORA,
    )
    [linha] = _linhas(db, "fluxo.aprovado")
    assert linha["fluxo_id"] == "padrao" and "padrao" in linha["detalhe_json"]


def test_tabela_ausente_nao_impede_decidir_o_fluxo(db):
    with db.transaction(immediate=True) as conn:
        conn.execute("DROP TABLE atividades")
    repo = ExperimentosRepository(db)
    estado = repo.decidir(
        C, "padrao", "abc", "aprovar", conta="pessoa", motivo=None, origem_padrao="embutido", quando=AGORA,
    )
    assert estado == "aprovado"
    assert repo.versao(C, "padrao", "abc")["estado"] == "aprovado"


def test_licao_grava_marco_com_id_confianca_e_amostra(db):
    sid = _sessao(db)
    licao_id = EstudosRepository(db).gravar_licao(C, sid, "Abrir com pergunta", "media", 4, ["a", "b"])
    [linha] = _linhas(db, "licao.registrada")
    assert linha["chave"] == f"licao.registrada:{licao_id}"
    assert linha["ator"] == "mente" and linha["sessao_id"] == sid and linha["canal_id"] == C
    assert "Abrir com pergunta" in linha["detalhe_json"] and "media" in linha["detalhe_json"]
