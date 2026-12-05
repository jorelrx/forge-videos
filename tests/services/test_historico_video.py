from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import pytest

from forge.domain.embalagem import Capitulo, Embalagem, ThumbnailProposta
from forge.infrastructure.config import Settings
from forge.repositories.connection import Database
from forge.repositories.mente_canal_experimentos import ExperimentosRepository
from forge.repositories.metricas_video import MetricasVideoRepository
from forge.repositories.schema import init_db
from forge.domain.mente_canal_experimentos import calcular_placar
from forge.services.historico_video import historico_video
from forge.services.mente_canal_experimentos import ExperimentosMente

C = "UC" + "c" * 22
HOJE = date(2026, 12, 5)
AGORA = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
PUB = "2026-11-20T18:00:00+00:00"  # 20/11 no fuso do Analytics


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "h.db")
    init_db(db)
    return db


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, studio_runs_dir=tmp_path / "runs",
                    mente_canal_estudos_dir=tmp_path / "estudos")


def _catalogo(db, video_id, publicado=PUB, run_id=None):
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT INTO catalogo_canal (canal_id, video_id, titulo, thumbnail, publicado_em, run_id)"
            " VALUES (?, ?, ?, ?, ?, ?)", (C, video_id, "T " + video_id, "", publicado, run_id),
        )


def _run(db, run_id):
    agora = AGORA.isoformat()
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO videos (id, tema, tese, created_at, updated_at) VALUES (?, 't', NULL, ?, ?)",
                     ("vid-" + run_id, agora, agora))
        conn.execute(
            "INSERT INTO runs (id, video_id, status, priority, queue_position, config_snapshot_json,"
            " workflow_version, git_commit, created_at, canal_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (run_id, "vid-" + run_id, "completed", 50, 1, "{}", 1, "t", agora, C))


def _formato(db, video_id, formato="longo", duracao=600):
    ExperimentosRepository(db).salvar_formato(C, video_id, duracao, formato, AGORA)


def _janela(db, video_id, n=7, views=43, pct=40.0, **extras):
    completo = {"views_engajadas": views, "minutos": 20, "duracao_media_s": 28, "curtidas": 4,
                "comentarios": 2, "compartilhamentos": 1, "inscritos_ganhos": 3, "inscritos_perdidos": 1}
    ExperimentosRepository(db).salvar_janela(
        C, video_id, n, views=views, pct=pct, origem="analytics", quando=AGORA,
        extras={**completo, **extras})


def _dias(db, video_id, linhas):
    repo = MetricasVideoRepository(db)
    with db.transaction(immediate=True) as conn:
        repo.gravar_dias(conn, C, video_id, linhas, AGORA)


def _dia(dia, views, **resto):
    base = {"dia": dia, "views": views, "views_engajadas": views, "minutos": views, "curtidas": 1,
            "comentarios": 1, "compartilhamentos": 0, "inscritos_ganhos": 1, "inscritos_perdidos": 0,
            "duracao_media": 30, "percentual_assistido": 50.0}
    return {**base, **resto}


def _coleta(db, video_id, **campos):
    repo = MetricasVideoRepository(db)
    with db.transaction(immediate=True) as conn:
        repo.marcar_coleta(conn, C, video_id, **campos)


def _historico(db, settings, video_id, periodo="d7", hoje=HOJE):
    return historico_video(db, settings, C, video_id, periodo, hoje=hoje)


def test_fora_do_catalogo_devolve_none(db, settings):
    assert _historico(db, settings, "nada") is None


def test_d7_usa_a_janela_quando_existe(db, settings):
    _catalogo(db, "v")
    _formato(db, "v")
    _janela(db, "v", 7, views=43)
    _dias(db, "v", [_dia("2026-11-20", 20), _dia("2026-11-21", 23)])
    _coleta(db, "v", dias_lidos_ate="2026-12-02")
    h = _historico(db, settings, "v")
    assert h["totais"]["views"] == 43
    assert h["totais"]["origem"] == "janela"
    assert (h["inicio"], h["fim"], h["fechado"]) == ("2026-11-20", "2026-11-26", True)
    assert len(h["dias"]) == 7
    assert sum(d["views"] for d in h["dias"]) == 43


def test_fluxo_vem_do_snapshot_da_execucao(db, settings):
    _run(db, "r1")
    with db.transaction(immediate=True) as conn:
        conn.execute("UPDATE runs SET config_snapshot_json=? WHERE id='r1'",
                     (json.dumps({"fluxo_geracao": {"id": "meu", "nome": "Meu fluxo"}}),))
    _run(db, "r2")
    _catalogo(db, "v", run_id="r1")
    _catalogo(db, "w", run_id="r2")
    _catalogo(db, "x")
    h = _historico(db, settings, "v")
    assert (h["fluxo_id"], h["fluxo_nome"]) == ("meu", "Meu fluxo")
    h2 = _historico(db, settings, "w")  # snapshot sem fluxo: o padrão
    assert h2["fluxo_id"] == "padrao" and h2["fluxo_nome"]
    h3 = _historico(db, settings, "x")  # sem execução
    assert (h3["fluxo_id"], h3["fluxo_nome"]) == (None, None)


def test_janela_manual_diz_a_origem(db, settings):
    _catalogo(db, "v")
    ExperimentosRepository(db).salvar_janela(C, "v", 7, views=30, pct=None, origem="manual", quando=AGORA)
    assert _historico(db, settings, "v")["totais"]["janela_origem"] == "manual"
    _janela(db, "v", 7, views=43)
    assert _historico(db, settings, "v")["totais"]["janela_origem"] == "analytics"
    _catalogo(db, "w")
    assert _historico(db, settings, "w")["totais"]["janela_origem"] is None


def test_periodo_lido_sem_linhas_tem_contagens_zero_e_nenhum_dia_gravado(db, settings):
    _catalogo(db, "v")
    _coleta(db, "v", dias_lidos_ate="2026-12-02")
    h = _historico(db, settings, "v")
    assert h["totais"]["views"] == 0 and h["totais"]["comentarios"] == 0
    assert h["totais"]["duracao_media_s"] is None and h["totais"]["percentual_assistido"] is None
    assert len(h["dias"]) == 7 and h["dias_gravados"] == 0
    _dias(db, "v", [_dia("2026-11-20", 5)])
    assert _historico(db, settings, "v")["dias_gravados"] == 1
    # sem leitura nenhuma o valor segue desconhecido
    _catalogo(db, "w")
    hw = _historico(db, settings, "w")
    assert hw["totais"]["views"] is None and hw["dias_gravados"] == 0


def test_d7_sem_janela_soma_os_dias(db, settings):
    _catalogo(db, "v")
    _formato(db, "v")
    _dias(db, "v", [_dia("2026-11-20", 20, minutos=10, percentual_assistido=40.0),
                    _dia("2026-11-21", 60, minutos=30, percentual_assistido=60.0)])
    _coleta(db, "v", dias_lidos_ate="2026-12-02")
    h = _historico(db, settings, "v")
    t = h["totais"]
    assert (t["views"], t["minutos"], t["comentarios"], t["origem"]) == (80, 40, 2, "dias")
    assert t["duracao_media_s"] == 30.0  # 40 min * 60 / 80 views
    assert t["percentual_assistido"] == 55.0  # média dos dias ponderada pelas views
    assert h["razao"] is None


def test_janela_antiga_completa_pelos_dias(db, settings):
    _catalogo(db, "v")
    _formato(db, "v")
    _janela(db, "v", 7, views=43, pct=41.0, comentarios=None, minutos=None)
    _dias(db, "v", [_dia("2026-11-20", 20, minutos=5), _dia("2026-11-21", 23, minutos=6)])
    _coleta(db, "v", dias_lidos_ate="2026-12-02")
    t = _historico(db, settings, "v")["totais"]
    assert (t["views"], t["percentual_assistido"]) == (43, 41.0)
    assert (t["comentarios"], t["minutos"]) == (2, 11)
    assert t["origem"] == "misto"


def test_fechado_usa_o_predicado_das_janelas(db, settings):
    _catalogo(db, "v", publicado="2026-11-26T18:00:00+00:00")
    h = _historico(db, settings, "v")  # fim = 02/12 = hoje - 3
    assert h["fim"] == "2026-12-02"
    assert h["fechado"] is False
    assert _historico(db, settings, "v", hoje=HOJE + timedelta(days=1))["fechado"] is True


def test_razao_contra_mediana_do_formato(db, settings):
    for vid, views in (("a", 16), ("b", 10), ("c", 20), ("v", 43)):
        _catalogo(db, vid)
        _formato(db, vid)
        _janela(db, vid, 7, views=views)
        _janela(db, vid, 28, views=views * 3)
    h = _historico(db, settings, "v")
    assert h["mediana_formato"] == {"valor": 18, "n": 4}
    assert h["razao"] == 2.39
    # a mesma mediana do canal que o placar mostra, em D+7 e D+28
    base = ExperimentosMente(db, settings, C).base_publico()
    entrada = calcular_placar(base.canal, {("padrao", "x"): ["a", "b", "c", "v"]})[0]
    assert h["mediana_formato"]["valor"] == entrada["d7"]["mediana_canal"]
    h28 = _historico(db, settings, "v", "d28")
    assert h28["mediana_formato"]["valor"] == entrada["d28"]["mediana_canal"] == 54
    assert h28["razao"] == round(129 / 54, 2)


def test_mediana_so_com_tres_do_mesmo_formato(db, settings):
    for vid, views, formato in (("a", 16, "longo"), ("b", 10, "short"), ("c", 20, "short"), ("v", 43, "longo")):
        _catalogo(db, vid)
        _formato(db, vid, formato)
        _janela(db, vid, 7, views=views)
    h = _historico(db, settings, "v")
    assert h["mediana_formato"] == {"valor": None, "n": 2}
    assert h["razao"] is None


def test_short_abertura_em_3_segundos_e_sem_secoes(db, settings):
    _catalogo(db, "s")
    _formato(db, "s", "short", duracao=40)
    repo = MetricasVideoRepository(db)
    with db.transaction(immediate=True) as conn:
        repo.gravar_retencao(conn, C, "s", [
            {"posicao": i / 100, "proporcao": 1.3 - i / 100, "relativa": 0.5} for i in range(1, 101)
        ], AGORA)
    _coleta(db, "s", retencao_abertura=1.2, retencao_lida_em="2026-12-01T00:00:00.000000+00:00")
    h = _historico(db, settings, "s")
    assert h["formato"] == "short" and h["duracao_s"] == 40
    assert h["retencao"]["abertura_segundos"] == 3
    assert h["retencao"]["abertura"] == 1.2
    assert len(h["retencao"]["pontos"]) == 100
    assert h["retencao"]["lida_em"] == "2026-12-01T00:00:00.000000+00:00"
    assert h["secoes"] == []


def _embalagem(run_dir, estimados):
    (run_dir / "video").mkdir(parents=True)
    emb = Embalagem(
        thumbnail=ThumbnailProposta(texto="x", prompt="y"), descricao="d", capitulos_estimados=estimados,
        capitulos=[Capitulo(secao="Gancho", titulo="Abertura", inicio_segundos=0),
                   Capitulo(secao="Espelho", titulo="Voce", inicio_segundos=90),
                   Capitulo(secao="Fecho", titulo="Fim", inicio_segundos=500)],
    )
    (run_dir / "video" / "embalagem.json").write_text(emb.model_dump_json(), encoding="utf-8")


def test_secoes_so_com_tempos_reais(db, settings):
    _run(db, "r1")
    _catalogo(db, "v", run_id="r1")
    _formato(db, "v", duracao=600)
    run_dir = settings.studio_runs_dir / "r1"
    _embalagem(run_dir, estimados=True)
    assert _historico(db, settings, "v")["secoes"] == []
    _embalagem_real = Embalagem.model_validate_json((run_dir / "video" / "embalagem.json").read_text("utf-8"))
    (run_dir / "video" / "embalagem.json").write_text(
        _embalagem_real.model_copy(update={"capitulos_estimados": False}).model_dump_json(), encoding="utf-8")
    assert _historico(db, settings, "v")["secoes"] == [
        {"secao": "Gancho", "titulo": "Abertura", "inicio_s": 0, "fim_s": 90},
        {"secao": "Espelho", "titulo": "Voce", "inicio_s": 90, "fim_s": 500},
        {"secao": "Fecho", "titulo": "Fim", "inicio_s": 500, "fim_s": 600},
    ]


def test_embalagem_ilegivel_da_lista_vazia(db, settings):
    _run(db, "r1")
    _catalogo(db, "v", run_id="r1")
    _formato(db, "v", duracao=600)
    run_dir = settings.studio_runs_dir / "r1"
    (run_dir / "video").mkdir(parents=True)
    (run_dir / "video" / "embalagem.json").write_text("{nao e json", encoding="utf-8")
    assert _historico(db, settings, "v")["secoes"] == []


def test_trafego_com_rotulo_portugues(db, settings):
    _catalogo(db, "v")
    repo = MetricasVideoRepository(db)
    with db.transaction(immediate=True) as conn:
        repo.gravar_trafego(conn, C, "v", [
            {"origem": "YT_SEARCH", "views": 30, "minutos": 12},
            {"origem": "OUTRA_NOVA", "views": 5, "minutos": 1},
        ], date(2026, 11, 20), date(2026, 12, 2), AGORA)
    h = _historico(db, settings, "v")
    assert h["trafego"] == [
        {"origem": "YT_SEARCH", "rotulo": "Busca do YouTube", "views": 30, "minutos": 12},
        {"origem": "OUTRA_NOVA", "rotulo": "OUTRA_NOVA", "views": 5, "minutos": 1},
    ]
    assert h["trafego_periodo"] == {"inicio": "2026-11-20", "fim": "2026-12-02"}


def test_video_sem_formato_nem_curva(db, settings):
    _catalogo(db, "v")
    h = _historico(db, settings, "v")
    assert h["formato"] is None and h["duracao_s"] is None
    assert h["retencao"] is None
    assert h["trafego"] == [] and h["trafego_periodo"] is None
    assert h["mediana_formato"] == {"valor": None, "n": 0} and h["razao"] is None
    assert h["dias"] == []
    assert h["coleta"] == {"coletado_em": None, "dias_lidos_ate": None}
    json.dumps(h)


def test_tudo_vai_ate_dias_lidos_ate(db, settings):
    _catalogo(db, "v")
    _dias(db, "v", [_dia("2026-11-20", 5), _dia("2026-11-25", 7), _dia("2026-12-01", 9)])
    _coleta(db, "v", dias_lidos_ate="2026-11-30")
    h = _historico(db, settings, "v", "tudo")
    assert (h["inicio"], h["fim"]) == ("2026-11-20", "2026-11-30")
    assert len(h["dias"]) == 11
    assert h["totais"]["views"] == 12 and h["totais"]["origem"] == "dias"
    assert h["mediana_formato"] == {"valor": None, "n": 0} and h["razao"] is None
    assert h["coleta"]["dias_lidos_ate"] == "2026-11-30"


def test_d28_corta_os_dias_em_dias_lidos_ate(db, settings):
    _catalogo(db, "v")
    _dias(db, "v", [_dia("2026-11-20", 5)])
    _coleta(db, "v", dias_lidos_ate="2026-11-25")
    h = _historico(db, settings, "v", "d28")
    assert (h["inicio"], h["fim"]) == ("2026-11-20", "2026-12-17")
    assert len(h["dias"]) == 6
