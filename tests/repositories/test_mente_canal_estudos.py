from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from forge.repositories.connection import Database
from forge.repositories.mente_canal import MenteRepository
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.repositories.migrations import LATEST_SCHEMA_VERSION, migrate
from forge.repositories.schema import init_db

C = "UC1"
FUSO = ZoneInfo("America/Sao_Paulo")


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "f.db")
    init_db(db)
    return db


@pytest.fixture
def repo(db):
    return EstudosRepository(db)


def _ref(repo, ref, estado, origem="criador"):
    return repo.salvar_referencia(
        C, ref, titulo="T", handle="h", estado=estado, origem=origem,
        origem_detalhe=None, conta="pessoa",
    )


def _video(video_id, **kw):
    base = {
        "video_id": video_id, "ref_canal_id": "UCr", "titulo": video_id, "formato": "longo",
        "views": 10, "publicado_em": "2026-01-01T00:00:00+00:00",
    }
    return {**base, **kw}


def test_migracao_v12_cria_tabelas_e_coluna_detalhe(tmp_path):
    db = Database(tmp_path / "v11.db")
    migrate(db)
    novas = (
        "mente_canal_cota", "mente_canal_licoes", "mente_canal_analises",
        "mente_canal_transcricoes", "mente_canal_retratos", "mente_canal_videos_estudados",
        "mente_canal_canais_estudados", "mente_canal_referencias",
    )
    with db.transaction(immediate=True) as conn:
        for t in novas:
            conn.execute(f"DROP TABLE {t}")
        for t in ("mente_canal_heatmaps", "mente_canal_comentarios", "demanda_termos",
                  "mente_canal_decisoes", "mente_canal_publicacoes", "mente_canal_fluxo_versoes", "mente_canal_janelas", "mente_canal_formatos_video"):
            conn.execute(f"DROP TABLE {t}")
        conn.execute("ALTER TABLE mente_canal_eventos DROP COLUMN detalhe")
        conn.execute(
            "INSERT INTO mente_canal_eventos (canal_id, conta_id, acao, criado_em) "
            "VALUES ('UC1', 'p', 'ativar', '2026-01-01T00:00:00+00:00')"
        )
        for _t in ("atividades", "atividades_retroativas", "producao_runs", "metricas_video_dia", "retencao_video", "trafego_video", "videos_coleta", "reporting_jobs", "configuracao_modelos", "mente_canal_agenda_tentativas", "mente_canal_indicacoes", "mente_canal_familias"):
            conn.execute(f"DROP TABLE {_t}")
        conn.execute("ALTER TABLE mentes_canal DROP COLUMN agenda_ligada")
        for _i in ("idx_mente_canal_agente_unico", "idx_mente_canal_sessoes_fila"):
            conn.execute(f"DROP INDEX {_i}")
        conn.execute("DROP TABLE mente_canal_agentes")
        for _c in ("provider", "preco_entrada_usd_mtok", "preco_saida_usd_mtok",
                   "enfileirada_em", "prioridade", "ordem_fila", "resultado"):
            conn.execute(f"ALTER TABLE mente_canal_sessoes DROP COLUMN {_c}")
        conn.execute("UPDATE schema_version SET version = 11")
    assert migrate(db) == LATEST_SCHEMA_VERSION
    with db.connection() as conn:
        tabelas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert set(novas) <= tabelas
    assert len(novas) == 8
    eventos = MenteRepository(db).eventos("UC1")
    assert len(eventos) == 1 and eventos[0]["detalhe"] is None


def test_referencia_lista_nao_e_rebaixada_por_sugestao(repo):
    _ref(repo, "UCx", "lista", "criador")
    r = _ref(repo, "UCx", "sugerido", "busca")
    assert r["estado"] == "lista" and r["origem"] == "criador"


def test_referencia_descartada_nao_volta_como_sugestao(repo):
    _ref(repo, "UCx", "descartado")
    assert _ref(repo, "UCx", "sugerido", "busca")["estado"] == "descartado"
    assert _ref(repo, "UCx", "lista")["estado"] == "lista"


def test_mudar_estado_e_remover_referencia(repo):
    _ref(repo, "UCx", "sugerido", "busca")
    assert repo.mudar_estado_referencia(C, "UCx", "lista")["estado"] == "lista"
    with pytest.raises(KeyError):
        repo.mudar_estado_referencia(C, "UCnada", "lista")
    repo.remover_referencia(C, "UCx")
    assert repo.referencia(C, "UCx") is None
    with pytest.raises(KeyError):
        repo.remover_referencia(C, "UCx")


def test_video_upsert_nao_duplica_e_guarda_tags(repo):
    repo.salvar_video(C, _video("v1", views=10, tags=["x"]))
    repo.salvar_video(C, _video("v1", views=20, tags=["a", "b"]))
    assert len(repo.videos_do_canal(C, "UCr")) == 1
    v = repo.video(C, "v1")
    assert v["views"] == 20 and v["tags"] == ["a", "b"]
    assert v["transcricao_estado"] == "pendente"


def test_salvar_video_so_com_estatisticas_preserva_estado_coletado(repo):
    repo.salvar_video(C, _video(
        "v1", views=10, transcricao_estado="ok", thumbnail_arquivo="t.jpg", outlier=2.5,
        transcricao_motivo="m",
    ))
    repo.salvar_video(C, _video("v1", views=99))
    v = repo.video(C, "v1")
    assert v["views"] == 99
    assert v["transcricao_estado"] == "ok"
    assert v["thumbnail_arquivo"] == "t.jpg"
    assert v["outlier"] == 2.5
    assert v["transcricao_motivo"] == "m"


def test_videos_filtra_por_formato_outlier_licao_e_data(repo):
    repo.salvar_video(C, _video("v1", formato="longo", publicado_em="2026-03-01T00:00:00+00:00"))
    repo.salvar_video(C, _video("v2", formato="short", publicado_em="2026-02-01T00:00:00+00:00"))
    repo.salvar_video(C, _video("v3", formato="longo", publicado_em="2026-01-01T00:00:00+00:00"))
    repo.salvar_video(C, _video("v4", formato="longo", publicado_em="2025-12-01T00:00:00+00:00"))
    repo.atualizar_outliers(C, {"v1": 3.0, "v2": 5.0, "v3": 1.0, "v4": None})
    repo.gravar_licao(C, None, "regra", "baixa", 1, ["v1"])

    ids = lambda **kw: [v["video_id"] for v in repo.videos(C, **kw)]  # noqa: E731
    base = dict(ref=None, formato=None, outlier_min=None, com_licao=None, desde=None, limite=10)
    assert ids(**base, ordem="outlier") == ["v2", "v1", "v3", "v4"]
    assert ids(**base, ordem="data") == ["v1", "v2", "v3", "v4"]
    assert ids(**{**base, "formato": "longo"}, ordem="outlier") == ["v1", "v3", "v4"]
    assert ids(**{**base, "outlier_min": 2.0}, ordem="outlier") == ["v2", "v1"]
    assert ids(**{**base, "com_licao": True}, ordem="data") == ["v1"]
    assert ids(**{**base, "com_licao": False}, ordem="data") == ["v2", "v3", "v4"]
    assert ids(**{**base, "desde": "2026-01-15"}, ordem="data") == ["v1", "v2"]
    assert ids(**{**base, "formato": "longo", "outlier_min": 2.0, "desde": "2026-01-15"},
               ordem="outlier") == ["v1"]
    assert ids(**{**base, "limite": 2}, ordem="outlier") == ["v2", "v1"]


def test_licao_guarda_videos_e_lista_por_video(repo):
    repo.gravar_licao(C, None, "primeira", "media", 3, ["v1", "v2"])
    repo.gravar_licao(C, None, "segunda", "baixa", 1, ["v3"])
    repo.gravar_licao(C, None, "terceira", "baixa", 1, ["v22"])
    assert [x["regra"] for x in repo.licoes(C)] == ["terceira", "segunda", "primeira"]
    so_v2 = repo.licoes(C, video_id="v2")
    assert [x["regra"] for x in so_v2] == ["primeira"]
    assert so_v2[0]["videos"] == ["v1", "v2"]


def test_cota_do_dia_soma_por_operacao_no_dia_local(repo):
    ontem = datetime(2026, 11, 25, 23, 30, tzinfo=FUSO).astimezone(UTC)
    hoje = datetime(2026, 11, 26, 0, 10, tzinfo=FUSO).astimezone(UTC)
    repo.registrar_cota(C, None, "search", 100, quando=ontem)
    repo.registrar_cota(C, None, "search", 100, quando=hoje)
    repo.registrar_cota(C, None, "videos", 1, quando=hoje)
    dia = date(2026, 11, 26)
    assert repo.cota_do_dia(C, dia, FUSO) == 101
    assert repo.cota_do_dia(C, dia, FUSO, operacao="search") == 100
    assert repo.cota_do_dia(C, date(2026, 11, 25), FUSO) == 100
    assert repo.cota_do_dia("outro", dia, FUSO) == 0


def test_retratos_e_transcricao_e_analise(repo):
    t1 = datetime(2026, 1, 1, tzinfo=UTC)
    t2 = datetime(2026, 1, 2, tzinfo=UTC)
    repo.gravar_retrato(C, "v1", 1, 2, 3, t1)
    repo.gravar_retrato(C, "v1", 4, 5, 6, t2)
    assert [r["views"] for r in repo.retratos(C, "v1")] == [1, 4]
    assert repo.ultimo_retrato(C, "v1")["views"] == 4
    assert repo.ultimo_retrato(C, "v9") is None
    repo.salvar_transcricao(C, "v1", "pt", "a")
    repo.salvar_transcricao(C, "v1", "pt", "b")
    assert repo.transcricao(C, "v1")["texto"] == "b"
    repo.gravar_analise(C, "v1", None, {"k": 1})
    repo.gravar_analise(C, "v1", None, {"k": 2})
    assert repo.ultima_analise(C, "v1")["analise"] == {"k": 2}


def test_canal_estudado_upsert(repo):
    repo.salvar_canal_estudado(C, {"ref_canal_id": "UCr", "titulo": "A", "inscritos": 1})
    repo.salvar_canal_estudado(C, {"ref_canal_id": "UCr", "titulo": "B", "inscritos": 2})
    assert len(repo.canais_estudados(C)) == 1
    assert repo.canal_estudado(C, "UCr")["titulo"] == "B"


def test_registrar_evento_com_detalhe(db):
    mente = MenteRepository(db)
    mente.registrar_evento(C, "pessoa", "referencia_aceita", "UCx")
    assert mente.eventos(C)[0]["detalhe"] == "UCx"
    with pytest.raises(ValueError):
        mente.registrar_evento(C, "pessoa", "inexistente", None)  # type: ignore[arg-type]


def test_v15_cria_tabelas_e_coluna(tmp_path):
    db = Database(tmp_path / "n.db")
    migrate(db)
    with db.connection() as c:
        nomes = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        cols = {r[1] for r in c.execute("PRAGMA table_info(mente_canal_transcricoes)")}
    assert {"mente_canal_heatmaps", "mente_canal_comentarios", "demanda_termos"} <= nomes
    assert "segmentos_json" in cols


def test_v14_para_v15_preserva_transcricoes(tmp_path):
    db = Database(tmp_path / "v14.db")
    migrate(db)
    with db.transaction(immediate=True) as c:
        for t in ("mente_canal_heatmaps", "mente_canal_comentarios", "demanda_termos"):
            c.execute(f"DROP TABLE {t}")
        c.execute("ALTER TABLE mente_canal_transcricoes DROP COLUMN segmentos_json")
        c.execute(
            "INSERT INTO mente_canal_transcricoes (canal_id, video_id, idioma, texto, coletada_em) "
            "VALUES ('UC1', 'v1', 'pt', 'oi', 'x')"
        )
        for _t in ("atividades", "atividades_retroativas", "producao_runs", "metricas_video_dia", "retencao_video", "trafego_video", "videos_coleta", "reporting_jobs", "configuracao_modelos", "mente_canal_agenda_tentativas", "mente_canal_indicacoes", "mente_canal_familias"):
            c.execute(f"DROP TABLE {_t}")
        c.execute("ALTER TABLE mentes_canal DROP COLUMN agenda_ligada")
        for _c in ("views_engajadas", "minutos", "duracao_media_s", "curtidas", "comentarios",
                   "compartilhamentos", "inscritos_ganhos", "inscritos_perdidos"):
            c.execute(f"ALTER TABLE mente_canal_janelas DROP COLUMN {_c}")
        c.execute("ALTER TABLE mente_canal_fluxo_versoes DROP COLUMN metrica_alvo")
        for _i in ("idx_mente_canal_agente_unico", "idx_mente_canal_sessoes_fila"):
            c.execute(f"DROP INDEX {_i}")
        c.execute("DROP TABLE mente_canal_agentes")
        for _c in ("provider", "preco_entrada_usd_mtok", "preco_saida_usd_mtok",
                   "enfileirada_em", "prioridade", "ordem_fila", "resultado"):
            c.execute(f"ALTER TABLE mente_canal_sessoes DROP COLUMN {_c}")
        c.execute("UPDATE schema_version SET version = 14")
    assert migrate(db) == LATEST_SCHEMA_VERSION
    t = EstudosRepository(db).transcricao("UC1", "v1")
    assert t["texto"] == "oi" and t["segmentos"] is None


def test_transcricao_com_segmentos_roundtrip(repo):
    segs = [{"inicio": 0.0, "duracao": 2.5, "texto": "olá ção"}]
    repo.salvar_transcricao(C, "v1", "pt", "olá ção", segmentos=segs)
    assert repo.transcricao(C, "v1")["segmentos"] == segs
    repo.salvar_transcricao(C, "v1", "pt", "outro")
    assert repo.transcricao(C, "v1")["segmentos"] is None


def test_comentario_cortado_em_500_e_substituido(repo):
    quando = datetime(2026, 11, 28, 12, tzinfo=UTC)
    repo.substituir_comentarios(C, "v1", [
        {"comentario_id": "a", "texto": "x" * 900, "curtidas": 5, "resposta": False},
        {"comentario_id": "b", "texto": "oi", "curtidas": 9, "resposta": True,
         "publicado_em": "2026-01-01T00:00:00+00:00", "autor": "nunca"},
    ], quando=quando)
    cs = repo.comentarios(C, "v1")
    assert [c["comentario_id"] for c in cs] == ["b", "a"]
    assert len(cs[1]["texto"]) == 500 and cs[0]["resposta"] is True
    assert all("autor" not in c for c in cs)
    assert repo.comentarios_coletados_em(C, "v1") is not None
    repo.substituir_comentarios(C, "v1", [{"comentario_id": "c", "texto": "novo"}], quando=quando)
    repo.substituir_comentarios(C, "v2", [{"comentario_id": "d", "texto": "outro"}], quando=quando)
    assert [c["comentario_id"] for c in repo.comentarios(C, "v1")] == ["c"]
    assert repo.comentarios_coletados_em(C, "vazio") is None


def test_heatmap_sem_heatmap_roundtrip(repo):
    quando = datetime(2026, 11, 28, 12, tzinfo=UTC)
    assert repo.heatmap(C, "v1") is None
    repo.salvar_heatmap(C, "v1", estado="sem_heatmap", pontos=None, capitulos=[], quando=quando)
    h = repo.heatmap(C, "v1")
    assert h["estado"] == "sem_heatmap" and h["pontos"] is None and h["capitulos"] == []
    pontos = [{"start_time": 0.0, "end_time": 5.0, "value": 1.0}]
    caps = [{"start_time": 0.0, "title": "Início", "end_time": 5.0}]
    repo.salvar_heatmap(C, "v1", estado="ok", pontos=pontos, capitulos=caps, quando=quando)
    h = repo.heatmap(C, "v1")
    assert h["estado"] == "ok" and h["pontos"] == pontos and h["capitulos"] == caps
