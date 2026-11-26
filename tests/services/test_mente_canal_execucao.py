from __future__ import annotations

import json

import pytest
from pydantic import BaseModel

from forge.repositories.connection import Database
from forge.repositories.mente_canal import MenteRepository
from forge.repositories.schema import init_db
from forge.services.mente_canal_execucao import (
    LIMITE_SAIDA,
    Ferramenta,
    LimitesOrcamento,
    Orcamento,
    RecusaRegra,
    executar_ferramenta,
)


@pytest.fixture
def repo(tmp_path):
    db = Database(tmp_path / "f.db")
    init_db(db)
    return MenteRepository(db)


@pytest.fixture
def sid(repo):
    repo.ativar("UC1", "pessoa")
    return repo.abrir_sessao("UC1", "ciclo_manual", "pessoa", "m")


class Vazio(BaseModel):
    pass


class ComN(BaseModel):
    n: int


def _f(fn, entrada=Vazio):
    return Ferramenta(nome="g", descricao="d", entrada=entrada, executar=fn)


def _passo(repo, sid):
    return repo.sessao("UC1", sid)["passos"][0]


def test_ferramenta_desconhecida_grava_erro_e_devolve_texto(repo, sid):
    texto = executar_ferramenta(repo, sid, {}, "x", {})
    p = _passo(repo, sid)
    assert p["estado"] == "erro"
    assert p["saida"] == {"erro": "ferramenta_desconhecida", "nome": "x"}
    assert "ferramenta_desconhecida" in texto


def test_argumentos_invalidos(repo, sid):
    texto = executar_ferramenta(repo, sid, {"g": _f(lambda a: 1, ComN)}, "g", {"n": "abc"})
    assert _passo(repo, sid)["estado"] == "erro"
    assert "argumentos_invalidos" in texto


def test_recusa_regra_vira_recusado(repo, sid):
    def f(a):
        raise RecusaRegra("x", "nao pode")

    texto = executar_ferramenta(repo, sid, {"g": _f(f)}, "g", {})
    p = _passo(repo, sid)
    assert p["estado"] == "recusado"
    assert p["saida"] == {"recusado": "x", "mensagem": "nao pode"}
    assert "recusado" in texto


def test_excecao_vira_erro_sem_propagar(repo, sid):
    def f(a):
        raise RuntimeError("boom")

    texto = executar_ferramenta(repo, sid, {"g": _f(f)}, "g", {})
    p = _passo(repo, sid)
    assert p["estado"] == "erro"
    assert p["saida"]["erro"] == "falha_ferramenta"
    assert p["saida"]["tipo"] == "RuntimeError"
    assert "boom" in texto


def test_sucesso_ok(repo, sid):
    texto = executar_ferramenta(repo, sid, {"g": _f(lambda a: {"a": "é"})}, "g", {})
    assert _passo(repo, sid)["estado"] == "ok"
    assert texto == '{"a": "é"}'


def test_saida_grande_truncada_para_modelo_integra_no_log(repo, sid):
    grande = _f(lambda a: {"t": "x" * 20000})
    texto = executar_ferramenta(repo, sid, {"g": grande}, "g", {})
    assert texto.endswith("íntegra no log]") and len(texto) < LIMITE_SAIDA + 100
    assert len(json.dumps(repo.sessao("UC1", sid)["passos"][0]["saida"])) > LIMITE_SAIDA


def _lim(**kw):
    base = dict(
        max_ferramentas=100, max_tokens=10**9, max_custo_usd=100.0, custo_dia_restante_usd=100.0,
        max_cota=10**6,
    )
    base.update(kw)
    return LimitesOrcamento(**base)


@pytest.mark.parametrize("limites,acao,esperado", [
    (dict(max_ferramentas=2), "ferr", "ferramentas"),
    (dict(max_tokens=100), "tok", "tokens"),
    (dict(max_custo_usd=0.001), "custo", "custo_ciclo"),
    (dict(custo_dia_restante_usd=0.0), "nada", "custo_dia"),
])
def test_orcamento_esgota(limites, acao, esperado):
    o = Orcamento(_lim(**limites), "claude-sonnet-5-5")
    if acao == "ferr":
        o.registrar_ferramenta()
        o.registrar_ferramenta()
    elif acao == "tok":
        o.registrar_modelo(80, 20)
    elif acao == "custo":
        o.registrar_modelo(1000, 0)
    assert o.esgotado() == esperado


def test_cota_esgota_orcamento():
    o = Orcamento(_lim(max_cota=3), "claude-sonnet-5-5")
    o.registrar_cota(2)
    assert o.esgotado() is None
    o.registrar_cota(1)
    assert o.esgotado() == "cota_youtube" and o.uso.cota == 3


def test_cota_testada_depois_de_ferramentas_e_antes_de_tokens():
    o = Orcamento(_lim(max_cota=1, max_ferramentas=1, max_tokens=10), "claude-sonnet-5-5")
    o.registrar_cota(1)
    o.registrar_modelo(10, 0)
    assert o.esgotado() == "cota_youtube"
    o.registrar_ferramenta()
    assert o.esgotado() == "ferramentas"


def test_nao_esgotado():
    o = Orcamento(_lim(), "claude-sonnet-5-5")
    o.registrar_modelo(10, 5)
    assert o.esgotado() is None
    assert o.uso.tokens_entrada == 10 and o.uso.ferramentas == 0


def test_custo_desconhecido_nao_estoura_custo():
    o = Orcamento(_lim(max_custo_usd=0.0), "modelo-x")
    o.registrar_modelo(10, 10)
    assert o.uso.custo_usd is None
    assert o.esgotado() is None


def test_saida_nao_serializavel_e_gravada_sem_propagar(repo, sid):
    from datetime import datetime

    texto = executar_ferramenta(repo, sid, {"g": _f(lambda a: {"quando": datetime(2026, 1, 2)})}, "g", {})
    assert _passo(repo, sid)["estado"] == "ok"
    assert "2026-01-02" in texto


def test_validation_error_dentro_da_ferramenta_e_falha_ferramenta(repo, sid):
    def f(a):
        ComN.model_validate({"n": "abc"})

    executar_ferramenta(repo, sid, {"g": _f(f)}, "g", {})
    p = _passo(repo, sid)
    assert p["estado"] == "erro"
    assert p["saida"]["erro"] == "falha_ferramenta"
    assert p["saida"]["tipo"] == "ValidationError"


def test_orcamento_usa_preco_sobrescrito():
    o = Orcamento(_lim(max_custo_usd=1.0), "gpt-x", (2.0, 8.0))
    o.registrar_modelo(250_000, 0)
    assert o.uso.custo_usd == pytest.approx(0.5)
    o.registrar_modelo(250_000, 0)
    assert o.esgotado() == "custo_ciclo"
