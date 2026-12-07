from pathlib import Path

from forge.domain.execucao import GateResult, RunSnapshot, StageExecutionResult
from forge.domain.models import Fonte, Roteiro, Secao
from forge.domain.operacao import StageName
from forge.agents.research import PassageEvidence, ResearchBundle
from forge.executors.roteiro import ScriptExecutor
from forge.infrastructure.config import Settings
from forge.services.persistencia import gravar_modelo


def _snapshot(tmp_path: Path) -> RunSnapshot:
    root = tmp_path / "runs"
    return RunSnapshot(
        run_id="run-1", video_id="video-1", tema="Tema", tese="Tese",
        stage=StageName.ROTEIRO, attempt=1, output_root=root,
        run_dir=root / "run-1", config_snapshot={}, artifacts=[], work_items=[],
    )


def test_prepare_hash_includes_research_artifact_and_preset(tmp_path):
    context = _snapshot(tmp_path)
    executor = ScriptExecutor(settings=Settings(_env_file=None))
    first = executor.prepare(context)
    context.artifacts.append({
        "id": "a1", "run_id": "run-1", "stage_run_id": "s1",
        "kind": "research_bundle", "relative_path": "video/research.json",
        "sha256": "a" * 64, "size_bytes": 1, "mime_type": "application/json",
        "metadata": {}, "is_current": True, "created_at": "2026-09-13T00:00:00Z",
    })
    second = executor.prepare(context)
    assert first.input_hash != second.input_hash


def test_validate_rejects_script_even_when_model_review_was_optimistic(tmp_path):
    executor = ScriptExecutor(settings=Settings(_env_file=None))
    executor._roteiro = {"tema": "Tema", "tese": "Tese", "secoes": [{"nome": "Gancho", "conteudo": "curto"}]}
    result = StageExecutionResult(current_items=1, total_items=1)
    gate = executor.validate(_snapshot(tmp_path), executor.prepare(_snapshot(tmp_path)), result)
    assert not gate.approved
    assert gate.code == "script_gate_failed"
    assert any(finding.code == "script_sections_invalid" for finding in gate.findings)


def test_execute_passes_reentered_research_evidence_to_gate(tmp_path, monkeypatch):
    context = _snapshot(tmp_path)
    context.run_dir.mkdir(parents=True)
    initial = {"path": "1/ch1/p1", "title": "Fonte inicial", "authors": ["Autor 1"], "text": "x"}
    reentered = {"path": "2/ch2/p2", "title": "Fonte dirigida", "authors": ["Autor 2"], "text": "y"}
    bundle = ResearchBundle(
        brief="brief", fontes=[Fonte(titulo="Fonte inicial", autor="Autor 1", path="1/ch1/p1")],
        raw_markdown="raw", passages=[initial], passage_count=1,
        canonical_paths=["1/ch1/p1"],
    )
    gravar_modelo(context.run_dir / "video" / "research.json", bundle)

    roteiro = Roteiro(
        tema="Tema", tese="Tese",
        secoes=[Secao(nome=name, conteudo="Autor 2 sustenta esta ideia com clareza.") for name in [
            "Gancho", "Estake", "Tensao", "Virada", "Filosofo", "Prova",
            "Espelho", "Aplicacao", "Fecho",
        ]],
    )

    class Graph:
        def invoke(self, state):
            return {"roteiro": roteiro, "research_passages": [reentered]}

    monkeypatch.setattr("forge.executors.roteiro.build_graph", lambda *args, **kwargs: Graph())
    executor = ScriptExecutor(settings=Settings(_env_file=None), model=object())
    executor.execute(context, executor.prepare(context), lambda **event: None)
    assert executor._passages_by_section["Prova"][0].path == "2/ch2/p2"


def test_retry_resumes_saved_draft_at_review_instead_of_rewriting(tmp_path, monkeypatch):
    from forge.services.artefatos import gravar_artefato
    from forge.domain.fluxo_geracao import FLUXOS_INICIAIS
    from forge.domain.roteiro import SECOES_NOMES

    fluxo = FLUXOS_INICIAIS[2]
    context = _snapshot(tmp_path).model_copy(update={
        "attempt": 2,
        "config_snapshot": {"fluxo_geracao": fluxo.model_dump()},
    })
    context.run_dir.mkdir(parents=True)
    bundle = ResearchBundle(brief="brief", fontes=[], raw_markdown="raw", passages=[], passage_count=0, canonical_paths=[])
    gravar_modelo(context.run_dir / "video/research.json", bundle)
    gravar_artefato(context.run_dir, "plan", {"tese":"Tese salva", "esboco":"Esboço salvo", "eixo":"autoconhecimento"})
    roteiro = Roteiro(tema=context.tema,tese="Tese salva",secoes=[Secao(nome=n,conteudo="Texto salvo.") for n in SECOES_NOMES])
    gravar_artefato(context.run_dir,"write",{"roteiro":roteiro})
    captured = {}
    class Graph:
        def invoke(self, state):
            captured.update(state)
            return {"roteiro":state["roteiro"]}
    def build(*args, **kwargs):
        captured["inicio"] = kwargs["inicio"]
        captured["fluxo_geracao"] = kwargs["fluxo_geracao"]
        return Graph()
    monkeypatch.setattr("forge.executors.roteiro.build_graph",build)
    executor=ScriptExecutor(settings=Settings(_env_file=None),model=object())
    executor.execute(context,executor.prepare(context),lambda **event:None)
    assert captured["inicio"] == "review"
    assert captured["fluxo_geracao"] == fluxo
    assert captured["roteiro"] == roteiro
    assert captured["esboco"] == "Esboço salvo"
    assert captured["eixo"] == "autoconhecimento"


def test_retry_ignores_draft_when_research_was_refreshed(tmp_path):
    import os
    from forge.services.artefatos import gravar_artefato
    from forge.domain.roteiro import SECOES_NOMES

    context = _snapshot(tmp_path).model_copy(update={"attempt":2})
    context.run_dir.mkdir(parents=True)
    bundle = ResearchBundle(brief="brief",fontes=[],raw_markdown="raw",passages=[],passage_count=0,canonical_paths=[])
    path = gravar_modelo(context.run_dir/"video/research.json",bundle)
    gravar_artefato(context.run_dir,"plan",{"tese":"T","esboco":"E"})
    draft=Roteiro(tema="Tema",tese="T",secoes=[Secao(nome=n,conteudo="Texto") for n in SECOES_NOMES])
    gravar_artefato(context.run_dir,"write",{"roteiro":draft})
    future=path.stat().st_mtime_ns+10_000_000_000
    os.utime(path,ns=(future,future))
    assert ScriptExecutor._resume_content(context,bundle)=={}


def test_execute_grava_citacoes_derivadas_do_roteiro(tmp_path, monkeypatch):
    """A auditoria de fontes sai junto do roteiro, sem chamada de modelo."""
    from forge.domain.models import BlocoRoteiro
    from forge.services.citacoes import carregar_citacoes

    context = _snapshot(tmp_path)
    context.run_dir.mkdir(parents=True)
    passagem = {
        "path": "4363/ch2/p7", "book_id": 4363, "title": "Beyond Good and Evil",
        "authors": ["Nietzsche, Friedrich Wilhelm"], "text": "x",
        "url": "https://www.gutenberg.org/ebooks/4363",
    }
    bundle = ResearchBundle(
        brief="brief", fontes=[], raw_markdown="raw", passages=[passagem],
        passage_count=1, canonical_paths=["4363/ch2/p7"],
    )
    gravar_modelo(context.run_dir / "video" / "research.json", bundle)
    roteiro = Roteiro(tema="Tema", tese="Tese", secoes=[Secao(
        nome="Prova", conteudo="Nietzsche desconfia da vontade de verdade.",
        blocos=[BlocoRoteiro(
            texto="Nietzsche desconfia da vontade de verdade.",
            referencias=["4363/ch2/p7"],
        )],
    )])

    class Graph:
        def invoke(self, state):
            return {"roteiro": roteiro, "research_passages": state["research_passages"]}

    monkeypatch.setattr("forge.executors.roteiro.build_graph", lambda *args, **kwargs: Graph())
    eventos = []
    executor = ScriptExecutor(settings=Settings(_env_file=None), model=object())
    result = executor.execute(
        context, executor.prepare(context), lambda **event: eventos.append(event),
    )

    citacoes = carregar_citacoes(context.run_dir)
    assert [(c.tipo, c.secao, c.obra) for c in citacoes] == [
        ("parafrase", "Prova", "Beyond Good and Evil"),
    ]
    assert citacoes[0].url == "https://www.gutenberg.org/ebooks/4363"
    artefato = next(a for a in result.artifacts if a.kind == "citacoes")
    assert artefato.relative_path == "video/citacoes.json"
    assert artefato.metadata == {"citations": 1}
    assert any(e["payload"]["kind"] == "citacoes" for e in eventos)


def _snapshot_short(tmp_path: Path, **update) -> RunSnapshot:
    return _snapshot(tmp_path).model_copy(update={
        "config_snapshot": {"formato": "short"}, **update,
    })


def test_execute_de_run_short_passa_perfil_curto_ao_grafo(tmp_path, monkeypatch):
    from forge.domain.formato import PERFIL_SHORT

    context = _snapshot_short(tmp_path)
    context.run_dir.mkdir(parents=True)
    bundle = ResearchBundle(brief="b", fontes=[], raw_markdown="r", passages=[], passage_count=0, canonical_paths=[])
    gravar_modelo(context.run_dir / "video/research.json", bundle)
    roteiro = Roteiro(tema="Tema", tese="Tese", secoes=[
        Secao(nome=n, conteudo="Texto.") for n in ["Gancho", "Nucleo", "Fecho"]
    ])
    captured = {}

    class Graph:
        def invoke(self, state):
            return {"roteiro": roteiro}

    def build(*args, **kwargs):
        captured["perfil"] = kwargs.get("perfil")
        return Graph()

    monkeypatch.setattr("forge.executors.roteiro.build_graph", build)
    executor = ScriptExecutor(settings=Settings(_env_file=None), model=object())
    executor.execute(context, executor.prepare(context), lambda **event: None)
    assert captured["perfil"] == PERFIL_SHORT
    assert [s.nome for s in executor._roteiro.secoes] == ["Gancho", "Nucleo", "Fecho"]


def test_retomada_de_short_reaproveita_rascunho(tmp_path):
    from forge.services.artefatos import gravar_artefato

    context = _snapshot_short(tmp_path, attempt=2)
    context.run_dir.mkdir(parents=True)
    bundle = ResearchBundle(brief="brief", fontes=[], raw_markdown="raw", passages=[], passage_count=0, canonical_paths=[])
    gravar_modelo(context.run_dir / "video/research.json", bundle)
    gravar_artefato(context.run_dir, "plan", {"tese": "Tese salva", "esboco": "Esboço salvo"})
    roteiro = Roteiro(tema=context.tema, tese="Tese salva", secoes=[
        Secao(nome=n, conteudo="Texto salvo.") for n in ["Gancho", "Nucleo", "Fecho"]
    ])
    gravar_artefato(context.run_dir, "write", {"roteiro": roteiro})
    resumed = ScriptExecutor._resume_content(context, bundle)
    assert resumed["roteiro"].secoes[1].nome == "Nucleo"


def test_validate_de_run_short_usa_perfil_curto(tmp_path):
    executor = ScriptExecutor(settings=Settings(_env_file=None))
    executor._roteiro = Roteiro(tema="Tema", tese="Tese", secoes=[
        Secao(nome=n, conteudo="curto") for n in ["Gancho", "Nucleo", "Fecho"]
    ])
    context = _snapshot_short(tmp_path)
    result = StageExecutionResult(current_items=1, total_items=1)
    gate = executor.validate(context, executor.prepare(context), result)
    codes = {f.code for f in gate.findings}
    assert "script_sections_invalid" not in codes


def _proposta_short():
    from forge.domain.shorts import PropostaShort, TrechoBase

    return PropostaShort(
        gancho="E se o medo fosse um aviso?", ideia="O medo informa, não manda.",
        trecho_base=TrechoBase(secao="Prova", trecho="O medo informa."),
        fontes=["4363/ch2/p7"],
    )


def _gate_do_fecho(tmp_path, proposta, frase):
    from services.test_qualidade_roteiro import _com_fecho, _roteiro_short

    executor = ScriptExecutor(settings=Settings(_env_file=None))
    executor._roteiro = _com_fecho(_roteiro_short(), frase)
    passagem = PassageEvidence(
        path="4363/ch2/p7", book_id=4363, title="Beyond Good and Evil", text="Texto.",
    )
    executor._passages_by_section = {s.nome: [passagem] for s in executor._roteiro.secoes}
    config = {"formato": "short"}
    if proposta is not None:
        config.update(proposta_short=proposta.model_dump(mode="json"), origem_tema="Medo")
    context = _snapshot(tmp_path).model_copy(update={"config_snapshot": config})
    result = StageExecutionResult(current_items=1, total_items=1)
    return executor.validate(context, executor.prepare(context), result)


def test_executor_derivado_aceita_ponte_no_fecho(tmp_path):
    gate = _gate_do_fecho(
        tmp_path, _proposta_short(), "O raciocínio inteiro está no vídeo completo do canal.",
    )
    assert gate.approved, [f.code for f in gate.findings]


def test_executor_do_zero_recusa_ponte_no_fecho(tmp_path):
    gate = _gate_do_fecho(
        tmp_path, None, "O raciocínio inteiro está no vídeo completo do canal.",
    )
    assert not gate.approved
    assert "referencia_longo" in {f.code for f in gate.findings}


def test_execute_do_derivado_repassa_proposta_e_tema_de_origem(tmp_path, monkeypatch):
    proposta = _proposta_short()
    context = _snapshot_short(tmp_path).model_copy(update={"config_snapshot": {
        "formato": "short", "proposta_short": proposta.model_dump(mode="json"),
        "origem_tema": "Medo",
    }})
    context.run_dir.mkdir(parents=True)
    bundle = ResearchBundle(brief="b", fontes=[], raw_markdown="r", passages=[], passage_count=0, canonical_paths=[])
    gravar_modelo(context.run_dir / "video/research.json", bundle)
    roteiro = Roteiro(tema="Tema", tese="Tese", secoes=[
        Secao(nome=n, conteudo="Texto.") for n in ["Gancho", "Nucleo", "Fecho"]
    ])
    captured = {}

    class Graph:
        def invoke(self, state):
            return {"roteiro": roteiro}

    def build(*args, **kwargs):
        captured.update(kwargs)
        return Graph()

    monkeypatch.setattr("forge.executors.roteiro.build_graph", build)
    executor = ScriptExecutor(settings=Settings(_env_file=None), model=object())
    executor.execute(context, executor.prepare(context), lambda **event: None)
    assert captured["proposta_short"] == proposta
    assert captured["origem_tema"] == "Medo"


def _relatorio_com_avisos(aprovado: bool):
    from forge.services.qualidade_roteiro import GateFinding as Achado, ScriptGateReport

    achados = [
        Achado(code="aberturas_parecidas_aviso", message="a", severity="aviso"),
        Achado(code="aberturas_parecidas_aviso", message="b", severity="aviso"),
        Achado(code="frase_longa_aviso", message="c", severity="aviso"),
    ]
    if not aprovado:
        achados.append(Achado(code="frase_longa", message="g", section="Fecho"))
    return ScriptGateReport(
        approved=aprovado, serious_count=0 if aprovado else 1, findings=achados,
        metrics={"sections_ok": 9},
    )


def _validar_com_relatorio(tmp_path, monkeypatch, relatorio):
    monkeypatch.setattr("forge.executors.roteiro.conferir_roteiro", lambda *a, **k: relatorio)
    executor = ScriptExecutor(settings=Settings(_env_file=None))
    executor._roteiro = Roteiro(tema="Tema", tese="Tese", secoes=[Secao(nome="Gancho", conteudo="x")])
    context = _snapshot(tmp_path)
    result = StageExecutionResult(current_items=1, total_items=1)
    return executor.validate(context, executor.prepare(context), result)


def test_validate_aprovado_guarda_avisos_por_codigo_nas_metricas(tmp_path, monkeypatch):
    gate = _validar_com_relatorio(tmp_path, monkeypatch, _relatorio_com_avisos(True))
    assert gate.approved
    assert gate.metrics["avisos"] == {"aberturas_parecidas_aviso": 2, "frase_longa_aviso": 1}
    assert gate.metrics["sections_ok"] == 9
    assert gate.findings == []


def test_validate_reprovado_mantem_graves_em_findings_e_avisos_nas_metricas(tmp_path, monkeypatch):
    gate = _validar_com_relatorio(tmp_path, monkeypatch, _relatorio_com_avisos(False))
    assert not gate.approved
    assert [f.code for f in gate.findings] == ["frase_longa"]
    assert gate.metrics["avisos"] == {"aberturas_parecidas_aviso": 2, "frase_longa_aviso": 1}


def test_validate_sem_aviso_leva_avisos_vazio(tmp_path, monkeypatch):
    from forge.services.qualidade_roteiro import ScriptGateReport

    relatorio = ScriptGateReport(approved=True, serious_count=0, findings=[], metrics={})
    gate = _validar_com_relatorio(tmp_path, monkeypatch, relatorio)
    assert gate.metrics["avisos"] == {}


def test_resultado_do_roteiro_atravessa_o_processo_filho_sem_invalid_event(tmp_path, monkeypatch):
    import json

    from forge.domain.execucao import StageChildResult

    gate = _validar_com_relatorio(tmp_path, monkeypatch, _relatorio_com_avisos(True))
    resultado = StageChildResult(current_items=1, total_items=1, gate=gate)
    linha = json.dumps(resultado.model_dump(mode="json"))
    lido = StageChildResult.model_validate(json.loads(linha))
    assert lido.gate.metrics["avisos"] == {"aberturas_parecidas_aviso": 2, "frase_longa_aviso": 1}


def test_roteiro_passa_eixo_fixo(tmp_path, monkeypatch):
    context = _snapshot(tmp_path).model_copy(update={
        "config_snapshot": {"variedade": {"eixo": "sem_eixo", "passagens": []}}})
    context.run_dir.mkdir(parents=True)
    bundle = ResearchBundle(brief="b", fontes=[], raw_markdown="r", passages=[], passage_count=0, canonical_paths=[])
    gravar_modelo(context.run_dir / "video/research.json", bundle)
    roteiro = Roteiro(tema="Tema", tese="Tese", secoes=[Secao(nome="Gancho", conteudo="Texto.")])
    captured = {}

    class Graph:
        def invoke(self, state):
            return {"roteiro": roteiro}

    def build(*args, **kwargs):
        captured.update(kwargs)
        return Graph()

    monkeypatch.setattr("forge.executors.roteiro.build_graph", build)
    executor = ScriptExecutor(settings=Settings(_env_file=None), model=object())
    executor.execute(context, executor.prepare(context), lambda **event: None)
    assert captured["eixo_fixo"] == "sem_eixo"
