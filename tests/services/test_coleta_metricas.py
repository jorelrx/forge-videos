from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from forge.infrastructure.config import Settings
from forge.repositories.connection import Database
from forge.repositories.metricas_video import MetricasVideoRepository
from forge.repositories.schema import init_db
from forge.services.coleta_metricas import coletar
from forge.services.youtube import YouTubeAuthError, YouTubeError

C = "UC" + "c" * 22
AGORA = datetime(2026, 12, 5, 20, 0, tzinfo=UTC)  # dia 5 no fuso do Analytics; leitura vai até 12-02


def _pub(dias: int) -> str:
    return (AGORA - timedelta(days=dias)).isoformat().replace("+00:00", "Z")


def _item(video_id: str, dias: int, run_id: str | None = None) -> dict:
    return {"video_id": video_id, "titulo": video_id, "publicado_em": _pub(dias), "run_id": run_id}


class FakeAnalytics:
    """Registra cada consulta; responde por dimensão, com falhas programáveis por vídeo."""

    def __init__(self, catalogo, *, dias=None, curva=None, origens=None, erros=None, erro_400_medias=False,
                 erro_400_relativa=False):
        self.erro_400_relativa = erro_400_relativa
        self._catalogo = catalogo
        self.dias = dias or {}
        self.curva = curva
        self.origens = origens
        self.erros = erros or {}
        self.erro_400_medias = erro_400_medias
        self.consultas: list[dict] = []

    def catalogo(self):
        return self._catalogo

    def consultar(self, canal, inicio, fim, metricas, *, dimensao=None, video=None):
        self.consultas.append(
            {"video": video, "dimensao": dimensao, "inicio": inicio, "fim": fim, "metricas": tuple(metricas)}
        )
        if dimensao == "day" and video in self.erros:
            raise self.erros[video]
        if dimensao == "day":
            if self.erro_400_medias and "averageViewDuration" in metricas:
                raise YouTubeError("falha", status=400)
            return [dict(linha) for linha in self.dias.get(video, [])]
        if dimensao == "elapsedVideoTimeRatio":
            if self.erro_400_relativa and "relativeRetentionPerformance" in metricas:
                raise YouTubeError("falha", status=400)
            return [
                {k: v for k, v in p.items() if k != "relativa" or "relativeRetentionPerformance" in metricas}
                for p in (self.curva or [])
            ]
        return self.origens if self.origens is not None else []

    def de(self, dimensao):
        return [c for c in self.consultas if c["dimensao"] == dimensao]


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "f.db")
    init_db(db)
    return db


def _settings(tmp_path, **kw):
    return Settings(_env_file=None, studio_runs_dir=tmp_path / "runs", **kw)


@pytest.fixture
def settings(tmp_path):
    return _settings(tmp_path)


def _dia(video, dia, views=5):
    return {
        "dia": dia, "views": views, "views_engajadas": 4, "minutos": 9, "duracao_media": 30,
        "percentual_assistido": 40.0, "curtidas": 1, "comentarios": 0, "compartilhamentos": 0,
        "inscritos_ganhos": 0, "inscritos_perdidos": 0,
    }


def test_primeira_coleta_le_da_publicacao_ate_hoje_menos_3(db, settings):
    fonte = FakeAnalytics([_item("v1", 10)])
    r = coletar(db, settings, C, fonte, agora=lambda: AGORA)
    diaria = fonte.de("day")
    assert len(diaria) == 1
    assert diaria[0]["inicio"] == date(2026, 11, 25) and diaria[0]["fim"] == date(2026, 12, 2)
    assert len(diaria[0]["metricas"]) == 10
    assert r["videos"] == 1 and r["dias"] == 8 and r["pendentes"] == 0 and r["falhas"] == 0
    coleta = MetricasVideoRepository(db).coleta(C)["v1"]
    assert coleta["dias_lidos_ate"] == "2026-12-02" and coleta["coletado_em"]


def test_coleta_seguinte_rele_so_os_ultimos_3_dias(db, settings):
    fonte = FakeAnalytics([_item("v1", 10)])
    coletar(db, settings, C, fonte, agora=lambda: AGORA)
    fonte.consultas.clear()
    coletar(db, settings, C, fonte, agora=lambda: AGORA + timedelta(days=2))
    diaria = fonte.de("day")
    assert diaria[0]["inicio"] == date(2026, 11, 29) and diaria[0]["fim"] == date(2026, 12, 4)


def test_dia_ausente_vira_zero(db, settings):
    fonte = FakeAnalytics([_item("v1", 10)], dias={"v1": [_dia("v1", "2026-11-27", 7)]})
    coletar(db, settings, C, fonte, agora=lambda: AGORA)
    dias = MetricasVideoRepository(db).dias(C, "v1")
    assert len(dias) == 8
    por_dia = {d["dia"]: d for d in dias}
    assert por_dia["2026-11-27"]["views"] == 7
    assert por_dia["2026-11-26"]["views"] == 0 and por_dia["2026-11-26"]["duracao_media_s"] is None


def test_400_na_diaria_repete_sem_as_medias(db, settings):
    fonte = FakeAnalytics([_item("v1", 10)], dias={"v1": [{"dia": "2026-11-27", "views": 3}]}, erro_400_medias=True)
    r = coletar(db, settings, C, fonte, agora=lambda: AGORA)
    diaria = fonte.de("day")
    assert len(diaria) == 2
    assert len(diaria[1]["metricas"]) == 8
    assert "averageViewDuration" not in diaria[1]["metricas"]
    assert "averageViewPercentage" not in diaria[1]["metricas"]
    assert r["falhas"] == 0 and r["dias"] == 8
    d = {x["dia"]: x for x in MetricasVideoRepository(db).dias(C, "v1")}
    assert d["2026-11-27"]["views"] == 3 and d["2026-11-27"]["duracao_media_s"] is None


def _quarenta():
    # v0..v39 com 10+i dias; v30, v31 e v32 são de execução
    return [_item(f"v{i}", 10 + i, run_id=f"r{i}" if i in (30, 31, 32) else None) for i in range(40)]


def test_teto_e_ordem(db, tmp_path):
    settings = _settings(tmp_path, metricas_max_videos_por_coleta=30)
    fonte = FakeAnalytics(_quarenta())
    r = coletar(db, settings, C, fonte, agora=lambda: AGORA)
    lidos = [c["video"] for c in fonte.de("day")]
    assert lidos == ["v30", "v31", "v32"] + [f"v{i}" for i in range(27)]
    assert r["videos"] == 30 and r["pendentes"] == 10


def test_segunda_coleta_cobre_os_que_ficaram_de_fora(db, tmp_path):
    settings = _settings(tmp_path, metricas_max_videos_por_coleta=30)
    fonte = FakeAnalytics(_quarenta())
    coletar(db, settings, C, fonte, agora=lambda: AGORA)
    fora = {f"v{i}" for i in range(27, 30)} | {f"v{i}" for i in range(33, 40)}
    fonte.consultas.clear()
    r = coletar(db, settings, C, fonte, agora=lambda: AGORA)
    primeiros = {c["video"] for c in fonte.de("day")[:10]}
    assert primeiros == fora
    assert r["videos"] == 30 and r["pendentes"] == 10


def test_video_sem_nada_a_ler_nao_ocupa_o_teto(db, tmp_path):
    settings = _settings(tmp_path, metricas_max_videos_por_coleta=2)
    catalogo = [_item("novo1", 1), _item("novo2", 0), _item("a", 10), _item("b", 11), _item("novo3", 2)]
    fonte = FakeAnalytics(catalogo)
    r = coletar(db, settings, C, fonte, agora=lambda: AGORA)
    assert {c["video"] for c in fonte.consultas} == {"a", "b"}
    assert r["videos"] == 2 and r["pendentes"] == 0
    coleta = MetricasVideoRepository(db).coleta(C)
    assert "novo1" not in coleta and "novo3" not in coleta


def test_prazo_vencido_para_e_guarda_o_que_leu(db, tmp_path):
    settings = _settings(tmp_path, metricas_prazo_s=120)
    fonte = FakeAnalytics([_item("a", 10), _item("b", 11), _item("c", 12)])
    tempo = iter(range(0, 10_000, 60))  # início 0; antes do 1º vídeo 60; antes do 2º 120 (vencido)
    r = coletar(db, settings, C, fonte, agora=lambda: AGORA, relogio=lambda: next(tempo))
    assert r["videos"] == 1 and r["pendentes"] == 2
    assert len(MetricasVideoRepository(db).dias(C, "a")) == 8
    assert MetricasVideoRepository(db).dias(C, "b") == []


@pytest.mark.parametrize("erro", [
    ValueError("coluna inesperada"), YouTubeError("falha", status=500), httpx.ConnectError("rede"),
])
def test_falha_de_um_video_nao_para_a_coleta(db, settings, erro):
    fonte = FakeAnalytics([_item("a", 10), _item("b", 11), _item("c", 12)], erros={"b": erro})
    r = coletar(db, settings, C, fonte, agora=lambda: AGORA)
    assert r["videos"] == 2 and r["falhas"] == 1
    b = MetricasVideoRepository(db).coleta(C)["b"]
    assert b["coletado_em"] and b["dias_lidos_ate"] is None  # vai para o fim da fila, segue pendente
    assert MetricasVideoRepository(db).dias(C, "c")


def test_erro_de_autenticacao_para_e_propaga(db, settings):
    fonte = FakeAnalytics(
        [_item("a", 10), _item("b", 11), _item("c", 12)], erros={"b": YouTubeAuthError("recusado")}
    )
    with pytest.raises(YouTubeAuthError):
        coletar(db, settings, C, fonte, agora=lambda: AGORA)
    assert MetricasVideoRepository(db).dias(C, "a")
    assert {c["video"] for c in fonte.consultas} == {"a", "b"}


def test_publicado_ha_2_dias_nao_consulta(db, settings):
    fonte = FakeAnalytics([_item("novo", 2)])
    r = coletar(db, settings, C, fonte, agora=lambda: AGORA)
    assert fonte.consultas == []
    assert r == {"videos": 0, "dias": 0, "retencoes": 0, "trafegos": 0, "pendentes": 0, "falhas": 0}


def test_retencao_e_trafego_semanais_ate_35_dias(db, settings):
    curva = [{"posicao": 0.5, "proporcao": 0.8, "relativa": 0.4}]
    origens = [{"origem": "YT_SEARCH", "views": 3, "minutos": 5}]
    fonte = FakeAnalytics([_item("a", 10), _item("b", 30)], curva=curva, origens=origens)

    def contar(video):
        return (
            sum(1 for c in fonte.de("elapsedVideoTimeRatio") if c["video"] == video),
            sum(1 for c in fonte.de("insightTrafficSourceType") if c["video"] == video),
        )

    r = coletar(db, settings, C, fonte, agora=lambda: AGORA)
    assert contar("a") == (1, 1) and contar("b") == (1, 1)
    assert r["retencoes"] == 2 and r["trafegos"] == 2
    ret = fonte.de("elapsedVideoTimeRatio")[0]
    assert ret["inicio"] == date(2026, 11, 25) and ret["fim"] == date(2026, 12, 2)
    assert ret["metricas"] == ("audienceWatchRatio", "relativeRetentionPerformance")
    assert fonte.de("insightTrafficSourceType")[0]["metricas"] == ("views", "estimatedMinutesWatched")
    coletar(db, settings, C, fonte, agora=lambda: AGORA + timedelta(days=3))
    assert contar("a") == (1, 1)  # lido há menos de 7 dias
    coletar(db, settings, C, fonte, agora=lambda: AGORA + timedelta(days=8))
    assert contar("a") == (2, 2)  # semanal, com 18 dias
    assert contar("b") == (1, 1)  # 38 dias: curva e origens ficam como estão
    repo = MetricasVideoRepository(db)
    assert repo.retencao(C, "a")[0]["ponto"] == 50 and repo.trafego(C, "a")[0]["origem"] == "YT_SEARCH"


def test_retencao_na_abertura_do_short_em_3_segundos(db, settings):
    run_id = str(uuid.uuid4())
    agora = AGORA.isoformat()
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT INTO videos (id, tema, tese, created_at, updated_at) VALUES (?,?,?,?,?)",
            ("vid", "t", None, agora, agora),
        )
        conn.execute(
            "INSERT INTO runs (id, video_id, status, priority, queue_position, config_snapshot_json,"
            " workflow_version, git_commit, created_at, canal_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (run_id, "vid", "completed", 50, 1, json.dumps({"formato": "short"}), 1, "t", agora, C),
        )
        # a tabela diz longo; o snapshot da execução vence
        for video_id, formato in (("short1", "longo"), ("longo1", "longo")):
            conn.execute(
                "INSERT INTO mente_canal_formatos_video (canal_id, video_id, duracao_s, formato, lido_em)"
                " VALUES (?,?,?,?,?)", (C, video_id, 30, formato, agora),
            )
    curva = [{"posicao": i / 100, "proporcao": 1.0 - (i / 100) * 0.5, "relativa": None} for i in range(1, 101)]
    fonte = FakeAnalytics([_item("short1", 10, run_id=run_id), _item("longo1", 10)], curva=curva)
    coletar(db, settings, C, fonte, agora=lambda: AGORA)
    coleta = MetricasVideoRepository(db).coleta(C)
    assert coleta["short1"]["retencao_abertura"] == pytest.approx(0.95)  # 3 s de 30 s = 0,10
    assert coleta["longo1"]["retencao_abertura"] == pytest.approx(0.5)  # longo: 30 s de 30 s = fim da curva


def test_primeira_leitura_de_curva_e_origens_nao_tem_limite_de_idade(db, settings):
    curva = [{"posicao": 0.5, "proporcao": 0.8, "relativa": 0.4}]
    fonte = FakeAnalytics(
        [_item("velho", 40)], curva=curva, origens=[{"origem": "YT_SEARCH", "views": 3, "minutos": 5}]
    )
    coletar(db, settings, C, fonte, agora=lambda: AGORA)
    assert len(fonte.de("elapsedVideoTimeRatio")) == 1 and len(fonte.de("insightTrafficSourceType")) == 1
    coletar(db, settings, C, fonte, agora=lambda: AGORA + timedelta(days=8))
    assert len(fonte.de("elapsedVideoTimeRatio")) == 1 and len(fonte.de("insightTrafficSourceType")) == 1


def test_dia_do_analytics_e_o_de_los_angeles(db, settings):
    agora = datetime(2026, 12, 6, 3, 0, tzinfo=UTC)  # 19:00 do dia 5 em Los Angeles
    item = {"video_id": "v", "titulo": "v", "publicado_em": "2026-11-30T02:00:00Z", "run_id": None}  # 29/11 em LA
    fonte = FakeAnalytics([item])
    coletar(db, settings, C, fonte, agora=lambda: agora)
    diaria = fonte.de("day")[0]
    assert diaria["inicio"] == date(2026, 11, 29) and diaria["fim"] == date(2026, 12, 2)


def _quarenta_velhos():
    # todos com 35 dias ou mais: a rotação pura do P4, sem a cota dos jovens
    return [_item(f"v{i}", 40 + i, run_id=f"r{i}" if i in (30, 31, 32) else None) for i in range(40)]


def test_terceira_coleta_comeca_pelos_de_coleta_mais_antiga(db, tmp_path):
    settings = _settings(tmp_path, metricas_max_videos_por_coleta=30)
    fonte = FakeAnalytics(_quarenta_velhos())
    coletar(db, settings, C, fonte, agora=lambda: AGORA)
    coletar(db, settings, C, fonte, agora=lambda: AGORA + timedelta(hours=1))
    fonte.consultas.clear()
    coletar(db, settings, C, fonte, agora=lambda: AGORA + timedelta(hours=2))
    primeiros = [c["video"] for c in fonte.de("day")[:10]]
    assert primeiros == [f"v{i}" for i in range(17, 27)]


def test_erro_500_na_diaria_nao_repete(db, settings):
    fonte = FakeAnalytics([_item("a", 10)], erros={"a": YouTubeError("falha", status=500)})
    r = coletar(db, settings, C, fonte, agora=lambda: AGORA)
    assert len(fonte.de("day")) == 1 and r["falhas"] == 1 and r["videos"] == 0


def test_400_na_curva_repete_sem_a_relativa(db, settings):
    curva = [{"posicao": 0.5, "proporcao": 0.8, "relativa": 0.4}]
    fonte = FakeAnalytics([_item("a", 10)], curva=curva, erro_400_relativa=True)
    r = coletar(db, settings, C, fonte, agora=lambda: AGORA)
    consultas = fonte.de("elapsedVideoTimeRatio")
    assert len(consultas) == 2 and consultas[1]["metricas"] == ("audienceWatchRatio",)
    assert r["falhas"] == 0 and r["retencoes"] == 1
    ponto = MetricasVideoRepository(db).retencao(C, "a")[0]
    assert ponto["proporcao"] == 0.8 and ponto["relativa"] is None


def test_parar_para_antes_do_proximo_video_e_conta_como_pendente(db, settings):
    fonte = FakeAnalytics([_item("a", 10), _item("b", 11), _item("c", 12)])
    chamadas = iter([False, True])  # confere antes de cada vídeo: o 2º já não roda
    r = coletar(db, settings, C, fonte, agora=lambda: AGORA, parar=lambda: next(chamadas))
    assert r["videos"] == 1 and r["pendentes"] == 2
    assert len(MetricasVideoRepository(db).dias(C, "a")) == 8
    assert MetricasVideoRepository(db).dias(C, "b") == []


def test_dado_inesperado_de_um_video_nao_para_as_outras(db, settings):
    fonte = FakeAnalytics(
        [_item("a", 10), _item("b", 11), _item("c", 12)], erros={"b": KeyError("posicao")}
    )
    r = coletar(db, settings, C, fonte, agora=lambda: AGORA)
    assert r["videos"] == 2 and r["falhas"] == 1
    assert MetricasVideoRepository(db).dias(C, "c")


def test_video_que_falha_vai_para_o_fim_da_fila(db, settings):
    fonte = FakeAnalytics([_item("b", 11)], erros={"b": KeyError("x")})
    coletar(db, settings, C, fonte, agora=lambda: AGORA)
    assert MetricasVideoRepository(db).coleta(C)["b"]["coletado_em"]
    fonte = FakeAnalytics([_item("a", 10), _item("b", 11), _item("c", 12)])
    coletar(db, settings, C, fonte, agora=lambda: AGORA + timedelta(days=1))
    assert [c["video"] for c in fonte.de("day")] == ["a", "c", "b"]


def test_abertura_nula_e_calculada_quando_a_duracao_chega_depois(db, settings):
    curva = [{"posicao": i / 100, "proporcao": 1 - i / 200, "relativa": 0.5} for i in range(1, 101)]
    fonte = FakeAnalytics([_item("v", 60)], curva=curva, origens=[])
    coletar(db, settings, C, fonte, agora=lambda: AGORA)
    repo = MetricasVideoRepository(db)
    assert repo.coleta(C)["v"]["retencao_abertura"] is None
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT INTO mente_canal_formatos_video (canal_id, video_id, duracao_s, formato, lido_em)"
            " VALUES (?, ?, ?, ?, ?)", (C, "v", 600, "longo", "2026-12-05T00:00:00.000000+00:00"))
    fonte.consultas.clear()
    coletar(db, settings, C, fonte, agora=lambda: AGORA + timedelta(days=8))
    assert repo.coleta(C)["v"]["retencao_abertura"] == pytest.approx(0.975)
    assert {c["dimensao"] for c in fonte.consultas} == {"day"}



def _coletado_ha(db, video_id, dias):
    quando = (AGORA - timedelta(days=dias)).isoformat().replace("+00:00", "Z")
    repo = MetricasVideoRepository(db)
    with db.transaction(immediate=True) as conn:
        repo.marcar_coleta(conn, C, video_id, coletado_em=quando, dias_lidos_ate="2026-11-30",
                           retencao_lida_em=quando, trafego_lido_em=quando)


def test_jovem_vem_antes_dos_velhos_ja_coletados(db, tmp_path):
    settings = _settings(tmp_path, metricas_max_videos_por_coleta=2)
    catalogo = [_item("velho1", 60), _item("velho2", 70), _item("jovem", 10)]
    fonte = FakeAnalytics(catalogo)
    _coletado_ha(db, "velho1", 3)
    _coletado_ha(db, "velho2", 4)
    _coletado_ha(db, "jovem", 1)
    r = coletar(db, settings, C, fonte, agora=lambda: AGORA)
    assert [c["video"] for c in fonte.de("day")] == ["jovem", "velho2"]
    assert r["videos"] == 2 and r["pendentes"] == 1


def test_jovens_nao_tomam_o_teto_inteiro(db, tmp_path):
    # velhos coletados há 5 dias, jovens há 1: a rotação pura leria só velhos; a cota (teto // 2)
    # garante 15 jovens, e os outros 15 lugares seguem a rotação (velhos, os de coleta mais antiga)
    settings = _settings(tmp_path, metricas_max_videos_por_coleta=30)
    catalogo = [_item(f"j{i:02d}", 5 + i % 20) for i in range(20)] + [_item(f"v{i:02d}", 60 + i) for i in range(40)]
    for item in catalogo:
        _coletado_ha(db, item["video_id"], 1 if item["video_id"].startswith("j") else 5)
    fonte = FakeAnalytics(catalogo)
    coletar(db, settings, C, fonte, agora=lambda: AGORA)
    lidos = [c["video"] for c in fonte.de("day")]
    assert len(lidos) == 30
    assert sum(v.startswith("j") for v in lidos) == 15
    assert sum(v.startswith("v") for v in lidos) == 15
    velhos = {v for v in lidos if v.startswith("v")}
    for hora in range(1, 6):
        fonte.consultas.clear()
        coletar(db, settings, C, fonte, agora=lambda h=hora: AGORA + timedelta(hours=h))
        velhos |= {c["video"] for c in fonte.de("day") if c["video"].startswith("v")}
    assert velhos == {f"v{i:02d}" for i in range(40)}


def _api_alcance(csv_texto: str):
    from forge.services.reporting_api import TIPO_ALCANCE, ReportingApi

    def responder(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/jobs":
            return httpx.Response(200, json={"jobs": [{"id": "j", "reportTypeId": TIPO_ALCANCE, "createTime": "t"}]})
        if request.url.path.endswith("/reports"):
            return httpx.Response(200, json={"reports": [{
                "id": "r1", "createTime": "2026-12-04T09:00:00Z", "startTime": "2026-12-03T08:00:00Z",
                "downloadUrl": "https://youtubereporting.googleapis.com/v1/media/r1"}]})
        return httpx.Response(200, text=csv_texto)

    return ReportingApi(lambda: "tok", client=httpx.Client(transport=httpx.MockTransport(responder)))


def test_coleta_ingere_o_alcance_no_fim(db, settings):
    with db.transaction() as conn:
        conn.execute("INSERT INTO catalogo_canal (canal_id, video_id, titulo, publicado_em) VALUES (?,?,?,?)",
                     (C, "v1", "v1", _pub(10)))
    csv_texto = ("date,channel_id,video_id,video_thumbnail_impressions,video_thumbnail_impressions_ctr\n"
                 f"20261203,{C},v1,40,0.05\n")
    fonte = FakeAnalytics([_item("v1", 10)])
    r = coletar(db, settings, C, fonte, agora=lambda: AGORA, alcance=_api_alcance(csv_texto))
    assert r["videos"] == 1
    assert r["alcance"] == {"estado": "ok", "relatorios": 1, "linhas": 1}
    dias = {d["dia"]: d for d in MetricasVideoRepository(db).dias(C, "v1")}
    assert dias["2026-12-03"]["impressoes"] == 40 and dias["2026-12-03"]["views"] is None
    assert dias["2026-12-02"]["views"] == 0  # o que o Analytics gravou segue igual


def test_falha_inesperada_do_alcance_nao_derruba_a_coleta(db, settings, monkeypatch):
    import forge.services.coleta_metricas as modulo

    def explode(*_a, **_k):
        raise RuntimeError("boom")
    monkeypatch.setattr(modulo, "ingerir_alcance", explode)
    r = coletar(db, settings, C, FakeAnalytics([_item("v1", 10)]), agora=lambda: AGORA,
                alcance=_api_alcance(""))
    assert r["videos"] == 1 and r["alcance"]["estado"] == "erro"


def test_sem_alcance_a_coleta_nao_traz_a_chave(db, settings):
    r = coletar(db, settings, C, FakeAnalytics([_item("v1", 10)]), agora=lambda: AGORA)
    assert "alcance" not in r
