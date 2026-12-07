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


def test_ambiente_do_filho_ve_o_modelo():
    from forge.domain.configuracao_modelos import ModeloProducao
    from forge.infrastructure.config import Settings

    env = {"FORGE_MODEL": "gpt-6.1-sol"}
    entrypoint.aplicar_modelo_no_ambiente(
        ModeloProducao(provider="claude", modelo="claude-opus-5-5"), env, lambda: Settings(_env_file=None)
    )
    assert env["FORGE_PROVIDER"] == "claude" and env["FORGE_MODEL"] == "claude-opus-5-5"


def test_sem_modelo_nao_mexe_no_ambiente():
    env = {"FORGE_MODEL": "x"}
    entrypoint.aplicar_modelo_no_ambiente(None, env)
    assert env == {"FORGE_MODEL": "x"}


def test_mesmo_provider_preserva_chave_generica():
    from forge.domain.configuracao_modelos import ModeloProducao
    from forge.infrastructure.config import Settings

    env = {"FORGE_API_KEY": "sk-x"}
    entrypoint.aplicar_modelo_no_ambiente(
        ModeloProducao(provider="openai", modelo="m"), env, lambda: Settings(_env_file=None, provider="openai")
    )
    assert env["FORGE_API_KEY"] == "sk-x"


def test_provider_diferente_zera_chave_generica():
    from forge.domain.configuracao_modelos import ModeloProducao
    from forge.infrastructure.config import Settings

    env = {"FORGE_API_KEY": "sk-x"}
    entrypoint.aplicar_modelo_no_ambiente(
        ModeloProducao(provider="anthropic", modelo="m"), env, lambda: Settings(_env_file=None, provider="openai")
    )
    assert env["FORGE_API_KEY"] == ""


def test_todo_settings_do_filho_ve_o_modelo_e_nao_herda_chave_do_env(tmp_path, monkeypatch):
    from forge.domain.configuracao_modelos import ModeloProducao
    from forge.infrastructure.config import Settings

    arquivo = tmp_path / ".env"
    arquivo.write_text("FORGE_API_KEY=sk-x"+chr(10)+"FORGE_PROVIDER=openai"+chr(10)+"FORGE_MODEL=gpt-6.1-sol"+chr(10), encoding="utf-8")
    # setenv antes de delenv: o monkeypatch grava a ausência original e a restaura no fim.
    for nome in ("FORGE_API_KEY", "FORGE_PROVIDER", "FORGE_MODEL"):
        monkeypatch.setenv(nome, "x")
        monkeypatch.delenv(nome)
    entrypoint.aplicar_modelo_no_ambiente(
        ModeloProducao(provider="anthropic", modelo="claude-opus-5-5"),
        ler_base=lambda: Settings(_env_file=arquivo),
    )
    s = Settings(_env_file=arquivo)
    assert s.provider == "anthropic"
    assert s.resolved_model == "claude-opus-5-5"
    assert not s.api_key


def test_base_ilegivel_conta_como_provider_diferente():
    from forge.domain.configuracao_modelos import ModeloProducao

    def quebra():
        raise ValueError("x")

    env = {"FORGE_API_KEY": "sk-x"}
    entrypoint.aplicar_modelo_no_ambiente(ModeloProducao(provider="claude", modelo="m"), env, quebra)
    assert env["FORGE_API_KEY"] == ""


def test_contexto_antigo_sem_campo_valida(tmp_path):
    snap = RunSnapshot(
        run_id="r", video_id="v", tema="t", tese=None, stage=StageName.ROTEIRO, attempt=1,
        output_root=tmp_path, run_dir=tmp_path / "r", config_snapshot={}, artifacts=[], work_items=[],
    )
    bruto = snap.model_dump_json(exclude={"modelo_producao"})
    assert RunSnapshot.model_validate_json(bruto).modelo_producao is None
