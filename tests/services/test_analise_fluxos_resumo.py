from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest
from structlog.testing import capture_logs

from forge.domain.analise_fluxos import CALCULO, ETAPAS
from forge.repositories.producao_runs import ProducaoRunsRepository
from forge.services import analise_fluxos
from forge.services.analise_fluxos import resumo_da_execucao, resumos_do_canal

CANAL = "UC1"


def _t(minuto: int, segundo: int = 0) -> str:
    return datetime(2026, 12, 1, 10 + minuto // 60, minuto % 60, segundo, tzinfo=UTC).isoformat()


def _run(
    db, run_id="r1", *, status="completed", snapshot=None, tema="Tema X", canal=CANAL,
    criado=_t(0), terminou=_t(60), falha=None, somente_leitura=0, snapshot_texto=None,
):
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO videos (id, tema, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (f"v-{run_id}", tema, criado, criado),
        )
        conn.execute(
            "INSERT INTO runs (id, video_id, status, priority, queue_position, config_snapshot_json,"
            " workflow_version, git_commit, created_at, finished_at, failure_code, is_read_only,"
            " canal_id) VALUES (?, ?, ?, 50, 1, ?, 1, 'x', ?, ?, ?, ?, ?)",
            (
                run_id, f"v-{run_id}", status,
                snapshot_texto if snapshot_texto is not None else json.dumps(snapshot or {}),
                criado, terminou, falha, somente_leitura, canal,
            ),
        )


def _stage(db, run_id, stage, sr_id, *, attempt=1, falha=None, criado=_t(0), status="succeeded"):
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT INTO stage_runs (id, run_id, stage, attempt, status, created_at, failure_code)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (sr_id, run_id, stage, attempt, status, criado, falha),
        )


def _evento(db, run_id, kind, quando, *, sr=None, payload=None):
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT INTO events (run_id, stage_run_id, kind, level, message, payload_json, created_at)"
            " VALUES (?, ?, ?, 'info', 'm', ?, ?)",
            (run_id, sr, kind, json.dumps(payload or {}), quando),
        )


def _arquivo(runs_dir: Path, run_id: str, nome: str, texto: str) -> None:
    alvo = runs_dir / run_id / nome
    alvo.parent.mkdir(parents=True, exist_ok=True)
    alvo.write_text(texto, encoding="utf-8")


def _review(runs_dir, run_id, n, rotulos):
    linhas = "\n".join(f"- [{r}] problema {i} → sugestao {i}" for i, r in enumerate(rotulos))
    _arquivo(runs_dir, run_id, f"04-review-r{n}.md",
             f"---\nagente: review\naprovado: False\n---\n\n## Notas\n\n{linhas}\n")


def _chamada(runs_dir, run_id, numero, *, no="review", etapa="roteiro", notas=None,
             tokens=None, tentativas=None, desfecho="ok"):
    corpo = {
        "id": f"{numero:03d}", "etapa": etapa, "no": no, "subfase": "structured" if no == "review" else "Gancho",
        "desfecho": desfecho, "tokens": tokens, "tentativas": tentativas or [],
        "estruturado": {"aprovado": False, "notas": notas or [], "verificar": []},
    }
    _arquivo(runs_dir, run_id, f"chamadas/{numero:03d}-{etapa}-{no}.json", json.dumps(corpo))


def _nota(dimensao, secao):
    return {"dimensao": dimensao, "problema": "p", "sugestao": "s", "secao": secao}


@pytest.fixture
def runs_dir(tmp_path):
    return tmp_path / "runs"


def test_resumo_de_uma_pasta_de_exemplo(db, runs_dir):
    _run(db, snapshot={"fluxo_geracao": {"id": "comentarios", "nome": "C", "descricao": "d",
                                         "instrucoes": "x"},
                       "mente_canal": {"sessao_id": "s1"}})
    for etapa, sr in (("roteiro", "sr-ro"), ("pesquisa", "sr-pe")):
        _stage(db, "r1", etapa, sr)
    _evento(db, "r1", "stage.started", _t(0), sr="sr-pe", payload={"stage": "pesquisa", "attempt": 1})
    _evento(db, "r1", "stage.succeeded", _t(10), sr="sr-pe")
    _evento(db, "r1", "stage.started", _t(10, 30), sr="sr-ro", payload={"stage": "roteiro", "attempt": 1})
    _evento(db, "r1", "stage.result", _t(20), sr="sr-ro", payload={"gate": {
        "approved": False, "code": "script_gate_failed",
        "findings": [{"code": "frase_longa"}, {"code": "frase_longa"}],
        "metrics": {"palavras_total": 1900, "avisos": {"aberturas_parecidas_aviso": 2}}}})
    _evento(db, "r1", "stage.result", _t(30), sr="sr-ro", payload={"gate": {
        "approved": True, "code": "script_approved", "findings": [],
        "metrics": {"palavras_total": 2038, "avisos": {"aberturas_parecidas_aviso": 1}}}})
    _evento(db, "r1", "stage.succeeded", _t(31), sr="sr-ro")
    for n in (1, 2):
        _arquivo(runs_dir, "r1", f"03-write-r{n}.md", "x")
    _review(runs_dir, "r1", 1, ["fact_check", "story / retention", "canal — duração"])
    _review(runs_dir, "r1", 2, ["story"])
    _chamada(runs_dir, "r1", 5, notas=[_nota("fact_check", "Gancho"), _nota("story / retention", "Virada"),
                                       _nota("canal — duração", None)],
             tokens={"entrada": 200, "saida": 20},
             tentativas=[{"tokens": {"entrada": 100, "saida": 10}}, {"tokens": {"entrada": 200, "saida": 20}}])
    _chamada(runs_dir, "r1", 9, notas=[_nota("story", "Fecho")], tokens={"entrada": 50, "saida": 5})
    _chamada(runs_dir, "r1", 7, no="write", tokens=None)

    resumo = resumo_da_execucao(db, "r1", runs_dir)

    assert resumo is not None
    assert (resumo.canal_id, resumo.fluxo_id, resumo.formato, resumo.autor, resumo.tema) == (
        CANAL, "comentarios", "longo", "mente", "Tema X")
    assert resumo.versao is not None
    d = resumo.dados
    assert set(d) == {
        "calculo", "status", "falha_codigo", "falha_etapa", "rodadas_revisao", "reescritas", "notas",
        "palavras", "achados", "avisos", "reinicios", "minutos_por_etapa", "minutos_maquina",
        "minutos_parede", "tokens_entrada", "tokens_saida", "chamadas"}
    assert d["calculo"] == CALCULO and d["status"] == "completed"
    assert d["rodadas_revisao"] == 2 and d["reescritas"] == 2
    assert d["notas"] == [
        {"dimensoes": ["fact_check"], "secao": "Gancho"},
        {"dimensoes": ["story", "retention"], "secao": "Virada"},
        {"dimensoes": ["canal"], "secao": None},
        {"dimensoes": ["story"], "secao": "Fecho"},
    ]
    assert d["palavras"] == 2038
    assert d["achados"] == {"roteiro": {"frase_longa": 2}}
    assert d["avisos"] == {"aberturas_parecidas_aviso": 3}
    assert d["tokens_entrada"] == 350 and d["tokens_saida"] == 35 and d["chamadas"] == 3
    assert d["minutos_por_etapa"] == {"pesquisa": 10.0, "roteiro": pytest.approx(20.5)}
    assert d["minutos_maquina"] == pytest.approx(30.5)
    assert d["minutos_parede"] == 60.0
    assert set(d["minutos_por_etapa"]) <= set(ETAPAS)


def test_tempo_da_execucao_pausada_e_retomada(db, runs_dir):
    _run(db)
    _stage(db, "r1", "pesquisa", "sr1")
    _evento(db, "r1", "stage.started", _t(0), sr="sr1", payload={"stage": "pesquisa"})
    _evento(db, "r1", "run.paused", _t(10), sr="sr1", payload={"stage": "pesquisa"})
    _evento(db, "r1", "stage.started", _t(30), sr="sr1", payload={"stage": "pesquisa"})
    _evento(db, "r1", "stage.succeeded", _t(35), sr="sr1")
    d = resumo_da_execucao(db, "r1", runs_dir).dados
    assert d["minutos_por_etapa"] == {"pesquisa": 15.0}
    assert d["minutos_maquina"] == 15.0
    assert d["reinicios"] == {"pesquisa": 1}


def test_falha_traz_codigo_e_etapa(db, runs_dir):
    _run(db, status="failed", falha="audio_incomplete")
    _stage(db, "r1", "audio", "sa1", attempt=1, falha="executor_error", criado=_t(1))
    _stage(db, "r1", "audio", "sa2", attempt=2, falha="audio_incomplete", criado=_t(2))
    _stage(db, "r1", "roteiro", "sr1", criado=_t(0))
    d = resumo_da_execucao(db, "r1", runs_dir).dados
    assert d["status"] == "failed"
    assert d["falha_codigo"] == "audio_incomplete" and d["falha_etapa"] == "audio"


def test_sem_pasta_e_sem_chamadas_da_nulos(db, runs_dir):
    _run(db)
    d = resumo_da_execucao(db, "r1", runs_dir / "inexistente").dados
    assert d["rodadas_revisao"] is None and d["reescritas"] is None and d["notas"] is None
    assert d["tokens_entrada"] is None and d["tokens_saida"] is None and d["chamadas"] is None
    assert d["palavras"] is None and d["minutos_maquina"] is None
    assert d["falha_codigo"] is None and d["falha_etapa"] is None
    assert d["achados"] == {} and d["avisos"] == {} and d["reinicios"] == {}


def test_snapshot_sem_fluxo_e_padrao(db, runs_dir):
    _run(db, snapshot={})
    resumo = resumo_da_execucao(db, "r1", runs_dir)
    assert resumo.fluxo_id == "padrao" and resumo.autor == "criador" and resumo.formato == "longo"
    _run(db, "r2", snapshot={"formato": "short"})
    assert resumo_da_execucao(db, "r2", runs_dir).formato == "short"


def test_snapshot_malformado_e_pulado_com_log(db, runs_dir):
    _run(db, "bom")
    _run(db, "ruim", snapshot_texto="{nao e json")
    _run(db, "ruim2", snapshot={"fluxo_geracao": {"id": 5}})
    _run(db, "ruim3", snapshot={}, terminou="ontem")
    with capture_logs() as logs:
        resumos = resumos_do_canal(db, CANAL, runs_dir)
    assert [r.run_id for r in resumos] == ["bom"]
    ignorados = [e for e in logs if e["event"] == "analise_fluxos_run_ignorada"]
    assert {e["run_id"] for e in ignorados} == {"ruim", "ruim2", "ruim3"}
    assert all("erro" in e for e in ignorados)


def test_recalcula_quando_termina_de_novo(db, runs_dir):
    _run(db, terminou=_t(60))
    primeiro = resumos_do_canal(db, CANAL, runs_dir)
    assert primeiro[0].dados["minutos_parede"] == 60.0
    with db.transaction(immediate=True) as conn:
        conn.execute("UPDATE runs SET finished_at = ? WHERE id = 'r1'", (_t(90),))
    segundo = resumos_do_canal(db, CANAL, runs_dir)
    assert segundo[0].dados["minutos_parede"] == 90.0
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM producao_runs").fetchone()[0] == 1
    assert ProducaoRunsRepository(db).do_canal(CANAL)["r1"].dados["minutos_parede"] == 90.0


def test_recalcula_quando_o_calculo_muda(db, runs_dir, monkeypatch):
    _run(db)
    resumos_do_canal(db, CANAL, runs_dir)
    monkeypatch.setattr(analise_fluxos, "CALCULO", CALCULO + 1)
    resumos = resumos_do_canal(db, CANAL, runs_dir)
    assert resumos[0].dados["calculo"] == CALCULO + 1
    assert ProducaoRunsRepository(db).do_canal(CANAL)["r1"].dados["calculo"] == CALCULO + 1


def test_resumo_guardado_nao_e_recalculado(db, runs_dir, monkeypatch):
    _run(db)
    resumos_do_canal(db, CANAL, runs_dir)
    chamadas = []
    monkeypatch.setattr(analise_fluxos, "resumo_da_execucao", lambda *a, **k: chamadas.append(a))
    assert [r.run_id for r in resumos_do_canal(db, CANAL, runs_dir)] == ["r1"]
    assert chamadas == []


def test_cancelada_e_importada_ficam_fora(db, runs_dir):
    _run(db, "ok")
    _run(db, "cancelada", status="cancelled")
    _run(db, "importada", somente_leitura=1)
    _run(db, "outro", canal="UC2")
    _run(db, "rodando", status="running", terminou=None)
    assert [r.run_id for r in resumos_do_canal(db, CANAL, runs_dir)] == ["ok"]
    assert resumo_da_execucao(db, "cancelada", runs_dir) is None
    assert resumo_da_execucao(db, "importada", runs_dir) is None
    assert resumo_da_execucao(db, "nao-existe", runs_dir) is None


def test_secao_nula_quando_as_listas_nao_casam(db, runs_dir):
    _run(db, "tamanho")
    _review(runs_dir, "tamanho", 1, ["story", "canal"])
    _chamada(runs_dir, "tamanho", 3, notas=[_nota("story", "Gancho")])
    _run(db, "rotulo")
    _review(runs_dir, "rotulo", 1, ["story", "canal"])
    _chamada(runs_dir, "rotulo", 3, notas=[_nota("story", "Gancho"), _nota("retention", "Fecho")])
    _run(db, "sem-chamada")
    _review(runs_dir, "sem-chamada", 1, ["story"])
    for rid in ("tamanho", "rotulo", "sem-chamada"):
        notas = resumo_da_execucao(db, rid, runs_dir).dados["notas"]
        assert all(n["secao"] is None for n in notas), rid
        assert len(notas) == (1 if rid == "sem-chamada" else 2)


def test_escrita_que_falha_devolve_os_resumos(db, runs_dir, monkeypatch):
    _run(db, "a")
    _run(db, "b")

    def falha(self, conn, resumo, calculado_em):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(ProducaoRunsRepository, "gravar", falha)
    with capture_logs() as logs:
        resumos = resumos_do_canal(db, CANAL, runs_dir)
    assert {r.run_id for r in resumos} == {"a", "b"}
    assert any(e["event"] == "analise_fluxos_resumo_nao_gravado" for e in logs)
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM producao_runs").fetchone()[0] == 0


def test_pasta_existente_sem_revisao_da_zero(db, runs_dir):
    _run(db)
    (runs_dir / "r1").mkdir(parents=True)
    d = resumo_da_execucao(db, "r1", runs_dir).dados
    assert d["rodadas_revisao"] == 0 and d["reescritas"] == 0 and d["notas"] == []


def test_chamada_de_revisao_com_erro_nao_desloca_o_pareamento(db, runs_dir):
    _run(db)
    _chamada(runs_dir, "r1", 1, notas=[], desfecho="erro")
    _chamada(runs_dir, "r1", 2, notas=[_nota("fact_check", "Gancho")])
    _chamada(runs_dir, "r1", 3, notas=[_nota("fact_check", "Fecho")])
    _review(runs_dir, "r1", 1, ["fact_check"])
    _review(runs_dir, "r1", 2, ["fact_check"])
    notas = resumo_da_execucao(db, "r1", runs_dir).dados["notas"]
    assert [n["secao"] for n in notas] == ["Gancho", "Fecho"]


def test_etapa_da_falha_acompanha_o_codigo_da_run(db, runs_dir):
    _run(db, "a", status="failed", falha="audio_incomplete")
    _stage(db, "a", "audio", "a1", attempt=1, falha="audio_incomplete", criado=_t(1), status="invalidated")
    _stage(db, "a", "audio", "a2", attempt=2, falha="audio_incomplete", criado=_t(2), status="failed")
    _stage(db, "a", "imagens", "a3", falha="executor_error", criado=_t(3), status="invalidated")
    assert resumo_da_execucao(db, "a", runs_dir).dados["falha_etapa"] == "audio"
    # grupo paralelo: imagens falhou por último, mas o código da run é o de audio
    _run(db, "b", status="failed", falha="audio_incomplete")
    _stage(db, "b", "audio", "b1", falha="audio_incomplete", criado=_t(1), status="failed")
    _stage(db, "b", "imagens", "b2", falha="subprocess_failed", criado=_t(2), status="failed")
    assert resumo_da_execucao(db, "b", runs_dir).dados["falha_etapa"] == "audio"


def test_oserror_de_uma_execucao_nao_derruba_as_outras(db, runs_dir, monkeypatch):
    _run(db, "bom")
    _run(db, "ruim")
    _chamada(runs_dir, "ruim", 1)
    original = analise_fluxos.listar_chamadas

    def listar(pasta):
        if pasta.name == "ruim":
            raise PermissionError("negado")
        return original(pasta)

    monkeypatch.setattr(analise_fluxos, "listar_chamadas", listar)
    with capture_logs() as logs:
        resumos = resumos_do_canal(db, CANAL, runs_dir)
    assert [r.run_id for r in resumos] == ["bom"]
    assert any(e["event"] == "analise_fluxos_run_ignorada" and e["run_id"] == "ruim" for e in logs)


def test_token_nao_numerico_nao_derruba_a_execucao(db, runs_dir):
    _run(db)
    _chamada(runs_dir, "r1", 1, tokens={"entrada": "muitos", "saida": 5})
    _chamada(runs_dir, "r1", 2, no="write", tokens={"entrada": 10, "saida": 2})
    d = resumo_da_execucao(db, "r1", runs_dir).dados
    assert d["tokens_entrada"] == 10 and d["tokens_saida"] == 2 and d["chamadas"] == 2
