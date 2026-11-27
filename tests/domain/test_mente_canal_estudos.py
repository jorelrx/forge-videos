from datetime import datetime, timedelta, timezone

import pytest

from forge.domain.mente_canal_estudos import (
    CUSTO_COTA,
    duracao_segundos,
    formato_por_duracao,
    frequencia_dias,
    interpretar_referencia,
    mediana,
    mediana_views,
    pontuacoes_outlier,
)

AGORA = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)
ID_CANAL = "UC" + "a" * 22


def _video(video_id, views, dias, formato=None):
    video = {
        "video_id": video_id,
        "views": views,
        "publicado_em": (AGORA - timedelta(days=dias)).isoformat(),
    }
    if formato is not None:
        video["formato"] = formato
    return video


@pytest.mark.parametrize(
    ("iso", "esperado"),
    [("PT1H2M3S", 3723), ("PT45S", 45), ("PT3M", 180), ("P0D", 0), ("lixo", None), (None, None)],
)
def test_duracao_iso(iso, esperado):
    assert duracao_segundos(iso) == esperado


def test_formato_limite_de_3_minutos():
    assert formato_por_duracao(180) == "short"
    assert formato_por_duracao(181) == "longo"
    assert formato_por_duracao(None) is None


def test_mediana():
    assert mediana([]) is None
    assert mediana([3.0, 1.0, 2.0]) == 2.0
    assert mediana([1.0, 2.0, 3.0, 4.0]) == 2.5


def test_outlier_ajusta_por_idade():
    videos = [_video("A", 200, 1), _video("B", 100, 100), _video("C", 400, 16)]
    p = pontuacoes_outlier(videos, AGORA)
    # taxas: A=200, B=10, C=100; mediana=100
    assert p["A"] == pytest.approx(2.0)
    assert p["C"] == pytest.approx((400 / 4) / 100)
    assert p["A"] > p["C"] > p["B"]


def test_outlier_none_com_poucos_videos_ou_sem_views():
    dois = [_video("A", 100, 1), _video("B", 100, 10)]
    assert pontuacoes_outlier(dois, AGORA) == {"A": None, "B": None}
    quatro = [_video("A", 100, 4), _video("B", 100, 4), _video("C", 100, 4), _video("D", None, 4)]
    p = pontuacoes_outlier(quatro, AGORA)
    assert p["D"] is None
    assert p["A"] == pytest.approx(1.0)


def test_outlier_idade_minima_de_um_dia():
    videos = [_video("A", 100, 0), _video("B", 100, 1), _video("C", 100, 1)]
    assert pontuacoes_outlier(videos, AGORA)["A"] == pytest.approx(1.0)


def test_outlier_compara_short_com_short_e_longo_com_longo():
    # Shorts com muitas views e longos com poucas: nenhum Short vira outlier só por ser Short.
    videos = [
        _video("S1", 10_000, 10, "short"), _video("S2", 12_000, 10, "short"),
        _video("S3", 11_000, 10, "short"),
        _video("L1", 100, 10, "longo"), _video("L2", 120, 10, "longo"),
        _video("L3", 110, 10, "longo"),
    ]
    p = pontuacoes_outlier(videos, AGORA)
    assert all(p[v] < 1.2 for v in ("S1", "S2", "S3", "L1", "L2", "L3"))
    assert p["S1"] == pytest.approx(10_000 / 11_000)
    assert p["L1"] == pytest.approx(100 / 110)


def test_outlier_none_no_formato_com_menos_de_tres_videos():
    videos = [
        _video("L1", 100, 10, "longo"), _video("L2", 200, 10, "longo"),
        _video("L3", 300, 10, "longo"),
        _video("S1", 9_000, 10, "short"), _video("S2", 50, 10, "short"),
    ]
    p = pontuacoes_outlier(videos, AGORA)
    assert p["S1"] is None and p["S2"] is None
    assert p["L1"] == pytest.approx(0.5)


def test_mediana_views_do_canal_usa_os_longos_quando_ha_tres():
    videos = [
        _video("L1", 100, 10, "longo"), _video("L2", 200, 10, "longo"),
        _video("L3", 300, 10, "longo"),
        _video("S1", 9_000, 10, "short"), _video("S2", 8_000, 10, "short"),
        _video("S3", 7_000, 10, "short"),
    ]
    assert mediana_views(videos, AGORA) == 200


def test_mediana_views_usa_todos_com_menos_de_tres_longos():
    videos = [
        _video("L1", 100, 10, "longo"), _video("L2", 200, 10, "longo"),
        _video("S1", 9_000, 10, "short"), _video("S2", 8_000, 10, "short"),
        _video("S3", 7_000, 10, "short"),
    ]
    assert mediana_views(videos, AGORA) == 7_000


def test_mediana_views_ignora_recentes_quando_ha_tres_antigos():
    videos = [
        _video("a", 100, 30),
        _video("b", 200, 20),
        _video("c", 300, 10),
        _video("d", 1, 1),
        _video("e", 2, 2),
    ]
    assert mediana_views(videos, AGORA) == 200


def test_mediana_views_usa_todos_com_menos_de_tres_antigos():
    videos = [_video("a", 100, 30), _video("b", 10, 1), _video("c", 20, 2), _video("d", None, 40)]
    assert mediana_views(videos, AGORA) == 20
    assert mediana_views([], AGORA) is None


def test_frequencia_media_entre_publicacoes():
    pubs = [AGORA - timedelta(days=3.5 * i) for i in range(5)]
    assert frequencia_dias(pubs) == pytest.approx(3.5)
    assert frequencia_dias(pubs[:1]) is None
    assert frequencia_dias([]) is None


def test_frequencia_usa_as_20_mais_recentes():
    pubs = [AGORA - timedelta(days=i) for i in range(20)]
    pubs.append(AGORA - timedelta(days=500))
    assert frequencia_dias(pubs) == pytest.approx(1.0)


@pytest.mark.parametrize(
    "texto",
    [
        "@conquistas",
        " @conquistas ",
        "youtube.com/@conquistas",
        "https://www.youtube.com/@conquistas/",
        "https://m.youtube.com/@conquistas?si=abc",
        "http://youtube.com/@conquistas/videos",
    ],
)
def test_interpretar_referencia_handle(texto):
    assert interpretar_referencia(texto) == ("handle", "conquistas")


@pytest.mark.parametrize(
    "texto",
    [
        ID_CANAL,
        f"youtube.com/channel/{ID_CANAL}",
        f"https://www.youtube.com/channel/{ID_CANAL}/",
        f"https://m.youtube.com/channel/{ID_CANAL}?si=x",
    ],
)
def test_interpretar_referencia_canal(texto):
    assert interpretar_referencia(texto) == ("id", ID_CANAL)


@pytest.mark.parametrize(
    "texto",
    ["", "https://vimeo.com/x", "youtube.com/watch?v=abc", "UCcurto", "@a", "@" + "a" * 31],
)
def test_interpretar_referencia_invalida(texto):
    with pytest.raises(ValueError, match="referencia_invalida"):
        interpretar_referencia(texto)


def test_custo_cota():
    assert CUSTO_COTA == {"channels": 1, "playlistItems": 1, "videos": 1, "channelSections": 1, "search": 100}


def test_modelos_rejeitam_extras_e_limites():
    from pydantic import ValidationError

    from forge.domain.mente_canal_estudos import Analise, Licao

    Licao(regra="r", confianca="baixa", videos=["a"])
    with pytest.raises(ValidationError):
        Licao(regra="r", confianca="baixa", videos=[])
    with pytest.raises(ValidationError):
        Licao(regra="r", confianca="baixa", videos=[""])
    with pytest.raises(ValidationError):
        Licao(regra="r", confianca="baixa", videos=["a"], extra=1)
    base = dict(video_id="v", abertura="a", estrutura="e", padrao_titulo="p", por_que_funcionou="x")
    assert Analise(**base).elementos_thumbnail is None
    with pytest.raises(ValidationError):
        Analise(**{**base, "abertura": ""})
    with pytest.raises(ValidationError):
        Analise(**base, elementos_thumbnail="x" * 601)


def test_textos_so_com_espacos_sao_recusados_e_aparados():
    from pydantic import ValidationError

    from forge.domain.mente_canal_estudos import Analise, Licao

    with pytest.raises(ValidationError):
        Licao(regra="   ", confianca="baixa", videos=["a"])
    with pytest.raises(ValidationError):
        Licao(regra="r", confianca="baixa", videos=["  "])
    assert Licao(regra="  regra  ", confianca="baixa", videos=[" a "]).regra == "regra"
    base = dict(video_id="v", abertura="a", estrutura="e", padrao_titulo="p", por_que_funcionou="x")
    with pytest.raises(ValidationError):
        Analise(**{**base, "por_que_funcionou": " 	 "})
    assert Analise(**{**base, "abertura": "  a  "}).abertura == "a"
    assert Analise(**base, elementos_thumbnail="  t ").elementos_thumbnail == "t"
