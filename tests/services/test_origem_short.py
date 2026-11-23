import pytest

from forge.services.origem_short import (
    LongoVinculado, OrigemShort, extrair_video_id, gravar_longo_manual,
    ler_origem, resolver_longo,
)
from forge.services.persistencia import gravar_modelo
from forge.services.publicacao import EstadoPublicacao, _gravar

ID = "dQw4w9WgXcQ"


@pytest.mark.parametrize("texto", [
    f"https://youtu.be/{ID}",
    f"https://www.youtube.com/watch?v={ID}&t=1",
    f"https://www.youtube.com/shorts/{ID}",
    f"https://studio.youtube.com/video/{ID}/edit",
    ID,
    f"  {ID}  ",
])
def test_extrai_id(texto):
    assert extrair_video_id(texto) == ID


@pytest.mark.parametrize("texto", ["meu vídeo", "", "https://youtu.be/curto"])
def test_texto_sem_id_falha(texto):
    with pytest.raises(ValueError):
        extrair_video_id(texto)


def _run_com_origem(tmp_path, origem_id="longo-1"):
    runs = tmp_path / "runs"
    run = runs / "short-1"
    gravar_modelo(run / "video" / "origem.json",
                  OrigemShort(origem_run_id=origem_id, origem_tema="Tema"))
    return runs, run


def test_publicacao_do_forge_vence_manual(tmp_path):
    runs, run = _run_com_origem(tmp_path)
    (runs / "longo-1" / "video").mkdir(parents=True)
    _gravar(runs / "longo-1", EstadoPublicacao(
        etapa="concluida", titulo="Longo", publicar_em="2026-12-01T18:00-03:00",
        video_id="AAAAAAAAAAA"))
    gravar_longo_manual(run, f"https://youtu.be/{ID}")

    longo = resolver_longo(run, runs)

    assert longo == LongoVinculado(
        video_id="AAAAAAAAAAA", fonte="forge", titulo="Longo",
        publicar_em="2026-12-01T18:00-03:00")


def test_manual_quando_forge_sem_video_id(tmp_path):
    runs, run = _run_com_origem(tmp_path)
    (runs / "longo-1" / "video").mkdir(parents=True)
    _gravar(runs / "longo-1", EstadoPublicacao(etapa="enviando", titulo="Longo"))
    gravar_longo_manual(run, f"https://youtu.be/{ID}")

    longo = resolver_longo(run, runs)

    assert longo.video_id == ID and longo.fonte == "manual"
    assert longo.titulo is None and longo.publicar_em is None


def test_sem_vinculo_devolve_none(tmp_path):
    runs, run = _run_com_origem(tmp_path)
    assert resolver_longo(run, runs) is None


def test_short_do_zero_sem_origem(tmp_path):
    assert ler_origem(tmp_path) is None
