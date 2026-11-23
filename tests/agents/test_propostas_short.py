"""Agente de propostas de Short: o modelo propõe, o código valida e conta."""
import pytest

from forge.agents import propostas_short
from forge.agents.propostas_short import (
    ResultadoPropostas, SemPropostaValida, propor_shorts,
)
from forge.agents.research import PassageEvidence, ResearchBundle
from forge.domain.models import Roteiro, Secao
from forge.domain.shorts import PropostaShort, PropostasShortDraft, TrechoBase
from forge.prompts.loader import load_prompt

CAMINHO = "4363/ch2/p7"
FRASES = [f"Frase numero {i} do trecho {i} com palavras suficientes para ancorar." for i in range(1, 9)]


def _roteiro() -> Roteiro:
    return Roteiro(
        tema="t", tese="tese",
        secoes=[Secao(nome="Gancho", conteudo=" ".join(FRASES))],
    )


def _bundle() -> ResearchBundle:
    return ResearchBundle(
        brief="brief da pesquisa", fontes=[], raw_markdown="",
        passages=[PassageEvidence(
            path=CAMINHO, title="Beyond Good and Evil", authors=["Nietzsche"],
            text="texto da passagem",
        )],
        passage_count=1, canonical_paths=[CAMINHO],
    )


def _p(i: int, fonte: str = CAMINHO) -> PropostaShort:
    return PropostaShort(
        gancho=f"Gancho {i}?", ideia=f"ideia {i}",
        trecho_base=TrechoBase(secao="Gancho", trecho=FRASES[i]),
        fontes=[fonte],
    )


class Fake:
    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.prompts: list[str] = []
        self.kwargs: list[dict] = []

    @property
    def chamadas(self) -> int:
        return len(self.prompts)

    def __call__(self, model, schema, messages, **kwargs):
        assert schema is PropostasShortDraft
        self.prompts.append(messages[0].content)
        self.kwargs.append(kwargs)
        return PropostasShortDraft(propostas=self.respostas.pop(0))


@pytest.fixture
def fake_model_propostas(monkeypatch):
    def montar(*respostas):
        fake = Fake(respostas)
        monkeypatch.setattr(propostas_short, "invoke_structured", fake)
        return fake
    return montar


def test_cinco_validas_numa_chamada(fake_model_propostas):
    fake = fake_model_propostas([_p(i) for i in range(5)])
    r = propor_shorts(object(), _roteiro(), _bundle())
    assert isinstance(r, ResultadoPropostas)
    assert fake.chamadas == 1 and len(r.propostas) == 5 and r.descartes == []
    assert fake.kwargs[0]["subfase"] == "propostas_short"


def test_nova_tentativa_recebe_achados(fake_model_propostas):
    fake = fake_model_propostas(
        [_p(0), _p(1), _p(2), _p(3, "9/x/y"), _p(4, "9/x/y")],
        [_p(3), _p(4)],
    )
    r = propor_shorts(object(), _roteiro(), _bundle())
    assert fake.chamadas == 2 and "fonte_inexistente" in fake.prompts[1]
    assert len(r.propostas) == 5
    assert "fonte_inexistente" not in fake.prompts[0]
    assert "2" in fake.prompts[1]


def test_nova_tentativa_conta_as_ja_aceitas(fake_model_propostas):
    # a 2ª resposta repete um trecho já aceito: não pode ser contada de novo
    fake = fake_model_propostas(
        [_p(0), _p(1), _p(2), _p(3, "9/x/y"), _p(4, "9/x/y")],
        [_p(0), _p(4)],
    )
    r = propor_shorts(object(), _roteiro(), _bundle())
    assert len(r.propostas) == 4
    assert "trecho_repetido" in {d.codigo for d in r.descartes}
    assert len({d.indice for d in r.descartes}) == len(r.descartes)


def test_sobra_menos_de_cinco_mostra_o_que_sobrou(fake_model_propostas):
    fake_model_propostas(
        [_p(0), _p(1), _p(2), _p(3, "9/x/y"), _p(4, "9/x/y")],
        [_p(5, "9/x/y")],
    )
    r = propor_shorts(object(), _roteiro(), _bundle())
    assert len(r.propostas) == 3 and len(r.descartes) >= 2


def test_nenhuma_valida_levanta(fake_model_propostas):
    fake_model_propostas([_p(0, "9/x/y")], [_p(1, "9/x/y")])
    with pytest.raises(SemPropostaValida) as erro:
        propor_shorts(object(), _roteiro(), _bundle())
    assert {d.codigo for d in erro.value.descartes} == {"fonte_inexistente"}


def test_prompt_tem_placeholders_preenchidos(fake_model_propostas):
    fake = fake_model_propostas([_p(i) for i in range(5)])
    propor_shorts(object(), _roteiro(), _bundle())
    prompt = fake.prompts[0]
    assert "## Gancho" in prompt and FRASES[0] in prompt
    assert "brief da pesquisa" in prompt
    assert f"{CAMINHO} — Beyond Good and Evil" in prompt
    assert "{" not in prompt.replace("{}", "")
    load_prompt("propostas_short").format(
        roteiro="", brief="", passagens="", pedido="", achados="",
    )


def test_retry_que_falha_mantem_as_validas(fake_model_propostas, monkeypatch):
    fake = fake_model_propostas([_p(0), _p(1), _p(2), _p(3, "9/x/y"), _p(4, "9/x/y")])
    original = fake.__call__

    def com_falha(model, schema, messages, **kwargs):
        if fake.chamadas == 1:
            fake.prompts.append(messages[0].content)
            raise TimeoutError("estourou")
        return original(model, schema, messages, **kwargs)

    monkeypatch.setattr(propostas_short, "invoke_structured", com_falha)
    r = propor_shorts(object(), _roteiro(), _bundle())
    assert len(r.propostas) == 3 and fake.chamadas == 2


def test_retry_que_falha_sem_validas_relanca(fake_model_propostas, monkeypatch):
    def falha(*a, **k):
        raise TimeoutError("estourou")

    monkeypatch.setattr(propostas_short, "invoke_structured", falha)
    with pytest.raises(TimeoutError):
        propor_shorts(object(), _roteiro(), _bundle())
