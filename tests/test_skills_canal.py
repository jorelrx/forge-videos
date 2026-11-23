"""Identidade do canal Conquistas Cósmicas dentro do pipeline.

A voz do canal e as referências por eixo são markdown carregado pelos agentes;
estes testes guardam o contrato de carga, não o texto.
"""
import pytest

from forge.skills.loader import EIXOS, carregar_eixo, load_skills, resumo_eixos


def test_os_quatro_eixos_do_canal():
    assert EIXOS == (
        "estoicismo", "autoconhecimento", "niilismo-absurdo", "etica-digital-ia",
    )


def test_canal_e_carregada_com_procedimento_so_para_o_dono():
    assert "## Procedimento" in load_skills(["canal"], "write")
    assert "## Procedimento" not in load_skills(["canal"], "review")


def test_canal_define_a_voz_em_segunda_pessoa():
    texto = load_skills(["canal"], "review").casefold()
    assert "você" in texto
    assert "tradução livre" in texto


def test_writing_pede_segunda_pessoa():
    texto = load_skills(["writing"], "write").casefold()
    assert "segunda pessoa" in texto
    assert "primeira pessoa" not in texto


@pytest.mark.parametrize("eixo", EIXOS)
def test_cada_eixo_tem_referencia(eixo):
    assert carregar_eixo(eixo).startswith("#")


def test_eixo_ausente_ou_desconhecido_nao_quebra():
    assert carregar_eixo(None) == "(sem referência de eixo)"
    assert carregar_eixo("xyz") == "(sem referência de eixo)"


def test_resumo_lista_os_quatro_eixos():
    resumo = resumo_eixos()
    assert all(f"- {eixo}:" in resumo for eixo in EIXOS)
    # A linha de foco de cada referência é o que orienta a classificação.
    assert "controle emocional" in resumo


@pytest.mark.parametrize("agente, modulo", [
    ("plan", "forge.agents.plan"),
    ("write", "forge.agents.write"),
    ("review", "forge.agents.review"),
])
def test_agentes_de_roteiro_carregam_a_skill_do_canal(agente, modulo):
    import importlib

    assert "canal" in importlib.import_module(modulo).SKILLS


def test_perfil_short_troca_as_skills_do_longo_pelas_curtas():
    from forge.domain.formato import PERFIL_LONGO, PERFIL_SHORT

    nomes = ["writing", "story", "retention", "fact_check", "canal"]
    assert PERFIL_LONGO.skills_de(nomes) == nomes
    assert PERFIL_SHORT.skills_de(nomes) == [
        "writing", "story_short", "retention_short", "fact_check", "canal_short",
    ]


@pytest.mark.parametrize("nome, dono", [
    ("story_short", "plan"), ("retention_short", "write"), ("canal_short", "write"),
])
def test_skills_curtas_seguem_o_formato_das_originais(nome, dono):
    from forge.skills.loader import carregar

    skill = carregar(nome)
    assert skill.dono == dono
    assert list(skill.secoes) == ["Critérios", "Anti-padrões", "Procedimento"]


def test_load_skills_com_o_mapa_curto_devolve_os_arquivos_curtos():
    from forge.domain.formato import PERFIL_SHORT

    texto = load_skills(PERFIL_SHORT.skills_de(["story", "retention", "canal"]), "write")
    assert "Gancho, Nucleo, Fecho" in texto or "45 a 60" in texto
    assert "11 a 16" not in texto and "nove" not in texto


@pytest.mark.parametrize("modulo, chamada", [
    ("write", "escrever"), ("plan", "planejar"), ("review", "revisar"),
])
def test_prompt_short_nao_traz_o_formato_longo(monkeypatch, modulo, chamada):
    import importlib

    from forge.domain.formato import PERFIL_LONGO, PERFIL_SHORT
    from forge.domain.models import (
        BlocoRoteiro, Plano, ReviewResult, Roteiro, Secao, SecaoDraft,
    )

    mod = importlib.import_module(f"forge.agents.{modulo}")

    def rodar(perfil):
        prompts = []

        def invoke(model, schema, messages, **kwargs):
            prompts.append(messages[0].content)
            if schema is SecaoDraft:
                return SecaoDraft(conteudo="x.", blocos=[BlocoRoteiro(texto="x.")])
            return Plano(tese="t", esboco="e") if schema is Plano else ReviewResult(aprovado=True)

        monkeypatch.setattr(mod, "invoke_structured", invoke)
        if modulo == "write":
            mod.escrever(object(), "t", "t", "e", "n", [], perfil=perfil)
        elif modulo == "plan":
            mod.planejar(object(), "t", "n", perfil=perfil)
        else:
            roteiro = Roteiro(tema="t", tese="te", secoes=[Secao(nome="Gancho", conteudo="c")])
            mod.revisar(object(), roteiro, perfil=perfil)
        return prompts

    for prompt in rodar(PERFIL_SHORT):
        assert "45" in prompt
        assert "11 a 16" not in prompt and "nove" not in prompt
    assert any("11 a 16" in p for p in rodar(PERFIL_LONGO))


@pytest.mark.parametrize("skill", ["canal_short", "retention_short"])
def test_skills_short_tem_excecao_do_fecho(skill):
    from pathlib import Path

    import forge.skills

    texto = " ".join((Path(forge.skills.__file__).parent / f"{skill}.md").read_text(encoding="utf-8").split())
    assert "exceto a ponte para o vídeo completo no Fecho, quando as diretrizes pedirem" in texto


def test_prompt_de_revisao_short_tem_excecao_do_fecho_e_o_longo_nao_muda():
    from forge.prompts.loader import load_prompt

    curto = " ".join(load_prompt("review_short").split())
    assert "exceto a ponte para o vídeo completo no Fecho, quando as diretrizes pedirem" in curto
    assert "{skills}" in curto and "{roteiro}" in curto
    assert "ponte para o vídeo completo" not in load_prompt("review")
