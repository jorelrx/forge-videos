from forge.domain.midia import BlocoNarracao
from forge.services.legenda_short import agrupar_palavras, gerar_ass_short, gerar_deixas_short
from forge.services.legendas import Deixa
from forge.services.linha_tempo import TrechoTempo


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


def test_gerar_deixas_short_cobre_cada_bloco_e_pula_sem_tempo():
    blocos = [
        BlocoNarracao(id="b1", secao="Gancho", texto="Você relê a mesma mensagem pela quinta vez"),
        BlocoNarracao(id="b2", secao="Nucleo", texto="Sem tempo nenhum aqui"),
        BlocoNarracao(id="b3", secao="Fecho", texto="Respire e siga em frente"),
    ]
    tempos = [
        TrechoTempo(bloco_id="b1", secao="Gancho", inicio=0.0, fim=3.0),
        TrechoTempo(bloco_id="b3", secao="Fecho", inicio=3.0, fim=5.0),
    ]
    d = gerar_deixas_short(blocos, tempos)
    assert d[0].inicio == 0.0 and d[-1].fim == 5.0
    assert all(a.fim == b.inicio for a, b in zip(d, d[1:]))
    assert all(x.fim > x.inicio for x in d)
    assert not any("tempo" in x.texto for x in d)


def test_gerar_deixas_short_respeita_maximo():
    blocos = [BlocoNarracao(id="b1", secao="Gancho", texto="um dois três quatro cinco seis")]
    tempos = [TrechoTempo(bloco_id="b1", secao="Gancho", inicio=0.0, fim=6.0)]
    assert [len(d.texto.split()) for d in gerar_deixas_short(blocos, tempos, maximo=1)] == [1] * 6
    assert len(gerar_deixas_short(blocos, tempos, maximo=6)) == 1
