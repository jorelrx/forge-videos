from __future__ import annotations

import json
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from structlog.testing import capture_logs

from forge.repositories.connection import Database
from forge.repositories.metricas_video import MetricasVideoRepository
from forge.repositories.schema import init_db
from forge.services.reporting_api import TIPO_ALCANCE, ReportingApi, garantir_job, ingerir_alcance
from forge.services.youtube import YouTubeAuthError

C = "UC" + "c" * 22
AGORA = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
CABECALHO = "date,channel_id,video_id,video_thumbnail_impressions,video_thumbnail_impressions_ctr"
BASE = "https://youtubereporting.googleapis.com/v1"


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "f.db")
    init_db(db)
    with db.transaction() as conn:
        for video in ("v1", "v2"):
            conn.execute(
                "INSERT INTO catalogo_canal (canal_id, video_id, titulo, publicado_em) VALUES (?, ?, ?, ?)",
                (C, video, video, "2026-11-01T12:00:00Z"),
            )
    return db


def _relatorio(n: int, dia: str, criado: str) -> dict:
    return {
        "id": f"r{n}", "jobId": "job-1", "startTime": dia + "T08:00:00Z", "endTime": dia + "T08:00:00Z",
        "createTime": criado, "downloadUrl": f"https://youtubereporting.googleapis.com/v1/media/r{n}?alt=media",
    }


class Servidor:
    """API falsa: jobs, relatórios (com createdAfter e paginação) e os CSVs."""

    def __init__(self, *, jobs=None, relatorios=None, csvs=None, erro=None, pagina=0):
        self.jobs = list(jobs or [])
        self.relatorios = list(relatorios or [])
        self.csvs = dict(csvs or {})
        self.erro = erro
        self.pagina = pagina
        self.pedidos: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.pedidos.append(request)
        if self.erro is not None:
            return self.erro
        caminho = request.url.path
        if caminho == "/v1/jobs" and request.method == "GET":
            return httpx.Response(200, json={"jobs": self.jobs} if self.jobs else {})
        if caminho == "/v1/jobs" and request.method == "POST":
            corpo = json.loads(request.content)
            job = {"id": "job-novo", "reportTypeId": corpo["reportTypeId"], "name": corpo["name"],
                   "createTime": "2026-12-07T12:00:00Z"}
            self.jobs.append(job)
            return httpx.Response(200, json=job)
        if caminho == "/v1/reportTypes":
            return httpx.Response(200, json={"reportTypes": [{"id": TIPO_ALCANCE}]})
        if caminho.endswith("/reports"):
            params = parse_qs(urlparse(str(request.url)).query)
            depois = params.get("createdAfter", [None])[0]
            lista = [r for r in self.relatorios if depois is None or r["createTime"] > depois]
            if self.pagina and "pageToken" not in params:
                return httpx.Response(200, json={"reports": lista[: self.pagina], "nextPageToken": "p2"})
            if self.pagina:
                return httpx.Response(200, json={"reports": lista[self.pagina:]})
            return httpx.Response(200, json={"reports": lista} if lista else {})
        if caminho.startswith("/v1/media/"):
            return httpx.Response(200, text=self.csvs[caminho.rsplit("/", 1)[1]],
                                  headers={"content-type": "text/csv"})
        return httpx.Response(404, json={"error": {"code": 404}})

    def baixados(self) -> list[str]:
        return [p.url.path.rsplit("/", 1)[1] for p in self.pedidos if p.url.path.startswith("/v1/media/")]


def _api(servidor: Servidor, token=lambda: "tok") -> ReportingApi:
    return ReportingApi(token, client=httpx.Client(transport=httpx.MockTransport(servidor)))


def _job_gravado(db) -> dict | None:
    with db.connection() as conn:
        linha = conn.execute("SELECT * FROM reporting_jobs WHERE canal_id=?", (C,)).fetchone()
    return dict(linha) if linha else None


def _dias(db, video):
    return {d["dia"]: d for d in MetricasVideoRepository(db).dias(C, video)}


def test_api_manda_o_token_e_pagina_os_relatorios():
    servidor = Servidor(relatorios=[_relatorio(1, "2026-12-01", "2026-12-02T09:00:00Z"),
                                    _relatorio(2, "2026-12-02", "2026-12-03T09:00:00Z")], pagina=1)
    api = _api(servidor)
    assert [r["id"] for r in api.relatorios("job-1")] == ["r1", "r2"]
    assert all(p.headers["Authorization"] == "Bearer tok" for p in servidor.pedidos)
    assert api.tipos() == [TIPO_ALCANCE]


def test_garantir_job_cria_uma_vez_e_reaproveita(db):
    servidor = Servidor()
    api = _api(servidor)
    assert garantir_job(db, C, api, AGORA) == "job-novo"
    assert garantir_job(db, C, api, AGORA) == "job-novo"
    criacoes = [p for p in servidor.pedidos if p.method == "POST"]
    assert len(criacoes) == 1
    assert json.loads(criacoes[0].content) == {"reportTypeId": TIPO_ALCANCE, "name": "forge-alcance"}
    assert _job_gravado(db)["job_id"] == "job-novo" and _job_gravado(db)["tipo"] == TIPO_ALCANCE


def test_garantir_job_reaproveita_job_existente_na_conta(db):
    servidor = Servidor(jobs=[{"id": "outro", "reportTypeId": "channel_basic_a2", "createTime": "x"},
                              {"id": "job-1", "reportTypeId": TIPO_ALCANCE, "name": "forge-alcance",
                               "createTime": "2026-12-05T19:08:27Z"}])
    assert garantir_job(db, C, _api(servidor), AGORA) == "job-1"
    assert not [p for p in servidor.pedidos if p.method == "POST"]
    assert _job_gravado(db)["criado_em"] == "2026-12-05T19:08:27Z"


def test_ingestao_grava_impressoes_e_ctr_por_dia_e_video(db):
    csv1 = "\n".join([CABECALHO, f"20261201,{C},v1,120,0.025", f"20261201,{C},v2,7,0",
                      f"20261201,{C},fora,50,0.1"]) + "\n"
    csv2 = "\n".join([CABECALHO, f"20261202,{C},v1,80,0.0125"]) + "\n"
    servidor = Servidor(
        jobs=[{"id": "job-1", "reportTypeId": TIPO_ALCANCE, "createTime": "2026-12-05T19:08:27Z"}],
        relatorios=[_relatorio(2, "2026-12-02", "2026-12-03T09:00:00.5Z"),
                    _relatorio(1, "2026-12-01", "2026-12-02T09:00:00Z")],
        csvs={"r1": csv1, "r2": csv2},
    )
    r = ingerir_alcance(db, C, _api(servidor), AGORA)
    assert r == {"estado": "ok", "relatorios": 2, "linhas": 3}
    v1 = _dias(db, "v1")
    assert v1["2026-12-01"]["impressoes"] == 120 and v1["2026-12-01"]["ctr"] == 0.025
    assert v1["2026-12-02"]["impressoes"] == 80 and v1["2026-12-02"]["ctr"] == 0.0125
    assert v1["2026-12-01"]["views"] is None  # o Analytics ainda não leu esse dia
    assert _dias(db, "v2")["2026-12-01"]["impressoes"] == 7
    assert _dias(db, "fora") == {}  # vídeo fora do catálogo do canal é ignorado
    assert _job_gravado(db)["ultimo_relatorio"] == "2026-12-03T09:00:00.5Z"


def test_ingestao_nao_apaga_o_que_o_analytics_gravou_e_vice_versa(db):
    repo = MetricasVideoRepository(db)
    with db.transaction() as conn:
        repo.gravar_dias(conn, C, "v1", [{"dia": "2026-12-01", "views": 9, "minutos": 3}], AGORA)
    servidor = Servidor(
        jobs=[{"id": "job-1", "reportTypeId": TIPO_ALCANCE, "createTime": "t"}],
        relatorios=[_relatorio(1, "2026-12-01", "2026-12-02T09:00:00Z")],
        csvs={"r1": CABECALHO + f"\n20261201,{C},v1,120,0.025\n"},
    )
    ingerir_alcance(db, C, _api(servidor), AGORA)
    with db.transaction() as conn:  # releitura do Analytics depois da ingestão
        repo.gravar_dias(conn, C, "v1", [{"dia": "2026-12-01", "views": 10, "minutos": 4}], AGORA)
    dia = _dias(db, "v1")["2026-12-01"]
    assert (dia["views"], dia["minutos"], dia["impressoes"], dia["ctr"]) == (10, 4, 120, 0.025)


def test_relatorio_ja_ingerido_nao_e_baixado_de_novo(db):
    servidor = Servidor(
        jobs=[{"id": "job-1", "reportTypeId": TIPO_ALCANCE, "createTime": "t"}],
        relatorios=[_relatorio(1, "2026-12-01", "2026-12-02T09:00:00Z")],
        csvs={"r1": CABECALHO + f"\n20261201,{C},v1,120,0.025\n"},
    )
    ingerir_alcance(db, C, _api(servidor), AGORA)
    servidor.relatorios.append(_relatorio(2, "2026-12-02", "2026-12-03T09:00:00Z"))
    servidor.csvs["r2"] = CABECALHO + f"\n20261202,{C},v1,30,0\n"
    r = ingerir_alcance(db, C, _api(servidor), AGORA)
    assert r["relatorios"] == 1
    assert servidor.baixados() == ["r1", "r2"]
    pedido = [p for p in servidor.pedidos if p.url.path.endswith("/reports")][-1]
    assert parse_qs(urlparse(str(pedido.url)).query)["createdAfter"] == ["2026-12-02T09:00:00Z"]


def test_dia_repetido_no_mesmo_relatorio_soma_e_pondera_o_ctr(db):
    csv = CABECALHO + f"\n20261201,{C},v1,100,0.02\n20261201,{C},v1,300,0.04\n"
    servidor = Servidor(jobs=[{"id": "job-1", "reportTypeId": TIPO_ALCANCE, "createTime": "t"}],
                        relatorios=[_relatorio(1, "2026-12-01", "2026-12-02T09:00:00Z")], csvs={"r1": csv})
    ingerir_alcance(db, C, _api(servidor), AGORA)
    dia = _dias(db, "v1")["2026-12-01"]
    assert dia["impressoes"] == 400 and dia["ctr"] == pytest.approx(0.035)


def test_cabecalho_diferente_nao_grava_e_loga(db):
    csv = "date,channel_id,video_id,impressions,impressions_ctr\n" + f"20261201,{C},v1,120,0.025\n"
    servidor = Servidor(jobs=[{"id": "job-1", "reportTypeId": TIPO_ALCANCE, "createTime": "t"}],
                        relatorios=[_relatorio(1, "2026-12-01", "2026-12-02T09:00:00Z")], csvs={"r1": csv})
    with capture_logs() as logs:
        r = ingerir_alcance(db, C, _api(servidor), AGORA)
    assert r == {"estado": "colunas_inesperadas", "relatorios": 0, "linhas": 0}
    assert _dias(db, "v1") == {}
    assert _job_gravado(db)["ultimo_relatorio"] is None
    evento = next(e for e in logs if e["event"] == "reporting_colunas_inesperadas")
    assert evento["cabecalho"] == ["date", "channel_id", "video_id", "impressions", "impressions_ctr"]


def test_valor_invalido_nao_grava_o_relatorio(db):
    csv = CABECALHO + f"\n20261201,{C},v1,120,0.025\n20261201,{C},v2,-3,0\n"
    servidor = Servidor(jobs=[{"id": "job-1", "reportTypeId": TIPO_ALCANCE, "createTime": "t"}],
                        relatorios=[_relatorio(1, "2026-12-01", "2026-12-02T09:00:00Z")], csvs={"r1": csv})
    r = ingerir_alcance(db, C, _api(servidor), AGORA)
    assert r["estado"] == "erro" and r["relatorios"] == 0
    assert _dias(db, "v1") == {}


@pytest.mark.parametrize("resposta, estado", [
    (httpx.Response(403, json={"error": {"code": 403, "status": "PERMISSION_DENIED", "errors": [],
                                         "details": [{"reason": "SERVICE_DISABLED"}]}}), "api_desativada"),
    (httpx.Response(403, json={"error": {"code": 403, "status": "PERMISSION_DENIED",
                                         "errors": [{"reason": "insufficientPermissions"}]}}), "sem_autorizacao"),
    (httpx.Response(401, json={"error": {"code": 401}}), "sem_autorizacao"),
    (httpx.Response(429, json={"error": {"code": 429}}), "falha_temporaria"),
    (httpx.Response(503, text="fora"), "falha_temporaria"),
])
def test_erro_da_api_vira_estado(db, resposta, estado):
    r = ingerir_alcance(db, C, _api(Servidor(erro=resposta)), AGORA)
    assert r == {"estado": estado, "relatorios": 0, "linhas": 0}


def test_token_recusado_vira_reconectar(db):
    def token():
        raise YouTubeAuthError("revogado")
    r = ingerir_alcance(db, C, _api(Servidor(), token=token), AGORA)
    assert r["estado"] == "reconectar"


def test_job_apagado_na_conta_e_esquecido_para_recriar(db):
    servidor = Servidor(jobs=[{"id": "job-1", "reportTypeId": TIPO_ALCANCE, "createTime": "t"}])
    garantir_job(db, C, _api(servidor), AGORA)
    servidor.erro = httpx.Response(404, json={"error": {"code": 404}})
    assert ingerir_alcance(db, C, _api(servidor), AGORA)["estado"] == "job_ausente"
    assert _job_gravado(db) is None
