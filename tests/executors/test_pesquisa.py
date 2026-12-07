from pathlib import Path
import os
from types import SimpleNamespace

import pytest

from forge.domain.execucao import FailureClass, RunSnapshot
from forge.domain.operacao import StageName
from forge.executors.pesquisa import ResearchExecutor
from forge.agents.research import ResearchBundle
from forge.domain.models import Fonte, VeredictoRelevancia
from forge.infrastructure.config import Settings
from forge.services.acervo import AcervoIndisponivel


def _snapshot(tmp_path: Path) -> RunSnapshot:
    output_root = tmp_path / "runs"
    return RunSnapshot(
        run_id="run-1",
        video_id="video-1",
        tema="A consciência",
        tese="A consciência organiza a experiência.",
        stage=StageName.PESQUISA,
        attempt=1,
        output_root=output_root,
        run_dir=output_root / "run-1",
        config_snapshot={},
        artifacts=[],
        work_items=[],
    )


class FakeModel:
    def __init__(self):
        self.responses = iter(["consciência", "brief com fontes"])

    def invoke(self, messages):
        from langchain_core.messages import AIMessage

        return AIMessage(content=next(self.responses))


def passage(path):
    return SimpleNamespace(
        path=path,
        book_id=1,
        book_title="Livro público",
        authors=["Autora"],
        breadcrumb="Capítulo 1",
        text="evidência literal",
        url="https://acervo.test/books/1",
        score=0.9,
    )


class FakeAcervo:
    def __init__(self, passages):
        self.passages = passages

    def buscar(self, query, **kwargs):
        return self.passages

    def descobrir(self, query, **kwargs):
        return []


class OfflineAcervo:
    def buscar(self, query, **kwargs):
        raise AcervoIndisponivel("offline")

    def descobrir(self, query, **kwargs):
        raise AssertionError("discover must not be used after unavailable search")


def test_research_requires_minimum_canonical_sources(tmp_path, scripted):
    events = []
    executor = ResearchExecutor(
        model=scripted(invoke_texts=["consciência", "Consciência", "brief com fontes"]),
        acervo=FakeAcervo([passage(None), passage("12/ch1/p2")]),
        minimum_sources=2,
        settings=Settings(_env_file=None, juiz_relevancia=False),
    )

    result = executor.run(
        _snapshot(tmp_path), lambda **event: events.append(event)
    )

    assert not result.gate.approved
    assert result.gate.code == "research_gate_failed"
    assert {finding.code for finding in result.gate.findings} == {
        "research_source_missing_path",
        "research_minimum_not_met",
    }


@pytest.mark.parametrize("aprovar_complemento", [True, False])
def test_research_complements_partial_evidence_before_the_gate(
    tmp_path, scripted, acervo_fake, aprovar_complemento,
):
    acervo = acervo_fake(por_query={
        "conflito entre decisão e vontade": [passage("12/ch1/p1"), passage("12/ch1/p2")],
        "pressão social sobre as decisões": [
            passage("12/ch1/p2"), passage("42/ch3/p7"),
            *(passage(f"78/ch2/p{i}") for i in range(10)),
        ],
    })
    model = scripted(
        invoke_texts=[
            "conflito entre decisão e vontade",
            "Conflito entre decisão e vontade\npressão social sobre as decisões",
            "brief consolidado",
        ],
        structured=[
            VeredictoRelevancia(relevantes=[0, 1], motivo=""),
            VeredictoRelevancia(relevantes=[0, 1] if aprovar_complemento else [], motivo=""),
        ],
    )
    context = _snapshot(tmp_path)
    executor = ResearchExecutor(
        model=model,
        acervo=acervo,
        minimum_sources=3,
        settings=Settings(_env_file=None, juiz_relevancia=True),
    )

    result = executor.run(context, lambda **event: None)

    assert result.gate.approved is aprovar_complemento
    assert acervo.chamadas == [
        "conflito entre decisão e vontade", "pressão social sobre as decisões",
    ]
    bundle = ResearchBundle.model_validate_json(
        (context.run_dir / "video" / "research.json").read_bytes()
    )
    expected = ["12/ch1/p1", "12/ch1/p2"]
    if aprovar_complemento:
        expected.append("42/ch3/p7")
    else:
        assert result.gate.findings[0].details == {"found": 2, "required": 3}
    assert bundle.canonical_paths == expected
    assert bundle.brief == "brief consolidado"


def test_research_persists_bundle_and_emits_counts_without_passage_bodies(tmp_path):
    events = []
    executor = ResearchExecutor(
        model=FakeModel(),
        acervo=FakeAcervo([passage("12/ch1/p1")]),
        minimum_sources=1,
        settings=Settings(_env_file=None, juiz_relevancia=False),
    )

    result = executor.run(
        _snapshot(tmp_path), lambda **event: events.append(event)
    )

    assert result.gate.approved
    assert (result_dir := _snapshot(tmp_path).run_dir / "video" / "research.json").is_file()
    assert (result_dir.parent.parent / "01-research.md").is_file()
    assert (result_dir.parent.parent / "01-research.raw.md").is_file()
    for event in events:
        assert "evidência literal" not in str(event["payload"])
    assert [event["payload"]["metadata"]["passage_count"] for event in events] == [1, 1, 1]


def test_research_markdown_artifacts_use_atomic_replace(tmp_path, monkeypatch):
    import forge.executors.pesquisa as pesquisa_module

    run_dir = tmp_path / "run"
    bundle = ResearchBundle(
        brief="brief",
        fontes=[Fonte(titulo="Livro", path="1/ch1/p1")],
        raw_markdown="raw",
        passages=[
            {"path": "1/ch1/p1", "title": "Livro", "text": "evidência"}
        ],
        passage_count=1,
        canonical_paths=["1/ch1/p1"],
    )
    replaced = []
    real_replace = os.replace

    def record_replace(source, target):
        replaced.append(Path(target).name)
        return real_replace(source, target)

    monkeypatch.setattr(pesquisa_module.os, "replace", record_replace)

    pesquisa_module.ResearchExecutor._write_artifacts(
        run_dir, bundle, lambda **event: None
    )

    assert "01-research.md" in replaced
    assert "01-research.raw.md" in replaced


def test_research_unavailable_has_stable_transient_failure(tmp_path):
    executor = ResearchExecutor(
        model=FakeModel(), acervo=OfflineAcervo(), minimum_sources=1,
        settings=Settings(_env_file=None, juiz_relevancia=False),
    )

    result = executor.run(_snapshot(tmp_path), lambda **event: None)

    assert result.failure_class is FailureClass.TRANSIENT
    assert result.gate.findings[0].code == "research_unavailable"


def test_pesquisa_com_pauta_usa_briefing_e_pausa_em_contradicao(tmp_path, monkeypatch):
    import forge.executors.pesquisa as modulo
    from forge.domain.pauta import ConferenciaPauta

    pedidos = []
    original = modulo.pesquisar

    def espiao(*args, **kwargs):
        pedidos.append(kwargs.get("pedido"))
        return original(*args, **kwargs)

    monkeypatch.setattr(modulo, "pesquisar", espiao)
    monkeypatch.setattr(modulo, "conferir_pauta", lambda *a, **k: ConferenciaPauta(
        compativel=False, explicacao="A fonte contraria.", evidencias=["12/ch1/p1"], recorte_proposto="Outro recorte"))
    snapshot = _snapshot(tmp_path).model_copy(update={"config_snapshot": {"pauta_aprovada": {
        "tema": "A consciência", "promessa": "Promessa", "recorte": "Recorte", "perguntas_pesquisa": ["Quem disse?"]}}})
    events = []
    executor = ResearchExecutor(model=FakeModel(), acervo=FakeAcervo([passage("12/ch1/p1")]), minimum_sources=1,
                                settings=Settings(_env_file=None, juiz_relevancia=False))

    result = executor.run(snapshot, lambda **event: events.append(event))

    assert result.gate.approved
    assert "Pergunta de pesquisa: Quem disse?" in pedidos[0]
    conflito = next(e["payload"] for e in events if e["payload"].get("kind") == "conflito_pauta")
    assert conflito["metadata"]["recorte_proposto"] == "Outro recorte"
    assert conflito["metadata"]["promessa_proposta"] == "Promessa"
    assert conflito["metadata"]["evidencias"][0]["trecho"] == "evidência literal"


def test_falha_da_conferencia_nao_trava_a_pesquisa(tmp_path, monkeypatch):
    import forge.executors.pesquisa as modulo

    def quebra(*a, **k):
        raise TimeoutError()

    monkeypatch.setattr(modulo, "conferir_pauta", quebra)
    snapshot = _snapshot(tmp_path).model_copy(update={"config_snapshot": {"pauta_aprovada": {"tema": "A consciência"}}})
    events = []
    executor = ResearchExecutor(model=FakeModel(), acervo=FakeAcervo([passage("12/ch1/p1")]), minimum_sources=1,
                                settings=Settings(_env_file=None, juiz_relevancia=False))
    result = executor.run(snapshot, lambda **event: events.append(event))
    assert result.gate.approved
    assert not any(e["payload"].get("kind") == "conflito_pauta" for e in events)
    assert any(e["level"] == "warning" for e in events)


def test_conferencia_compativel_fica_registrada(tmp_path, monkeypatch):
    import forge.executors.pesquisa as modulo
    from forge.domain.pauta import ConferenciaPauta

    monkeypatch.setattr(modulo, "conferir_pauta", lambda *a, **k: ConferenciaPauta(
        compativel=True, explicacao="As fontes sustentam o recorte.", evidencias=["12/ch1/p1"]))
    snapshot = _snapshot(tmp_path).model_copy(update={"config_snapshot": {"pauta_aprovada": {"tema": "A consciência"}}})
    events = []
    executor = ResearchExecutor(model=FakeModel(), acervo=FakeAcervo([passage("12/ch1/p1")]), minimum_sources=1,
                                settings=Settings(_env_file=None, juiz_relevancia=False))
    executor.run(snapshot, lambda **event: events.append(event))
    assert any(e["payload"].get("conferencia_pauta") == "compativel" for e in events)


# --- Short derivado: a pesquisa vem da run de origem -------------------------

from forge.domain.shorts import PropostaShort, TrechoBase  # noqa: E402
from forge.services.persistencia import gravar_modelo  # noqa: E402


class AcervoQueExplode:
    def buscar(self, query, **kwargs):
        raise AssertionError("o derivado não pode chamar o acervo")

    def descobrir(self, query, **kwargs):
        raise AssertionError("o derivado não pode chamar o acervo")


class ModeloQueExplode:
    def invoke(self, *args, **kwargs):
        raise AssertionError("o derivado não pode chamar o modelo")

    def with_structured_output(self, *args, **kwargs):
        raise AssertionError("o derivado não pode chamar o modelo")


class BrokerQueExplode:
    def exclusivo(self, recurso):
        raise AssertionError("o derivado não toma o slot da GPU")


def _proposta(fontes):
    return PropostaShort(
        gancho="Você já decidiu sem pensar?",
        ideia="Decisões nascem antes da consciência.",
        trecho_base=TrechoBase(secao="Gancho", trecho="um trecho base"),
        fontes=fontes,
    )


def _gravar_origem(root: Path, caminhos: list[str]) -> None:
    passagens = [
        {"path": c, "title": f"Livro {c}", "text": f"texto de {c}"} for c in caminhos
    ]
    bundle = ResearchBundle(
        brief="brief da origem",
        fontes=[Fonte(titulo=f"Livro {c}", path=c) for c in caminhos],
        raw_markdown="raw da origem",
        passages=passagens,
        passage_count=len(passagens),
        canonical_paths=caminhos,
    )
    gravar_modelo(root / "origem-1" / "video" / "research.json", bundle)


def _snapshot_derivado(tmp_path: Path, proposta, *, com_origem=True, caminhos=None):
    if com_origem:
        _gravar_origem(tmp_path / "runs", caminhos or ["1/a", "2/b", "3/c"])
    base = _snapshot(tmp_path)
    return base.model_copy(update={"config_snapshot": {
        "formato": "short",
        "origem_run_id": "origem-1",
        "origem_tema": "A consciência",
        "proposta_short": proposta.model_dump(mode="json"),
    }})


def _executor_derivado(**kwargs):
    return ResearchExecutor(
        model=ModeloQueExplode(), acervo=AcervoQueExplode(), broker=BrokerQueExplode(),
        minimum_sources=2, settings=Settings(_env_file=None, juiz_relevancia=False),
        **kwargs,
    )


def test_derivado_nao_chama_acervo(tmp_path):
    snapshot = _snapshot_derivado(tmp_path, _proposta(["2/b"]))

    result = _executor_derivado().run(snapshot, lambda **event: None)

    assert result.gate.approved
    assert snapshot.origem_run_dir == snapshot.output_root / "origem-1"


def test_derivado_poe_fontes_da_proposta_primeiro(tmp_path):
    snapshot = _snapshot_derivado(tmp_path, _proposta(["3/c", "2/b"]))

    result = _executor_derivado().run(snapshot, lambda **event: None)

    assert result.gate.approved
    bundle = ResearchBundle.model_validate_json(
        (snapshot.run_dir / "video" / "research.json").read_bytes()
    )
    assert [p.path for p in bundle.passages] == ["3/c", "2/b", "1/a"]
    assert bundle.canonical_paths == ["3/c", "2/b", "1/a"]
    assert [f.path for f in bundle.fontes] == ["3/c", "2/b", "1/a"]
    assert (snapshot.run_dir / "01-research.md").is_file()
    assert (snapshot.run_dir / "01-research.raw.md").is_file()


def test_derivado_brief_tem_proposta(tmp_path):
    proposta = _proposta(["2/b"])
    snapshot = _snapshot_derivado(tmp_path, proposta)

    _executor_derivado().run(snapshot, lambda **event: None)

    bundle = ResearchBundle.model_validate_json(
        (snapshot.run_dir / "video" / "research.json").read_bytes()
    )
    assert bundle.brief.startswith("## Proposta deste Short")
    assert proposta.gancho in bundle.brief
    assert proposta.ideia in bundle.brief
    assert proposta.trecho_base.trecho in bundle.brief
    assert "2/b" in bundle.brief
    assert bundle.brief.endswith("brief da origem")


def test_origem_ausente_falha_sem_retry(tmp_path):
    snapshot = _snapshot_derivado(tmp_path, _proposta(["2/b"]), com_origem=False)

    result = _executor_derivado().run(snapshot, lambda **event: None)

    assert not result.gate.approved
    assert result.failure.code == "origem_indisponivel"
    assert result.failure.failure_class is FailureClass.USER
    assert not result.failure.retriable
    assert result.failure.recommended_action == (
        "A run de origem não está mais no disco; gere o Short a partir de outra run"
    )


def test_origem_ilegivel_falha_sem_retry(tmp_path):
    snapshot = _snapshot_derivado(tmp_path, _proposta(["2/b"]))
    (snapshot.origem_run_dir / "video" / "research.json").write_text("{quebrado", encoding="utf-8")

    result = _executor_derivado().run(snapshot, lambda **event: None)

    assert result.failure.code == "origem_indisponivel"


def test_fonte_ausente_na_origem_falha(tmp_path):
    snapshot = _snapshot_derivado(tmp_path, _proposta(["9/zz"]))

    result = _executor_derivado().run(snapshot, lambda **event: None)

    assert not result.gate.approved
    assert result.failure.code == "fonte_da_proposta_ausente"
    assert result.failure.failure_class is FailureClass.USER
    assert not result.failure.retriable


def test_derivado_mantem_gate_de_minimo_de_fontes(tmp_path):
    snapshot = _snapshot_derivado(tmp_path, _proposta(["1/a"]), caminhos=["1/a"])

    result = _executor_derivado().run(snapshot, lambda **event: None)

    assert not result.gate.approved
    assert result.gate.findings[0].code == "research_minimum_not_met"


def test_short_do_zero_ainda_pesquisa(tmp_path):
    acervo = FakeAcervo([passage("12/ch1/p1")])
    executor = ResearchExecutor(
        model=FakeModel(), acervo=acervo, minimum_sources=1,
        settings=Settings(_env_file=None, juiz_relevancia=False),
    )
    snapshot = _snapshot(tmp_path).model_copy(update={"config_snapshot": {"formato": "short"}})

    result = executor.run(snapshot, lambda **event: None)

    assert result.gate.approved
    assert snapshot.proposta_short is None
    assert snapshot.origem_run_dir is None


def test_pesquisa_derivada_grava_origem(tmp_path):
    from forge.services.origem_short import ler_origem

    snapshot = _snapshot_derivado(tmp_path, _proposta(["2/b"]))

    result = _executor_derivado().run(snapshot, lambda **event: None)

    origem = ler_origem(snapshot.run_dir)
    assert origem.origem_run_id == "origem-1"
    assert origem.origem_tema == "A consciência"
    assert "origem_short" in [a.kind for a in result.artifacts]


def test_pesquisa_passa_sementes(tmp_path, monkeypatch):
    vistos = {}

    def espiao(*args, **kwargs):
        vistos.update(kwargs)
        return ResearchBundle(brief="b", fontes=[], raw_markdown="r", passages=[],
                              passage_count=0, canonical_paths=[])

    monkeypatch.setattr("forge.executors.pesquisa.pesquisar", espiao)
    bom = {"path": "1/c/p1", "book_id": 1, "book_title": "L", "authors": ["A"],
           "breadcrumb": "c", "text": "t", "url": "http://x", "score": 0.5}
    snapshot = _snapshot(tmp_path).model_copy(
        update={"config_snapshot": {"variedade": {"eixo": "estoicismo", "passagens": [bom]}}})
    executor = ResearchExecutor(model=FakeModel(), acervo=FakeAcervo([]), minimum_sources=1,
                                settings=Settings(_env_file=None, juiz_relevancia=False))
    try:
        executor.run(snapshot, lambda **event: None)
    except Exception:
        pass
    assert [p.path for p in vistos["sementes"]] == ["1/c/p1"]
