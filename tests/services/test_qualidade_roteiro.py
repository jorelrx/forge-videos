import pytest

from forge.domain.formato import PERFIL_SHORT
from forge.domain.models import Roteiro, Secao
from forge.services.qualidade_roteiro import avaliar_roteiro, conferir_roteiro, conferir_secao


def test_named_section_count_is_a_deterministic_gate():
    roteiro = Roteiro(
        tema="Tema", tese="Tese", secoes=[Secao(nome="Gancho", conteudo="texto")]
    )
    report = conferir_roteiro(roteiro, {})
    assert not report.approved
    assert "script_sections_invalid" in report.codes


def test_citation_anchor_accepts_author_or_title():
    payload = {
        "tema": "Tema",
        "tese": "Tese",
        "secoes": [
            {"nome": name, "conteudo": ("Abertura direta. " if name == "Gancho" else "A análise de Ada Lovelace mostra uma consequência concreta para a tese.")}
            for name in ["Gancho", "Estake", "Tensao", "Virada", "Filosofo", "Prova", "Espelho", "Aplicacao", "Fecho"]
        ],
        "passages_by_section": {
            name: [{"title": "Notas da máquina", "authors": ["Ada Lovelace"]}]
            for name in ["Estake", "Tensao", "Virada", "Filosofo", "Prova", "Espelho", "Aplicacao", "Fecho"]
        },
    }
    report = conferir_roteiro(payload)
    assert "sem_citacao" not in report.codes


def test_espelho_requires_question_as_final_sentence():
    report = conferir_secao(
        "Espelho",
        {
            "nome": "Espelho",
            "conteudo": (
                "Ada Lovelace devolve a decisão para sua rotina e pede um gesto concreto. "
                "Qual escolha está escondida? A resposta começa no próximo passo."
            ),
        },
        [{"title": "Notas", "authors": ["Ada Lovelace"]}],
    )
    assert not report.approved
    assert "espelho_sem_pergunta" in report.codes


def test_citacao_reconhece_nome_em_ordem_natural_e_sobrenome_com_path():
    source = {"title": "Principles", "authors": ["James, William"], "path": "2.2.60.f3"}
    for text in ("William James descreve o eu social.", "James descreve o eu social. [2.2.60.f3]"):
        assert "sem_citacao" not in conferir_secao("Estake", text, [source]).codes
    for text in ("James descreve o eu social.", "James descreve o eu social. [9.f1]", "Outro autor descreve o eu social. [2.2.60.f3]"):
        assert "sem_citacao" in conferir_secao("Estake", text, [source]).codes


def _texto_com_palavras(nome: str, quantidade: int) -> str:
    aberturas = {
        "Gancho": "ab", "Estake": "cd", "Tensao": "ef",
        "Virada": "gh", "Filosofo": "ij", "Prova": "kl",
        "Espelho": "mn", "Aplicacao": "op", "Fecho": "qr",
    }
    palavras = [aberturas[nome] if indice < 18 else f"palavra{indice}" for indice in range(quantidade)]
    if nome != "Gancho":
        palavras[20:22] = ["Ada", "Lovelace"]
    if nome == "Fecho":
        palavras[22] = "agora"
    frases = [palavras[inicio:inicio + 20] for inicio in range(0, quantidade, 20)]
    pontuacao_final = "?" if nome == "Espelho" else "."
    return " ".join(
        " ".join(frase) + (pontuacao_final if indice == len(frases) - 1 else ".")
        for indice, frase in enumerate(frases)
    )


def test_gancho_66_palavras_passam_com_desenvolvimento_mais_longo():
    from forge.domain.roteiro import ARQUITETURA

    nomes = ["Gancho", "Estake", "Tensao", "Virada", "Filosofo", "Prova", "Espelho", "Aplicacao", "Fecho"]
    minimos = {secao.nome: secao.alvo_palavras[0] for secao in ARQUITETURA}
    payload = {
        "tema": "Tema",
        "tese": "Tese",
        "secoes": [
            {"nome": nome, "conteudo": _texto_com_palavras(nome, 66 if nome == "Gancho" else minimos[nome])}
            for nome in nomes
        ],
        "passages_by_section": {
            nome: [{"title": "Notas da máquina", "authors": ["Ada Lovelace"]}]
            for nome in nomes if nome != "Gancho"
        },
    }

    report = conferir_roteiro(payload)

    assert report.approved, [(finding.code, finding.section, finding.details) for finding in report.findings if finding.serious]
    assert "tamanho_desviante" not in report.codes


def test_secao_muito_abaixo_do_minimo_individual_continua_reprovada():
    report = conferir_secao("Gancho", " ".join(f"palavra{indice}" for indice in range(11)), None)

    assert not report.approved
    assert "secao_curta" in report.codes


# --- roteiro de canal: duração e técnicas de retenção ---

def test_roteiro_dentro_dos_alvos_passa(roteiro_longo):
    report = avaliar_roteiro(roteiro_longo())

    assert report.approved, [(f.code, f.section, f.details) for f in report.findings if f.serious]
    assert report.metrics["palavras_total"] == 1600


def test_total_abaixo_de_1500_reprova(roteiro_longo):
    """Cada seção ainda passa sozinha (>= 60% do mínimo); o total é que não fecha."""
    report = avaliar_roteiro(roteiro_longo(Prova=170, Filosofo=160))

    assert "secao_curta" not in report.codes
    assert "roteiro_curto" in report.codes


def test_total_acima_de_2800_e_aviso(roteiro_longo):
    report = avaliar_roteiro(roteiro_longo(Prova=630, Filosofo=600, Aplicacao=500, Tensao=440))

    assert "roteiro_longo" not in report.codes
    assert any(f.code == "roteiro_longo" and not f.serious for f in report.findings)


@pytest.mark.parametrize("abertura", [
    "Olá, bem-vindo ao canal.",
    "Neste vídeo vamos falar de escolhas.",
    "Hoje vamos entender o vazio.",
    "Antes de começar, um aviso.",
    "Fala, pessoal, tudo bem?",
])
def test_gancho_com_preambulo_reprova(roteiro_longo, texto_de, abertura):
    report = avaliar_roteiro(roteiro_longo(Gancho=abertura + " " + texto_de(70, "ba")))

    assert "gancho_com_preambulo" in report.codes


def test_gancho_que_entra_na_cena_nao_e_preambulo(roteiro_longo, texto_de):
    report = avaliar_roteiro(
        roteiro_longo(Gancho="Você acorda às três da manhã. " + texto_de(70, "ba"))
    )

    assert "gancho_com_preambulo" not in report.codes


def test_cta_agressivo_fora_do_fecho_e_aviso(roteiro_longo, texto_de):
    report = avaliar_roteiro(
        roteiro_longo(Tensao=texto_de(200, "di") + " Inscreva-se no canal.")
    )

    assert report.approved
    assert any(f.code == "cta_agressivo" and f.section == "Tensao" for f in report.findings)


def test_convite_no_fecho_nao_e_cta_agressivo(roteiro_longo, texto_de):
    report = avaliar_roteiro(
        roteiro_longo(Fecho=texto_de(120, "nq") + " Se fizer sentido, inscreva-se no canal.")
    )

    assert not any(f.code == "cta_agressivo" for f in report.findings)


# --- perfil de formato: Short ---

def _roteiro_short(gancho=None, nucleo=None, fecho=None):
    from forge.domain.models import BlocoRoteiro, Fonte, Roteiro, Secao
    from forge.narracao.fatiar import texto_narravel

    caminho = "4363/ch2/p7"
    textos = {
        "Gancho": gancho or _texto_short(20, "ba"),
        "Nucleo": nucleo or _texto_short(90, "ce"),
        "Fecho": fecho or _texto_short(30, "di"),
    }
    secoes = [
        Secao(
            nome=nome, conteudo=texto,
            blocos=[BlocoRoteiro(
                texto=texto_narravel(texto),
                referencias=[] if nome == "Gancho" else [caminho],
            )],
        )
        for nome, texto in textos.items()
    ]
    return Roteiro(
        tema="Tema", tese="Tese", secoes=secoes,
        fontes=[Fonte(
            titulo="Beyond Good and Evil", autor="Nietzsche, Friedrich Wilhelm",
            path=caminho, book_id=4363, url="https://www.gutenberg.org/ebooks/4363",
        )],
    )


def _texto_short(quantidade, silaba):
    palavras = [silaba * (2 + indice % 3) for indice in range(quantidade)]
    frases = [palavras[i:i + 12] for i in range(0, quantidade, 12)]
    return " ".join(" ".join(frase).capitalize() + "." for frase in frases)


def _trocar(roteiro, nome, conteudo):
    from forge.domain.models import BlocoRoteiro
    from forge.narracao.fatiar import texto_narravel

    secoes = []
    for secao in roteiro.secoes:
        if secao.nome == nome:
            bloco = secao.blocos[0]
            secao = secao.model_copy(update={
                "conteudo": conteudo,
                "blocos": [BlocoRoteiro(texto=texto_narravel(conteudo), referencias=bloco.referencias)],
            })
        secoes.append(secao)
    return roteiro.model_copy(update={"secoes": secoes})


def _com_fecho(roteiro, frase):
    atual = next(s.conteudo for s in roteiro.secoes if s.nome == "Fecho")
    return _trocar(roteiro, "Fecho", f"{atual} {frase}")


def _com_gancho(roteiro, frase):
    atual = next(s.conteudo for s in roteiro.secoes if s.nome == "Gancho")
    return _trocar(roteiro, "Gancho", f"{frase} {atual}")


def _inflar(roteiro, palavras):
    atual = next(s.conteudo for s in roteiro.secoes if s.nome == "Nucleo")
    return _trocar(roteiro, "Nucleo", f"{atual} {_texto_short(palavras, 'ce')}")


@pytest.fixture
def roteiro_short_valido():
    return _roteiro_short()


def test_short_valido_aprova(roteiro_short_valido):
    report = conferir_roteiro(roteiro_short_valido, perfil=PERFIL_SHORT)

    assert report.approved, [(f.code, f.section, f.details) for f in report.findings if f.serious]
    assert report.metrics["palavras_total"] == 140


def test_short_acima_de_175_reprova(roteiro_short_valido):
    report = conferir_roteiro(_inflar(roteiro_short_valido, 200), perfil=PERFIL_SHORT)

    assert "palavras_total_acima" in report.codes


def test_short_abaixo_de_100_reprova():
    report = conferir_roteiro(
        _roteiro_short(nucleo=_texto_short(45, "ce")), perfil=PERFIL_SHORT,
    )

    assert "roteiro_curto" in report.codes


def test_short_com_nove_secoes_reprova_por_secao_inesperada(roteiro_longo):
    report = conferir_roteiro(roteiro_longo(), perfil=PERFIL_SHORT)

    assert not report.approved
    assert "script_sections_invalid" in report.codes


def test_longo_com_tres_secoes_reprova_com_perfil_padrao(roteiro_short_valido):
    assert "script_sections_invalid" in conferir_roteiro(roteiro_short_valido).codes


def test_short_do_zero_nao_cita_video_longo(roteiro_short_valido):
    report = conferir_roteiro(
        _com_fecho(roteiro_short_valido, "O raciocínio completo está no vídeo completo."),
        perfil=PERFIL_SHORT,
    )

    assert "referencia_longo" in report.codes


def test_longo_nao_checa_referencia_longo(roteiro_longo, texto_de):
    report = avaliar_roteiro(
        roteiro_longo(Prova=texto_de(200, "hy") + " Veja o vídeo completo no link na descrição.")
    )

    assert "referencia_longo" not in report.codes


def test_derivado_aceita_referencia_so_no_fecho(roteiro_short_valido):
    fecho = _com_fecho(roteiro_short_valido, "O raciocínio inteiro está no vídeo completo do canal.")
    assert conferir_roteiro(
        fecho, perfil=PERFIL_SHORT, permite_referencia_longo_no_fecho=True,
    ).approved
    gancho = _com_gancho(roteiro_short_valido, "Assista ao vídeo completo antes.")
    assert "referencia_longo" in conferir_roteiro(
        gancho, perfil=PERFIL_SHORT, permite_referencia_longo_no_fecho=True,
    ).codes


def test_secao_que_aceita_referencia_ao_longo_vem_do_fecha_loop_do_perfil(roteiro_short_valido):
    """Sem nome fixo: a isenção vale para a seção com `fecha_loop` na arquitetura."""
    arquitetura = tuple(
        spec.model_copy(update={"fecha_loop": spec.nome == "Nucleo"})
        for spec in PERFIL_SHORT.arquitetura
    )
    perfil = PERFIL_SHORT.model_copy(update={"arquitetura": arquitetura})
    frase = "O raciocínio inteiro está no vídeo completo do canal."
    nucleo = next(s.conteudo for s in roteiro_short_valido.secoes if s.nome == "Nucleo")

    no_nucleo = avaliar_roteiro(
        _trocar(roteiro_short_valido, "Nucleo", f"{nucleo} {frase}"),
        perfil=perfil, permite_referencia_longo_no_fecho=True,
    )
    no_fecho = avaliar_roteiro(
        _com_fecho(roteiro_short_valido, frase), perfil=perfil, permite_referencia_longo_no_fecho=True,
    )

    assert "referencia_longo" not in no_nucleo.codes
    assert "referencia_longo" in no_fecho.codes


def test_gancho_short_com_saudacao_reprova(roteiro_short_valido):
    report = conferir_roteiro(
        _com_gancho(roteiro_short_valido, "Olá, pessoal! Hoje vamos..."), perfil=PERFIL_SHORT,
    )

    assert not report.approved
    assert "gancho_com_preambulo" in report.codes
