"""Leitura do porquê das execuções da Mente: títulos e referências no texto.

Só lê banco e pastas das execuções; nunca chama YouTube, acervo ou modelo.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable
from pathlib import Path

from forge.infrastructure.logging import get_logger
from forge.repositories.connection import Database
from forge.services.publicacao import ler_estado

log = get_logger(__name__)

MAX_REFERENCIAS = 50

_HEX_PREFIXO = re.compile(r"[0-9a-f]{8,12}")
_ID_VIDEO = re.compile(r"[A-Za-z0-9_-]{11}")


def _marcas(n: int) -> str:
    return ",".join("?" * n)


def _titulos_do_catalogo(conn, canal: str, video_ids: Iterable[str]) -> dict[str, str]:
    ids = sorted(set(video_ids))
    if not ids:
        return {}
    linhas = conn.execute(
        f"SELECT video_id, titulo FROM catalogo_canal WHERE canal_id = ? "
        f"AND video_id IN ({_marcas(len(ids))})", (canal, *ids)).fetchall()
    return {r["video_id"]: r["titulo"] for r in linhas}


def _titulo_da_pauta(snapshot: str | None) -> str | None:
    try:
        pauta = (json.loads(snapshot or "{}") or {}).get("pauta_aprovada")
    except (ValueError, AttributeError):
        return None
    titulo = pauta.get("titulo") if isinstance(pauta, dict) else None
    return titulo.strip() if isinstance(titulo, str) and titulo.strip() else None


def _titulos(conn, runs_dir: Path, canal: str, run_ids: list[str]) -> dict[str, str]:
    ids = list(dict.fromkeys(run_ids))
    if not ids:
        return {}
    linhas = conn.execute(
        f"SELECT r.id AS id, v.tema AS tema, r.config_snapshot_json AS snap FROM runs r "
        f"JOIN videos v ON v.id = r.video_id WHERE r.canal_id = ? "
        f"AND r.id IN ({_marcas(len(ids))})", (canal, *ids)).fetchall()
    videos: dict[str, str] = {}
    for r in linhas:
        try:
            estado = ler_estado(runs_dir / r["id"])
        except (ValueError, OSError):
            log.warning("mente_porque_publicacao_ilegivel", run_id=r["id"])
            continue
        if estado is not None and estado.etapa == "concluida" and estado.video_id:
            videos[r["id"]] = estado.video_id
    catalogo = _titulos_do_catalogo(conn, canal, videos.values())
    saida: dict[str, str] = {}
    for r in linhas:
        titulo = catalogo.get(videos.get(r["id"], "")) or _titulo_da_pauta(r["snap"])
        saida[r["id"]] = titulo or r["tema"]
    return saida


def titulos_das_execucoes(db: Database, runs_dir: Path, canal: str,
                          run_ids: Iterable[str]) -> dict[str, str]:
    """Título de cada execução do canal: catálogo, senão pauta, senão tema."""
    ids = list(run_ids)
    if not ids:
        return {}
    with db.connection() as conn:
        return _titulos(conn, runs_dir, canal, ids)


def resolver_referencias(db: Database, runs_dir: Path, canal: str, ids: list[str]) -> list[dict]:
    """Resolve ids citados no texto da Mente (run por prefixo ou vídeo do catálogo)."""
    unicos = list(dict.fromkeys(ids))
    achados: dict[str, tuple[str, str]] = {}  # id como veio -> (tipo, id completo)
    with db.connection() as conn:
        for bruto in unicos:
            if len(bruto) == 36:
                linha = conn.execute("SELECT id FROM runs WHERE id = ? AND canal_id = ?",
                                     (bruto, canal)).fetchone()
                if linha:
                    achados[bruto] = ("run", linha["id"])
                continue
            if _HEX_PREFIXO.fullmatch(bruto):
                # Só hex passa pelo filtro: não há curinga de LIKE a escapar.
                linhas = conn.execute(
                    "SELECT id FROM runs WHERE canal_id = ? AND id LIKE ? || '%' LIMIT 2",
                    (canal, bruto)).fetchall()
                if len(linhas) == 1:
                    achados[bruto] = ("run", linhas[0]["id"])
                    continue
                if len(linhas) > 1:
                    continue
            if _ID_VIDEO.fullmatch(bruto):
                achados[bruto] = ("video", bruto)
        titulos = _titulos(conn, runs_dir, canal, [c for t, c in achados.values() if t == "run"])
        catalogo = _titulos_do_catalogo(
            conn, canal, [c for t, c in achados.values() if t == "video"])
    saida = []
    for bruto in unicos:
        if bruto not in achados:
            continue
        tipo, completo = achados[bruto]
        titulo = titulos.get(completo) if tipo == "run" else catalogo.get(completo)
        if titulo is None:
            continue
        saida.append({"id": bruto, "tipo": tipo, "id_completo": completo, "titulo": titulo})
    return saida
