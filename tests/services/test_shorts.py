"""Serviço de propostas de Short: lote, falhas e snapshot do derivado."""
import pytest

from forge.agents import propostas_short
from forge.agents.research import PassageEvidence, ResearchBundle
from forge.domain.models import Roteiro, Secao
from forge.domain.operacao import Run, Video
from forge.domain.shorts import PropostaShort, PropostasShortDraft, TrechoBase
from forge.infrastructure.config import Settings
from forge.repositories.connection import Database
from forge.repositories.migrations import migrate
from forge.repositories.shorts import ShortsRepository
from forge.services.persistencia import gravar_modelo
from forge.services.shorts import elegivel, gerar_lote, sha_roteiro, snapshot_do_short

CAMINHO = "4363/ch2/p7"
FRASES = [f"Frase numero {i} do trecho {i} com palavras suficientes para ancorar." for i in range(1, 9)]
AGORA = "2026-01-01T00:00:00Z"


def _proposta(i: int, fonte: str = CAMINHO) -> PropostaShort:
    return PropostaShort(
        gancho=f"Gancho {i}?", ideia=f"ideia {i}",
        trecho_base=TrechoBase(secao="Gancho", trecho=FRASES[i]), fontes=[fonte],
    )


@pytest.fixture
def run_longo_no_disco(tmp_path):
    video = tmp_path / "run" / "video"
    video.mkdir(parents=True)
    gravar_modelo(video / "roteiro.json", Roteiro(
        tema="t", tese="tese", secoes=[Secao(nome="Gancho", conteudo=" ".join(FRASES))]))
    gravar_modelo(video / "research.json", ResearchBundle(
        brief="brief", fontes=[], raw_markdown="",
        passages=[PassageEvidence(path=CAMINHO, title="Livro", authors=["A"], text="texto")],
        passage_count=1, canonical_paths=[CAMINHO]))
    return tmp_path / "run"


@pytest.fixture
def repo(tmp_path):
    db = Database(tmp_path / "forge.db")
    migrate(db)
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO videos (id, tema, created_at, updated_at) VALUES ('v','T','x','x')")
        conn.execute(
            "INSERT INTO runs (id, video_id, status, priority, queue_position, "
            "config_snapshot_json, workflow_version, git_commit, created_at) "
            "VALUES ('r1', 'v', 'completed', 50, 1, '{}', 1, 'g', 'x')")
    return ShortsRepository(db)


@pytest.fixture
def fake_model(monkeypatch):
    def montar(*respostas):
        fila = list(respostas)

        def fake(model, schema, messages, **kwargs):
            return PropostasShortDraft(propostas=fila.pop(0))

        monkeypatch.setattr(propostas_short, "invoke_structured", fake)
    return montar


def _gerar(repo, run_dir):
    lote = repo.reservar_lote("r1", sha_roteiro(run_dir))
    gerar_lote(repo, lote, run_dir, Settings(_env_file=None), modelo=lambda: object())
    return repo.listar("r1")[0]


def test_gerar_lote_grava_propostas(fake_model, run_longo_no_disco, repo):
    fake_model([_proposta(i) for i in range(5)])
    view = _gerar(repo, run_longo_no_disco)
    assert view.status == "pronto" and len(view.propostas) == 5


def test_gerar_lote_sem_validas_falha_com_descartes(fake_model, run_longo_no_disco, repo):
    ruins = [_proposta(i, "9/x/y") for i in range(5)]
    fake_model(ruins, ruins)
    view = _gerar(repo, run_longo_no_disco)
    assert view.status == "falhou" and "fonte_inexistente" in view.erro
    assert view.descartes and view.propostas == []


def test_gerar_lote_erro_de_modelo_vira_geracao_indisponivel(monkeypatch, run_longo_no_disco, repo):
    def quebra(*a, **k):
        raise RuntimeError("fora do ar")

    monkeypatch.setattr(propostas_short, "invoke_structured", quebra)
    view = _gerar(repo, run_longo_no_disco)
    assert view.status == "falhou" and view.erro == "geracao_indisponivel"


def _run(snapshot, status="completed"):
    return Run(
        id="r1", video_id="v", status=status, priority=50, queue_position=1,
        config_snapshot=snapshot, workflow_version=1, git_commit="g", created_at=AGORA,
    )


def test_snapshot_do_short_herda_fluxo():
    longo = _run({"preset": "p", "fluxo_geracao": {"id": "comentarios"}})
    video = Video(id="v", tema="Tema", created_at=AGORA, updated_at=AGORA)
    snap = snapshot_do_short(longo, video, _proposta(0))
    assert snap["fluxo_geracao"]["id"] == "comentarios" and snap["formato"] == "short"
    assert snap["origem_run_id"] == "r1" and snap["origem_tema"] == "Tema"
    assert snap["proposta_short"]["ideia"] == "ideia 0" and snap["preset"] == "p"


def test_elegivel():
    assert elegivel(_run({"preset": "p"}))
    assert not elegivel(_run({"preset": "p", "formato": "short"}))
    assert not elegivel(_run({"preset": "p"}, status="running"))


def test_gerar_lote_com_roteiro_alterado_falha_roteiro_mudou(fake_model, run_longo_no_disco, repo):
    fake_model([_proposta(i) for i in range(5)])
    lote = repo.reservar_lote("r1", "sha-de-antes")
    gerar_lote(
        repo, lote, run_longo_no_disco, Settings(_env_file=None),
        modelo=lambda: object(), sha_esperado="sha-de-antes",
    )
    view = repo.listar("r1")[0]
    assert view.status == "falhou" and view.erro == "roteiro_mudou" and view.propostas == []


def test_gerar_lote_com_sha_igual_segue(fake_model, run_longo_no_disco, repo):
    fake_model([_proposta(i) for i in range(5)])
    sha = sha_roteiro(run_longo_no_disco)
    lote = repo.reservar_lote("r1", sha)
    gerar_lote(
        repo, lote, run_longo_no_disco, Settings(_env_file=None),
        modelo=lambda: object(), sha_esperado=sha,
    )
    assert repo.listar("r1")[0].status == "pronto"


@pytest.mark.parametrize("fluxo", [None, "fluxo"])
def test_snapshot_do_short_passa_pela_preparacao(tmp_path, fluxo):
    """A lista de chaves do derivado em `_snapshot_input` acompanha `snapshot_do_short`."""
    from forge.domain.execucao import RunSnapshot
    from forge.domain.fluxo_geracao import FLUXOS_INICIAIS
    from forge.domain.operacao import StageName
    from forge.executors.preparacao import PreparationExecutor

    config = {"preset": "local-recomendado-v1"}
    if fluxo:
        config["fluxo_geracao"] = FLUXOS_INICIAIS[0].model_dump(mode="json")
    longo = _run(config)
    video = Video(id="v", tema="Tema", created_at=AGORA, updated_at=AGORA)
    snap = snapshot_do_short(longo, video, _proposta(0))
    raiz = tmp_path / "runs"
    contexto = RunSnapshot(
        run_id="r2", video_id="v", tema="Ideia", tese=None, stage=StageName.PREPARACAO,
        attempt=1, output_root=raiz, run_dir=raiz / "r2", config_snapshot=snap,
        artifacts=[], work_items=[],
    )
    entrada = PreparationExecutor()._snapshot_input(contexto)
    assert entrada.formato == "short"
