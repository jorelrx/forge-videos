"""Regras puras de demanda e heatmap da coleta aberta da Mente do canal (sem I/O)."""

import math
import re
import statistics
from collections import Counter
from datetime import datetime

import yake

from forge.domain.mente_canal_estudos import AMOSTRA_MINIMA_CALCULO, _idade_dias, mediana

ROTULO_HEATMAP = "replays relativos, não retenção"
ROTULO_DEMANDA = "sinais relativos, sem volume de busca"
HEATMAP_VALIDADE_DIAS = 7
INTERROGATIVOS = (
    "por que",
    "porque",
    "como",
    "o que",
    "quando",
    "quem",
    "qual",
    "quais",
    "onde",
    "pra que",
    "para que",
)

_STOPWORDS = frozenset(
    {
        "de", "da", "do", "das", "dos", "e", "o", "a", "os", "as", "um", "uma",
        "para", "pra", "com", "em", "no", "na", "nos", "nas", "que", "é", "por",
        "se", "sobre", "como", "mais",
    }
)  # fmt: skip
_PALAVRA = re.compile(r"\w+")
_INTERROGATIVO = re.compile(
    "^(?:" + "|".join(re.escape(i) for i in INTERROGATIVOS) + r")(?=\W|$)"
)


def _comeca_com_interrogativo(texto: str) -> bool:
    return _INTERROGATIVO.match(texto.casefold()) is not None
_TOLERANCIA = 1e-6
_RECENTES_DIAS = 90


def normalizar_termo(termo: str) -> str:
    return " ".join(termo.split()).casefold()


def picos_heatmap(pontos: list[dict], *, top: int = 3) -> list[dict]:
    """Trechos de maior repetição: pontos acima do percentil 90, contíguos fundidos."""
    if not pontos:
        return []
    ordenados = sorted(pontos, key=lambda p: p["start_time"])
    valores = [p["value"] for p in ordenados]
    if max(valores) == min(valores):
        return []  # sem pico: tudo igual
    if len(valores) < 10:
        limiar = max(valores)
    else:
        # inclusive: o percentil 90 dos próprios dados, não extrapolado além deles.
        limiar = statistics.quantiles(valores, n=10, method="inclusive")[-1]
    picos: list[dict] = []
    atual: dict | None = None
    for p in ordenados:
        if p["value"] < limiar:
            atual = None
            continue
        if atual is not None and abs(p["start_time"] - atual["fim"]) <= _TOLERANCIA:
            atual["fim"] = p["end_time"]
            atual["valor"] = max(atual["valor"], p["value"])
        else:
            atual = {"inicio": p["start_time"], "fim": p["end_time"], "valor": p["value"]}
            picos.append(atual)
    picos.sort(key=lambda x: x["valor"], reverse=True)
    return picos[:top]


def queda_abertura(pontos: list[dict], *, segundos: float = 30) -> float | None:
    """Média do início do vídeo dividida pela mediana geral; >1 = abertura mais repetida."""
    if not pontos:
        return None
    base = mediana([p["value"] for p in pontos])
    if not base:
        return None
    abertura = [p["value"] for p in pontos if p["start_time"] < segundos]
    if not abertura:
        return None
    return (sum(abertura) / len(abertura)) / base


def trecho_do_pico(pico: dict, segmentos: list[dict], *, limite: int = 300) -> str | None:
    falas = [
        s["text"]
        for s in segmentos
        if s["start"] < pico["fim"] and s["start"] + s["duration"] > pico["inicio"]
    ]
    if not falas:
        return None
    return " ".join(falas)[:limite]


def busca_incompleta(resultados: list[dict]) -> bool:
    """Busca com resultados, mas nenhum com views: a concorrência não sai dela."""
    return bool(resultados) and all(r.get("views") is None for r in resultados)


def concorrencia(resultados: list[dict], agora: datetime) -> dict:
    taxas: list[float] = []
    recentes = 0
    sem_data = 0
    for r in resultados:
        if not r.get("publicado_em"):
            sem_data += 1
            continue
        idade = _idade_dias(r["publicado_em"], agora)
        if idade <= _RECENTES_DIAS:
            recentes += 1
        if r.get("views") is not None:
            taxas.append(r["views"] / math.sqrt(max(1.0, idade)))
    views = [float(r["views"]) for r in resultados if r.get("views") is not None]
    return {
        "total": len(resultados),
        "recentes_90d": recentes,
        "sem_data": sem_data,
        "mediana_views": mediana(views) if len(views) >= AMOSTRA_MINIMA_CALCULO else None,
        "mediana_taxa": mediana(taxas) if len(taxas) >= AMOSTRA_MINIMA_CALCULO else None,
        "canais_distintos_top10": len({r["canal_id"] for r in resultados[:10] if r.get("canal_id") is not None}),
    }


def demanda(termo: str, sugestoes: list[str]) -> dict:
    alvo = normalizar_termo(termo)
    palavras_do_termo = set(_PALAVRA.findall(alvo))
    normalizadas = [normalizar_termo(s) for s in sugestoes]
    contador: Counter[str] = Counter()
    for s in normalizadas:
        for palavra in _PALAVRA.findall(s):
            if len(palavra) >= 3 and palavra not in _STOPWORDS and palavra not in palavras_do_termo:
                contador[palavra] += 1
    return {
        "termo": termo,
        "total_sugestoes": len(sugestoes),
        "contem_termo": sum(1 for s in normalizadas if alvo in s),
        "interrogativas": [
            original
            for original, s in zip(sugestoes, normalizadas)
            if _comeca_com_interrogativo(s)
        ],
        "modificadores": [p for p, _ in contador.most_common(10)],
        "rotulo": ROTULO_DEMANDA,
    }


def nivel_demanda(resumo: dict | None) -> int:
    total = (resumo or {}).get("total_sugestoes") or 0
    if total == 0:
        return 0
    if total <= 3:
        return 1
    if total <= 7:
        return 2
    return 3


def perguntas(comentarios: list[dict], *, limite: int = 30, corte: int = 300) -> list[dict]:
    melhores: dict[str, dict] = {}
    for c in comentarios:
        texto = (c.get("texto") or "").strip()
        if not texto:
            continue
        chave = texto.casefold()
        if not (texto.endswith("?") or _comeca_com_interrogativo(chave)):
            continue
        curtidas = c.get("curtidas") or 0
        anterior = melhores.get(chave)
        if anterior is None or curtidas > anterior["curtidas"]:
            melhores[chave] = {"texto": texto[:corte], "curtidas": curtidas}
    return sorted(melhores.values(), key=lambda x: x["curtidas"], reverse=True)[:limite]


def palavras_chave(textos: list[str], *, idioma: str = "pt", top: int = 15) -> list[str]:
    corpus = "\n".join(t for t in textos if t and t.strip())
    if not corpus.strip():
        return []
    extrator = yake.KeywordExtractor(lan=idioma, n=3, top=top, dedupLim=0.9)
    termos = [termo for termo, _score in sorted(extrator.extract_keywords(corpus), key=lambda x: x[1])]
    base = corpus.casefold()
    return [t for t in termos if t.casefold() in base]
