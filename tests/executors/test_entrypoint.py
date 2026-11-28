from __future__ import annotations

import subprocess
import sys

from forge.domain.execucao import RunSnapshot
from forge.domain.operacao import StageName
import forge.executors.entrypoint as entrypoint


def test_entrypoint_rejects_non_allowlisted_stage(tmp_path):
    context = tmp_path / "context.json"
    context.write_text("{}", encoding="utf-8")

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "forge.executors.entrypoint",
            "--context",
            str(context.resolve()),
            "--stage",
            "shell:whoami",
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 2
    assert "invalid choice" in completed.stderr


def test_entrypoint_rejects_stage_flag_mismatch_before_importing_executor(
    tmp_path, monkeypatch, capsys
):
    output_root = tmp_path / "runs"
    snapshot = RunSnapshot(
        run_id="run-1",
        video_id="video-1",
        tema="Tema",
        tese="Tese",
        stage=StageName.AUDIO,
        attempt=1,
        output_root=output_root,
        run_dir=output_root / "run-1",
        config_snapshot={},
        artifacts=[],
        work_items=[],
    )
    context = tmp_path / "context.json"
    context.write_text(snapshot.model_dump_json(), encoding="utf-8")
    imported: list[StageName] = []

    def fail_if_imported(stage):
        imported.append(stage)
        raise AssertionError("executor import must not happen")

    monkeypatch.setattr(entrypoint, "_implementation", fail_if_imported)

    result = entrypoint.main(
        [
            "--context",
            str(context.resolve()),
            "--stage",
            StageName.IMAGENS.value,
        ]
    )

    assert result == 1
    assert imported == []
    assert "does not match" in capsys.readouterr().err


def test_entrypoint_grava_chamadas_do_modelo_da_etapa(tmp_path, monkeypatch, capsys):
    import json

    from langchain_core.messages import AIMessage

    from forge.domain.models import Plano
    from forge.llms.model import invoke_structured

    output_root = tmp_path / "runs"
    run_dir = output_root / "run-1"
    snapshot = RunSnapshot(
        run_id="run-1", video_id="video-1", tema="Tema", tese="Tese",
        stage=StageName.ROTEIRO, attempt=1, output_root=output_root,
        run_dir=run_dir, config_snapshot={}, artifacts=[], work_items=[],
    )
    context = tmp_path / "context.json"
    context.write_text(snapshot.model_dump_json(), encoding="utf-8")

    class Modelo:
        def with_structured_output(self, schema, include_raw=True):
            class S:
                def invoke(self, messages):
                    return {
                        "parsed": Plano(tese="T", esboco="E"),
                        "raw": AIMessage(content="x"),
                        "parsing_error": None,
                    }

            return S()

    class Falso:
        def run(self, snap, emit):
            invoke_structured(Modelo(), Plano, ["oi"], etapa="roteiro")
            return {
                "current_items": 0, "total_items": 0,
                "gate": {"approved": True, "code": "ok", "findings": []},
            }

    monkeypatch.setattr(entrypoint, "_implementation", lambda stage: Falso())

    result = entrypoint.main(
        ["--context", str(context.resolve()), "--stage", StageName.ROTEIRO.value]
    )

    assert result == 0
    linhas = [json.loads(l) for l in capsys.readouterr().out.splitlines() if l.strip()]
    assert any(l["kind"] == "llm.call" for l in linhas)
    assert list((run_dir / "chamadas").glob("001-roteiro-*.json"))
