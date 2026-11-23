from forge.services.legenda_short import agrupar_palavras, gerar_ass_short
from forge.services.legendas import Deixa


def test_agrupa_ate_tres_palavras_cobrindo_o_bloco():
    d = agrupar_palavras("Você relê a mesma mensagem pela quinta vez", 10.0, 13.0)
    assert all(1 <= len(x.texto.split()) <= 3 for x in d)
    assert d[0].inicio == 10.0 and d[-1].fim == 13.0
    assert all(a.fim == b.inicio for a, b in zip(d, d[1:]))


def test_bloco_sem_palavras_ou_sem_duracao_nao_gera_deixa():
    assert agrupar_palavras("", 0.0, 1.0) == []
    assert agrupar_palavras("oi", 1.0, 1.0) == []


def test_ass_short_posicao_e_escape():
    ass = gerar_ass_short(
        [Deixa(inicio=0, fim=1, texto="{chave}")], fonte="Inter", largura=1080, altura=1920,
    )
    assert "1080" in ass and ",2," in ass and str(round(1920 * 0.28)) in ass
    assert "{chave}" not in ass   # marcação ASS escapada
