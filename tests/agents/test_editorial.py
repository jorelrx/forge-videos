"""Recortes editoriais no vocabulário do formato da run."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from forge.agents import editorial
from forge.domain.editorial import PropostaEditorial
from forge.domain.fluxo_geracao import FLUXOS_INICIAIS
from forge.domain.formato import PERFIL_LONGO, PERFIL_SHORT

_SECOES_SO_DO_LONGO = ("Estake", "Tensao", "Filosofo", "Prova", "Espelho", "Aplicacao")
_BUNDLE = SimpleNamespace(
    passages=[SimpleNamespace(path="1/ch1/p1", title="Livro", text="trecho")], brief="síntese",
)


def _prompt(monkeypatch, **kwargs) -> str:
    vistos = []

    def invoke(model, schema, mensagens, **_):
        vistos.append(mensagens[0].content)
        raise RuntimeError("parar")

    monkeypatch.setattr(editorial, "invoke_structured", invoke)
    with pytest.raises(RuntimeError, match="parar"):
        editorial.propor_recortes(None, "tema", None, _BUNDLE, **kwargs)
    return vistos[0]


def test_recortes_do_longo_pedem_ensaio_e_thumbnail(monkeypatch):
    gancho = next(f for f in FLUXOS_INICIAIS if f.id == "gancho-inicial")
    prompt = _prompt(monkeypatch, fluxo=gancho)
    assert prompt == _prompt(monkeypatch, fluxo=gancho, perfil=PERFIL_LONGO)
    assert prompt.startswith("Proponha dois ou três recortes distintos para um ensaio filosófico")
    assert "direção visual concreta para a thumbnail. Em fonte" in prompt
    assert f"Fluxo: {gancho.instrucoes}\n" in prompt


def test_recortes_do_short_falam_so_das_tres_partes(monkeypatch):
    comentarios = next(f for f in FLUXOS_INICIAIS if f.id == "comentarios")
    prompt = _prompt(monkeypatch, fluxo=comentarios, perfil=PERFIL_SHORT)
    assert "Short vertical" in prompt and "Gancho, Nucleo e Fecho" in prompt
    assert "ensaio filosófico" not in prompt
    assert "primeira imagem do Short" in prompt
    for nome in _SECOES_SO_DO_LONGO:
        assert nome not in prompt


def test_diretrizes_da_proposta_sem_thumbnail_viram_direcao_da_primeira_imagem():
    proposta = PropostaEditorial(
        titulo="a", situacao="b", pergunta="c", virada="d", fecho="e", thumbnail="f", fonte="g",
    )
    longo = proposta.diretrizes()
    assert longo == proposta.diretrizes(com_thumbnail=True)
    assert "Direção de thumbnail: f\n" in longo
    curto = proposta.diretrizes(com_thumbnail=False)
    assert "thumbnail" not in curto
    assert "Direção visual da primeira imagem: f\n" in curto


def test_montar_diretrizes_do_short_com_proposta_nao_fala_de_thumbnail():
    from forge.orchestration.graph import montar_diretrizes

    proposta = PropostaEditorial(
        titulo="a", situacao="b", pergunta="c", virada="d", fecho="e", thumbnail="f", fonte="g",
    )
    assert "Direção de thumbnail" in montar_diretrizes(proposta_editorial=proposta)
    assert "thumbnail" not in montar_diretrizes(proposta_editorial=proposta, perfil=PERFIL_SHORT)
