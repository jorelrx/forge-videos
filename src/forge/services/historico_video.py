"""Histórico de um vídeo do catálogo para a página dele: só banco e pasta da execução, sem YouTube."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from forge.domain.embalagem import Embalagem
from forge.domain.mente_canal_experimentos import mediana_views_do_canal
from forge.domain.metricas_video import ABERTURA_SEGUNDOS, linhas_diarias, rotulo_origem
from forge.infrastructure.logging import get_logger
from forge.repositories.catalogo_canal import _fluxo_da_execucao, obter
from forge.repositories.metricas_video import MetricasVideoRepository
from forge.services.coleta_metricas import _dia_publicacao, _formato_e_duracao
from forge.services.mente_canal_experimentos import ATRASO_ANALYTICS_DIAS, ExperimentosMente

log = get_logger(__name__)

Periodo = Literal["d7", "d28", "tudo"]
_DIAS_DO_PERIODO = {"d7": 7, "d28": 28}
_CONTAGENS = (
    "views", "views_engajadas", "minutos", "comentarios", "curtidas", "compartilhamentos",
    "inscritos_ganhos", "inscritos_perdidos",
)
# Colunas de `mente_canal_janelas` que a página mostra; o resto do totais sai dos dias.
_DA_JANELA = _CONTAGENS + ("duracao_media_s", "percentual_assistido")


def _da_data(texto: str | None) -> date | None:
    return date.fromisoformat(texto) if texto else None


def _sem_leitura() -> dict:
    """Período que a coleta ainda não leu: o valor é desconhecido (nulo)."""
    return {c: None for c in _DA_JANELA}


def _somar_dias(linhas: list[dict], inicio: date, fim: date) -> dict:
    """Totais do período lido: dia omitido pelo Analytics vale zero nas contagens e nulo nas médias."""
    cheias = linhas_diarias(linhas, inicio, fim)
    totais: dict = {c: sum(d[c] for d in cheias) for c in _CONTAGENS}
    views, minutos = totais["views"], totais["minutos"]
    totais["duracao_media_s"] = round(minutos * 60 / views, 2) if views > 0 else None
    pesos = [(d["percentual_assistido"], d["views"]) for d in cheias if d["percentual_assistido"] is not None]
    peso = sum(v for _, v in pesos)
    totais["percentual_assistido"] = round(sum(p * v for p, v in pesos) / peso, 2) if peso > 0 else None
    return totais


def _fluxo(db, run_id: str | None) -> tuple[str | None, str | None]:
    """Id e nome do fluxo de geração gravados no snapshot da execução do vídeo."""
    if not run_id:
        return None, None
    with db.connection() as conn:
        linha = conn.execute("SELECT config_snapshot_json FROM runs WHERE id=?", (run_id,)).fetchone()
    if linha is None:
        return None, None
    texto = linha["config_snapshot_json"]
    return _fluxo_da_execucao(texto, "id"), _fluxo_da_execucao(texto, "nome")


def _totais(janela: dict | None, dias: dict) -> dict:
    """Campo a campo: o valor da janela quando não é nulo, senão o dos dias."""
    saida: dict = {}
    fontes: set[str] = set()
    for campo in _DA_JANELA:
        valor = janela.get(campo) if janela else None
        if valor is not None:
            saida[campo], fonte = valor, "janela"
        else:
            saida[campo], fonte = dias[campo], "dias"
        if saida[campo] is not None:
            fontes.add(fonte)
    saida["janela_origem"] = janela.get("origem") if janela else None
    saida["origem"] = "misto" if len(fontes) == 2 else (fontes.pop() if fontes else "dias")
    return saida


def _mediana_formato(base, formato: str | None, periodo: str) -> dict:
    """Mediana das views da janela dos vídeos do canal (ele incluído, como o placar) no mesmo formato (3 ou mais)."""
    if formato is None or periodo not in _DIAS_DO_PERIODO:
        return {"valor": None, "n": 0}
    m = mediana_views_do_canal(base.canal, formato, periodo)
    return {"valor": m["mediana"], "n": m["n"]}


def _secoes(settings, run_id: str | None, duracao_s: int | None) -> list[dict]:
    """Faixas dos capítulos reais da execução; sem tempo real ou sem duração não há o que mostrar."""
    if not run_id or run_id != Path(run_id).name or not duracao_s:
        return []
    caminho = Path(settings.studio_runs_dir) / run_id / "video" / "embalagem.json"
    try:
        embalagem = Embalagem.model_validate_json(caminho.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError, ValidationError) as erro:
        log.warning("historico_embalagem_ilegivel", run_id=run_id, erro=type(erro).__name__)
        return []
    if embalagem.capitulos_estimados:
        return []
    caps = embalagem.capitulos
    return [
        {
            "secao": c.secao, "titulo": c.titulo, "inicio_s": c.inicio_segundos,
            "fim_s": caps[i + 1].inicio_segundos if i + 1 < len(caps) else duracao_s,
        }
        for i, c in enumerate(caps)
    ]


def historico_video(
    db, settings, canal: str, video_id: str, periodo: Periodo = "d7", *, hoje: date
) -> dict | None:
    """Métricas guardadas do vídeo no período; `None` quando o vídeo não está no catálogo."""
    item = obter(db, canal, video_id)
    if item is None:
        return None
    repo = MetricasVideoRepository(db)
    coleta = repo.coleta(canal).get(video_id) or {}
    lidos_ate = _da_data(coleta.get("dias_lidos_ate"))
    publicado = _dia_publicacao(item["publicado_em"]) if item.get("publicado_em") else None

    inicio = fim = None
    if publicado is not None:
        inicio = publicado
        fim = lidos_ate if periodo == "tudo" else publicado + timedelta(days=_DIAS_DO_PERIODO[periodo] - 1)
    fechado = fim is not None and fim < hoje - timedelta(days=ATRASO_ANALYTICS_DIAS)

    # Os dias só existem até onde a coleta leu.
    ate = min(fim, lidos_ate) if fim is not None and lidos_ate is not None else None
    dias: list[dict] = []
    somados = _sem_leitura()
    dias_gravados = 0
    if inicio is not None and ate is not None and inicio <= ate:
        lidos = repo.dias(canal, video_id, inicio, ate)
        dias = linhas_diarias(lidos, inicio, ate)
        somados = _somar_dias(lidos, inicio, ate)
        dias_gravados = len(lidos)

    formato, duracao_s = _formato_e_duracao(db, canal, video_id, item.get("run_id"))
    experimentos = ExperimentosMente(db, settings, canal)
    janela = experimentos.janelas_do_video(video_id).get(_DIAS_DO_PERIODO[periodo]) if periodo != "tudo" else None
    totais = _totais(janela, somados)
    mediana_formato = _mediana_formato(experimentos.base_publico(), formato, periodo)
    razao = None
    views_janela = janela.get("views") if janela else None
    if views_janela is not None and mediana_formato["valor"]:
        razao = round(views_janela / mediana_formato["valor"], 2)

    curva = repo.retencao(canal, video_id)
    retencao = None
    if curva:
        retencao = {
            "pontos": [{"ponto": p["ponto"], "proporcao": p["proporcao"], "relativa": p["relativa"]} for p in curva],
            "abertura": coleta.get("retencao_abertura"),
            "abertura_segundos": ABERTURA_SEGUNDOS.get(formato) if formato else None,
            "lida_em": coleta.get("retencao_lida_em") or curva[0].get("lido_em"),
        }
    origens = repo.trafego(canal, video_id)

    fluxo_id, fluxo_nome = _fluxo(db, item.get("run_id"))
    return {
        "video_id": video_id, "fluxo_id": fluxo_id, "fluxo_nome": fluxo_nome, "formato": formato, "duracao_s": duracao_s,
        "publicado_em": item.get("publicado_em"), "periodo": periodo,
        "inicio": inicio.isoformat() if inicio else None, "fim": fim.isoformat() if fim else None,
        "fechado": fechado, "totais": totais, "mediana_formato": mediana_formato, "razao": razao,
        "dias": dias, "dias_gravados": dias_gravados, "retencao": retencao,
        "trafego": [
            {"origem": o["origem"], "rotulo": rotulo_origem(o["origem"]), "views": o["views"], "minutos": o["minutos"]}
            for o in origens
        ],
        "trafego_periodo": {"inicio": origens[0]["inicio"], "fim": origens[0]["fim"]} if origens else None,
        "secoes": _secoes(settings, item.get("run_id"), duracao_s),
        "coleta": {"coletado_em": coleta.get("coletado_em"), "dias_lidos_ate": coleta.get("dias_lidos_ate")},
    }
