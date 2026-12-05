from __future__ import annotations

import json
from pathlib import Path

import pytest

from forge.domain.execucao import RunSnapshot
from forge.domain.midia import Beat, BeatProposto, BeatsDaSecao, PlanoMidia
from forge.domain.models import Roteiro, Secao
from forge.domain.operacao import StageName
from forge.executors.plano_midia import MediaPlanExecutor, hash_json
from forge.infrastructure.config import Settings
from forge.services.persistencia import carregar_modelo, gravar_modelo


@pytest.fixture(autouse=True)
def embalagem_pronta(monkeypatch):
    """Estes testes são do plano de mídia; a embalagem tem arquivo próprio.

    A etapa embala antes de planejar a mídia. Sem esta troca, cada teste daqui
    teria de roteirizar também a proposta de embalagem e as citações.
    """
    from forge.domain.embalagem import (
        Capitulo, Embalagem, ThumbnailProposta, TituloProposto,
    )

    pronta = Embalagem(
        titulos=[TituloProposto(texto=f"Título {n}") for n in (1, 2, 3)],
        thumbnail=ThumbnailProposta(texto="Texto", prompt="p"),
        descricao="Abertura.",
        capitulos=[
            Capitulo(secao=f"S{n}", titulo=f"Parte {n}", inicio_segundos=n * 30)
            for n in range(3)
        ],
        comentario_fixado="E você?",
        fontes=["Obra"],
    )
    monkeypatch.setattr(
        "forge.executors.plano_midia.embalar_com_relatorio",
        lambda *args, **kwargs: (pronta, 1, {}),
    )
    return pronta


def _snapshot(tmp_path: Path) -> RunSnapshot:
    root = tmp_path / "runs"
    snapshot = RunSnapshot(
        run_id="run-1",
        video_id="video-1",
        tema="Tema",
        tese="Tese",
        stage=StageName.PLANO_MIDIA,
        attempt=1,
        output_root=root,
        run_dir=root / "run-1",
        config_snapshot={"midia_alvo_segundos": 15},
        artifacts=[],
        work_items=[],
    )
    roteiro = Roteiro(
        tema="Tema",
        tese="Tese",
        secoes=[
            Secao(
                nome="Gancho",
                conteudo="A primeira frase abre o problema. A segunda mantém a tensão.",
            ),
            Secao(
                nome="Fecho",
                conteudo="A última frase devolve a pergunta ao público.",
            ),
        ],
    )
    gravar_modelo(snapshot.run_dir / "video" / "roteiro.json", roteiro)
    return snapshot


def _model(scripted):
    return scripted(
        structured=[
            BeatsDaSecao(
                beats=[
                    BeatProposto(bloco_id="b001", prompt="a door opening"),
                ]
            ),
            BeatsDaSecao(
                beats=[
                    BeatProposto(bloco_id="b002", prompt="a road at dusk"),
                ]
            ),
        ]
    )


def test_media_plan_reproduces_narration_word_for_word(tmp_path, scripted):
    snapshot = _snapshot(tmp_path)
    events = []
    result = MediaPlanExecutor(
        model=_model(scripted), settings=Settings(_env_file=None, provider="anthropic")
    ).run(
        snapshot, lambda **event: events.append(event)
    )

    plan = carregar_modelo(snapshot.run_dir / "video" / "midia.json", PlanoMidia)

    assert " ".join(block.texto for block in plan.blocos) == (
        "A primeira frase abre o problema. A segunda mantém a tensão. "
        "A última frase devolve a pergunta ao público."
    )
    assert result.gate.approved
    assert result.gate.code == "media_plan_approved"
    assert [event["payload"]["item_key"] for event in events if event["kind"] == "item.planned"] == [
        "b001", "b002", "i001", "i002"
    ]


def test_media_plan_rejects_missing_beat_reference(tmp_path, monkeypatch, scripted):
    snapshot = _snapshot(tmp_path)
    invalid = PlanoMidia(
        blocos=[
            {"id": "b001", "secao": "Gancho", "texto": "A primeira frase abre o problema. A segunda mantém a tensão."},
            {"id": "b002", "secao": "Fecho", "texto": "A última frase devolve a pergunta ao público."},
        ],
        beats=[
            Beat(id="i001", bloco_id="ghost", prompt="a missing block"),
            Beat(id="i002", bloco_id="b002", prompt="a road at dusk"),
        ],
    )
    monkeypatch.setattr("forge.executors.plano_midia.planejar_midia", lambda *args, **kwargs: invalid)

    result = MediaPlanExecutor(
        model=scripted(), settings=Settings(_env_file=None, provider="anthropic")
    ).run(
        snapshot, lambda **event: None
    )

    assert result.gate.code == "media_plan_gate_failed"
    assert result.gate.findings[0].code == "beat_block_missing"


def test_media_item_hash_is_derived_from_canonical_model_json():
    block = {"id": "b001", "secao": "Gancho", "texto": "Uma fala."}

    assert hash_json(block) == (
        "62f76a572160931687da9d507320736df04d0d747839594435f08cf89c5132eb"
    )


def test_media_plan_rejects_crossed_block_and_beat_id_prefixes(tmp_path, monkeypatch, scripted):
    snapshot = _snapshot(tmp_path)
    events = []
    invalid = PlanoMidia(
        blocos=[
            {"id": "i001", "secao": "Gancho", "texto": "A primeira frase abre o problema. A segunda mantém a tensão."},
            {"id": "i002", "secao": "Fecho", "texto": "A última frase devolve a pergunta ao público."},
        ],
        beats=[
            Beat(id="b001", bloco_id="i001", prompt="a door opening"),
            Beat(id="b002", bloco_id="i002", prompt="a road at dusk"),
        ],
    )
    monkeypatch.setattr("forge.executors.plano_midia.planejar_midia", lambda *args, **kwargs: invalid)

    result = MediaPlanExecutor(
        model=scripted(), settings=Settings(_env_file=None, provider="anthropic")
    ).run(snapshot, lambda **event: events.append(event))

    assert {finding.code for finding in result.gate.findings} >= {
        "block_id_invalid", "beat_id_invalid"
    }
    assert not [event for event in events if event["kind"] == "item.planned"]
    assert not (snapshot.run_dir / "video" / "midia.json").exists()


def _com_demanda(monkeypatch, tmp_path, resumo, chamadas, *, db=True):
    """Troca o serviço de demanda por um falso e devolve Settings com banco."""
    db_path = tmp_path / "forge.db"
    if db:
        db_path.touch()

    class Servico:
        def pesquisar(self, termo):
            chamadas.append(termo)
            return resumo

    monkeypatch.setattr(
        "forge.executors.plano_midia.demanda_service_padrao",
        lambda db, settings: Servico(),
    )
    return Settings(_env_file=None, provider="anthropic", studio_db_path=db_path,
                    mente_canal_coleta_aberta=True)


def _rodar(tmp_path, scripted, settings):
    snapshot = _snapshot(tmp_path)
    result = MediaPlanExecutor(model=_model(scripted), settings=settings).run(
        snapshot, lambda **event: None
    )
    return snapshot, result


def test_plano_midia_grava_e_reusa_demanda_json(tmp_path, monkeypatch, scripted, embalagem_pronta):
    chamadas = []
    resumo = {"estado": "ok", "sugestoes": ["estoicismo prático"], "palavras_chave": ["calma"]}
    settings = _com_demanda(monkeypatch, tmp_path, resumo, chamadas)
    termos_vistos = []
    monkeypatch.setattr(
        "forge.executors.plano_midia.embalar_com_relatorio",
        lambda *a, **k: termos_vistos.append(k.get("termos_publico")) or (embalagem_pronta, 1, {}),
    )

    snapshot, result = _rodar(tmp_path, scripted, settings)
    gravado = json.loads((snapshot.run_dir / "video" / "demanda.json").read_text(encoding="utf-8"))
    assert gravado["termos"] == ["estoicismo prático", "calma"]
    assert gravado["estado"] == "ok"
    assert chamadas == ["Tema"]

    MediaPlanExecutor(model=_model(scripted), settings=settings).run(snapshot, lambda **e: None)

    assert chamadas == ["Tema"]
    assert termos_vistos == [["estoicismo prático", "calma"]] * 2
    assert result.gate.approved


def test_plano_midia_demanda_json_corrompido_e_recalculado(tmp_path, monkeypatch, scripted):
    chamadas = []
    resumo = {"estado": "ok", "sugestoes": ["a"], "palavras_chave": []}
    settings = _com_demanda(monkeypatch, tmp_path, resumo, chamadas)
    snapshot = _snapshot(tmp_path)
    (snapshot.run_dir / "video" / "demanda.json").write_text("{nao e json", encoding="utf-8")

    MediaPlanExecutor(model=_model(scripted), settings=settings).run(snapshot, lambda **e: None)

    assert chamadas == ["Tema"]


def test_plano_midia_demanda_bloqueada_vira_aviso(tmp_path, monkeypatch, scripted):
    chamadas = []
    resumo = {"estado": "bloqueado", "sugestoes": [], "palavras_chave": []}
    settings = _com_demanda(monkeypatch, tmp_path, resumo, chamadas)

    snapshot, result = _rodar(tmp_path, scripted, settings)

    assert result.gate.approved
    assert "demanda_ausente" in [f.code for f in result.gate.findings]
    assert not (snapshot.run_dir / "video" / "demanda.json").exists()


def test_plano_midia_excecao_da_demanda_vira_erro_sem_derrubar(tmp_path, monkeypatch, scripted):
    settings = _com_demanda(monkeypatch, tmp_path, {}, [])

    class Quebrado:
        def pesquisar(self, termo):
            raise RuntimeError("boom")

    monkeypatch.setattr(
        "forge.executors.plano_midia.demanda_service_padrao", lambda db, s: Quebrado()
    )

    _, result = _rodar(tmp_path, scripted, settings)

    assert result.gate.approved
    assert "demanda_ausente" in [f.code for f in result.gate.findings]


def test_plano_midia_coleta_desligada_sem_aviso(tmp_path, monkeypatch, scripted):
    settings = _com_demanda(monkeypatch, tmp_path, {}, [])
    monkeypatch.setattr(
        "forge.executors.plano_midia.demanda_service_padrao", lambda db, s: None
    )

    _, result = _rodar(tmp_path, scripted, settings)

    assert result.gate.approved
    assert "demanda_ausente" not in [f.code for f in result.gate.findings]


def test_demanda_da_run_desligada_ignora_demanda_json_gravado(tmp_path, monkeypatch):
    from forge.executors.plano_midia import demanda_da_run

    chamadas = []
    ligada = _com_demanda(monkeypatch, tmp_path, {"estado": "ok", "sugestoes": ["x"]}, chamadas)
    run_dir = tmp_path / "run"
    (run_dir / "video").mkdir(parents=True)
    (run_dir / "video" / "demanda.json").write_text(
        json.dumps({"estado": "ok", "termos": ["antigo"]}), encoding="utf-8")
    assert demanda_da_run(run_dir, "Tema", ligada) == (["antigo"], "ok")
    desligada = ligada.model_copy(update={"mente_canal_coleta_aberta": False})
    assert demanda_da_run(run_dir, "Tema", desligada) == ([], "desligada")
    assert chamadas == []


def test_demanda_da_run_que_nao_grava_mantem_os_termos(tmp_path, monkeypatch):
    from forge.executors.plano_midia import demanda_da_run

    chamadas = []
    resumo = {"estado": "ok", "sugestoes": ["estoicismo prático"], "palavras_chave": []}
    settings = _com_demanda(monkeypatch, tmp_path, resumo, chamadas)
    run_dir = tmp_path / "run"
    # Um diretório no lugar do arquivo: a escrita levanta OSError.
    (run_dir / "video" / "demanda.json").mkdir(parents=True)
    assert demanda_da_run(run_dir, "Tema", settings) == (["estoicismo prático"], "ok")
    assert chamadas == ["Tema"]


def test_plano_midia_sem_banco_do_studio_sem_aviso(tmp_path, monkeypatch, scripted):
    settings = _com_demanda(monkeypatch, tmp_path, {}, [], db=False)

    _, result = _rodar(tmp_path, scripted, settings)

    assert result.gate.approved
    assert result.gate.findings == []
