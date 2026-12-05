"""Resumo de produção por execução, calculado na leitura e guardado em `producao_runs`."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from forge.domain.analise_fluxos import (
    CALCULO,
    EventoEtapa,
    ResumoExecucao,
    normalizar_dimensao,
    tempo_por_etapa,
)
from forge.domain.atividade import ator_da_execucao, ler_instante
from forge.domain.formato import formato_da_run
from forge.infrastructure.logging import get_logger
from forge.repositories.connection import Database
from forge.repositories.producao_runs import ProducaoRunsRepository
from forge.services.chamadas_modelo import ChamadaIlegivel, ler_chamada, listar_chamadas
from forge.services.mente_canal_experimentos import versao_da_run

log = get_logger(__name__)

_STATUS_ANALISADOS = ("completed", "failed")
_NOTA = re.compile(r"^- \[([^\]]+)\]", re.MULTILINE)
_RODADA = re.compile(r"-r(\d+)\.md$")


def _por_rodada(pasta: Path, padrao: str) -> list[Path]:
    achados = []
    for arquivo in pasta.glob(padrao):
        m = _RODADA.search(arquivo.name)
        if m:
            achados.append((int(m.group(1)), arquivo))
    return [arquivo for _, arquivo in sorted(achados)]


def _rotulos_da_revisao(arquivo: Path) -> list[str]:
    try:
        texto = arquivo.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    return [r.strip() for r in _NOTA.findall(texto)]


def _soma_tokens(chamada: dict) -> tuple[int, int] | None:
    tentativas = chamada.get("tentativas")
    fontes = []
    if isinstance(tentativas, list):
        fontes = [t["tokens"] for t in tentativas
                  if isinstance(t, dict) and isinstance(t.get("tokens"), dict)]
    if not fontes and isinstance(chamada.get("tokens"), dict):
        fontes = [chamada["tokens"]]
    if not fontes:
        return None
    totais = []
    for chave in ("entrada", "saida"):
        valores = [f.get(chave) for f in fontes]
        if any(v is not None and (not isinstance(v, int) or isinstance(v, bool)) for v in valores):
            return None  # valor que não é número: a chamada não soma, e a execução segue
        totais.append(sum(v or 0 for v in valores))
    return totais[0], totais[1]


def _secoes_da_chamada(pasta: Path, chamada: dict, rotulos: list[str]) -> list[str | None]:
    """Seção de cada nota da revisão, ou `None` em tudo se as listas não casarem."""
    vazio: list[str | None] = [None] * len(rotulos)
    try:
        completa = ler_chamada(pasta, str(chamada["id"]))
        notas = completa["estruturado"]["notas"]
        if len(notas) != len(rotulos):
            return vazio
        if any(str(n.get("dimensao", "")).strip() != r for n, r in zip(notas, rotulos, strict=True)):
            return vazio
        return [n["secao"] if isinstance(n.get("secao"), str) and n["secao"] else None for n in notas]
    except (ChamadaIlegivel, FileNotFoundError, OSError, KeyError, TypeError, AttributeError, ValueError):
        return vazio


def _analisar_pasta(pasta: Path) -> dict[str, Any]:
    if not pasta.is_dir():  # pasta ausente: o que vem dela é desconhecido, não zero
        return {"rodadas_revisao": None, "reescritas": None, "notas": None,
                "tokens_entrada": None, "tokens_saida": None, "chamadas": None}
    revisoes = _por_rodada(pasta, "04-review-r*.md")
    chamadas = listar_chamadas(pasta) if (pasta / "chamadas").is_dir() else None
    de_revisao = sorted(
        (c for c in chamadas or [] if c.get("etapa") == "roteiro" and c.get("no") == "review"
         and c.get("desfecho") == "ok"),  # chamada que falhou não gera `04-review`
        key=lambda c: int(c.get("id") or 0) if str(c.get("id", "")).isdigit() else 0,
    )
    notas: list[dict[str, Any]] = []
    for k, arquivo in enumerate(revisoes):
        rotulos = _rotulos_da_revisao(arquivo)
        secoes = (
            _secoes_da_chamada(pasta, de_revisao[k], rotulos) if k < len(de_revisao)
            else [None] * len(rotulos)
        )
        notas += [
            {"dimensoes": list(normalizar_dimensao(r)), "secao": s}
            for r, s in zip(rotulos, secoes, strict=True)
        ]
    entrada = saida = None
    for c in chamadas or []:
        soma = _soma_tokens(c)
        if soma is not None:
            entrada, saida = (entrada or 0) + soma[0], (saida or 0) + soma[1]
    return {
        "rodadas_revisao": len(revisoes),
        "reescritas": len(_por_rodada(pasta, "03-write-r*.md")),
        "notas": notas,
        "tokens_entrada": entrada,
        "tokens_saida": saida,
        "chamadas": None if chamadas is None else len(chamadas),
    }


def _somar(destino: dict[str, int], codigos: Any) -> None:
    if isinstance(codigos, dict):
        for codigo, n in codigos.items():
            if isinstance(n, int):
                destino[codigo] = destino.get(codigo, 0) + n


def _resultados(eventos: list[sqlite3.Row]) -> dict[str, Any]:
    """Palavras, achados graves e avisos dos `stage.result` (decisão 7)."""
    palavras = None
    achados: dict[str, dict[str, int]] = {}
    avisos: dict[str, int] = {}
    for ev in eventos:
        if ev["kind"] != "stage.result" or ev["stage"] is None:
            continue
        try:
            gate = json.loads(ev["payload_json"]).get("gate")
        except (ValueError, AttributeError):
            continue
        if not isinstance(gate, dict):
            continue
        metrics = gate.get("metrics") if isinstance(gate.get("metrics"), dict) else {}
        if ev["stage"] == "roteiro" and isinstance(metrics.get("palavras_total"), int):
            palavras = metrics["palavras_total"]
        _somar(avisos, metrics.get("avisos"))
        _somar(avisos, metrics.get("embalagem_avisos"))
        achados_do_gate = achados.setdefault(ev["stage"], {}) if not gate.get("approved") else avisos
        for achado in gate.get("findings") or []:
            if isinstance(achado, dict) and achado.get("code"):
                achados_do_gate[achado["code"]] = achados_do_gate.get(achado["code"], 0) + 1
    return {"palavras": palavras, "achados": {e: c for e, c in achados.items() if c}, "avisos": avisos}


def _ler_banco(db: Database, run_id: str) -> tuple[sqlite3.Row, list[sqlite3.Row], str | None] | None:
    with db.connection() as conn:
        run = conn.execute(
            "SELECT r.*, v.tema AS tema FROM runs r LEFT JOIN videos v ON v.id = r.video_id "
            "WHERE r.id = ?", (run_id,),
        ).fetchone()
        if run is None or run["status"] not in _STATUS_ANALISADOS or run["is_read_only"]:
            return None
        eventos = conn.execute(
            "SELECT e.id, e.kind, e.stage_run_id, e.payload_json, e.created_at, s.stage AS stage "
            "FROM events e LEFT JOIN stage_runs s ON s.id = e.stage_run_id "
            "WHERE e.run_id = ? ORDER BY e.id", (run_id,),
        ).fetchall()
        falha = conn.execute(
            "SELECT stage FROM stage_runs WHERE run_id = ?1 AND failure_code IS NOT NULL "
            "ORDER BY failure_code = (SELECT failure_code FROM runs WHERE id = ?1) DESC, "
            "status = 'failed' DESC, created_at DESC, rowid DESC LIMIT 1", (run_id,),
        ).fetchone()
    return run, eventos, falha["stage"] if falha else None


def _etapa_do_evento(ev: sqlite3.Row) -> str | None:
    if ev["kind"] == "stage.started":
        try:
            etapa = json.loads(ev["payload_json"]).get("stage")
        except (ValueError, AttributeError):
            etapa = None
        return etapa or ev["stage"]
    return ev["stage"]


def resumo_da_execucao(db: Database, run_id: str, runs_dir: Path) -> ResumoExecucao | None:
    """Resumo de uma execução terminada; `None` se ela não entra na análise ou não pôde ser lida."""
    try:
        return _resumir(db, run_id, runs_dir)
    except (ValueError, TypeError, KeyError) as erro:  # snapshot malformado, data ilegível
        log.warning("analise_fluxos_run_ignorada", run_id=run_id, erro=str(erro))
        return None


def _resumir(db: Database, run_id: str, runs_dir: Path) -> ResumoExecucao | None:
    lido = _ler_banco(db, run_id)  # a conexão fecha aqui: os arquivos são lidos sem ela
    if lido is None:
        return None
    run, eventos, falha_etapa = lido
    if run["canal_id"] is None or run["finished_at"] is None:
        raise ValueError("execução sem canal ou sem data de término")
    snapshot = json.loads(run["config_snapshot_json"])
    if not isinstance(snapshot, dict):
        raise ValueError("snapshot não é um objeto")
    fluxo_id, versao = versao_da_run(snapshot)
    formato = formato_da_run(snapshot)
    criado_em = ler_instante(run["created_at"])
    terminou_em = ler_instante(run["finished_at"])

    minutos, reinicios = tempo_por_etapa([
        EventoEtapa(ev["kind"], ev["stage_run_id"], _etapa_do_evento(ev), ler_instante(ev["created_at"]))
        for ev in eventos
    ])
    dados: dict[str, Any] = {
        "calculo": CALCULO,
        "status": run["status"],
        "falha_codigo": run["failure_code"],
        "falha_etapa": falha_etapa if run["status"] == "failed" else None,
        "reinicios": reinicios,
        "minutos_por_etapa": {e: round(m, 3) for e, m in minutos.items()},
        "minutos_maquina": round(sum(minutos.values()), 3) if minutos else None,
        "minutos_parede": max(0.0, (terminou_em - criado_em).total_seconds() / 60),
        **_resultados(eventos),
        **_analisar_pasta(Path(runs_dir) / run_id),
    }
    return ResumoExecucao(
        run_id=run_id, canal_id=run["canal_id"], fluxo_id=fluxo_id, versao=versao, formato=formato,
        autor=ator_da_execucao(snapshot), tema=run["tema"], criado_em=criado_em,
        terminou_em=terminou_em, dados=dados,
    )


def resumos_do_canal(db: Database, canal_id: str, runs_dir: Path) -> list[ResumoExecucao]:
    """Resumos das execuções analisáveis do canal; calcula e guarda os que faltam ou envelheceram."""
    with db.connection() as conn:
        runs = conn.execute(
            "SELECT id, finished_at FROM runs WHERE canal_id = ? AND is_read_only = 0 "
            "AND status IN ('completed', 'failed') ORDER BY created_at, id", (canal_id,),
        ).fetchall()
    guardados = ProducaoRunsRepository(db).do_canal(canal_id)

    resumos: list[ResumoExecucao] = []
    novos: list[ResumoExecucao] = []
    for run in runs:
        run_id = run["id"]
        try:
            terminou = ler_instante(run["finished_at"]) if run["finished_at"] else None
        except (ValueError, TypeError) as erro:
            log.warning("analise_fluxos_run_ignorada", run_id=run_id, erro=str(erro))
            continue
        atual = guardados.get(run_id)
        if atual is not None and atual.terminou_em == terminou and atual.dados.get("calculo") == CALCULO:
            resumos.append(atual)
            continue
        resumo = resumo_da_execucao(db, run_id, runs_dir)
        if resumo is not None:
            resumos.append(resumo)
            novos.append(resumo)

    if novos:
        _guardar(db, novos)
    return resumos


def _guardar(db: Database, novos: list[ResumoExecucao]) -> None:
    repo = ProducaoRunsRepository(db)
    agora = datetime.now(UTC)
    try:
        with db.transaction(immediate=True) as conn:
            for resumo in novos:
                repo.gravar(conn, resumo, agora)
    except sqlite3.Error as erro:  # o worker pode estar segurando a trava: a próxima leitura tenta
        log.warning("analise_fluxos_resumo_nao_gravado", canal_id=novos[0].canal_id,
                    execucoes=len(novos), erro=str(erro))
