"""Legenda queimada: poucas palavras por vez, embaixo ao centro.

Nasceu no Short, onde é a única legenda do vídeo; o longo usa o mesmo estilo
(tamanho e margem vêm do perfil). Fica gravada na imagem, então precisa ser
grande e curta: grupos de até três palavras, branco com contorno grosso. Os tempos seguem a mesma regra de `legendas`: só existe a duração do
bloco, então ela é repartida por caracteres e o erro fica confinado ao bloco.
"""

from __future__ import annotations

from pathlib import Path

from forge.domain.midia import BlocoNarracao
from forge.services.cartoes import escapar_ass, tempo_ass
from forge.services.legendas import Deixa, _falado
from forge.services.linha_tempo import TrechoTempo

PALAVRAS_MAXIMO = 3
# Fração da altura reservada embaixo: a interface do YouTube cobre essa faixa
# e o cartão de fonte fica no alto (cartoes.gerar_ass), então não colidem.
MARGEM_V = 0.28
TAMANHO_FONTE = 0.045
CONTORNO = 6

_FORMATO_ESTILO = (
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
    "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
    "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
    "MarginR, MarginV, Encoding"
)
_FORMATO_EVENTO = (
    "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
)


def _tamanhos(total: int, maximo: int) -> list[int]:
    """Reparte `total` palavras no menor número de grupos de até `maximo`, parelhos."""
    grupos = -(-total // maximo)
    base, resto = divmod(total, grupos)
    return [base + (1 if i < resto else 0) for i in range(grupos)]


def agrupar_palavras(
    texto: str, inicio: float, fim: float, *, maximo: int = PALAVRAS_MAXIMO,
) -> list[Deixa]:
    """Grupos de 1 a `maximo` palavras cobrindo `[inicio, fim]` sem lacuna."""
    palavras = texto.split()
    if not palavras or fim <= inicio:
        return []
    textos: list[str] = []
    cursor = 0
    for tamanho in _tamanhos(len(palavras), max(1, maximo)):
        textos.append(" ".join(palavras[cursor:cursor + tamanho]))
        cursor += tamanho

    duracao = fim - inicio
    total = sum(len(t) for t in textos)
    deixas: list[Deixa] = []
    acumulado = 0
    anterior = inicio
    for i, grupo in enumerate(textos):
        acumulado += len(grupo)
        proximo = fim if i == len(textos) - 1 else round(
            inicio + duracao * acumulado / total, 3
        )
        deixas.append(Deixa(inicio=anterior, fim=proximo, texto=grupo))
        anterior = proximo
    return deixas


def gerar_ass_short(
    deixas: list[Deixa], *, fonte: Path | str, largura: int, altura: int,
    tamanho_fonte: float = TAMANHO_FONTE, margem_v_fracao: float = MARGEM_V,
) -> str:
    """Arquivo ASS completo com o estilo `Short`; sem deixas, sem eventos.

    O vídeo longo usa o mesmo estilo; tamanho e margem (frações da altura)
    vêm do perfil, porque a faixa livre embaixo muda com a orientação.
    """
    # Vírgula no nome da fonte quebraria a linha `Style`, separada por vírgula.
    nome = str(fonte).replace(",", " ").strip() or "Georgia"
    tamanho = round(altura * tamanho_fonte)
    margem_v = round(altura * margem_v_fracao)
    margem_h = round(largura / 24)
    linhas = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {largura}",
        f"PlayResY: {altura}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        _FORMATO_ESTILO,
        # Branco, negrito, contorno preto grosso, sem caixa (BorderStyle 1).
        f"Style: Short,{nome},{tamanho},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,"
        f"-1,0,0,0,100,100,0,0,1,{CONTORNO},0,2,{margem_h},{margem_h},{margem_v},1",
        "",
        "[Events]",
        _FORMATO_EVENTO,
    ]
    for deixa in deixas:
        texto = escapar_ass(" ".join(deixa.texto.split()))
        if not texto:
            continue
        linhas.append(
            f"Dialogue: 0,{tempo_ass(deixa.inicio)},{tempo_ass(deixa.fim)},Short,,0,0,0,,{texto}"
        )
    return "\n".join(linhas) + "\n"


def gerar_deixas_short(
    blocos: list[BlocoNarracao], tempos: list[TrechoTempo],
    *, ocultar: list[tuple[float, float]] | None = None, maximo: int = PALAVRAS_MAXIMO,
) -> list[Deixa]:
    """Grupos de palavras de todos os blocos narrados, na ordem da narração.

    `ocultar` são intervalos em que a tela já mostra o texto falado (o cartão
    de citação em tela cheia): a deixa que os toca sai, para a frase não
    aparecer duas vezes, uma no centro e outra embaixo.
    """
    por_id = {t.bloco_id: t for t in tempos}
    faixas = ocultar or []
    deixas: list[Deixa] = []
    for bloco in blocos:
        trecho = por_id.get(bloco.id)
        if trecho is None:
            continue
        deixas.extend(
            deixa
            for deixa in agrupar_palavras(
                _falado(bloco.texto), trecho.inicio, trecho.fim, maximo=maximo,
            )
            if not any(deixa.inicio < fim and deixa.fim > inicio for inicio, fim in faixas)
        )
    return deixas


__all__ = ["agrupar_palavras", "gerar_ass_short", "gerar_deixas_short"]
