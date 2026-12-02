"""Executor de imagens: um beat por item, arquivo dentro da run, gate 100%.

O prompt visual de cada beat já vem escrito pelo plano de mídia. O cliente de
imagem é injetável: ComfyUI local ou geração nativa pelo Codex remoto.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path
from time import monotonic
from typing import Any

from forge.domain.execucao import (
    ArtifactOutput,
    FailureClass,
    FailureDetail,
    GateFinding,
    GateResult,
    RunSnapshot,
    StageChildResult,
    StageExecutionResult,
    StagePlan,
    WorkItemPlan,
)
from forge.domain.edicao import beat_efetivo
from forge.domain.embalagem import Embalagem
from forge.domain.formato import PerfilFormato
from forge.domain.midia import PlanoMidia
from forge.domain.operacao import Artifact, ItemStatus, StageName
from forge.executors.abertura import artefato_aprovado, copiar_arquivo
from forge.executors.base import StageImplementation
from forge.executors.comfy import ComfyClient
from forge.executors.estilo_visual import COSMOS_INTERIOR, preset_visual
from forge.gpu.liberadores import montar_broker
from forge.infrastructure.config import Settings
from forge.services.catalogo import verified_artifact_file
from forge.services.codex import CodexUsageLimitError
from forge.infrastructure.logging import get_logger
from forge.services.persistencia import carregar_modelo
from forge.services.thumbnail import ALTURA as THUMB_ALTURA
from forge.services.thumbnail import LARGURA as THUMB_LARGURA
from forge.services.thumbnail import compor_thumbnail
from forge.services.worker import EventSink

logger = get_logger(__name__)

GENERATION_FAILED = "image_generation_failed"
THUMBNAIL_KIND = "thumbnail.jpg"
THUMBNAIL_AUSENTE = "thumbnail_ausente"


class ImageExecutor(StageImplementation):
    def __init__(
        self,
        *,
        client: Any | None = None,
        settings: Settings | None = None,
        broker: Any | None = None,
    ) -> None:
        self.settings = settings or Settings()
        self._injetado = client is not None
        self.client = client if client is not None else self._montar_cliente(self.settings)
        self._por_formato: dict[str, Any] = {}
        self.broker = broker

    def _montar_cliente(self, settings: Settings) -> Any:
        if settings.image_provider == "codex":
            if settings.codex_transport == "native":
                from forge.executors.codex_native_images import NativeCodexImageClient
                return NativeCodexImageClient(settings)
            from forge.executors.codex_images import CodexImageClient
            return CodexImageClient(settings)
        return ComfyClient(settings)

    def _cliente(self, perfil: PerfilFormato) -> Any:
        """Cliente do formato: o injetado, o das settings, ou um com as dimensões do perfil."""
        if self._injetado or not perfil.sobrescreve_settings:
            return self.client
        if perfil.formato not in self._por_formato:
            self._por_formato[perfil.formato] = self._montar_cliente(perfil.aplicar(self.settings))
        return self._por_formato[perfil.formato]

    # ------------------------------------------------------------------
    # Plano
    # ------------------------------------------------------------------

    def prepare(self, context: RunSnapshot) -> StagePlan:
        if context.stage is not StageName.IMAGENS:
            raise ValueError("context stage does not match image executor")
        media = carregar_modelo(context.run_dir / "video" / "midia.json", PlanoMidia)
        cliente = self._cliente(context.perfil)
        preset = preset_visual(context.perfil)
        semente_run = self._semente_run(context)
        items: list[WorkItemPlan] = []
        for beat in media.beats:
            prompt, semente = beat_efetivo(beat, context.config_snapshot, semente_run)
            items.append(
                WorkItemPlan(
                    item_key=beat.id,
                    input={"beat": beat.model_dump(mode="json"), "prompt": prompt, "seed": semente},
                    input_hash=hashlib.sha256(
                        (beat.id + cliente.cache_key(prompt, semente, preset, [])).encode("utf-8")
                    ).hexdigest(),
                )
            )
        # A thumbnail não é item do plano — o gate dos beats é 100% e ela é
        # acabamento —, mas entra no hash da etapa: embalagem refeita com outro
        # texto precisa invalidar o resultado reaproveitado.
        partes = [item.input_hash for item in items]
        proposta = self._thumbnail_proposta(context)
        if proposta is not None:
            partes.append(f"thumbnail|{proposta[0]}|{proposta[1]}|{self.settings.fonte_thumbnail}")
        return StagePlan(
            stage=StageName.IMAGENS,
            input_hash=hashlib.sha256(json.dumps(partes).encode("utf-8")).hexdigest(),
            items=items,
        )

    def _semente_run(self, context: RunSnapshot) -> int:
        """Semente da run: a do snapshot, ou a das settings quando ausente."""
        valor = context.config_snapshot.get("image_seed")
        return int(self.settings.image_seed if valor is None else valor)

    def _thumbnail_proposta(self, context: RunSnapshot) -> tuple[str, str] | None:
        """(prompt, texto) da embalagem; None em run sem embalagem legível."""
        if not context.perfil.thumbnail:
            return None
        caminho = context.run_dir / "video" / "embalagem.json"
        if not caminho.is_file():
            return None
        try:
            embalagem = carregar_modelo(caminho, Embalagem)
        except Exception as error:  # noqa: BLE001 - embalagem ruim não derruba imagens
            logger.warning("Embalagem ilegível para a thumbnail", error=str(error))
            return None
        if embalagem.thumbnail is None:
            return None
        prompt = embalagem.thumbnail.prompt.strip()
        if not prompt:
            return None
        return prompt, embalagem.thumbnail.texto.strip()

    # ------------------------------------------------------------------
    # Execução
    # ------------------------------------------------------------------

    def execute(
        self, context: RunSnapshot, plan: StagePlan, emit: EventSink
    ) -> StageExecutionResult:
        output_dir = context.run_dir / "video" / "images"
        output_dir.mkdir(parents=True, exist_ok=True)
        seed = self._semente_run(context)

        cliente = self._cliente(context.perfil)
        artifacts: list[ArtifactOutput] = []
        failures: list[tuple[str, str]] = []
        failure: FailureDetail | None = None
        completed = {
            (item.item_key, item.input_hash): item.id
            for item in context.work_items
            if item.status is ItemStatus.SUCCEEDED
        }
        catalogued: dict[str, list[Artifact]] = defaultdict(list)
        for artifact in reversed(context.artifacts):
            if artifact.is_current and artifact.kind == "image.png" and artifact.work_item_id:
                catalogued[artifact.work_item_id].append(artifact)

        for item in plan.items:
            completed_id = completed.get((item.item_key, item.input_hash))
            if completed_id is not None:
                existing = next(
                    (artifact for artifact in catalogued[completed_id]
                     if verified_artifact_file(context.run_dir, artifact) is not None),
                    None,
                )
                if existing is None:
                    failure = FailureDetail(
                        code="image_checkpoint_invalid",
                        message=f"Imagem concluída ausente ou modificada: {item.item_key}",
                        failure_class=FailureClass.ITEM,
                        retriable=True,
                        recommended_action="Iniciar nova tentativa da etapa Imagens",
                        adapter="imagens",
                        attempt=context.attempt,
                        item_key=item.item_key,
                    )
                    break
                artifacts.append(ArtifactOutput(
                    item_key=item.item_key,
                    kind=existing.kind,
                    relative_path=existing.relative_path,
                    mime_type=existing.mime_type,
                    metadata=existing.metadata,
                ))
                continue

            prompt = str(item.input["prompt"])
            semente = int(item.input["seed"])
            emit(
                kind="item.started",
                level="info",
                message="Imagem iniciada",
                payload={"item_key": item.item_key, "duration_ms": 0},
            )
            started = monotonic()
            destino = output_dir / f"{item.item_key}.png"
            aprovado = artefato_aprovado(
                context, "abertura.imagem", item=item.item_key, input_hash=item.input_hash,
                image_provider=self.settings.image_provider,
            )
            try:
                if aprovado is not None:
                    copiar_arquivo(aprovado[0], destino)
                    generated = destino
                else:
                    generated = self._generate(context, prompt, semente, destino)
            except Exception as error:  # noqa: BLE001 - o item falho não derruba o lote
                elapsed = round((monotonic() - started) * 1000)
                detail = str(error) or type(error).__name__
                quota_exhausted = isinstance(error, CodexUsageLimitError)
                emit(
                    kind="item.failed",
                    level="error",
                    message=detail,
                    payload={
                        "item_key": item.item_key,
                        "failure_code": "codex_usage_limit" if quota_exhausted else GENERATION_FAILED,
                        "failure_message": detail,
                        "duration_ms": elapsed,
                    },
                )
                failures.append((item.item_key, detail))
                if quota_exhausted:
                    failure = FailureDetail(
                        code="codex_usage_limit",
                        message=detail,
                        failure_class=FailureClass.CAPACITY,
                        retriable=False,
                        recommended_action=(
                            "Aguardar renovação da cota Codex ou verificar créditos em "
                            "https://chatgpt.com/codex/settings/usage; depois retomar a etapa"
                        ),
                        adapter="imagens",
                        attempt=context.attempt,
                        item_key=item.item_key,
                        services={"failed": [key for key, _ in failures]},
                    )
                    break
                continue

            elapsed = round((monotonic() - started) * 1000)
            relative = Path(generated).resolve().relative_to(
                context.run_dir.resolve()
            ).as_posix()
            output = ArtifactOutput(
                item_key=item.item_key,
                kind="image.png",
                relative_path=relative,
                mime_type="image/png",
                metadata={
                    "prompt": prompt,
                    "seed": semente,
                    "preset": COSMOS_INTERIOR.name,
                    "cache_key": cliente.cache_key(
                        prompt, semente, preset_visual(context.perfil), []
                    ),
                    "image_provider": self.settings.image_provider,
                    **(
                        aprovado[1] if aprovado is not None else
                        cliente.artifact_metadata(destino) if hasattr(cliente, "artifact_metadata") else {}
                    ),
                    "source": "abertura_aprovada" if aprovado is not None else "generated",
                },
            )
            emit(
                kind="artifact.created",
                level="info",
                message="Imagem criada",
                payload=output.model_dump(mode="json"),
            )
            emit(
                kind="item.succeeded",
                level="info",
                message="Beat concluído",
                payload={"item_key": item.item_key, "duration_ms": elapsed},
            )
            artifacts.append(output)

        failure = failure or (
            FailureDetail(
                code=GENERATION_FAILED,
                message=f"Beats sem imagem: {', '.join(key for key, _ in failures)}",
                failure_class=FailureClass.ITEM,
                retriable=True,
                recommended_action=(
                    "Verificar Codex CLI e sessão ChatGPT; repetir a etapa"
                    if self.settings.image_provider == "codex"
                    else "Verificar o ComfyUI (VRAM, checkpoint) e repetir a etapa"
                ),
                adapter="imagens",
                attempt=context.attempt,
                item_key=failures[0][0],
                services={"failed": [key for key, _ in failures]},
            )
            if failures
            else None
        )

        beats = len(artifacts)
        if failure is None:
            thumbnail = self._thumbnail(context, seed, emit)
            if thumbnail is not None:
                artifacts.append(thumbnail)

        return StageExecutionResult(
            current_items=beats,
            total_items=len(plan.items),
            artifacts=artifacts,
            failure=failure,
        )

    def _thumbnail(self, context: RunSnapshot, seed: int, emit: EventSink) -> ArtifactOutput | None:
        """Gera a base e compõe a thumbnail; qualquer erro vira aviso.

        Só roda com todos os beats prontos: etapa que vai falhar de qualquer
        jeito não gasta cota com acabamento. A base leva o hash do prompt no
        nome, então repetir a etapa não gera de novo a mesma imagem — só a
        composição, que é local e barata, é refeita.
        """
        proposta = self._thumbnail_proposta(context)
        if proposta is None:
            return None
        prompt, texto = proposta
        video_dir = context.run_dir / "video"
        marca = hashlib.sha256(f"{prompt}|{seed}".encode("utf-8")).hexdigest()[:12]
        base = video_dir / "thumbnail" / f"base-{marca}.png"
        saida = video_dir / "thumbnail.jpg"
        aprovado = artefato_aprovado(
            context, "abertura.thumbnail", prompt=prompt, texto=texto,
            image_provider=self.settings.image_provider,
        )
        if aprovado is not None:
            copiar_arquivo(aprovado[0], saida)
            output = ArtifactOutput(
                kind=THUMBNAIL_KIND, relative_path="video/thumbnail.jpg",
                mime_type="image/jpeg", metadata=aprovado[1],
            )
            emit(kind="artifact.created", level="info", message="Thumbnail aprovada reutilizada",
                 payload=output.model_dump(mode="json"))
            return output
        try:
            if not base.is_file():
                base.parent.mkdir(parents=True, exist_ok=True)
                self._generate(context, prompt, seed, base)
            info = compor_thumbnail(base, texto, saida, fonte=self.settings.fonte_thumbnail)
        except Exception as error:  # noqa: BLE001 - thumbnail nunca derruba a etapa
            logger.warning("Thumbnail não gerada", error=str(error) or type(error).__name__)
            emit(
                kind="stage.progress",
                level="warning",
                message="Thumbnail não gerada",
                payload={"error": str(error) or type(error).__name__},
            )
            return None
        output = ArtifactOutput(
            item_key=None,
            kind=THUMBNAIL_KIND,
            relative_path=saida.relative_to(context.run_dir).as_posix(),
            mime_type="image/jpeg",
            metadata={
                "prompt": prompt,
                "texto": texto,
                "com_texto": info.com_texto,
                "bytes": info.bytes,
                "image_provider": self.settings.image_provider,
            },
        )
        emit(
            kind="artifact.created",
            level="info",
            message="Thumbnail criada",
            payload=output.model_dump(mode="json"),
        )
        return output

    def _generate(self, context: RunSnapshot, prompt: str, seed: int, destino: Path) -> Path:
        """Geração sob o slot de GPU — troca de residente acontece por fase."""
        cliente = self._cliente(context.perfil)
        extras: dict[str, Any] = {}
        preset = preset_visual(context.perfil)
        if preset is not COSMOS_INTERIOR and isinstance(cliente, ComfyClient):
            extras["preset"] = preset
        if self.settings.image_provider == "codex":
            return cliente.generate(prompt, seed=seed, dest=destino)
        with self._broker().exclusivo("imagem"):
            return cliente.generate(prompt, seed=seed, dest=destino, **extras)

    def _broker(self) -> Any:
        if self.broker is None:
            self.broker = montar_broker(self.settings)
        return self.broker

    # ------------------------------------------------------------------
    # Gate
    # ------------------------------------------------------------------

    def validate(
        self, context: RunSnapshot, plan: StagePlan, result: StageExecutionResult
    ) -> GateResult:
        findings: list[GateFinding] = []
        esperados = {item.item_key for item in plan.items}
        imagens = [a for a in result.artifacts if a.kind != THUMBNAIL_KIND]
        thumbnails = [a for a in result.artifacts if a.kind == THUMBNAIL_KIND]
        obtidos = {artifact.item_key for artifact in imagens}

        for faltando in sorted(esperados - obtidos):
            findings.append(
                GateFinding(
                    code="images_incomplete",
                    message=f"Beat sem imagem: {faltando}",
                    item_key=faltando,
                )
            )
        for extra in sorted(obtidos - esperados):
            findings.append(
                GateFinding(
                    code="images_unexpected",
                    message=f"Imagem sem beat correspondente: {extra}",
                    item_key=extra,
                )
            )

        for artifact in imagens:
            findings.extend(self._inspect(context, artifact))

        metrics = {
            "current_items": len(imagens),
            "total_items": len(plan.items),
            "thumbnail": bool(thumbnails),
        }
        if findings:
            return GateResult(
                approved=False,
                code="images_gate_failed",
                findings=findings,
                metrics=metrics,
            )
        avisos: list[GateFinding] = []
        if not thumbnails and self._thumbnail_proposta(context) is not None:
            # Aviso, não reprovação: o vídeo não depende da thumbnail, e a aba
            # de publicação mostra a ausência.
            avisos.append(
                GateFinding(
                    code=THUMBNAIL_AUSENTE,
                    message="Thumbnail não gerada; repita a etapa ou crie a capa à mão",
                )
            )
        elif thumbnails:
            avisos.extend(self._inspect_thumbnail(context, thumbnails[0]))
        return GateResult(
            approved=True, code="images_approved", findings=avisos, metrics=metrics
        )

    def _inspect_thumbnail(self, context: RunSnapshot, artifact: ArtifactOutput) -> list[GateFinding]:
        caminho = context.run_dir / artifact.relative_path
        try:
            from PIL import Image

            with Image.open(str(caminho)) as imagem:
                tamanho = imagem.size
        except Exception as error:  # noqa: BLE001
            return [GateFinding(code=THUMBNAIL_AUSENTE, message=f"Thumbnail ilegível: {error}")]
        if tamanho != (THUMB_LARGURA, THUMB_ALTURA):
            return [
                GateFinding(
                    code="thumbnail_resolucao",
                    message=f"Thumbnail fora de {THUMB_LARGURA}x{THUMB_ALTURA}: {tamanho}",
                )
            ]
        return []

    def _inspect(self, context: RunSnapshot, artifact: ArtifactOutput) -> list[GateFinding]:
        caminho = context.run_dir / artifact.relative_path
        if not caminho.is_file():
            return [
                GateFinding(
                    code="image_unreadable",
                    message=f"Imagem ausente no disco: {artifact.relative_path}",
                    item_key=artifact.item_key,
                )
            ]
        try:
            from PIL import Image

            with Image.open(str(caminho)) as imagem:
                tamanho = imagem.size
        except Exception as error:  # noqa: BLE001 - arquivo ilegível é finding
            return [
                GateFinding(
                    code="image_unreadable",
                    message=f"Imagem não legível: {error}",
                    item_key=artifact.item_key,
                )
            ]

        dimensoes = context.perfil.aplicar(self.settings)
        esperado = (dimensoes.image_width, dimensoes.image_height)
        if tamanho != esperado:
            return [
                GateFinding(
                    code="image_resolution",
                    message=f"Resolução incorreta: {tamanho}",
                    item_key=artifact.item_key,
                    details={"expected": list(esperado), "actual": list(tamanho)},
                )
            ]
        return []

    def run(self, context: RunSnapshot, emit: EventSink) -> StageChildResult:
        plan = self.prepare(context)
        for item in plan.items:
            emit(
                kind="item.planned",
                level="info",
                message="Beat planejado",
                # `stage` e `kind` são o contrato do projetor de eventos: um
                # `kind` divergente é recusado como protocolo inválido.
                payload={**item.model_dump(mode="json"), "kind": "imagem", "stage": "imagens"},
            )
        execution = self.execute(context, plan, emit)
        gate = self.validate(context, plan, execution)
        return StageChildResult(**execution.model_dump(), gate=gate)


__all__ = ["ImageExecutor"]
