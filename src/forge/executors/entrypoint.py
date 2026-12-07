"""Allowlisted child-process dispatcher for Studio stages."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
from collections.abc import Callable, MutableMapping
from pathlib import Path
from typing import Any

from forge.domain.configuracao_modelos import ModeloProducao
from forge.domain.execucao import FailureClass, FailureDetail, GateFinding, GateResult, RunSnapshot, StageChildResult
from forge.domain.operacao import StageName
from forge.infrastructure.config import Settings
from forge.infrastructure.logging import get_logger
from forge.services.chamadas_modelo import RegistradorChamadas, instalar_registrador
from forge.services.codex_native import CodexUnavailableError
from forge.services.redacao import Redactor

logger = get_logger(__name__)

IMPLEMENTATIONS = {
    StageName.PREPARACAO: "forge.executors.preparacao:PreparationExecutor",
    StageName.PESQUISA: "forge.executors.pesquisa:ResearchExecutor",
    StageName.ROTEIRO: "forge.executors.roteiro:ScriptExecutor",
    StageName.PLANO_MIDIA: "forge.executors.plano_midia:MediaPlanExecutor",
    StageName.AUDIO: "forge.executors.audio:AudioExecutor",
    StageName.IMAGENS: "forge.executors.imagens:ImageExecutor",
    StageName.MONTAGEM: "forge.executors.montagem:ComposeExecutor",
    StageName.VALIDACAO: "forge.executors.validacao:ValidationExecutor",
}


def emit(*, kind: str, level: str, message: str, payload: dict) -> None:
    line = {"kind": kind, "level": level, "message": message, "payload": payload}
    print(json.dumps(line, ensure_ascii=False), flush=True)


def _absolute_context(value: str) -> Path:
    path = Path(value)
    if not path.is_absolute():
        raise argparse.ArgumentTypeError("context must be an absolute path")
    return path


def _implementation(stage: StageName) -> Any:
    target = IMPLEMENTATIONS[stage]
    module_name, class_name = target.split(":", 1)
    return getattr(importlib.import_module(module_name), class_name)()


def aplicar_modelo_no_ambiente(
    modelo: ModeloProducao | None,
    environ: MutableMapping[str, str] = os.environ,
    ler_base: Callable[[], Settings] = Settings,
) -> None:
    """Faz todo `Settings()` do filho ver o modelo da Produção escolhido na tela."""
    if modelo is None:
        return
    try:
        provider_env = ler_base().provider
    except Exception:  # noqa: BLE001 - base ilegível: trata como provider diferente
        provider_env = None
    environ["FORGE_PROVIDER"] = modelo.provider
    environ["FORGE_MODEL"] = modelo.modelo
    if provider_env != modelo.provider:
        # Vazio vence o .env (apagar a variável deixaria o arquivo valer de novo) e
        # `resolved_api_key` cai na chave do provider.
        environ["FORGE_API_KEY"] = ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="forge-stage")
    parser.add_argument("--context", required=True, type=_absolute_context)
    parser.add_argument(
        "--stage",
        required=True,
        choices=[stage.value for stage in IMPLEMENTATIONS],
    )
    args = parser.parse_args(argv)
    stage = StageName(args.stage)

    try:
        snapshot = RunSnapshot.model_validate_json(args.context.read_text(encoding="utf-8"))
        if snapshot.stage is not stage:
            raise ValueError(
                f"stage flag {stage.value!r} does not match context stage "
                f"{snapshot.stage.value!r}"
            )
        aplicar_modelo_no_ambiente(snapshot.modelo_producao)
        implementation = _implementation(stage)
        try:
            settings = Settings()
            redactor = Redactor(settings.secret_values())
            provider = settings.provider
        except Exception as error:  # noqa: BLE001 - registrar não pode impedir a etapa
            logger.warning("settings_indisponiveis_para_registro", erro=str(error))
            redactor = Redactor([])
            provider = None
        registrador = RegistradorChamadas(
            run_dir=snapshot.run_dir,
            etapa=stage.value,
            tentativa_etapa=snapshot.attempt,
            emit=emit,
            redactor=redactor,
            provider=provider,
        )
        with instalar_registrador(registrador):
            resultado = implementation.run(snapshot, emit)
        child_result = StageChildResult.model_validate(resultado)
    except CodexUnavailableError as error:
        failure = FailureDetail(
            code="codex_unavailable",
            message="Codex temporariamente indisponível após as tentativas de reconexão",
            failure_class=FailureClass.TRANSIENT,
            retriable=True,
            recommended_action="Retomar a etapa quando o Codex voltar a responder",
            adapter="codex",
            attempt=snapshot.attempt,
            services={"codex": str(error)},
        )
        child_result = StageChildResult(
            current_items=0,
            total_items=0,
            failure=failure,
            gate=GateResult(
                approved=False,
                code=failure.code,
                findings=[GateFinding(code=failure.code, message=failure.message)],
            ),
        )
    except Exception as error:  # noqa: BLE001 - child reports diagnostics on stderr
        print(f"stage executor failed: {error}", file=sys.stderr)
        return 1
    emit(
        kind="stage.result",
        level="info",
        message="Etapa concluída",
        payload=child_result.model_dump(mode="json"),
    )
    return 0


if __name__ == "__main__":
    # O log vai para stderr: o stdout DESTE processo é o canal do protocolo
    # JSONL lido pelo pai, e qualquer linha não-JSON ali derruba a etapa.
    # A configuração vive no guard de módulo, e não em `main()`, porque os
    # testes chamam `main()` no próprio processo do pytest — reconfigurar o
    # structlog global ali vazaria para o resto da sessão.
    from forge.infrastructure.logging import setup_child_logging

    setup_child_logging()
    raise SystemExit(main())


__all__ = ["IMPLEMENTATIONS", "emit", "main"]
