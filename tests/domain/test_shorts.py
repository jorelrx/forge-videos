import pytest

from forge.domain.models import Roteiro, Secao
from forge.domain.shorts import PropostaShort, TrechoBase, validar_propostas

TRECHO = "o silêncio da cidade pesava sobre cada decisão"
OUTRO = "a segunda frase também está no texto"


@pytest.fixture
def roteiro_longo() -> Roteiro:
    return Roteiro(
        tema="t",
        tese="tese",
        secoes=[
            Secao(nome="Gancho", conteudo=f"Antes de tudo, {TRECHO}. Depois {OUTRO}."),
            Secao(nome="Tensao", conteudo="Uma frase longa\n  com   quebra de linha no meio."),
        ],
    )


@pytest.fixture
def caminhos() -> set[str]:
    return {"livro/cap1", "livro/cap2"}


def _proposta(
    *,
    secao="Gancho",
    trecho=TRECHO,
    fontes=("livro/cap1",),
    gancho="Você já sentiu o peso de decidir?",
) -> PropostaShort:
    return PropostaShort(
        gancho=gancho,
        ideia="ideia",
        trecho_base=TrechoBase(secao=secao, trecho=trecho),
        fontes=list(fontes),
    )


def test_proposta_valida_passa(roteiro_longo, caminhos):
    p = _proposta()
    validas, descartes = validar_propostas([p], roteiro_longo, caminhos)
    assert validas == [p] and descartes == []


def test_trecho_inexistente_descarta(roteiro_longo, caminhos):
    validas, descartes = validar_propostas(
        [_proposta(trecho="frase que não está lá")], roteiro_longo, caminhos
    )
    assert validas == [] and descartes[0].codigo == "trecho_inexistente"
    assert descartes[0].indice == 0


def test_trecho_compara_com_espacos_normalizados(roteiro_longo, caminhos):
    validas, _ = validar_propostas(
        [_proposta(secao="Tensao", trecho="Uma frase longa com quebra de linha no meio.")],
        roteiro_longo,
        caminhos,
    )
    assert len(validas) == 1


def test_fonte_fora_da_pesquisa_descarta(roteiro_longo, caminhos):
    validas, descartes = validar_propostas(
        [_proposta(fontes=("livro/cap1", "livro/inventado"))], roteiro_longo, caminhos
    )
    assert validas == [] and descartes[0].codigo == "fonte_inexistente"


@pytest.mark.parametrize(
    "gancho", ["Olá, pessoal, hoje é dia", "No vídeo completo eu mostro isso"]
)
def test_gancho_com_saudacao_ou_video_descarta(roteiro_longo, caminhos, gancho):
    validas, descartes = validar_propostas(
        [_proposta(gancho=gancho)], roteiro_longo, caminhos
    )
    assert validas == [] and descartes[0].codigo == "gancho_invalido"


def test_trecho_repetido_descarta_o_segundo(roteiro_longo, caminhos):
    a, b = _proposta(), _proposta(trecho=f"  {TRECHO} ", gancho="Outro gancho")
    validas, descartes = validar_propostas([a, b], roteiro_longo, caminhos)
    assert validas == [a]
    assert descartes[0].codigo == "trecho_repetido" and descartes[0].indice == 1


def test_secao_com_acento_canoniza(roteiro_longo, caminhos):
    validas, descartes = validar_propostas(
        [_proposta(secao="Tensão", trecho="Uma frase longa com quebra de linha no meio")], roteiro_longo, caminhos
    )
    assert len(validas) == 1 and descartes == []


def test_secao_inexistente_vira_trecho_inexistente(roteiro_longo, caminhos):
    _, descartes = validar_propostas(
        [_proposta(secao="Fecho")], roteiro_longo, caminhos
    )
    assert descartes[0].codigo == "trecho_inexistente"


def test_maximo_cinco(roteiro_longo, caminhos):
    roteiro = Roteiro(
        tema="t",
        tese="x",
        secoes=[Secao(nome="Gancho", conteudo=" ".join(f"frase{i} com palavras suficientes para ancorar bem o trecho." for i in range(7)))],
    )
    props = [_proposta(trecho=f"frase{i} com palavras suficientes para ancorar bem o trecho.") for i in range(7)]
    validas, descartes = validar_propostas(props, roteiro, caminhos)
    assert len(validas) == 5
    assert [d.codigo for d in descartes] == ["excedente", "excedente"]
    assert descartes[-1].indice == 6


def test_fontes_exige_ao_menos_uma():
    with pytest.raises(ValueError):
        _proposta(fontes=())


def test_trecho_curto_descarta(roteiro_longo, caminhos):
    validas, descartes = validar_propostas(
        [_proposta(trecho="Antes de tudo")], roteiro_longo, caminhos
    )
    assert validas == [] and descartes[0].codigo == "trecho_curto"
