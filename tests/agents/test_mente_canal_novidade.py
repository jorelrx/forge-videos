from dataclasses import replace
from datetime import datetime, timezone

from forge.agents.mente_canal_novidade import (
    PautaCandidata,
    RotuloFamilia,
    RotulosFamilia,
    VereditoNovidade,
    julgar_novidade,
    rotular_familias,
)
from forge.domain.mente_canal_variedade import ItemHistorico


class _ModeloQueEspia:
    def __init__(self, resposta):
        self.resposta = resposta
        self.prompt = None

    def with_structured_output(self, schema):
        pai = self

        class _S:
            def invoke(self, messages):
                pai.prompt = messages[0].content
                return pai.resposta

        return _S()


def _item(chave, tema="tema", titulo="titulo", familia=None):
    return ItemHistorico(
        chave=chave, tema=tema, titulo=titulo, eixo="estoicismo", familia=familia,
        autores={}, quando=datetime(2026, 12, 1, tzinfo=timezone.utc),
        conta_no_rodizio=True, run_id=chave,
    )


def _veredicto(**kw):
    base = dict(eixo="estoicismo", familia="Relações do dia a dia", mesmo_assunto_de=None,
                motivo="ok")
    base.update(kw)
    return VereditoNovidade(**base)


def test_juiz_recebe_familias_existentes_e_recentes():
    hist = [_item(f"r{i}", tema=f"tema-{i}", familia=f"fam-{i % 2}") for i in range(8)]
    modelo = _ModeloQueEspia(_veredicto())
    julgar_novidade(modelo, PautaCandidata(tema="nova"), hist, janela_familia=5)
    p = modelo.prompt
    assert "fam-0" in p and "fam-1" in p
    assert sum(l.startswith("- [RECENTE]") for l in p.splitlines()) == 5
    linha = next(l for l in p.splitlines() if "tema-5" in l)
    assert "[RECENTE]" not in linha
    assert "tema-4" in next(l for l in p.splitlines() if "[RECENTE]" in l and "tema-4" in l)


def test_recentes_sao_os_da_janela_do_rodizio():
    # run falha recente fica no histórico (assunto), mas não conta na janela de família
    hist = [_item(f"r{i}", tema=f"tema-{i}", familia=f"fam-{i}") for i in range(7)]
    hist[1] = replace(hist[1], conta_no_rodizio=False)
    modelo = _ModeloQueEspia(_veredicto())
    julgar_novidade(modelo, PautaCandidata(tema="nova"), hist, janela_familia=5)
    linhas = modelo.prompt.splitlines()
    recentes = [l for l in linhas if l.startswith("- [RECENTE]")]
    assert [next(t for t in (f"tema-{i}" for i in range(7)) if t in l) for l in recentes] == [
        "tema-0", "tema-2", "tema-3", "tema-4", "tema-5"]
    falha = next(l for l in linhas if "tema-1" in l)
    assert "[RECENTE]" not in falha and "família" not in falha


def test_prompt_do_juiz_nomeia_o_marcador_como_aparece():
    from forge.prompts.loader import load_prompt

    assert "[RECENTE]" in load_prompt("mente_canal_novidade")


def test_juiz_corta_tema_e_titulo_em_120():
    hist = [_item("r0", tema="t" * 300, titulo="u" * 300)]
    modelo = _ModeloQueEspia(_veredicto())
    julgar_novidade(modelo, PautaCandidata(tema="x"), hist, janela_familia=5)
    assert "t" * 120 in modelo.prompt and "t" * 121 not in modelo.prompt
    assert "u" * 120 in modelo.prompt and "u" * 121 not in modelo.prompt


def test_juiz_devolve_veredito():
    hist = [_item("r0")]
    v = _veredicto(mesmo_assunto_de="r0", motivo="igual")
    got = julgar_novidade(_ModeloQueEspia(v), PautaCandidata(tema="x"), hist, janela_familia=5)
    assert got.mesmo_assunto_de == "r0"
    assert got.eixo == "estoicismo"
    assert got.familia == "relações do dia a dia"
    assert got.motivo == "igual"


def test_mesmo_assunto_de_desconhecido_vira_none():
    hist = [_item("r0")]
    v = _veredicto(mesmo_assunto_de="nao-existe")
    got = julgar_novidade(_ModeloQueEspia(v), PautaCandidata(tema="x"), hist, janela_familia=5)
    assert got.mesmo_assunto_de is None


def test_familia_cortada_em_80():
    v = _veredicto(familia="A" * 200)
    assert len(v.familia) == 80
    got = julgar_novidade(_ModeloQueEspia(v), PautaCandidata(tema="x"), [], janela_familia=5)
    assert len(got.familia) <= 80


def test_rotulador_so_rotula_os_pedidos():
    itens = [_item("a", tema="tema a"), _item("b", tema="tema b")]
    modelo = _ModeloQueEspia(
        RotulosFamilia(rotulos=[
            RotuloFamilia(chave="a", familia="  Foco   Interior "),
            RotuloFamilia(chave="zzz", familia="outra"),
            RotuloFamilia(chave="[b]", familia="Vida  Digital"),
        ])
    )
    got = rotular_familias(modelo, itens, ["foco interior"])
    assert got == {"a": "foco interior", "b": "vida digital"}
    assert "foco interior" in modelo.prompt
    assert "tema a" in modelo.prompt


def test_chave_com_colchetes_ainda_resolve():
    hist = [_item("r0")]
    v = _veredicto(mesmo_assunto_de=" [r0] ")
    got = julgar_novidade(_ModeloQueEspia(v), PautaCandidata(tema="x"), hist, janela_familia=5)
    assert got.mesmo_assunto_de == "r0"


def test_chaves_vao_sem_colchetes_no_prompt():
    modelo = _ModeloQueEspia(_veredicto())
    julgar_novidade(modelo, PautaCandidata(tema="x"), [_item("yt:abc")], janela_familia=5)
    assert "chave: yt:abc" in modelo.prompt and "[yt:abc]" not in modelo.prompt


def test_schemas_sem_mapa_aberto_no_codex():
    from forge.services.codex import _strict_schema

    for modelo in (RotulosFamilia, VereditoNovidade):
        fechado = _strict_schema(modelo.model_json_schema())

        def objetos(no):
            if isinstance(no, dict):
                if no.get("type") == "object":
                    yield no
                for v in no.values():
                    yield from objetos(v)
            elif isinstance(no, list):
                for v in no:
                    yield from objetos(v)

        nos = list(objetos(fechado))
        assert nos
        assert all(n.get("additionalProperties") is False for n in nos)
