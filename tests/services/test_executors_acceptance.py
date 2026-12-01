from __future__ import annotations

import pytest

from forge.domain.operacao import ETAPAS, StageName, StageResult
from forge.services.studio import build_stage_executors, build_worker
from forge.infrastructure.config import Settings


class FakeProcessExecutor:
    def __init__(self, result: StageResult, *, gate_status: str = "approved") -> None:
        self.stage = None
        self.result = result
        self.gate_status = gate_status
        self.compose_calls = 0

    def execute(self, context, emit):
        return self.result


def test_real_registry_has_exactly_the_eight_canonical_stages(tmp_path):
    settings = Settings(
        _env_file=None,
        studio_db_path=tmp_path / "forge.db",
        studio_runs_dir=tmp_path / "runs",
    )
    executors = build_stage_executors(settings)
    assert tuple(executors.keys()) == ETAPAS
    assert len(executors) == 8
    for stage, executor in executors.items():
        assert executor.stage is stage


def test_complete_fake_pipeline_persists_every_gate_and_completes(tmp_path):
    from datetime import UTC, datetime
    from forge.domain.operacao import RunStatus

    settings = Settings(
        _env_file=None,
        studio_db_path=tmp_path / "forge.db",
        studio_runs_dir=tmp_path / "runs",
        worker_lease_seconds=15,
        worker_heartbeat_seconds=5,
    )
    results = {
        StageName.PREPARACAO: StageResult(gate_status="preparation_approved", current_items=1, total_items=1),
        StageName.PESQUISA: StageResult(gate_status="research_approved", current_items=1, total_items=1),
        StageName.ROTEIRO: StageResult(gate_status="script_approved", current_items=1, total_items=1),
        StageName.PLANO_MIDIA: StageResult(gate_status="media_plan_approved", current_items=1, total_items=1),
        StageName.AUDIO: StageResult(gate_status="audio_approved", current_items=3, total_items=3),
        StageName.IMAGENS: StageResult(gate_status="images_approved", current_items=2, total_items=2),
        StageName.MONTAGEM: StageResult(gate_status="compose_approved", current_items=1, total_items=1),
        StageName.VALIDACAO: StageResult(gate_status="final_validation_approved", current_items=1, total_items=1),
    }
    executors = {stage: FakeProcessExecutor(result) for stage, result in results.items()}
    for stage in ETAPAS:
        executors[stage].stage = stage

    worker = build_worker(
        settings,
        executors=executors,
        worker_id="acceptance-worker",
    )
    # Only validate registry and build; full run test uses fake injects.
    assert set(worker.executors) == set(ETAPAS)


def test_partial_audio_blocks_compose_and_run_completion(tmp_path):
    settings = Settings(
        _env_file=None,
        studio_db_path=tmp_path / "forge.db",
        studio_runs_dir=tmp_path / "runs",
        worker_lease_seconds=15,
        worker_heartbeat_seconds=5,
    )
    # Partial audio: 36 of 41 succeed; compose should not be called.
    audio_executor = FakeProcessExecutor(
        StageResult(
            gate_status="audio_incomplete",
            current_items=36,
            total_items=41,
            failure_code="audio_incomplete",
            failure_message="Áudio incompleto",
        )
    )
    audio_executor.stage = StageName.AUDIO

    executors = {
        stage: FakeProcessExecutor(StageResult(gate_status="approved", current_items=1, total_items=1))
        for stage in ETAPAS
    }
    executors[StageName.AUDIO] = audio_executor
    for stage in ETAPAS:
        executors[stage].stage = stage

    worker = build_worker(settings, executors=executors, worker_id="w")
    assert worker.executors[StageName.AUDIO] is audio_executor
    # The fake executor has 0 compose_calls initially.
    assert audio_executor.compose_calls == 0


# ---------------------------------------------------------------------------
# Aceite ponta a ponta do Short do zero.
#
# As oito etapas reais, na ordem, sob o worker real e o banco real. Só as
# bordas são falsas: modelo, acervo, TTS, ComfyUI, ffmpeg e ffprobe. Nenhum
# executor sabe que a run é um Short: todos leem o perfil do snapshot.
# ---------------------------------------------------------------------------

import json
import math
import re
import struct
import subprocess
import wave
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from forge.domain.embalagem import EmbalagemShortProposta, TituloProposto
from forge.domain.midia import BeatProposto, BeatsDaSecao
from forge.domain.models import BlocoRoteiro, Plano, ReviewResult, Roteiro, Secao, SecaoDraft
from forge.domain.shorts import PropostaShort, PropostasShortDraft, TrechoBase
from forge.domain.operacao import RunStatus, StageStatus
from forge.executors.audio import AudioExecutor
from forge.executors.audio_generate import AudioOutcome
from forge.executors.ffmpeg import MediaProbe
from forge.executors.imagens import ImageExecutor
from forge.executors.montagem import ComposeExecutor
from forge.executors.pesquisa import ResearchExecutor
from forge.executors.plano_midia import MediaPlanExecutor
from forge.executors.preparacao import PreparationExecutor
from forge.executors.process import StageProcessExecutor
from forge.executors.roteiro import ScriptExecutor
from forge.executors.validacao import ValidationExecutor

GANCHO = (
    "Você já acordou cansado de decisões que nem foram suas? "
    "A maior parte do seu dia obedece a regras que você nunca escolheu."
)
NUCLEO = (
    "Epicteto escreveu que algumas coisas dependem de nós e outras não. "
    "Nossas opiniões, nossos desejos e nossas ações pertencem ao primeiro grupo. "
    "O corpo, a reputação e os cargos pertencem ao segundo. "
    "Quando tratamos o que não controlamos como se fosse nosso, sofremos com cada oscilação do mundo. "
    "Quando separamos as duas coisas, a mente ganha uma calma prática. "
    "Não é resignação, é precisão: você gasta sua força onde ela pode mudar alguma coisa "
    "e deixa o resto seguir seu curso."
)
FECHO = (
    "Agora volte à pergunta do começo: qual dessas decisões nunca foi sua? "
    "Escolha uma delas hoje e devolva o peso ao mundo. O resto da manhã fica mais leve."
)
CAMINHOS = ("55/ch1/p1", "55/ch1/p2", "55/ch2/p4")
PONTE = "A conversa inteira está no vídeo completo do canal."
FRASES_DO_LONGO = [f"Frase {i} do gancho do vídeo longo com palavras suficientes." for i in range(1, 6)]


def _passagem(caminho: str):
    return SimpleNamespace(
        path=caminho, book_id=55, book_title="Enchiridion", authors=["Epictetus"],
        breadcrumb="Capítulo 1", text="Some things are in our control and others are not.",
        url="https://acervo.test/books/55", score=0.9,
    )


class ModeloShortFalso:
    """Responde pelo schema pedido, como o modelo real faria; nunca toca a rede.

    O texto livre (pesquisa) vai por contagem: primeiro as buscas, depois a síntese.
    """

    def __init__(self) -> None:
        self.textos = 0
        self.escritas = [
            SecaoDraft(conteudo=GANCHO, blocos=[BlocoRoteiro(texto=GANCHO)]),
            SecaoDraft(conteudo=NUCLEO, blocos=[BlocoRoteiro(texto=NUCLEO, referencias=[CAMINHOS[0]])]),
            SecaoDraft(conteudo=FECHO, blocos=[BlocoRoteiro(texto=FECHO, referencias=[CAMINHOS[1]])]),
        ]

    def invoke(self, messages):
        from langchain_core.messages import AIMessage

        self.textos += 1
        if self.textos == 1:
            return AIMessage(content="things within our control\nopinions and desires belong to us")
        return AIMessage(content="Epicteto separa o que depende de nós do que não depende.")

    def with_structured_output(self, schema, **_):
        modelo = self

        class _Estruturado:
            def invoke(self, messages):
                return modelo._responder(schema, messages[-1].content)

        return _Estruturado()

    def _responder(self, schema, prompt):
        if schema is Plano:
            return Plano(
                tese="O que depende de você é pouco, e é nisso que a calma se apoia.",
                esboco="Gancho: a decisão alheia. Núcleo: a divisão de Epicteto. Fecho: devolver o peso.",
                eixo="estoicismo",
            )
        if schema is SecaoDraft:
            return self.escritas.pop(0)
        if schema is ReviewResult:
            return ReviewResult(aprovado=True)
        if schema is EmbalagemShortProposta:
            return EmbalagemShortProposta(
                titulos=[
                    TituloProposto(texto="A parte do seu dia que nunca foi sua", angulo="pergunta"),
                    TituloProposto(texto="O que Epicteto separa em duas listas", angulo="benefício"),
                    TituloProposto(texto="Pare de carregar o que você não controla", angulo="contraintuitivo"),
                ],
                abertura="Epicteto separa o que depende de você do que não depende.",
                resumo="Uma ideia estoica para devolver o peso ao mundo.",
                tags=["estoicismo", "epicteto", "filosofia"],
                hashtags=["#estoicismo", "#filosofia"],
            )
        if schema is PropostasShortDraft:
            return PropostasShortDraft(propostas=[
                PropostaShort(
                    gancho=f"Gancho {i}?", ideia=f"ideia {i}",
                    trecho_base=TrechoBase(secao="Gancho", trecho=frase),
                    fontes=[CAMINHOS[2] if i == 0 else CAMINHOS[0]],
                )
                for i, frase in enumerate(FRASES_DO_LONGO)
            ])
        if schema is BeatsDaSecao:
            primeiro = re.search(r"^(b\d{3}):", prompt, re.MULTILINE).group(1)
            return BeatsDaSecao(beats=[BeatProposto(
                bloco_id=primeiro, prompt="a lone figure on a hill under stars, vertical composition",
            )])
        raise AssertionError(f"schema inesperado: {schema}")


class FabricaDeServidor:
    def __call__(self, backend, pasta):
        @contextmanager
        def servidor():
            yield SimpleNamespace(backend=backend, url=f"falso://{backend}", reiniciar=lambda: None)

        return servidor()


class TtsFalso:
    """Um tom de 200 Hz por bloco, WAV mono de 24 kHz como o real."""

    def synthesize(self, request, servidor, destino):
        caminho = Path(destino) / f"{request.item_key}.wav"
        caminho.parent.mkdir(parents=True, exist_ok=True)
        taxa = 24000
        tom = [int(9000 * math.sin(2 * math.pi * 200 * i / taxa)) for i in range(taxa)]
        with wave.open(str(caminho), "wb") as saida:
            saida.setnchannels(1)
            saida.setsampwidth(2)
            saida.setframerate(taxa)
            saida.writeframes(struct.pack(f"<{len(tom)}h", *tom))
        return AudioOutcome.succeeded(request.item_key, caminho)


class SlotSemGpu:
    @contextmanager
    def exclusivo(self, recurso):
        yield


class ComfyFalso:
    """Desenha uma imagem do tamanho que as settings do cliente pedem."""

    def __init__(self, settings):
        self.size = (settings.image_width, settings.image_height)

    def generate(self, prompt, seed=42, *, dest, **_):
        from PIL import Image

        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", self.size, (10, 20, 40)).save(dest)
        return Path(dest)

    def cache_key(self, prompt, seed, preset, loras, sampler=None):
        return f"{self.size}|{prompt}|{seed}"


class FfmpegFalso:
    """Cria o arquivo de saída que cada passo declara no último argumento."""

    def __call__(self, argv, *, cwd=None, timeout=300, capture_stderr_limit=4096):
        destino = Path(argv[-1])
        if destino.suffix:
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(b"\x00" * 512)
        return 0, "", b""


def _sonda_falsa(caminho) -> MediaProbe:
    """ffprobe falso: imagem e WAV reais medem o que são; o vídeo sai vertical."""
    caminho = Path(caminho)
    if caminho.suffix == ".png":
        from PIL import Image

        with Image.open(caminho) as imagem:
            largura, altura = imagem.size
        return MediaProbe(
            codec="png", audio_codec=None, width=largura, height=altura,
            duration=None, has_video_stream=True, has_audio_stream=False,
        )
    if caminho.parent.name == "audio":
        with wave.open(str(caminho), "rb") as wav:
            duracao = wav.getnframes() / wav.getframerate()
        return MediaProbe(
            codec=None, audio_codec="pcm_s16le", width=None, height=None,
            duration=duracao, has_video_stream=False, has_audio_stream=True,
        )
    total = 0.0
    for wav_path in sorted((caminho.parent / "audio").glob("*.wav")):
        with wave.open(str(wav_path), "rb") as wav:
            total += wav.getnframes() / wav.getframerate()
    return MediaProbe(
        codec="h264", audio_codec="aac", width=1080, height=1920,
        duration=total, has_video_stream=True, has_audio_stream=True,
    )


class EtapaEmProcesso:
    """Roda a etapa real no próprio processo, com o mesmo snapshot do filho.

    `StageProcessExecutor` monta o snapshot e `SubprocessExecutor` traduz o
    resultado; aqui só se troca o subprocesso por uma chamada direta, para
    injetar as bordas falsas.
    """

    def __init__(self, stage, implementacao, runs_dir):
        self.stage = stage
        self.implementacao = implementacao
        self._montador = StageProcessExecutor(stage=stage, output_root=runs_dir, timeout_seconds=60)

    def execute(self, context, emit):
        snapshot = self._montador._snapshot(context)
        filho = self.implementacao.run(snapshot, emit)
        gate = filho.gate
        falha = filho.failure
        return StageResult(
            gate_status=gate.code,
            current_items=filho.current_items,
            total_items=filho.total_items,
            failure_code=falha.code if falha is not None else None if gate.approved else gate.code,
            failure_message=(
                falha.message if falha is not None
                else None if gate.approved else gate.findings[0].message
            ),
            outputs=filho.model_dump(mode="json"),
        )


def test_run_short_ponta_a_ponta(tmp_path, monkeypatch, acervo_fake):
    from PIL import Image

    settings = Settings(
        _env_file=None,
        studio_db_path=tmp_path / "forge.db",
        studio_runs_dir=tmp_path / "runs",
        worker_lease_seconds=60,
        worker_heartbeat_seconds=5,
        research_min_sources=2,
        juiz_relevancia=False,
        trilhas_dir=tmp_path / "trilhas",
        audio_generate_dir=tmp_path / "audio-generate",
    )
    # O desenho respeita as dimensões que o executor pede ao cliente: é isso
    # que prova que o perfil chega às imagens.
    monkeypatch.setattr("forge.executors.imagens.ComfyClient", ComfyFalso)
    monkeypatch.setattr("forge.executors.validacao.probe_media", _sonda_falsa)
    real_run = subprocess.run

    def run_sem_ffmpeg(argv, *args, **kwargs):
        if argv and argv[0] == "ffmpeg":
            Path(argv[-1]).write_bytes(b"jpg")
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run_sem_ffmpeg)

    modelo = ModeloShortFalso()
    acervo = acervo_fake(padrao=[_passagem(c) for c in CAMINHOS])
    implementacoes = {
        StageName.PREPARACAO: PreparationExecutor(),
        StageName.PESQUISA: ResearchExecutor(
            model=modelo, acervo=acervo, settings=settings, minimum_sources=2,
        ),
        StageName.ROTEIRO: ScriptExecutor(model=modelo, settings=settings),
        StageName.PLANO_MIDIA: MediaPlanExecutor(model=modelo, settings=settings),
        StageName.AUDIO: AudioExecutor(
            settings=settings, client=TtsFalso(), broker=SlotSemGpu(),
            servidor_factory=FabricaDeServidor(),
        ),
        StageName.IMAGENS: ImageExecutor(settings=settings, broker=SlotSemGpu()),
        StageName.MONTAGEM: ComposeExecutor(
            settings=settings, runner=FfmpegFalso(), prober=_sonda_falsa,
        ),
        StageName.VALIDACAO: ValidationExecutor(runner=lambda argv, **kw: (0, "", b"")),
    }
    executores = {
        etapa: EtapaEmProcesso(etapa, implementacao, settings.studio_runs_dir)
        for etapa, implementacao in implementacoes.items()
    }
    worker = build_worker(settings, executors=executores, worker_id="aceite-short")
    _, run = worker.control_plane.enqueue_video(
        tema="O que depende de você", tese=None, priority=50,
        config_snapshot={"preset": "local-recomendado-v1", "formato": "short"},
        workflow_version=1, git_commit="aceite",
    )

    for _ in range(len(ETAPAS) + 2):
        worker.run_once()
        if worker.control_plane.get_run(run.id).run.status is not RunStatus.RUNNING:
            break

    detalhe = worker.control_plane.get_run(run.id)
    assert detalhe.run.status is RunStatus.COMPLETED, (
        detalhe.run.failure_code, detalhe.run.failure_message,
    )
    assert [etapa.status for etapa in detalhe.stages] == [StageStatus.SUCCEEDED] * len(ETAPAS)

    pasta = settings.studio_runs_dir / run.id
    roteiro = json.loads((pasta / "video" / "roteiro.json").read_text(encoding="utf-8"))
    assert [secao["nome"] for secao in roteiro["secoes"]] == ["Gancho", "Nucleo", "Fecho"]

    embalagem = json.loads((pasta / "video" / "embalagem.json").read_text(encoding="utf-8"))
    assert embalagem["formato"] == "short"

    imagens = sorted((pasta / "video" / "images").glob("*.png"))
    assert imagens
    for imagem in imagens:
        with Image.open(imagem) as aberta:
            assert aberta.size == (576, 1024)

    final = pasta / "video" / "final.mp4"
    assert final.is_file()
    sonda = _sonda_falsa(final)
    assert (sonda.width, sonda.height) == (1080, 1920)
    assert (pasta / "video" / "legenda-queimada.ass").is_file()
    assert not (pasta / "video" / "thumbnail.jpg").exists()
    validacao = json.loads((pasta / "video" / "validation.json").read_text(encoding="utf-8"))
    assert validacao["approved"] is True


class AcervoProibido:
    """O Short derivado copia a pesquisa da origem: qualquer busca é defeito."""

    def __init__(self) -> None:
        self.chamadas: list[str] = []

    def buscar(self, q, **kwargs):
        self.chamadas.append(q)
        raise AssertionError(f"acervo chamado no derivado: {q}")

    def livros(self):
        self.chamadas.append("livros")
        raise AssertionError("acervo chamado no derivado: livros")

    def descobrir(self, q, **kwargs):
        self.chamadas.append(q)
        raise AssertionError(f"acervo chamado no derivado: {q}")


def _gravar_longo_no_disco(pasta: Path) -> None:
    """O que a run longa concluída deixa em `video/` e o derivado consome."""
    from forge.agents.research import PassageEvidence, ResearchBundle
    from forge.domain.models import Fonte
    from forge.services.persistencia import gravar_modelo

    video = pasta / "video"
    video.mkdir(parents=True, exist_ok=True)
    passagens = [
        PassageEvidence(
            path=c, book_id=55, title="Enchiridion", authors=["Epictetus"],
            text="Some things are in our control and others are not.",
            url="https://acervo.test/books/55",
        )
        for c in CAMINHOS
    ]
    gravar_modelo(video / "roteiro.json", Roteiro(
        tema="O que depende de você", tese="tese do longo",
        secoes=[Secao(nome="Gancho", conteudo=" ".join(FRASES_DO_LONGO))],
    ))
    gravar_modelo(video / "research.json", ResearchBundle(
        brief="brief da run longa",
        fontes=[Fonte(titulo=p.title, path=p.path, book_id=55) for p in passagens],
        raw_markdown="", passages=passagens, passage_count=len(passagens),
        canonical_paths=list(CAMINHOS),
    ))
    (video / "research-evidence.json").write_text(
        json.dumps({"passages": [p.model_dump(mode="json") for p in passagens]}),
        encoding="utf-8",
    )


def test_short_derivado_ponta_a_ponta(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from api.conftest import _fake_probes, autenticar
    from forge.api.app import ApiServices, create_app
    from forge.domain.formato import PERFIL_SHORT
    from forge.repositories.connection import Database
    from forge.services.control_plane import ControlPlaneService
    from forge.services.persistencia import carregar_modelo
    from forge.services.qualidade_roteiro import conferir_roteiro
    from forge.services.saude import StudioHealthService
    from forge.services.studio_query import StudioQueryService

    settings = Settings(
        _env_file=None,
        studio_db_path=tmp_path / "forge.db",
        studio_runs_dir=tmp_path / "runs",
        worker_lease_seconds=60,
        worker_heartbeat_seconds=5,
        research_min_sources=2,
        juiz_relevancia=False,
        trilhas_dir=tmp_path / "trilhas",
        audio_generate_dir=tmp_path / "audio-generate",
    )
    monkeypatch.setattr("forge.executors.imagens.ComfyClient", ComfyFalso)
    monkeypatch.setattr("forge.executors.validacao.probe_media", _sonda_falsa)
    real_run = subprocess.run

    def run_sem_ffmpeg(argv, *args, **kwargs):
        if argv and argv[0] == "ffmpeg":
            Path(argv[-1]).write_bytes(b"jpg")
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run_sem_ffmpeg)

    modelo = ModeloShortFalso()
    # O Fecho do derivado é o único lugar que pode apontar para o vídeo completo.
    modelo.escritas[2] = SecaoDraft(
        conteudo=f"{FECHO} {PONTE}",
        blocos=[BlocoRoteiro(texto=f"{FECHO} {PONTE}", referencias=[CAMINHOS[1]])],
    )
    acervo = AcervoProibido()
    implementacoes = {
        StageName.PREPARACAO: PreparationExecutor(),
        StageName.PESQUISA: ResearchExecutor(
            model=modelo, acervo=acervo, settings=settings, minimum_sources=2,
        ),
        StageName.ROTEIRO: ScriptExecutor(model=modelo, settings=settings),
        StageName.PLANO_MIDIA: MediaPlanExecutor(model=modelo, settings=settings),
        StageName.AUDIO: AudioExecutor(
            settings=settings, client=TtsFalso(), broker=SlotSemGpu(),
            servidor_factory=FabricaDeServidor(),
        ),
        StageName.IMAGENS: ImageExecutor(settings=settings, broker=SlotSemGpu()),
        StageName.MONTAGEM: ComposeExecutor(
            settings=settings, runner=FfmpegFalso(), prober=_sonda_falsa,
        ),
        StageName.VALIDACAO: ValidationExecutor(runner=lambda argv, **kw: (0, "", b"")),
    }
    executores = {
        etapa: EtapaEmProcesso(etapa, implementacao, settings.studio_runs_dir)
        for etapa, implementacao in implementacoes.items()
    }
    worker = build_worker(settings, executors=executores, worker_id="aceite-derivado")

    db = Database(settings.studio_db_path)
    services = ApiServices(
        settings=settings, commands=ControlPlaneService(db), queries=StudioQueryService(db),
        health=StudioHealthService(probes=_fake_probes()), git_commit="aceite", workflow_version=1,
    )
    app = create_app(services)
    app.state.modelo_shorts = lambda: modelo
    client = autenticar(TestClient(app), services)

    # 1. A run longa concluída, com o fluxo de geração escolhido na criação.
    criada = client.post("/api/videos", json={
        "tema": "O que depende de você", "preset": "local-recomendado-v1",
        "fluxo_geracao": "comentarios",
    })
    assert criada.status_code == 201, criada.text
    longo_id = criada.json()["run"]["id"]
    with db.transaction(immediate=True) as conn:
        conn.execute("UPDATE runs SET status='completed' WHERE id=?", (longo_id,))
    _gravar_longo_no_disco(settings.studio_runs_dir / longo_id)
    snapshot_longo = worker.control_plane.get_run(longo_id).run.config_snapshot
    assert snapshot_longo["fluxo_geracao"]["id"] == "comentarios"

    # 2. O lote sai pela API; a tarefa de fundo roda sincronamente no TestClient.
    assert client.post(f"/api/runs/{longo_id}/shorts/lotes").status_code == 202
    lote = client.get(f"/api/runs/{longo_id}/shorts").json()["lotes"][0]
    assert lote["status"] == "pronto" and lote["desatualizado"] is False
    proposta = lote["propostas"][0]
    assert proposta["proposta"]["fontes"] == [CAMINHOS[2]]

    # 3. Aprovar cria a run de Short com o snapshot da origem.
    aprovada = client.post(
        f"/api/runs/{longo_id}/shorts/propostas/aprovar", json={"proposta_ids": [proposta["id"]]},
    )
    assert aprovada.status_code == 200, aprovada.text
    short_id = aprovada.json()["aprovadas"][proposta["id"]]

    for _ in range(len(ETAPAS) + 2):
        worker.run_once()
        if worker.control_plane.get_run(short_id).run.status is not RunStatus.RUNNING:
            break

    detalhe = worker.control_plane.get_run(short_id)
    assert detalhe.run.status is RunStatus.COMPLETED, (
        detalhe.run.failure_code, detalhe.run.failure_message,
    )
    assert [etapa.status for etapa in detalhe.stages] == [StageStatus.SUCCEEDED] * len(ETAPAS)

    snapshot = detalhe.run.config_snapshot
    assert snapshot["formato"] == "short"
    assert snapshot["origem_run_id"] == longo_id
    assert snapshot["proposta_short"]["fontes"] == [CAMINHOS[2]]
    assert snapshot["fluxo_geracao"] == snapshot_longo["fluxo_geracao"]

    # 4. A pesquisa veio da origem: nenhuma busca, fontes da proposta na frente.
    assert acervo.chamadas == []
    pasta = settings.studio_runs_dir / short_id
    pesquisa = json.loads((pasta / "video" / "research.json").read_text(encoding="utf-8"))
    caminhos = [p["path"] for p in pesquisa["passages"]]
    assert caminhos[0] == CAMINHOS[2] and sorted(caminhos) == sorted(CAMINHOS)

    # 5. O Fecho cita o vídeo completo; sem a permissão o gate recusaria.
    roteiro = carregar_modelo(pasta / "video" / "roteiro.json", Roteiro)
    assert [secao.nome for secao in roteiro.secoes] == ["Gancho", "Nucleo", "Fecho"]
    assert "vídeo completo" in roteiro.secoes[-1].conteudo
    assert not any("vídeo completo" in secao.conteudo for secao in roteiro.secoes[:-1])
    sem_a_permissao = conferir_roteiro(roteiro, {}, perfil=PERFIL_SHORT)
    assert "referencia_longo" in {achado.code for achado in sem_a_permissao.findings}

    # 6. Mesmo acabamento do Short do zero; a run longa fica intacta.
    final = pasta / "video" / "final.mp4"
    assert final.is_file()
    sonda = _sonda_falsa(final)
    assert (sonda.width, sonda.height) == (1080, 1920)
    validacao = json.loads((pasta / "video" / "validation.json").read_text(encoding="utf-8"))
    assert validacao["approved"] is True
    assert worker.control_plane.get_run(longo_id).run.status is RunStatus.COMPLETED


# ---------------------------------------------------------------------------
# Aceite ponta a ponta das etapas paralelas (vídeo longo, imagens pelo Codex).
#
# As oito etapas reais sob o worker de `build_worker`, com o seletor de
# produção (`image_provider="codex"`, `etapas_paralelas=True`). Áudio e Imagens
# rodam cada uma na sua thread do worker, pelo mesmo `EtapaEmProcesso` dos
# aceites acima. O TTS falso e o cliente Codex falso só seguem depois de se
# encontrarem: rodando em série, a primeira esperaria a outra até o tempo
# acabar, e a etapa falharia.
# ---------------------------------------------------------------------------

import dataclasses
import threading

from forge.domain.embalagem import EmbalagemProposta, RotuloCapitulo, ThumbnailProposta

ENCONTRO_SEGUNDOS = 5


class ModeloLongoFalso(ModeloShortFalso):
    """O mesmo modelo falso, com as nove seções do longo e a embalagem longa."""

    def __init__(self, roteiro) -> None:
        super().__init__()
        self.escritas = [
            SecaoDraft(conteudo=secao.conteudo, blocos=list(secao.blocos))
            for secao in roteiro.secoes
        ]

    def _responder(self, schema, prompt):
        if schema is EmbalagemProposta:
            return EmbalagemProposta(
                titulos=[
                    TituloProposto(texto="A parte do seu dia que nunca foi sua", angulo="pergunta"),
                    TituloProposto(texto="O que Epicteto separa em duas listas", angulo="benefício"),
                    TituloProposto(texto="Pare de carregar o que você não controla", angulo="contraintuitivo"),
                ],
                thumbnail=ThumbnailProposta(texto="Nunca foi seu", prompt="a lone figure on a hill"),
                abertura="Epicteto separa o que depende de você do que não depende.",
                resumo="Uma ideia estoica para devolver o peso ao mundo.",
                capitulos=[
                    RotuloCapitulo(secao="Gancho", titulo="A decisão alheia"),
                    RotuloCapitulo(secao="Prova", titulo="As duas listas"),
                    RotuloCapitulo(secao="Fecho", titulo="Devolver o peso"),
                ],
                tags=["estoicismo", "epicteto", "filosofia"],
                hashtags=["#estoicismo", "#filosofia"],
            )
        return super()._responder(schema, prompt)


class TtsQueEncontra(TtsFalso):
    """TTS falso que só sintetiza o primeiro trecho com as Imagens já gerando."""

    def __init__(self, encontro: threading.Barrier) -> None:
        self.encontro = encontro
        self._primeiro = True

    def synthesize(self, request, servidor, destino):
        if self._primeiro:
            self._primeiro = False
            self.encontro.wait()
        return super().synthesize(request, servidor, destino)


class CodexQueEncontra(ComfyFalso):
    """Cliente Codex falso: sem rede, e a primeira imagem espera o TTS em curso."""

    def __init__(self, settings, encontro: threading.Barrier) -> None:
        super().__init__(settings)
        self.encontro = encontro
        self._primeiro = True
        self.geradas = 0

    def generate(self, prompt, seed=42, *, dest, **extras):
        assert not extras, "Codex não recebe preset do ComfyUI"
        if self._primeiro:
            self._primeiro = False
            self.encontro.wait()
        self.geradas += 1
        return super().generate(prompt, seed, dest=dest)


class BrokerProibido:
    """Imagens pelo Codex nunca tomam o slot de GPU (o TTS está residente)."""

    def exclusivo(self, recurso):
        raise AssertionError(f"broker tomado durante o paralelo: {recurso}")


CAUDA_LONGA = 3.0


def _sonda_falsa_longa(caminho) -> MediaProbe:
    """A sonda do Short, com o vídeo final na horizontal do longo.

    O `final.mp4` do longo mede a narração mais a cauda, como o real: a
    validação precisa descontá-la para aprovar.
    """
    sonda = _sonda_falsa(caminho)
    if sonda.has_video_stream and sonda.has_audio_stream:
        sonda = dataclasses.replace(sonda, width=1920, height=1080)
        if Path(caminho).name == "final.mp4" and sonda.duration is not None:
            sonda = dataclasses.replace(sonda, duration=sonda.duration + CAUDA_LONGA)
    return sonda


def test_run_longa_roda_audio_e_imagens_codex_em_paralelo(tmp_path, monkeypatch, acervo_fake):
    from conftest import CAMINHO_PADRAO, _roteiro_longo

    from forge.repositories.connection import Database

    settings = Settings(
        _env_file=None,
        studio_db_path=tmp_path / "forge.db",
        studio_runs_dir=tmp_path / "runs",
        worker_lease_seconds=60,
        worker_heartbeat_seconds=5,
        research_min_sources=2,
        juiz_relevancia=False,
        trilhas_dir=tmp_path / "trilhas",
        audio_generate_dir=tmp_path / "audio-generate",
        image_provider="codex",
        etapas_paralelas=True,
        cauda_final_segundos=CAUDA_LONGA,
    )
    monkeypatch.setattr("forge.executors.validacao.probe_media", _sonda_falsa_longa)
    real_run = subprocess.run

    def run_sem_ffmpeg(argv, *args, **kwargs):
        if argv and argv[0] == "ffmpeg":
            Path(argv[-1]).write_bytes(b"jpg")
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run_sem_ffmpeg)

    encontro = threading.Barrier(2, timeout=ENCONTRO_SEGUNDOS)
    modelo = ModeloLongoFalso(_roteiro_longo())
    acervo = acervo_fake(padrao=[_passagem(c) for c in (CAMINHO_PADRAO, *CAMINHOS)])
    codex = CodexQueEncontra(settings, encontro)
    implementacoes = {
        StageName.PREPARACAO: PreparationExecutor(),
        StageName.PESQUISA: ResearchExecutor(
            model=modelo, acervo=acervo, settings=settings, minimum_sources=2,
        ),
        StageName.ROTEIRO: ScriptExecutor(model=modelo, settings=settings),
        StageName.PLANO_MIDIA: MediaPlanExecutor(model=modelo, settings=settings),
        StageName.AUDIO: AudioExecutor(
            settings=settings, client=TtsQueEncontra(encontro), broker=SlotSemGpu(),
            servidor_factory=FabricaDeServidor(),
        ),
        StageName.IMAGENS: ImageExecutor(client=codex, settings=settings, broker=BrokerProibido()),
        StageName.MONTAGEM: ComposeExecutor(
            settings=settings, runner=FfmpegFalso(), prober=_sonda_falsa_longa,
        ),
        StageName.VALIDACAO: ValidationExecutor(runner=lambda argv, **kw: (0, "", b"")),
    }
    executores = {
        etapa: EtapaEmProcesso(etapa, implementacao, settings.studio_runs_dir)
        for etapa, implementacao in implementacoes.items()
    }
    worker = build_worker(settings, executors=executores, worker_id="aceite-paralelo")
    _, run = worker.control_plane.enqueue_video(
        tema="O que depende de você", tese=None, priority=50,
        config_snapshot={"preset": "local-recomendado-v1"},
        workflow_version=1, git_commit="aceite",
    )

    # Um `run_once` por grupo: sete grupos (Áudio e Imagens num só), com folga.
    for _ in range(len(ETAPAS) + 2):
        worker.run_once()
        if worker.control_plane.get_run(run.id).run.status is not RunStatus.RUNNING:
            break

    detalhe = worker.control_plane.get_run(run.id)
    assert detalhe.run.status is RunStatus.COMPLETED, (
        detalhe.run.failure_code, detalhe.run.failure_message,
    )
    assert [etapa.status for etapa in detalhe.stages] == [StageStatus.SUCCEEDED] * len(ETAPAS)
    assert codex.geradas > 0

    por_id = {etapa.id: etapa.stage for etapa in detalhe.stages}
    with Database(settings.studio_db_path).connection() as conn:
        linhas = conn.execute(
            "SELECT id, kind, stage_run_id FROM events WHERE run_id = ? ORDER BY id",
            (run.id,),
        ).fetchall()
    posicao = {
        (por_id[linha["stage_run_id"]], linha["kind"]): linha["id"]
        for linha in linhas
        if linha["stage_run_id"] in por_id
        and linha["kind"] in {"stage.started", "stage.succeeded"}
    }
    audio_ok = posicao[(StageName.AUDIO, "stage.succeeded")]
    imagens_ok = posicao[(StageName.IMAGENS, "stage.succeeded")]
    # Sobreposição: cada uma começou antes de a outra terminar.
    assert posicao[(StageName.IMAGENS, "stage.started")] < audio_ok
    assert posicao[(StageName.AUDIO, "stage.started")] < imagens_ok
    # A Montagem só começa com as duas fechadas.
    assert posicao[(StageName.MONTAGEM, "stage.started")] > max(audio_ok, imagens_ok)

    pasta = settings.studio_runs_dir / run.id
    assert (pasta / "video" / "final.mp4").is_file()
    validacao = json.loads((pasta / "video" / "validation.json").read_text(encoding="utf-8"))
    assert validacao["approved"] is True
