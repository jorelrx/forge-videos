"""Histórico dos vídeos longos do canal, calculado na leitura (runs, plano, citações, catálogo)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from forge.domain.atividade import ler_instante
from forge.domain.formato import formato_da_run
from forge.domain.mente_canal_variedade import ItemHistorico
from forge.infrastructure.logging import get_logger
from forge.repositories.mente_canal_variedade import FamiliasRepository
from forge.services.artefatos import ler_tese

log = get_logger(__name__)

LIMITE_HISTORICO = 60


def _ilegivel(chave: str, motivo: str) -> None:
    log.warning("mente_canal_historico_ilegivel", chave=chave, motivo=motivo)


def _autores_do_snapshot(variedade: Any) -> dict[str, int]:
    bruto = variedade.get("autores") if isinstance(variedade, dict) else None
    if not isinstance(bruto, dict):
        return {}
    return {
        str(a): n for a, n in bruto.items()
        if isinstance(n, int) and not isinstance(n, bool) and n > 0
    }


def _autores_das_citacoes(caminho: Path, chave: str) -> dict[str, int] | None:
    """`None` quando não há arquivo ou ele é ilegível (cai para o snapshot)."""
    if not caminho.is_file():
        return None
    try:
        entradas = json.loads(caminho.read_text(encoding="utf-8"))
        if not isinstance(entradas, list):
            raise ValueError("citacoes.json não é lista")
    except (OSError, ValueError) as e:
        _ilegivel(chave, f"citacoes: {e}")
        return None
    contagem: dict[str, int] = {}
    for entrada in entradas:
        if not isinstance(entrada, dict):
            continue
        autores = entrada.get("autores")
        if not isinstance(autores, list) or not any(isinstance(a, str) and a.strip() for a in autores):
            autores = [entrada.get("autor")]
        for autor in autores:
            if isinstance(autor, str) and autor.strip():
                contagem[autor.strip()] = contagem.get(autor.strip(), 0) + 1
    return contagem


def _item_de_run(linha: sqlite3.Row, quando: datetime, conta: bool, runs_dir: Path,
                 familias: dict[str, str]) -> ItemHistorico:
    chave = linha["id"]
    try:
        snapshot = json.loads(linha["config_snapshot_json"] or "{}")
        if not isinstance(snapshot, dict):
            raise ValueError("snapshot não é objeto")
    except ValueError as e:
        _ilegivel(chave, f"snapshot: {e}")
        snapshot = {}
    variedade = snapshot.get("variedade")
    pauta = snapshot.get("pauta_aprovada")
    tema = linha["tema"] or ""
    titulo = pauta.get("titulo") if isinstance(pauta, dict) else None
    run_dir = runs_dir / chave

    eixo: str | None = None
    try:
        tese, eixo_plano = ler_tese(run_dir)
    except (OSError, ValueError) as e:
        _ilegivel(chave, f"plano: {e}")
        tese, eixo_plano = None, None
    if tese is not None:
        eixo = eixo_plano or "sem_eixo"
    elif isinstance(variedade, dict) and isinstance(variedade.get("eixo"), str):
        eixo = variedade["eixo"] or None

    autores = _autores_das_citacoes(run_dir / "video" / "citacoes.json", chave)
    if autores is None:
        autores = _autores_do_snapshot(variedade)

    return ItemHistorico(
        chave=chave, tema=tema, titulo=titulo if isinstance(titulo, str) and titulo.strip() else tema,
        eixo=eixo, familia=familias.get(chave), autores=autores, quando=quando,
        conta_no_rodizio=conta, run_id=chave,
    )


def historico_longos(
    db, runs_dir: Path, canal: str, *, agora: datetime, dias_tema_falho: int,
    conn: sqlite3.Connection | None = None,
) -> list[ItemHistorico]:
    """Longos do canal, do mais novo ao mais antigo, até `LIMITE_HISTORICO`.

    Run cancelada fica de fora; falha entra só dentro de `dias_tema_falho` e sem contar no
    rodízio. Com `conn`, tudo lê pela conexão de quem chama (pode estar numa transação).
    """
    if conn is None:
        with db.connection() as c:
            return historico_longos(db, runs_dir, canal, agora=agora,
                                    dias_tema_falho=dias_tema_falho, conn=c)

    corte = agora - timedelta(days=dias_tema_falho)
    candidatos: list[tuple[datetime, str, Any, bool]] = []
    runs = conn.execute(
        "SELECT r.id, r.status, r.created_at, r.finished_at, r.config_snapshot_json, v.tema "
        "FROM runs r LEFT JOIN videos v ON v.id = r.video_id WHERE r.canal_id=? AND r.status<>'cancelled'",
        (canal,),
    ).fetchall()
    for r in runs:
        try:
            quando = ler_instante(r["created_at"])
            snapshot = json.loads(r["config_snapshot_json"] or "{}")
            formato = formato_da_run(snapshot) if isinstance(snapshot, dict) else "longo"
        except (ValueError, TypeError):
            # Snapshot ou data ilegível: não dá para saber o formato; a run segue como longo.
            snapshot, formato = {}, "longo"
            try:
                quando = ler_instante(r["created_at"])
            except (ValueError, TypeError):
                _ilegivel(r["id"], "created_at")
                continue
        if formato != "longo":
            continue
        conta = r["status"] != "failed"
        if not conta:
            try:
                fim = ler_instante(r["finished_at"] or r["created_at"])
            except (ValueError, TypeError):
                _ilegivel(r["id"], "finished_at")
                continue
            if fim < corte:
                continue
        candidatos.append((quando, r["id"], r, conta))

    catalogo = conn.execute(
        "SELECT c.video_id, c.titulo, c.publicado_em FROM catalogo_canal c "
        "JOIN mente_canal_formatos_video f ON f.canal_id=c.canal_id AND f.video_id=c.video_id "
        "WHERE c.canal_id=? AND c.run_id IS NULL AND f.formato='longo'",
        (canal,),
    ).fetchall()
    for c in catalogo:
        try:
            quando = ler_instante(c["publicado_em"])
        except (ValueError, TypeError):
            _ilegivel(f"yt:{c['video_id']}", "publicado_em")
            continue
        candidatos.append((quando, f"yt:{c['video_id']}", c, True))

    candidatos.sort(key=lambda t: (t[0], t[1]), reverse=True)
    familias = FamiliasRepository(db).familias(canal, conn=conn)
    itens: list[ItemHistorico] = []
    for quando, chave, linha, conta in candidatos[:LIMITE_HISTORICO]:
        if chave.startswith("yt:"):
            itens.append(ItemHistorico(
                chave=chave, tema=linha["titulo"], titulo=linha["titulo"], eixo=None,
                familia=familias.get(chave), autores={}, quando=quando,
                conta_no_rodizio=True, run_id=None,
            ))
        else:
            itens.append(_item_de_run(linha, quando, conta, runs_dir, familias))
    return itens
