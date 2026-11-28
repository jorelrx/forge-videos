from datetime import UTC, datetime

import pytest

from forge.domain.operacao import ETAPAS, StageName, StageRun, StageStatus
from forge.domain.paralelismo import (
    etapas_prontas,
    grupo_paralelo,
    recursos_locais,
)

S = StageName
ST = StageStatus


def _stages(**status):
    """Todas as etapas `succeeded` até PLANO_MIDIA e `pending` depois, salvo override."""
    agora = datetime.now(UTC)
    padrao = {
        e: ST.SUCCEEDED if e in (S.PREPARACAO, S.PESQUISA, S.ROTEIRO, S.PLANO_MIDIA)
        else ST.PENDING
        for e in ETAPAS
    }
    padrao.update({StageName(k): v for k, v in status.items()})
    return [
        StageRun(
            id=f"s-{e}", run_id="r", stage=e, attempt=1, status=padrao[e],
            created_at=agora,
        )
        for e in ETAPAS
    ]


def _nomes(stages):
    return [s.stage for s in stages]


def test_recursos_locais():
    assert recursos_locais(S.AUDIO, image_provider="codex") == {"tts"}
    assert recursos_locais(S.AUDIO, image_provider="comfyui") == {"tts"}
    assert recursos_locais(S.IMAGENS, image_provider="codex") == frozenset()
    assert recursos_locais(S.IMAGENS, image_provider="comfyui") == {"imagem"}
    assert recursos_locais(S.MONTAGEM, image_provider="codex") == {"local"}


def test_etapas_prontas_audio_e_imagens_depois_do_plano():
    assert _nomes(etapas_prontas(_stages())) == [S.AUDIO, S.IMAGENS]


def test_etapas_prontas_montagem_espera_as_duas():
    assert _nomes(etapas_prontas(_stages(audio=ST.SUCCEEDED))) == [S.IMAGENS]


@pytest.mark.parametrize(
    "status", [ST.FAILED, ST.PAUSED, ST.PAUSING, ST.INTERRUPTED, ST.INVALIDATED, ST.RUNNING]
)
def test_etapas_prontas_vazia_com_etapa_parada_ou_rodando(status):
    assert etapas_prontas(_stages(audio=status)) == []


def test_etapa_sem_stagerun_nao_conta_como_succeeded():
    stages = [s for s in _stages() if s.stage != S.PLANO_MIDIA]
    assert S.AUDIO not in _nomes(etapas_prontas(stages))


def test_grupo_codex_paralelo():
    prontas = etapas_prontas(_stages())
    grupo = grupo_paralelo(prontas, image_provider="codex", ligado=True)
    assert _nomes(grupo) == [S.AUDIO, S.IMAGENS]


def test_grupo_comfy_e_sequencial():
    prontas = etapas_prontas(_stages())
    grupo = grupo_paralelo(prontas, image_provider="comfyui", ligado=True)
    assert _nomes(grupo) == [S.AUDIO]


def test_grupo_desligado_e_sequencial():
    prontas = etapas_prontas(_stages())
    grupo = grupo_paralelo(prontas, image_provider="codex", ligado=False)
    assert _nomes(grupo) == [S.AUDIO]
