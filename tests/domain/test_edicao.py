import pytest
from pydantic import ValidationError

from forge.domain.edicao import (
    BeatEditado,
    EdicaoRun,
    beat_efetivo,
    palavras_legenda,
    sortear_semente,
)
from forge.domain.midia import Beat


def test_beat_efetivo_sem_edicao_usa_plano_e_semente_da_run():
    beat = Beat(id="b01", bloco_id="x", prompt="nebulosa")
    assert beat_efetivo(beat, {}, 42) == ("nebulosa", 42)


def test_beat_efetivo_com_prompt_nulo_mantem_prompt_do_plano():
    snap = {"beats_editados": {"b01": {"semente": 7, "prompt": None}}}
    assert beat_efetivo(Beat(id="b01", bloco_id="x", prompt="nebulosa"), snap, 42) == ("nebulosa", 7)


def test_beat_efetivo_semente_zero_vale():
    snap = {"beats_editados": {"b01": {"semente": 0, "prompt": "outro"}}}
    assert beat_efetivo(Beat(id="b01", bloco_id="x", prompt="nebulosa"), snap, 42) == ("outro", 0)


def test_sortear_semente_nunca_repete_a_atual():
    valores = iter([5, 5, 9])
    assert sortear_semente(5, lambda: next(valores)) == 9


def test_edicao_rejeita_prompt_em_branco_e_ids_repetidos():
    with pytest.raises(ValidationError):
        EdicaoRun(beats=[BeatEditado(id="b01", prompt="   ")])
    with pytest.raises(ValidationError):
        EdicaoRun(beats=[BeatEditado(id="b01"), BeatEditado(id="b01")])


def test_edicao_limites():
    with pytest.raises(ValidationError):
        EdicaoRun(palavras_legenda=9)
    with pytest.raises(ValidationError):
        EdicaoRun(cauda_final_segundos=20.5)
    assert EdicaoRun().vazia and not EdicaoRun(palavras_legenda=1).vazia


def test_palavras_legenda_padrao():
    assert palavras_legenda({}, 3) == 3 and palavras_legenda({"palavras_legenda": 1}, 3) == 1
