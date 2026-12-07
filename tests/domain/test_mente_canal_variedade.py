from __future__ import annotations

from datetime import UTC, datetime, timedelta

from forge.domain.mente_canal_variedade import (
    ItemHistorico,
    Travas,
    autores_principais,
    calcular_travas,
    conferir_travas,
)
from forge.infrastructure.config import Settings

BASE = datetime(2026, 12, 7, 12, tzinfo=UTC)
PADRAO = dict(max_eixo_seguidos=2, max_autor=2, janela_autor=7, janela_familia=5)


def _item(chave, eixo=None, familia=None, autores=None, dias=0, conta=True):
    return ItemHistorico(chave=chave, tema=chave, titulo=chave, eixo=eixo, familia=familia,
                         autores=autores or {}, quando=BASE - timedelta(days=dias),
                         conta_no_rodizio=conta, run_id=chave)


def test_dois_seguidos_do_mesmo_eixo_travam():
    t = calcular_travas([_item("a", "estoicismo"), _item("b", "estoicismo", dias=1)], **PADRAO)
    assert t.eixos_travados == {"estoicismo"}


def test_eixo_intercalado_nao_trava():
    h = [_item("a", "estoicismo"), _item("b", "autoconhecimento", dias=1), _item("c", "estoicismo", dias=2)]
    assert calcular_travas(h, **PADRAO).eixos_travados == frozenset()


def test_item_sem_eixo_e_pulado_na_sequencia():
    h = [_item("a", "estoicismo"), _item("b", None, dias=1), _item("c", "estoicismo", dias=2)]
    assert calcular_travas(h, **PADRAO).eixos_travados == {"estoicismo"}


def test_autor_principal_duas_vezes_em_sete_trava():
    h = [_item("a", autores={"Epictetus": 5, "Plutarch": 1}),
         _item("b", autores={"Epictetus": 3}, dias=1), _item("c", autores={"Kant": 2}, dias=2)]
    assert calcular_travas(h, **PADRAO).autores_travados == {"Epictetus"}


def test_empate_conta_todos_os_empatados():
    assert autores_principais({"A": 2, "B": 2, "C": 1}) == {"A", "B"}


def test_autor_fora_da_janela_nao_trava():
    h = [_item(str(i), autores={"Kant": 1}, dias=i) for i in range(7)] + [
        _item("x", autores={"Epictetus": 1}, dias=8), _item("y", autores={"Epictetus": 1}, dias=9)]
    assert "Epictetus" not in calcular_travas(h, **PADRAO).autores_travados


def test_familia_recente_e_normalizada():
    h = [_item("a", familia="Relações  do dia a dia"), _item("b", familia=None, dias=1)]
    assert calcular_travas(h, **PADRAO).familias_recentes == ("relações do dia a dia",)


def test_run_falha_recente_nao_conta_no_rodizio():
    h = [_item("a", "estoicismo", conta=False), _item("b", "estoicismo", dias=1),
         _item("c", "autoconhecimento", dias=2)]
    assert calcular_travas(h, **PADRAO).eixos_travados == frozenset()


def test_conferir_ordem_das_travas():
    t = Travas(frozenset({"estoicismo"}), frozenset({"Epictetus"}), ("trabalho",))
    assert conferir_travas(t, eixo="estoicismo", autores={"Epictetus": 3}, familia="trabalho")[0] == "eixo_repetido"
    assert conferir_travas(t, eixo="autoconhecimento", autores={"Epictetus": 3}, familia="Trabalho")[0] == "familia_repetida"
    assert conferir_travas(t, eixo="autoconhecimento", autores={"Epictetus": 3}, familia=None)[0] == "autor_repetido"
    assert conferir_travas(t, eixo="autoconhecimento", autores={"Kant": 3}, familia="morte") is None


def test_settings_padroes():
    s = Settings(_env_file=None)
    assert (s.mente_canal_max_eixo_seguidos, s.mente_canal_max_autor_na_janela, s.mente_canal_janela_autor,
            s.mente_canal_janela_familia, s.mente_canal_dias_tema_falho, s.mente_canal_max_julgamentos,
            s.mente_canal_reserva_livros) == (2, 2, 7, 5, 7, 8, 8)
