"""Instruções do fluxo no vocabulário do formato da run."""

from __future__ import annotations

import pytest

from forge.domain.fluxo_geracao import (
    FLUXO_PADRAO,
    FLUXOS_INICIAIS,
    FluxoGeracao,
    instrucoes_do_fluxo,
)
from forge.domain.formato import PERFIL_LONGO, PERFIL_SHORT

_SECOES_SO_DO_LONGO = ("Estake", "Tensao", "Virada", "Filosofo", "Prova", "Espelho", "Aplicacao")


def _fluxo(fluxo_id: str) -> FluxoGeracao:
    return next(f for f in FLUXOS_INICIAIS if f.id == fluxo_id)


@pytest.mark.parametrize("fluxo_id", ["comentarios", "gancho-inicial"])
def test_longo_recebe_as_instrucoes_como_estao(fluxo_id):
    fluxo = _fluxo(fluxo_id)
    assert instrucoes_do_fluxo(fluxo, PERFIL_LONGO) == fluxo.instrucoes


def test_fluxo_padrao_e_ausente_nao_tem_instrucoes():
    for perfil in (PERFIL_LONGO, PERFIL_SHORT):
        assert instrucoes_do_fluxo(None, perfil) is None
        assert instrucoes_do_fluxo(_fluxo(FLUXO_PADRAO), perfil) is None


@pytest.mark.parametrize("fluxo_id", ["comentarios", "gancho-inicial"])
def test_short_com_fluxo_embutido_fala_so_das_tres_partes(fluxo_id):
    texto = instrucoes_do_fluxo(_fluxo(fluxo_id), PERFIL_SHORT)
    assert texto and texto != _fluxo(fluxo_id).instrucoes
    assert "Gancho" in texto and "Fecho" in texto
    for nome in _SECOES_SO_DO_LONGO:
        assert nome not in texto


def test_short_comentarios_fecha_com_pergunta_especifica():
    texto = instrucoes_do_fluxo(_fluxo("comentarios"), PERFIL_SHORT)
    assert "O Fecho termina com uma única pergunta específica" in texto
    assert "escolha ou um exemplo" in texto
    assert "\"comente\"" in texto  # citado só para proibir o convite genérico


def test_short_gancho_inicial_cumpre_a_promessa_no_fecho():
    texto = instrucoes_do_fluxo(_fluxo("gancho-inicial"), PERFIL_SHORT)
    assert "primeira frase falada já expõe a tensão" in texto
    assert "O Fecho cumpre a promessa do Gancho" in texto
    assert "suspense artificial" in texto


def test_short_com_fluxo_personalizado_ganha_o_aviso_de_adaptacao():
    personalizado = FluxoGeracao(
        id="personalizado-abc", nome="Meu", descricao="d",
        instrucoes="No Espelho, faça uma pergunta.",
    )
    texto = instrucoes_do_fluxo(personalizado, PERFIL_SHORT)
    assert texto == (
        "Adapte estas diretrizes às três partes do Short (Gancho, Nucleo, Fecho); "
        "ignore menções a seções que não existem nele.\n\nNo Espelho, faça uma pergunta."
    )
    assert instrucoes_do_fluxo(personalizado, PERFIL_LONGO) == "No Espelho, faça uma pergunta."
