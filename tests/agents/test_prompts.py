import pytest
from forge.prompts.loader import load_prompt

@pytest.mark.parametrize("name", ["tema_candidatos", "tema_juiz", "research", "queries", "plan", "write_secao", "review"])
def test_load_prompt(name):
    text = load_prompt(name)
    assert isinstance(text, str) and text.strip()

def test_research_prompt_tem_placeholder_tema():
    assert "{tema}" in load_prompt("research")


def _placeholders(nome):
    from string import Formatter

    return {campo for _, campo, _, _ in Formatter().parse(load_prompt(nome)) if campo}


@pytest.mark.parametrize("curto,longo", [
    ("plan_short", "plan"), ("write_short_secao", "write_secao"), ("review_short", "review"),
])
def test_prompts_curtos_tem_placeholders_dos_longos(curto, longo):
    assert _placeholders(curto) == _placeholders(longo)
    assert _placeholders(curto)


@pytest.mark.parametrize("name", ["plan_short", "write_short_secao"])
def test_prompt_de_producao_curto_nao_manda_citar_o_video(name):
    texto = load_prompt(name).casefold()
    for frase in ("vídeo completo", "vídeo longo", "neste vídeo"):
        assert frase not in texto
