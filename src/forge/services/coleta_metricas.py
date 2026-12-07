"""Coleta das métricas por vídeo do Analytics: dias, retenção e origens de tráfego.

Cada vídeo é lido e gravado na própria transação curta, então um prazo vencido ou uma
falha no meio nunca perde o que já foi lido. Erro de autenticação, cota ou API desativada
interrompe a coleta (`_FATAIS` propaga); falha de um vídeo deixa só ele pendente.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Protocol

from httpx import RequestError

from forge.domain.atividade import instante as formatar_instante
from forge.domain.atividade import ler_instante
from forge.domain.formato import formato_da_run
from forge.domain.metricas_video import intervalo_de_leitura, linhas_diarias, retencao_abertura
from forge.infrastructure.logging import get_logger
from forge.repositories.connection import Database
from forge.repositories.metricas_video import MetricasVideoRepository
from forge.services.insights_canal import FUSO
from forge.services.mente_canal_experimentos import _FATAIS
from forge.services.reporting_api import ingerir_alcance
from forge.services.youtube import YouTubeError

if TYPE_CHECKING:
    from forge.services.catalogo_canal import ContextoCanal
    from forge.services.reporting_api import ReportingApi

log = get_logger(__name__)

ATRASO_DIAS = 3
RELEITURA_DIAS = 7
IDADE_MAXIMA_DIAS = 35
METRICAS_DIA = (
    "views", "engagedViews", "estimatedMinutesWatched", "averageViewDuration", "averageViewPercentage",
    "likes", "comments", "shares", "subscribersGained", "subscribersLost",
)
_MEDIAS = ("averageViewDuration", "averageViewPercentage")
METRICAS_DIA_SEM_MEDIAS = tuple(m for m in METRICAS_DIA if m not in _MEDIAS)
METRICAS_RETENCAO = ("audienceWatchRatio", "relativeRetentionPerformance")
METRICAS_TRAFEGO = ("views", "estimatedMinutesWatched")


class FonteMetricas(Protocol):
    def catalogo(self) -> list[dict]: ...
    def consultar(self, canal, inicio, fim, metricas, *, dimensao=None, video=None) -> list[dict]: ...


class _FonteReal:
    def __init__(self, ctx: ContextoCanal) -> None:
        self._ctx = ctx

    def catalogo(self) -> list[dict]:
        ctx = self._ctx
        ctx.catalogo()
        with ctx.db.connection() as conn:
            rows = conn.execute(
                "SELECT video_id, titulo, publicado_em, run_id FROM catalogo_canal WHERE canal_id=?",
                (ctx.canal,),
            ).fetchall()
        return [dict(r) for r in rows]

    def consultar(self, canal, inicio, fim, metricas, *, dimensao=None, video=None) -> list[dict]:
        return self._ctx.analytics.consultar(canal, inicio, fim, metricas, dimensao=dimensao, video=video)


def fonte_real(ctx: ContextoCanal) -> FonteMetricas:
    return _FonteReal(ctx)


def _dia_publicacao(publicado_em: str) -> date:
    return ler_instante(publicado_em).astimezone(FUSO).date()


def _data(texto: str | None) -> date | None:
    return date.fromisoformat(texto) if texto else None


def _consultar_com_reserva(fonte, canal, inicio, fim, metricas, reserva, *, dimensao, video) -> list[dict]:
    """Repete só com `reserva` quando a consulta completa responde 400."""
    try:
        return fonte.consultar(canal, inicio, fim, metricas, dimensao=dimensao, video=video)
    except YouTubeError as erro:
        if isinstance(erro, _FATAIS) or erro.status != 400:
            raise
        return fonte.consultar(canal, inicio, fim, reserva, dimensao=dimensao, video=video)


def _vencida(lida_em: str | None, agora: datetime) -> bool:
    return lida_em is None or agora - ler_instante(lida_em) >= timedelta(days=RELEITURA_DIAS)


def _formato_e_duracao(
    db: Database, canal: str, video_id: str, run_id: str | None
) -> tuple[str | None, int | None]:
    """Duração da tabela de formatos; o formato do snapshot da execução vence o da tabela."""
    with db.connection() as conn:
        linha = conn.execute(
            "SELECT duracao_s, formato FROM mente_canal_formatos_video WHERE canal_id=? AND video_id=?",
            (canal, video_id),
        ).fetchone()
        formato = linha["formato"] if linha else None
        if run_id:
            run = conn.execute("SELECT config_snapshot_json FROM runs WHERE id=?", (run_id,)).fetchone()
            if run:
                try:
                    formato = formato_da_run(json.loads(run["config_snapshot_json"]))
                except (ValueError, TypeError):
                    pass  # snapshot ilegível: fica o formato da tabela
    return formato, (linha["duracao_s"] if linha else None)


def coletar(
    db: Database, settings, canal: str, fonte: FonteMetricas, *,
    agora: Callable[[], datetime] = lambda: datetime.now(UTC),
    relogio: Callable[[], float] = time.monotonic,
    parar: Callable[[], bool] | None = None,
    alcance: ReportingApi | None = None,
) -> dict:
    inicio_relogio = relogio()
    instante = agora()
    hoje = instante.astimezone(FUSO).date()
    repo = MetricasVideoRepository(db)
    coleta = repo.coleta(canal)
    limite = hoje - timedelta(days=ATRASO_DIAS)

    fila = []
    for item in fonte.catalogo():
        _completar_abertura(db, repo, canal, item, coleta.get(item.get("video_id"), {}))
        try:
            publicado = _dia_publicacao(item["publicado_em"])
        except (KeyError, ValueError, TypeError):
            log.warning("metricas_video_sem_data", video_id=item.get("video_id"))
            continue
        estado = coleta.get(item["video_id"], {})
        intervalo = intervalo_de_leitura(publicado, _data(estado.get("dias_lidos_ate")), hoje, ATRASO_DIAS)
        # A primeira leitura é incondicional; só a releitura semanal para aos 35 dias.
        jovem = (hoje - publicado).days < IDADE_MAXIMA_DIAS
        curva_devida = publicado <= limite and (
            estado.get("retencao_lida_em") is None
            or (jovem and _vencida(estado.get("retencao_lida_em"), instante))
        )
        trafego_devido = publicado <= limite and (
            estado.get("trafego_lido_em") is None
            or (jovem and _vencida(estado.get("trafego_lido_em"), instante))
        )
        if intervalo is None and not curva_devida and not trafego_devido:
            continue
        coletado = estado.get("coletado_em")
        chave = (coletado is not None, coletado or "", 0 if item.get("run_id") else 1, -publicado.toordinal())
        fila.append((chave, item, publicado, intervalo, curva_devida, trafego_devido, jovem))
    fila = _ordenar(fila, settings.metricas_max_videos_por_coleta)

    resultado = {"videos": 0, "dias": 0, "retencoes": 0, "trafegos": 0, "pendentes": 0, "falhas": 0}
    feitos = 0
    for _chave, item, publicado, intervalo, curva_devida, trafego_devido, _jovem in fila:
        if feitos >= settings.metricas_max_videos_por_coleta:
            break
        if relogio() - inicio_relogio >= settings.metricas_prazo_s:
            break
        if parar is not None and parar():  # orçamento da sessão esgotado: conta como prazo vencido
            break
        feitos += 1
        try:
            _coletar_video(
                db, repo, fonte, canal, item, publicado, intervalo, curva_devida, trafego_devido,
                instante, limite, resultado,
            )
            resultado["videos"] += 1
        except _FATAIS:
            raise
        except (YouTubeError, ValueError, RequestError, KeyError, TypeError, sqlite3.IntegrityError) as erro:
            log.warning("metricas_video_falhou", video_id=item["video_id"], erro=str(erro))
            resultado["falhas"] += 1
            _ir_para_o_fim_da_fila(db, repo, canal, item["video_id"], instante)
    resultado["pendentes"] = len(fila) - feitos
    if alcance is not None:
        resultado["alcance"] = _ingerir_alcance(db, canal, alcance, instante)
    return resultado


def _ingerir_alcance(db, canal, alcance, instante) -> dict:
    """Impressões e CTR no fim da coleta; nada do Reporting API derruba o que já foi coletado."""
    try:
        return ingerir_alcance(db, canal, alcance, instante)
    except Exception as erro:  # noqa: BLE001 - a ingestão já traduz o esperado em estado
        log.warning("reporting_alcance_falhou", canal=canal, estado="erro", tipo_erro=type(erro).__name__)
        return {"estado": "erro", "relatorios": 0, "linhas": 0}


def _ordenar(fila: list, teto: int) -> list:
    """Nunca coletados primeiro; depois até `teto // 2` jovens (< 35 dias) pela rotação de
    `coletado_em`; o resto do teto segue a rotação do P4 sobre o que sobrou, jovem ou não.
    Sem a metade reservada, vídeo velho nunca teria vez enquanto houvesse jovem na frente."""
    fila = sorted(fila, key=lambda f: f[0])
    novos = [f for f in fila if not f[0][0]]
    coletados = [f for f in fila if f[0][0]]
    vagas = max(0, teto - len(novos))
    jovens = [f for f in coletados if f[6]][: min(teto // 2, vagas)]
    escolhidos = {id(f) for f in jovens}
    resto = [f for f in coletados if id(f) not in escolhidos]
    return novos + jovens + resto


def _ir_para_o_fim_da_fila(db, repo, canal, video_id, instante) -> None:
    """Um vídeo que falha não retoma o começo da fila na coleta seguinte; falhar aqui só loga."""
    try:
        with db.transaction(immediate=True) as conn:
            repo.marcar_coleta(conn, canal, video_id, coletado_em=formatar_instante(instante))
    except sqlite3.Error as erro:
        log.warning("metricas_video_sem_marca", video_id=video_id, erro=str(erro))


def _completar_abertura(db, repo, canal, item, estado) -> None:
    """A duração pode chegar depois da primeira leitura da curva: recalcula a abertura do que está
    guardado, sem chamar a API, para o vídeo que já passou dos 35 dias não ficar nulo para sempre."""
    if not estado.get("retencao_lida_em") or estado.get("retencao_abertura") is not None:
        return
    video_id = item.get("video_id")
    try:
        formato, duracao = _formato_e_duracao(db, canal, video_id, item.get("run_id"))
        if not duracao:
            return
        curva = [(p["ponto"] / 100, p["proporcao"]) for p in repo.retencao(canal, video_id)
                 if p["proporcao"] is not None]
        abertura = retencao_abertura(curva, duracao, formato or "")
        if abertura is None:
            return
        with db.transaction(immediate=True) as conn:
            repo.marcar_coleta(conn, canal, video_id, retencao_abertura=abertura)
    except (sqlite3.Error, KeyError, TypeError, ValueError) as erro:
        log.warning("metricas_abertura_nao_recalculada", video_id=video_id, erro=str(erro))


def _coletar_video(
    db, repo, fonte, canal, item, publicado, intervalo, curva_devida, trafego_devido, instante, fim, resultado,
) -> None:
    video_id = item["video_id"]
    quando = formatar_instante(instante)
    if intervalo is not None:
        de, ate = intervalo
        brutas = _consultar_com_reserva(
            fonte, canal, de, ate, METRICAS_DIA, METRICAS_DIA_SEM_MEDIAS, dimensao="day", video=video_id,
        )
        linhas = linhas_diarias(brutas, de, ate)
        with db.transaction(immediate=True) as conn:
            repo.gravar_dias(conn, canal, video_id, linhas, instante)
            repo.marcar_coleta(conn, canal, video_id, dias_lidos_ate=ate.isoformat(), coletado_em=quando)
        resultado["dias"] += len(linhas)
    if curva_devida:
        pontos = _consultar_com_reserva(
            fonte, canal, publicado, fim, METRICAS_RETENCAO, METRICAS_RETENCAO[:1],
            dimensao="elapsedVideoTimeRatio", video=video_id,
        )
        formato, duracao = _formato_e_duracao(db, canal, video_id, item.get("run_id"))
        abertura = retencao_abertura(
            [(p["posicao"], p["proporcao"]) for p in pontos if p.get("proporcao") is not None],
            duracao, formato or "",
        )
        campos: dict = {"retencao_lida_em": quando}
        if pontos:
            campos["retencao_abertura"] = abertura
        with db.transaction(immediate=True) as conn:
            repo.gravar_retencao(conn, canal, video_id, pontos, instante)
            repo.marcar_coleta(conn, canal, video_id, **campos)
        resultado["retencoes"] += 1 if pontos else 0
    if trafego_devido:
        origens = fonte.consultar(
            canal, publicado, fim, METRICAS_TRAFEGO, dimensao="insightTrafficSourceType", video=video_id,
        )
        with db.transaction(immediate=True) as conn:
            repo.gravar_trafego(conn, canal, video_id, origens, publicado, fim, instante)
            repo.marcar_coleta(conn, canal, video_id, trafego_lido_em=quando)
        resultado["trafegos"] += 1 if origens else 0
