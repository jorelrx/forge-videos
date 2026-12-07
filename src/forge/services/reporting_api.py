"""Impressões e taxa de cliques por vídeo e dia, pela YouTube Reporting API.

A API de consultas do Analytics não tem impressões nem CTR. A Reporting API tem, em lote: um job
permanente por canal gera um CSV por dia (o primeiro leva até 48 h, e o Google preenche os 30 dias
anteriores à criação). Formato medido em 2026-12-07 no relatório `channel_reach_basic_a1`: uma linha
por vídeo e dia, colunas `date` (AAAAMMDD, dia do Pacífico), `channel_id`, `video_id`,
`video_thumbnail_impressions` e `video_thumbnail_impressions_ctr` (fração de 0 a 1, não %). Vídeo sem
impressão no dia não aparece no arquivo.

A ingestão nunca levanta para a coleta: todo erro vira `estado`.
"""
from __future__ import annotations

import csv
import io
import math
import sqlite3
from collections.abc import Callable
from datetime import date, datetime

import httpx

from forge.domain.atividade import instante
from forge.infrastructure.logging import get_logger
from forge.repositories.connection import Database
from forge.repositories.metricas_video import MetricasVideoRepository
from forge.services.youtube import YouTubeError

log = get_logger(__name__)

BASE = "https://youtubereporting.googleapis.com/v1"
TIPO_ALCANCE = "channel_reach_basic_a1"
NOME_JOB = "forge-alcance"
COL_DIA, COL_CANAL, COL_VIDEO = "date", "channel_id", "video_id"
COL_IMPRESSOES, COL_CTR = "video_thumbnail_impressions", "video_thumbnail_impressions_ctr"
COLUNAS = (COL_DIA, COL_VIDEO, COL_IMPRESSOES, COL_CTR)


class ReportingErro(Exception):
    """Falha da Reporting API já traduzida no estado que a ingestão devolve."""

    def __init__(self, estado: str, status: int | None = None) -> None:
        super().__init__(estado)
        self.estado = estado
        self.status = status


def _estado_do_erro(resposta: httpx.Response) -> str:
    if resposta.status_code == 429 or resposta.status_code >= 500:
        return "falha_temporaria"
    if resposta.status_code == 404:
        return "job_ausente"
    if resposta.status_code in (401, 403):
        try:
            erro = resposta.json().get("error", {})
        except ValueError:
            erro = {}
        # Forma medida: com a API desativada `errors[]` vem vazia e o motivo só aparece em `details`.
        motivos = {d.get("reason") for d in erro.get("details", []) if isinstance(d, dict)}
        motivos |= {e.get("reason") for e in erro.get("errors", []) if isinstance(e, dict)}
        if motivos & {"SERVICE_DISABLED", "accessNotConfigured", "serviceDisabled"}:
            return "api_desativada"
        if motivos & {"quotaExceeded", "rateLimitExceeded", "RATE_LIMIT_EXCEEDED"}:
            return "falha_temporaria"
        return "sem_autorizacao"
    return "erro"


class ReportingApi:
    def __init__(self, token: Callable[[], str], *, client: httpx.Client | None = None) -> None:
        self.token = token
        self.client = client

    def _pedir(self, metodo: str, url: str, **kw) -> httpx.Response:
        try:
            cabecalho = {"Authorization": "Bearer " + self.token()}
        except YouTubeError as erro:  # refresh recusado ou sem login
            raise ReportingErro("reconectar") from erro
        try:
            if self.client is not None:
                resposta = self.client.request(metodo, url, headers=cabecalho, timeout=60, **kw)
            else:
                resposta = httpx.request(metodo, url, headers=cabecalho, timeout=60, **kw)
        except httpx.RequestError as erro:
            raise ReportingErro("falha_temporaria") from erro
        if resposta.status_code != 200:
            raise ReportingErro(_estado_do_erro(resposta), resposta.status_code)
        return resposta

    def _json(self, metodo: str, url: str, **kw) -> dict:
        try:
            dados = self._pedir(metodo, url, **kw).json()
        except ValueError as erro:
            raise ReportingErro("erro") from erro
        if not isinstance(dados, dict):
            raise ReportingErro("erro")
        return dados

    def tipos(self) -> list[str]:
        return [t["id"] for t in self._json("GET", BASE + "/reportTypes").get("reportTypes", [])]

    def jobs(self) -> list[dict]:
        return list(self._json("GET", BASE + "/jobs").get("jobs", []))

    def criar_job(self, tipo: str, nome: str) -> dict:
        return self._json("POST", BASE + "/jobs", json={"reportTypeId": tipo, "name": nome})

    def relatorios(self, job_id: str, desde: str | None = None) -> list[dict]:
        """Relatórios do job, com `createTime` depois de `desde` quando dado, todas as páginas."""
        params: dict = {}
        if desde:
            params["createdAfter"] = desde
        saida: list[dict] = []
        while True:
            dados = self._json("GET", BASE + "/jobs/" + job_id + "/reports", params=params)
            saida.extend(dados.get("reports", []))
            proxima = dados.get("nextPageToken")
            if not proxima:
                return saida
            params["pageToken"] = proxima

    def baixar(self, url: str) -> str:
        resposta = self._pedir("GET", url, follow_redirects=True)
        return resposta.content.decode("utf-8-sig")


def garantir_job(db: Database, canal: str, api: ReportingApi, agora: datetime) -> str:
    """Um job por canal: o gravado, senão um job do mesmo tipo já existente na conta, senão um novo."""
    repo = MetricasVideoRepository(db)
    gravado = repo.job_alcance(canal)
    if gravado is not None:
        return gravado["job_id"]
    existente = next((j for j in api.jobs() if j.get("reportTypeId") == TIPO_ALCANCE), None)
    job = existente if existente is not None else api.criar_job(TIPO_ALCANCE, NOME_JOB)
    if not job.get("id"):
        raise ReportingErro("erro")
    with db.transaction(immediate=True) as conn:
        repo.gravar_job_alcance(conn, canal, job["id"], TIPO_ALCANCE, job.get("createTime") or instante(agora))
    log.info("reporting_job_alcance", canal=canal, job_id=job["id"], reaproveitado=existente is not None)
    return job["id"]


class _ColunasInesperadas(Exception):
    pass


def _linhas(texto: str, canal: str, catalogo: set[str]) -> list[dict]:
    """Linhas do CSV do catálogo do canal; um dia repetido do mesmo vídeo soma as impressões e
    pondera o CTR. Valor inválido levanta `ValueError`: o relatório inteiro não é gravado."""
    leitor = csv.reader(io.StringIO(texto))
    cabecalho = next(leitor, [])
    if not set(COLUNAS) <= set(cabecalho):
        raise _ColunasInesperadas(cabecalho)
    pos = {c: cabecalho.index(c) for c in (*COLUNAS, COL_CANAL) if c in cabecalho}
    juntas: dict[tuple[str, str], list[float]] = {}
    for campos in leitor:
        if not campos:
            continue
        if COL_CANAL in pos and campos[pos[COL_CANAL]] != canal:
            continue
        video = campos[pos[COL_VIDEO]]
        if video not in catalogo:
            continue
        texto_dia = campos[pos[COL_DIA]]
        if len(texto_dia) != 8 or not texto_dia.isdigit():
            raise ValueError("dia inválido")
        dia = date(int(texto_dia[:4]), int(texto_dia[4:6]), int(texto_dia[6:8])).isoformat()
        impressoes = int(campos[pos[COL_IMPRESSOES]])
        ctr = float(campos[pos[COL_CTR]])
        if impressoes < 0 or not math.isfinite(ctr) or not 0 <= ctr <= 1:
            raise ValueError("valor de alcance inválido")
        soma = juntas.setdefault((video, dia), [0, 0.0])
        soma[0] += impressoes
        soma[1] += impressoes * ctr
    return [
        {"video_id": video, "dia": dia, "impressoes": int(imp), "ctr": (cliques / imp) if imp else 0.0}
        for (video, dia), (imp, cliques) in sorted(juntas.items(), key=lambda x: (x[0][1], x[0][0]))
    ]


def _catalogo(db: Database, canal: str) -> set[str]:
    with db.connection() as conn:
        return {r["video_id"] for r in conn.execute(
            "SELECT video_id FROM catalogo_canal WHERE canal_id=?", (canal,)).fetchall()}


def ingerir_alcance(db: Database, canal: str, api: ReportingApi, agora: datetime) -> dict:
    """Baixa os relatórios novos do job, do mais antigo ao mais novo, e grava cada um na própria
    transação; a marca `ultimo_relatorio` (o `createTime`) só avança depois de gravar. Relatório
    regerado pelo Google chega com `createTime` novo e substitui os dias dele."""
    resultado = {"estado": "ok", "relatorios": 0, "linhas": 0}
    repo = MetricasVideoRepository(db)
    try:
        job_id = garantir_job(db, canal, api, agora)
        desde = (repo.job_alcance(canal) or {}).get("ultimo_relatorio")
        novos = sorted(api.relatorios(job_id, desde), key=lambda r: r.get("createTime", ""))
        catalogo = _catalogo(db, canal)
        for relatorio in novos:
            texto = api.baixar(relatorio["downloadUrl"])
            linhas = _linhas(texto, canal, catalogo)
            with db.transaction(immediate=True) as conn:
                repo.gravar_alcance(conn, canal, linhas, agora)
                repo.marcar_relatorio(conn, canal, relatorio["createTime"])
            resultado["relatorios"] += 1
            resultado["linhas"] += len(linhas)
    except _ColunasInesperadas as erro:
        log.warning("reporting_colunas_inesperadas", canal=canal, cabecalho=erro.args[0])
        resultado["estado"] = "colunas_inesperadas"
    except ReportingErro as erro:
        if erro.estado == "job_ausente":  # job apagado na conta: a próxima coleta cria ou acha outro
            repo.esquecer_job_alcance(canal)
        log.warning("reporting_alcance_falhou", canal=canal, estado=erro.estado, status=erro.status)
        resultado["estado"] = erro.estado
    except (ValueError, KeyError, IndexError, TypeError, sqlite3.Error) as erro:
        log.warning("reporting_alcance_falhou", canal=canal, estado="erro", erro=str(erro))
        resultado["estado"] = "erro"
    return resultado
