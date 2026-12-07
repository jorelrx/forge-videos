from __future__ import annotations

import pytest

from forge.domain.shorts import Descarte, PropostaShort, TrechoBase
from forge.repositories.connection import Database
from forge.repositories.migrations import LATEST_SCHEMA_VERSION, MIGRATIONS, migrate
from forge.repositories.shorts import LoteEmAndamento, ShortsRepository, liberar_lotes_orfaos


def _proposta(n: int) -> PropostaShort:
    return PropostaShort(
        gancho=f"gancho {n}",
        ideia=f"ideia {n}",
        trecho_base=TrechoBase(secao="Gancho", trecho=f"trecho {n}"),
        fontes=["livro/cap1"],
    )


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "forge.db")
    migrate(db)
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT INTO videos (id, tema, created_at, updated_at) VALUES ('v','T','x','x')"
        )
        for rid in ("r1", "r2", "s1", "s2"):
            conn.execute(
                "INSERT INTO runs (id, video_id, status, priority, queue_position, "
                "config_snapshot_json, workflow_version, git_commit, created_at) "
                "VALUES (?, 'v', 'completed', 50, 1, '{}', 1, 'g', 'x')",
                (rid,),
            )
    return db


@pytest.fixture
def repo(db):
    return ShortsRepository(db)


def _lote_pronto(repo, n=2, run_id="r1"):
    lote = repo.reservar_lote(run_id, "sha")
    repo.concluir_lote(lote, [_proposta(i) for i in range(n)], [])
    return repo.listar(run_id)[0]


def test_migracao_9_para_10_cria_tabelas(tmp_path):
    db = Database(tmp_path / "v9.db")
    migrate(db)
    with db.transaction(immediate=True) as conn:
        conn.execute("ALTER TABLE mente_canal_eventos DROP COLUMN detalhe")
        for t in ("mente_canal_heatmaps", "mente_canal_comentarios", "demanda_termos",
                  "mente_canal_decisoes", "mente_canal_publicacoes", "mente_canal_fluxo_versoes", "mente_canal_janelas", "mente_canal_formatos_video",
                  "mente_canal_cota", "mente_canal_licoes", "mente_canal_analises",
                  "mente_canal_transcricoes", "mente_canal_retratos",
                  "mente_canal_videos_estudados", "mente_canal_canais_estudados",
                  "mente_canal_referencias", "mente_canal_gastos", "mente_canal_relatorios", "mente_canal_notas",
                  "mente_canal_passos",
                  "mente_canal_mensagens", "mente_canal_sessoes", "mente_canal_eventos",
                  "mentes_canal", "shorts_propostas", "shorts_lotes"):
            conn.execute(f"DROP TABLE {t}")
        for _t in ("atividades", "atividades_retroativas", "producao_runs", "metricas_video_dia", "retencao_video", "trafego_video", "videos_coleta", "reporting_jobs", "configuracao_modelos", "mente_canal_agenda_tentativas", "mente_canal_indicacoes", "mente_canal_familias", "mente_canal_agentes"):
            conn.execute(f"DROP TABLE {_t}")
        conn.execute("UPDATE schema_version SET version = 9")
    assert migrate(db) == LATEST_SCHEMA_VERSION
    with db.connection() as conn:
        tabelas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"shorts_lotes", "shorts_propostas"} <= tabelas
        assert conn.execute("SELECT version FROM schema_version").fetchone()[0] == LATEST_SCHEMA_VERSION
    assert 9 in MIGRATIONS


def test_segundo_lote_gerando_recusa(repo):
    repo.reservar_lote("r1", "a")
    with pytest.raises(LoteEmAndamento):
        repo.reservar_lote("r1", "a")
    repo.reservar_lote("r2", "a")


def test_lote_concluido_libera_novo(repo):
    lote = repo.reservar_lote("r1", "a")
    repo.concluir_lote(lote, [_proposta(0)], [Descarte(indice=1, codigo="c", motivo="m")])
    novo = repo.reservar_lote("r1", "b")
    assert novo != lote
    views = repo.listar("r1")
    assert [v.id for v in views] == [novo, lote]
    anterior = views[1]
    assert anterior.status == "pronto" and anterior.concluido_em
    assert anterior.descartes[0].codigo == "c"
    assert anterior.propostas[0].proposta == _proposta(0)
    assert anterior.propostas[0].status == "proposta"


def test_lote_falhado_libera_novo(repo):
    lote = repo.reservar_lote("r1", "a")
    repo.falhar_lote(lote, "erro", [Descarte(indice=0, codigo="c", motivo="m")])
    view = repo.listar("r1")[0]
    assert view.status == "falhou" and view.erro == "erro" and len(view.descartes) == 1
    repo.reservar_lote("r1", "a")


def test_aprovar_e_idempotente(repo, db):
    lote = _lote_pronto(repo)
    p1, p2 = (p.id for p in lote.propostas)
    chamadas = []

    def criar(p):
        chamadas.append(p)
        return f"s{len(chamadas)}"

    with db.transaction(immediate=True) as conn:
        assert repo.aprovar(conn, [p1], criar_run=criar) == {p1: "s1"}
    with db.transaction(immediate=True) as conn:
        again = repo.aprovar(conn, [p1, p2], criar_run=criar)
    assert again == {p1: "s1", p2: "s2"} and len(chamadas) == 2
    views = {p.id: p for p in repo.listar("r1")[0].propostas}
    assert views[p1].status == "aprovada" and views[p1].short_run_id == "s1"


def test_aprovar_descartada_recusa(repo, db):
    lote = _lote_pronto(repo)
    p1 = lote.propostas[0].id
    repo.descartar([p1])
    with pytest.raises(ValueError):
        with db.transaction(immediate=True) as conn:
            repo.aprovar(conn, [p1], criar_run=lambda p: "s1")


def test_descartar_so_afeta_propostas(repo, db):
    lote = _lote_pronto(repo)
    p1, p2 = (p.id for p in lote.propostas)
    with db.transaction(immediate=True) as conn:
        repo.aprovar(conn, [p1], criar_run=lambda p: "s1")
    repo.descartar([p1, p2])
    views = {p.id: p.status for p in repo.listar("r1")[0].propostas}
    assert views == {p1: "aprovada", p2: "descartada"}


def test_orfaos_viram_falhou(repo, db):
    repo.reservar_lote("r1", "a")
    assert liberar_lotes_orfaos(db) == 1
    view = repo.listar("r1")[0]
    assert view.status == "falhou" and view.erro == "interrompido"
    assert liberar_lotes_orfaos(db) == 0


def test_concluir_e_falhar_so_mexem_em_lote_gerando(repo):
    lote = repo.reservar_lote("r1", "sha")
    repo.falhar_lote(lote, "geracao_indisponivel")
    repo.concluir_lote(lote, [_proposta(0)], [])
    view = repo.listar("r1")[0]
    assert view.status == "falhou" and view.propostas == []

    pronto = _lote_pronto(repo, n=1, run_id="r2")
    repo.falhar_lote(pronto.id, "tarde_demais")
    view = repo.listar("r2")[0]
    assert view.status == "pronto" and view.erro is None and len(view.propostas) == 1
