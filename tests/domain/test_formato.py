from pathlib import Path

import pytest

from forge.domain.execucao import RunSnapshot
from forge.domain.formato import PERFIL_LONGO, PERFIL_SHORT, formato_da_run, perfil_de
from forge.domain.operacao import StageName
from forge.domain.roteiro import ARQUITETURA_SHORT, SECOES_NOMES, canonizar_nome
from forge.infrastructure.config import Settings


def _snapshot(tmp_path: Path, config_snapshot: dict) -> RunSnapshot:
    return RunSnapshot(
        run_id="r1", video_id="v1", tema="Tema", tese=None,
        stage=StageName.PREPARACAO, attempt=1,
        output_root=tmp_path, run_dir=tmp_path / "r1",
        config_snapshot=config_snapshot, artifacts=[], work_items=[],
    )


def test_run_sem_formato_e_longa():
    assert formato_da_run({}) == "longo"
    assert perfil_de(formato_da_run({"preset": "local-recomendado-v1"})) is PERFIL_LONGO


def test_formato_desconhecido_falha():
    with pytest.raises(ValueError, match="formato"):
        formato_da_run({"formato": "reels"})


def test_perfil_longo_reproduz_constantes_atuais():
    assert PERFIL_LONGO.nomes == SECOES_NOMES
    assert (PERFIL_LONGO.video_largura, PERFIL_LONGO.video_altura) == (1920, 1080)
    assert (PERFIL_LONGO.imagem_largura, PERFIL_LONGO.imagem_altura) == (1024, 576)
    assert PERFIL_LONGO.palavras_minimo == 1500
    assert PERFIL_LONGO.palavras_maximo is None
    assert PERFIL_LONGO.palavras_aviso == 2800
    assert PERFIL_LONGO.midia_alvo_segundos is None
    assert PERFIL_LONGO.proibe_referencia_longo is False
    assert PERFIL_LONGO.legenda_queimada is True
    assert PERFIL_LONGO.cauda_final is True
    assert PERFIL_LONGO.duracao_maxima_segundos is None
    assert PERFIL_LONGO.duracao_aviso_segundos is None
    assert PERFIL_LONGO.prompt_write == "write_secao"
    assert all([
        PERFIL_LONGO.thumbnail, PERFIL_LONGO.capitulos, PERFIL_LONGO.comentario_fixado,
        PERFIL_LONGO.cartoes_tela_cheia, PERFIL_LONGO.enviar_srt,
    ])


def test_perfil_short():
    assert PERFIL_SHORT.nomes == ["Gancho", "Nucleo", "Fecho"]
    assert (PERFIL_SHORT.video_largura, PERFIL_SHORT.video_altura) == (1080, 1920)
    assert PERFIL_SHORT.imagem_largura * PERFIL_SHORT.imagem_altura == 1024 * 576
    assert sum(s.alvo_palavras[0] for s in ARQUITETURA_SHORT) >= PERFIL_SHORT.palavras_minimo
    assert sum(s.alvo_palavras[1] for s in ARQUITETURA_SHORT) <= PERFIL_SHORT.palavras_maximo
    assert PERFIL_SHORT.proibe_referencia_longo is True
    assert PERFIL_SHORT.legenda_queimada is True
    assert PERFIL_SHORT.cauda_final is True
    assert PERFIL_SHORT.cauda_padrao_segundos == 0.0
    assert PERFIL_LONGO.cauda_padrao_segundos is None
    assert not any([
        PERFIL_SHORT.thumbnail, PERFIL_SHORT.capitulos, PERFIL_SHORT.comentario_fixado,
        PERFIL_SHORT.cartoes_tela_cheia, PERFIL_SHORT.enviar_srt,
    ])
    assert (PERFIL_SHORT.duracao_maxima_segundos, PERFIL_SHORT.duracao_aviso_segundos) == (180, 75)
    assert PERFIL_SHORT.prompt_beats == "beats_short"
    assert perfil_de("short") is PERFIL_SHORT


def test_canonizar_acento_no_short():
    assert PERFIL_SHORT.canonizar("Núcleo") == "Nucleo"
    assert canonizar_nome("Tensão") == "Tensao"  # longo inalterado


def test_aplicar_troca_dimensoes_sem_mutar():
    base = Settings()
    curto = PERFIL_SHORT.aplicar(base)
    assert (curto.image_width, curto.image_height) == (576, 1024)
    assert curto.midia_alvo_segundos == 7
    assert (base.image_width, base.image_height) == (1024, 576)
    longo = PERFIL_LONGO.aplicar(base)
    assert longo.midia_alvo_segundos == base.midia_alvo_segundos


def test_aplicar_do_longo_e_identidade():
    settings = Settings(image_width=1280, image_height=720, midia_alvo_segundos=11)
    longo = PERFIL_LONGO.aplicar(settings)
    assert longo is settings
    assert (longo.image_width, longo.image_height) == (1280, 720)
    assert longo.midia_alvo_segundos == 11


def test_run_snapshot_resolve_perfil(tmp_path):
    assert _snapshot(tmp_path, {"formato": "short"}).perfil is PERFIL_SHORT
    assert _snapshot(tmp_path, {}).perfil is PERFIL_LONGO
