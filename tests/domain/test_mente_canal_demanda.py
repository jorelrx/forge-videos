from datetime import datetime, timezone

import pytest

from forge.domain.mente_canal_demanda import (
    ROTULO_DEMANDA,
    concorrencia,
    demanda,
    nivel_demanda,
    normalizar_termo,
    palavras_chave,
    perguntas,
    picos_heatmap,
    queda_abertura,
    trecho_do_pico,
)

PONTOS = [{"start_time": i * 10, "end_time": (i + 1) * 10, "value": v}
          for i, v in enumerate([0.9, 0.5, 0.2, 0.2, 0.3, 1.0, 0.95, 0.2, 0.2, 0.2, 0.2, 0.2])]


def test_picos_funde_contiguos_e_ordena():
    picos = picos_heatmap(PONTOS)
    assert picos[0] == {"inicio": 50, "fim": 70, "valor": 1.0}
    assert picos_heatmap([]) == []


def test_queda_abertura():
    assert queda_abertura(PONTOS) == pytest.approx(((0.9 + 0.5 + 0.2) / 3) / 0.2)
    assert queda_abertura([]) is None


def test_trecho_do_pico_pega_fala_sobreposta():
    segs = [{"start": 48, "duration": 5, "text": "e então"}, {"start": 55, "duration": 10, "text": "a virada"},
            {"start": 90, "duration": 5, "text": "fora"}]
    assert trecho_do_pico({"inicio": 50, "fim": 70, "valor": 1}, segs) == "e então a virada"
    assert trecho_do_pico({"inicio": 200, "fim": 210, "valor": 1}, segs) is None


def test_concorrencia_conta_recentes_e_mediana():
    agora = datetime(2026, 11, 28, tzinfo=timezone.utc)
    rs = [{"video_id": f"v{i}", "canal_id": f"c{i % 2}", "views": 1000, "publicado_em": "2026-11-27T00:00:00+00:00"} for i in range(3)]
    rs.append({"video_id": "x", "canal_id": "c9", "views": None, "publicado_em": None})
    c = concorrencia(rs, agora)
    assert (c["total"], c["recentes_90d"], c["sem_data"], c["canais_distintos_top10"]) == (4, 3, 1, 3)
    assert c["mediana_taxa"] == pytest.approx(1000.0) and c["mediana_views"] == 1000
    sem_datas = concorrencia([{"video_id": f"s{i}", "canal_id": "c", "views": v, "publicado_em": None}
                              for i, v in enumerate([10, 20, 30])], agora)
    assert (sem_datas["sem_data"], sem_datas["recentes_90d"], sem_datas["mediana_taxa"], sem_datas["mediana_views"]) == (3, 0, None, 20)


def test_demanda_e_nivel():
    d = demanda("Estoicismo", ["estoicismo como praticar", "o que é estoicismo", "estoicismo marco aurélio"])
    assert d["total_sugestoes"] == 3 and d["contem_termo"] == 3
    assert d["interrogativas"] == ["o que é estoicismo"]
    assert "praticar" in d["modificadores"] and "estoicismo" not in d["modificadores"]
    assert d["rotulo"] == ROTULO_DEMANDA
    assert [nivel_demanda(x) for x in (None, {"total_sugestoes": 0}, {"total_sugestoes": 3},
            {"total_sugestoes": 5}, {"total_sugestoes": 10})] == [0, 0, 1, 2, 3]


def test_perguntas_filtra_dedup_ordena_corta():
    cs = [{"texto": "Como aplico isso?", "curtidas": 2}, {"texto": "como aplico isso?", "curtidas": 9},
          {"texto": "Ótimo vídeo", "curtidas": 50}, {"texto": "Por que " + "x" * 400, "curtidas": 1}]
    ps = perguntas(cs)
    assert [p["curtidas"] for p in ps] == [9, 1]   # dedup mantém a de mais curtidas
    assert len(ps) == 2 and len(ps[-1]["texto"]) == 300


def test_palavras_chave_saem_do_corpus():
    textos = ["Estoicismo para iniciantes", "Marco Aurélio e o estoicismo prático", "Sêneca sobre a raiva"]
    ks = palavras_chave(textos, top=5)
    corpus = " ".join(textos).casefold()
    assert ks and all(k.casefold() in corpus for k in ks)
    assert palavras_chave([]) == []


def test_interrogativo_exige_limite_de_palavra():
    cs = [{"texto": "Qualidade ótima", "curtidas": 1}, {"texto": "Comovente demais", "curtidas": 1},
          {"texto": "Como faço?", "curtidas": 1}]
    assert [p["texto"] for p in perguntas(cs)] == ["Como faço?"]
    d = demanda("estoicismo", ["qualidade do estoicismo", "como estoicismo"])
    assert d["interrogativas"] == ["como estoicismo"]


def test_concorrencia_ignora_canal_nulo():
    rs = [{"video_id": "a", "canal_id": None, "views": 1, "publicado_em": None},
          {"video_id": "b", "canal_id": "c1", "views": 1, "publicado_em": None}]
    assert concorrencia(rs, datetime(2026, 11, 28, tzinfo=timezone.utc))["canais_distintos_top10"] == 1


def test_picos_heatmap_valores_iguais_sem_pico():
    pontos = [{"start_time": i, "end_time": i + 1, "value": 0.5} for i in range(12)]
    assert picos_heatmap(pontos) == []


def test_normalizar_termo():
    assert normalizar_termo("  Estoicismo   Prático ") == "estoicismo prático"
