from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime

import pytest

from forge.domain.fluxo_geracao import FluxoGeracao
from forge.domain.mente_canal_experimentos import TransicaoInvalida
from forge.repositories.connection import Database
from forge.repositories.fluxos_geracao import FluxosGeracaoRepository
from forge.repositories.mente_canal import MenteRepository
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.repositories.mente_canal_experimentos import ExperimentosRepository
from forge.repositories.migrations import LATEST_SCHEMA_VERSION
from forge.repositories.schema import init_db

C = "UC1"
AGORA = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "f.db")
    init_db(db)
    return db


@pytest.fixture
def repo(db):
    return ExperimentosRepository(db)


def _fluxo(n="1"):
    return FluxoGeracao(id=f"personalizado-{n}", nome="N", descricao="D", instrucoes=f"instr {n}")


def test_migracao_v13_cria_tabelas(db):
    with db.connection() as conn:
        versao = conn.execute("SELECT version FROM schema_version").fetchone()[0]
        tabelas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert versao == LATEST_SCHEMA_VERSION
    assert {"mente_canal_fluxo_versoes", "mente_canal_janelas", "mente_canal_formatos_video"} <= tabelas


def test_criar_fluxo_mente_grava_fluxo_versao_e_aplicacao(db, repo):
    licao = EstudosRepository(db).gravar_licao(C, None, "regra", "baixa", 1, ["v1"])
    fluxo = _fluxo()
    repo.criar_fluxo_mente(
        C, fluxo, sessao_id=None, raciocinio="porque", licoes=[licao],
        base_fluxo_id="padrao", quando=AGORA,
    )
    assert FluxosGeracaoRepository(db).obter(fluxo.id, canal_id=C) is not None
    v = repo.versao(C, fluxo.id, fluxo.versao)
    assert v["estado"] == "experimental" and v["origem"] == "mente"
    assert v["licoes"] == [licao] and v["base_fluxo_id"] == "padrao"
    [l] = EstudosRepository(db).licoes(C)
    assert l["aplicacoes"] == [{
        "tipo": "fluxo", "fluxo_id": fluxo.id, "versao": fluxo.versao,
        "sessao_id": None, "em": "2026-11-27T12:00:00.000000+00:00",
    }]


def test_criar_fluxo_mente_e_atomico(db, repo):
    licao_outro = EstudosRepository(db).gravar_licao("UC2", None, "regra", "baixa", 1, ["v1"])
    fluxo = _fluxo()
    with pytest.raises(KeyError):
        repo.criar_fluxo_mente(
            C, fluxo, sessao_id=None, raciocinio="r", licoes=[licao_outro],
            base_fluxo_id=None, quando=AGORA,
        )
    assert FluxosGeracaoRepository(db).obter(fluxo.id, canal_id=C) is None
    assert repo.versoes(C) == []


def test_decidir_registra_estado_e_evento(db, repo):
    kw = dict(conta="p", origem_padrao="embutido", quando=AGORA)
    assert repo.decidir(C, "padrao", "abc", "aprovar", motivo=None, **kw) == "aprovado"
    assert repo.versao(C, "padrao", "abc")["origem"] == "embutido"
    assert repo.decidir(C, "padrao", "abc", "rebaixar", motivo="caiu", **kw) == "rebaixado"
    v = repo.versao(C, "padrao", "abc")
    assert v["estado"] == "rebaixado" and v["motivo"] == "caiu" and v["decidido_por"] == "p"
    assert repo.rebaixamentos(C, 5)[0]["motivo"] == "caiu"
    eventos = MenteRepository(db).eventos(C)
    aprovados = [e for e in eventos if e["acao"] == "fluxo_aprovado"]
    assert len(aprovados) == 1
    assert json.loads(aprovados[0]["detalhe"])["fluxo_id"] == "padrao"
    assert json.loads(aprovados[0]["detalhe"])["versao"] == "abc"
    repo.decidir(C, "padrao", "abc", "aprovar", motivo=None, **kw)
    with pytest.raises(TransicaoInvalida):
        repo.decidir(C, "padrao", "abc", "aprovar", motivo=None, **kw)
    eventos = MenteRepository(db).eventos(C)
    assert len([e for e in eventos if e["acao"] == "fluxo_aprovado"]) == 2


def test_aprovar_duas_vezes_direto_recusa_e_grava_um_evento(db, repo):
    kw = dict(conta="p", motivo=None, origem_padrao="mente", quando=AGORA)
    repo.decidir(C, "f", "v", "aprovar", **kw)
    with pytest.raises(TransicaoInvalida):
        repo.decidir(C, "f", "v", "aprovar", **kw)
    eventos = MenteRepository(db).eventos(C)
    assert len([e for e in eventos if e["acao"] == "fluxo_aprovado"]) == 1


def test_janela_manual_nao_sobrescreve_analytics(repo):
    repo.salvar_janela(C, "v", 7, views=100, pct=None, origem="analytics", quando=AGORA)
    repo.salvar_janela(C, "v", 7, views=50, pct=None, origem="manual", quando=AGORA)
    assert repo.janelas(C)[("v", 7)]["views"] == 100
    repo.salvar_janela(C, "w", 7, views=50, pct=None, origem="manual", quando=AGORA)
    repo.salvar_janela(C, "w", 7, views=100, pct=None, origem="analytics", quando=AGORA)
    j = repo.janelas(C)[("w", 7)]
    assert j["views"] == 100 and j["origem"] == "analytics"


def test_releitura_sem_medias_do_analytics_mantem_as_guardadas(repo):
    repo.salvar_janela(C, "v", 7, views=100, pct=42.0, origem="analytics", quando=AGORA,
                       extras={"duracao_media_s": 31})
    repo.salvar_janela(C, "v", 7, views=110, pct=None, origem="analytics", quando=AGORA)
    j = repo.janelas(C)[("v", 7)]
    assert j["views"] == 110 and j["percentual_assistido"] == 42.0 and j["duracao_media_s"] == 31


def test_analytics_sobre_manual_nao_herda_o_percentual_manual(repo):
    repo.salvar_janela(C, "v", 7, views=50, pct=80.0, origem="manual", quando=AGORA,
                       extras={"duracao_media_s": 99})
    repo.salvar_janela(C, "v", 7, views=100, pct=None, origem="analytics", quando=AGORA)
    j = repo.janelas(C)[("v", 7)]
    assert j["origem"] == "analytics" and j["percentual_assistido"] is None
    assert j["duracao_media_s"] is None


def test_formatos(repo):
    repo.salvar_formato(C, "v", 30, "short", AGORA)
    repo.salvar_formato(C, "v", 600, "longo", AGORA)
    assert repo.formatos(C) == {"v": "longo"}


def test_experimentais_da_mente_conta_so_experimental_mente(db, repo):
    for n in ("1", "2"):
        f = _fluxo(n)
        repo.criar_fluxo_mente(
            C, f, sessao_id=None, raciocinio="r", licoes=[], base_fluxo_id=None, quando=AGORA,
        )
    repo.decidir(C, "personalizado-2", _fluxo("2").versao, "aprovar",
                 conta="p", motivo=None, origem_padrao="mente", quando=AGORA)
    repo.decidir(C, "padrao", "abc", "rebaixar", conta="p", motivo=None,
                 origem_padrao="embutido", quando=AGORA)
    assert repo.experimentais_da_mente(C) == 1


def test_migracao_v20_acrescenta_metrica_alvo(db):
    with db.connection() as conn:
        colunas = {r[1] for r in conn.execute("PRAGMA table_info(mente_canal_fluxo_versoes)")}
    assert "metrica_alvo" in colunas
    insert = ("INSERT INTO mente_canal_fluxo_versoes (canal_id, fluxo_id, versao, estado, origem, "
              "criada_em, metrica_alvo) VALUES ('UC1', 'f', 'v', 'experimental', 'criador', 'x', ?)")
    with db.transaction() as conn:
        conn.execute(insert, (None,))
    with pytest.raises(sqlite3.IntegrityError):
        with db.transaction() as conn:
            conn.execute(insert.replace("'v'", "'w'"), ("outra",))


def test_definir_alvo_cria_linha_e_evento(db, repo):
    repo.definir_alvo(C, "comentarios", "abc", "views_d7", conta="ana",
                      origem_padrao="embutido", quando=AGORA)
    v = repo.versao(C, "comentarios", "abc")
    assert v["estado"] == "experimental" and v["origem"] == "embutido"
    assert v["metrica_alvo"] == "views_d7"
    [e] = [e for e in MenteRepository(db).eventos(C) if e["acao"] == "fluxo_alvo_definido"]
    assert e["conta_id"] == "ana"
    assert json.loads(e["detalhe"]) == {
        "fluxo_id": "comentarios", "versao": "abc", "metrica_alvo": "views_d7"}
    repo.definir_alvo(C, "comentarios", "abc", None, conta="ana",
                      origem_padrao="embutido", quando=AGORA)
    assert repo.versao(C, "comentarios", "abc")["metrica_alvo"] is None
    assert len([e for e in MenteRepository(db).eventos(C)
                if e["acao"] == "fluxo_alvo_definido"]) == 2
