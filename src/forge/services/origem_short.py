"""Vínculo do Short derivado com o vídeo longo de onde nasceu.

`video/origem.json` nasce com a pesquisa derivada e diz de qual run o Short
veio. O `video_id` do longo vem da publicação do próprio forge
(`publicacao.json` da run de origem) ou, se o longo subiu por fora, do link que
o criador informou (`video/longo-manual.json`). A publicação do forge vence: é
o estado que o forge mesmo gravou.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from forge.services.persistencia import carregar_modelo, gravar_modelo
from forge.services.publicacao import ler_estado

_ID = r"[A-Za-z0-9_-]{11}"
_ID_PURO = re.compile(rf"^{_ID}$")
_ID_NA_URL = re.compile(
    rf"(?:youtu\.be/|[?&]v=|/shorts/|/video/|/embed/|/live/)({_ID})(?![A-Za-z0-9_-])"
)


class OrigemShort(BaseModel):
    origem_run_id: str
    origem_tema: str


class LongoVinculado(BaseModel):
    video_id: str
    fonte: Literal["forge", "manual"]
    titulo: str | None = None
    publicar_em: str | None = None


def _caminho_origem(run_dir: Path) -> Path:
    return Path(run_dir) / "video" / "origem.json"


def _caminho_manual(run_dir: Path) -> Path:
    return Path(run_dir) / "video" / "longo-manual.json"


def gravar_origem(run_dir: Path, origem: OrigemShort) -> Path:
    return gravar_modelo(_caminho_origem(run_dir), origem)


def ler_origem(run_dir: Path) -> OrigemShort | None:
    caminho = _caminho_origem(run_dir)
    if not caminho.is_file():
        return None
    return carregar_modelo(caminho, OrigemShort)


def extrair_video_id(texto: str) -> str:
    texto = (texto or "").strip()
    if _ID_PURO.match(texto):
        return texto
    achado = _ID_NA_URL.search(texto)
    if achado is None:
        raise ValueError("Não encontrei o ID do vídeo; informe o link do YouTube ou o ID de 11 caracteres")
    return achado.group(1)


def gravar_longo_manual(run_dir: Path, texto: str) -> LongoVinculado:
    longo = LongoVinculado(video_id=extrair_video_id(texto), fonte="manual")
    gravar_modelo(_caminho_manual(run_dir), longo)
    return longo


def resolver_longo(run_dir: Path, runs_root: Path) -> LongoVinculado | None:
    origem = ler_origem(run_dir)
    if origem is not None:
        estado = ler_estado(Path(runs_root) / origem.origem_run_id)
        if estado is not None and estado.video_id:
            return LongoVinculado(
                video_id=estado.video_id, fonte="forge",
                titulo=estado.titulo, publicar_em=estado.publicar_em,
            )
    caminho = _caminho_manual(run_dir)
    if caminho.is_file():
        return carregar_modelo(caminho, LongoVinculado)
    return None
