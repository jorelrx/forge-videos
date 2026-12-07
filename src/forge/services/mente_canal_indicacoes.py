"""Quadro de indicações para a tela: resolve em lote lições, vídeos e execuções citados."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from forge.services.mente_canal_porque import _titulos_do_catalogo, titulos_das_execucoes

Trava = Callable[[dict], tuple[str, str] | None]


def _marcas(n: int) -> str:
    return ",".join("?" * n)


def _inteiros(valores: object) -> list[int]:
    if not isinstance(valores, list):
        return []
    return [v for v in valores if isinstance(v, int) and not isinstance(v, bool)]


def _textos(valores: object) -> list[str]:
    return [v for v in valores if isinstance(v, str)] if isinstance(valores, list) else []


def indicacoes_para_tela(db, runs_dir: Path, canal: str, linhas: list[dict], *,
                         trava: Trava | None) -> list[dict]:
    """Uma consulta por tipo de referência, sem modelo; `trava` só é consultada para as abertas."""
    licoes_ids: set[int] = set()
    videos_ids: set[str] = set()
    catalogo_ids: set[str] = set()
    runs_ids: set[str] = set()
    for ind in linhas:
        e = ind.get("evidencia") or {}
        licoes_ids.update(_inteiros(e.get("licoes")))
        videos_ids.update(_textos(e.get("videos")))
        dado = e.get("dado_canal")
        if isinstance(dado, dict) and isinstance(dado.get("video_id"), str):
            catalogo_ids.add(dado["video_id"])
        if ind.get("run_id"):
            runs_ids.add(ind["run_id"])
        outro = (ind.get("novidade") or {}).get("mesmo_assunto_de")
        if isinstance(outro, str):
            if outro.startswith("yt:"):
                catalogo_ids.add(outro[3:])
            else:
                runs_ids.add(outro)

    pedidos_ids = {ind["pedido_sessao_id"] for ind in linhas if ind.get("pedido_sessao_id")}
    licoes: dict[int, str] = {}
    estudados: dict[str, str] = {}
    pedidos_vivos: set[str] = set()
    with db.connection() as conn:
        if pedidos_ids:
            # Lido aqui, não inferido de "aberta + pedido": a varredura do quadro pode ter falhado.
            pedidos_vivos = {r["id"] for r in conn.execute(
                f"SELECT id FROM mente_canal_sessoes WHERE id IN ({_marcas(len(pedidos_ids))}) "
                "AND estado IN ('na_fila','em_andamento')", tuple(sorted(pedidos_ids)))}
        if licoes_ids:
            for r in conn.execute(
                    f"SELECT id, regra FROM mente_canal_licoes WHERE canal_id=? AND id IN ({_marcas(len(licoes_ids))})",
                    (canal, *sorted(licoes_ids))):
                licoes[r["id"]] = r["regra"]
        if videos_ids:
            for r in conn.execute(
                    f"SELECT video_id, titulo FROM mente_canal_videos_estudados WHERE canal_id=? "
                    f"AND video_id IN ({_marcas(len(videos_ids))})", (canal, *sorted(videos_ids))):
                estudados[r["video_id"]] = r["titulo"] or r["video_id"]
        catalogo = _titulos_do_catalogo(conn, canal, catalogo_ids)
    titulos_runs = titulos_das_execucoes(db, runs_dir, canal, runs_ids)

    itens = []
    for ind in linhas:
        e = ind.get("evidencia") or {}
        nov = ind.get("novidade") or {}
        verificacao = ind.get("verificacao") or {}
        dado = e.get("dado_canal")
        if isinstance(dado, dict):
            dado = {**dado, "video_titulo": catalogo.get(dado.get("video_id"))}
        ideia = e.get("ideia_board")
        demanda = e.get("demanda")
        outro = nov.get("mesmo_assunto_de")
        if isinstance(outro, str):
            outro_titulo = catalogo.get(outro[3:]) if outro.startswith("yt:") else titulos_runs.get(outro)
        else:
            outro_titulo = None
        par = trava(ind) if trava is not None and ind["estado"] == "aberta" else None
        itens.append({
            "id": ind["id"], "estado": ind["estado"], "origem": ind["origem"], "agente": ind.get("agente"),
            "tema": ind["tema"], "titulo": ind["titulo"], "promessa": ind["promessa"], "angulo": ind["angulo"],
            "eixo": ind["eixo"], "familia": ind["familia"],
            "autores_principais": verificacao.get("autores_principais", []),
            "livros": [l.get("titulo") for l in verificacao.get("livros", []) if isinstance(l, dict)],
            "verificada_em": ind.get("verificada_em"),
            "novidade": {"julgada": nov.get("julgada"), "motivo": nov.get("motivo"),
                         "julgada_em": nov.get("julgada_em"), "mesmo_assunto": isinstance(outro, str),
                         "mesmo_assunto_de_titulo": outro_titulo},
            "pedido_em_andamento": ind.get("pedido_sessao_id") in pedidos_vivos,
            "evidencia": {
                "licoes": [{"id": i, "texto": licoes[i]} for i in _inteiros(e.get("licoes")) if i in licoes],
                "videos": [{"video_id": v, "titulo": estudados[v]} for v in _textos(e.get("videos"))
                           if v in estudados],
                "dado_canal": dado,
                "ideia_board": ideia.get("titulo") if isinstance(ideia, dict) else None,
                "demanda": ({"total_sugestoes": (demanda.get("demanda") or {}).get("total_sugestoes")}
                            if isinstance(demanda, dict) else None),
                "pedido": e.get("pedido"),
            },
            "trava": {"codigo": par[0], "mensagem": par[1]} if par is not None else None,
            "run": ({"id": ind["run_id"], "titulo": titulos_runs.get(ind["run_id"])}
                    if ind.get("run_id") else None),
            "motivo_codigo": ind.get("motivo_codigo"), "motivo": ind.get("motivo"),
            "decidida_por": ind.get("decidida_por"), "criada_em": ind["criada_em"],
            "fechada_em": ind.get("fechada_em"),
        })
    return itens
