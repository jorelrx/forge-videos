"""Preenchimento do passado do diário de atividades (Tarefa 8)."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from structlog.testing import capture_logs

from forge.domain.atividade import instante, ler_instante
from forge.domain.operacao import StageName, StageResult
from forge.repositories.mente_canal import MenteRepository
from forge.repositories.mente_canal_plano import PlanoRepository
from forge.services import atividades_retroativas
from forge.services.atividades_retroativas import marcos_do_passado, preencher, preencher_uma_vez
from forge.services.control_plane import ControlPlaneService

from .test_atividades_producao import _Executor, _worker

CANAL = "UC1"
CONTA = "c1"
FUSO = ZoneInfo("America/Sao_Paulo")
T0 = datetime(2026, 9, 12, 15, 30, tzinfo=UTC)
T1 = datetime(2026, 9, 12, 16, 30, tzinfo=UTC)
FINALIZADA = "2026-09-12T16:30:00+00:00"  # sem microssegundos, como as tabelas antigas


def _linhas(db):
    with db.connection() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM atividades ORDER BY chave")]


def _chaves(db):
    return {linha["chave"] for linha in _linhas(db)}


def _sql(db, comando, *params):
    with db.transaction(immediate=True) as conn:
        return conn.execute(comando, params).lastrowid


def _run(db, *, canal=CANAL, snapshot=None, tema="Tema"):
    return ControlPlaneService(db, now=lambda: T0).enqueue_video(
        tema=tema, tese=None, priority=50, config_snapshot=snapshot or {}, workflow_version=1,
        git_commit="x", canal_id=canal, conta_id=CONTA if canal else None,
    )[1].id


def _status(db, run_id, status, finished=FINALIZADA, codigo=None, mensagem=None):
    _sql(db, "UPDATE runs SET status=?, finished_at=?, failure_code=?, failure_message=? WHERE id=?",
         status, finished, codigo, mensagem, run_id)


def _publicacao(runs, run_id, **campos):
    pasta = runs / run_id / "video"
    pasta.mkdir(parents=True, exist_ok=True)
    estado = {"etapa": "concluida", "titulo": "Título do vídeo", "video_id": f"v-{run_id[:6]}",
              "canal_id": CANAL, "atualizado_em": "2026-09-13T12:00:00Z", **campos}
    (pasta / "publicacao.json").write_text(json.dumps(estado), encoding="utf-8")


def _evento(db, acao, detalhe=None):
    return _sql(db, "INSERT INTO mente_canal_eventos (canal_id, conta_id, acao, detalhe, criado_em) "
                    "VALUES (?, ?, ?, ?, ?)", CANAL, CONTA, acao, detalhe, "2026-09-12T10:00:00+00:00")


def _montar(db, runs):
    """Um caso de cada fonte. Devolve os ids e as chaves esperadas; o diário nasce vazio."""
    ids = {
        "ok": _run(db), "falha": _run(db), "cancelada": _run(db), "importada": _run(db),
        "sem_canal": _run(db, canal=None), "pub_agendada": _run(db), "pub_cancelada": _run(db),
        "pub_falhou": _run(db), "pub_enviada": _run(db),
    }
    for nome in ("ok", "pub_agendada", "pub_cancelada", "pub_falhou", "pub_enviada", "importada",
                 "sem_canal"):
        _status(db, ids[nome], "completed")
    _status(db, ids["falha"], "failed", codigo="gate_rejected", mensagem="Não passou")
    _status(db, ids["cancelada"], "cancelled")
    _sql(db, "UPDATE runs SET is_read_only=1 WHERE id=?", ids["importada"])
    f = instante(ler_instante(FINALIZADA))
    esperadas = set()
    for nome in ("ok", "falha", "cancelada", "pub_agendada", "pub_cancelada", "pub_falhou", "pub_enviada"):
        esperadas.add(f"video.criado:{ids[nome]}")
    for nome in ("ok", "pub_agendada", "pub_cancelada", "pub_falhou", "pub_enviada"):
        esperadas.add(f"video.concluido:{ids[nome]}:{f}")
    esperadas.add(f"video.falhou:{ids['falha']}:{f}")
    esperadas.add(f"video.cancelado:{ids['cancelada']}")

    # comandos
    _sql(db, "INSERT INTO commands (id, run_id, type, stage, idempotency_key, status, result_json, "
             "created_at, applied_at) VALUES ('cmd-e', ?, 'editar', NULL, 'k1', 'applied', '{}', "
             "'2026-09-12T17:00:00', '2026-09-12T17:00:01+00:00')", ids["ok"])
    _sql(db, "INSERT INTO commands (id, run_id, type, stage, idempotency_key, status, result_json, "
             "created_at, applied_at) VALUES ('cmd-r', ?, 'retry_stage', 'audio', 'k2', 'applied', "
             "'{}', '2026-09-12T18:00:00+00:00', NULL)", ids["ok"])
    _sql(db, "INSERT INTO commands (id, run_id, type, stage, idempotency_key, status, result_json, "
             "created_at) VALUES ('cmd-p', ?, 'pause', NULL, 'k3', 'applied', '{}', "
             "'2026-09-12T18:00:00+00:00')", ids["ok"])
    esperadas |= {"video.editado:cmd-e", "etapa.refeita:cmd-r"}

    # lotes de Short
    _sql(db, "INSERT INTO shorts_lotes (id, run_id, status, roteiro_sha256, criado_em, concluido_em) "
             "VALUES ('lote-ok', ?, 'pronto', 'h', '2026-09-12T19:00:00+00:00', '2026-09-12T19:01:00+00:00')",
         ids["ok"])
    _sql(db, "INSERT INTO shorts_lotes (id, run_id, status, roteiro_sha256, erro, criado_em) "
             "VALUES ('lote-ruim', ?, 'falhou', 'h', 'modelo caiu', '2026-09-12T19:10:00+00:00')",
         ids["falha"])
    _sql(db, "INSERT INTO shorts_lotes (id, run_id, status, roteiro_sha256, criado_em) "
             "VALUES ('lote-gerando', ?, 'gerando', 'h', '2026-09-12T19:20:00+00:00')", ids["cancelada"])
    _sql(db, "INSERT INTO shorts_lotes (id, run_id, status, roteiro_sha256, criado_em, concluido_em) "
             "VALUES ('lote-importada', ?, 'pronto', 'h', '2026-09-12T19:30:00+00:00', "
             "'2026-09-12T19:31:00+00:00')", ids["importada"])
    esperadas |= {"shorts.lote_gerado:lote-ok", "shorts.lote_falhou:lote-ruim",
                   "shorts.lote_gerado:lote-importada"}

    # pautas
    _sql(db, "INSERT INTO contas (id, nome) VALUES (?, 'Joel')", CONTA)
    _sql(db, "INSERT INTO mente_canal_sessoes (id, canal_id, tipo, estado, conta_id, modelo, ferramentas, "
             "custo_usd, iniciada_em, terminada_em) VALUES ('s-ciclo', ?, 'ciclo_diario', 'concluida', ?, 'm', "
             "3, 0.5, '2026-09-12T06:00:00+00:00', '2026-09-12T06:05:00+00:00')", CANAL, CONTA)
    _sql(db, "INSERT INTO mente_canal_sessoes (id, canal_id, tipo, estado, conta_id, modelo, iniciada_em, "
             "terminada_em) VALUES ('s-conversa', ?, 'conversa', 'concluida', ?, 'm', "
             "'2026-09-12T07:00:00+00:00', '2026-09-12T07:01:00+00:00')", CANAL, CONTA)
    _sql(db, "INSERT INTO mente_canal_sessoes (id, canal_id, tipo, estado, conta_id, modelo, iniciada_em) "
             "VALUES ('s-andando', ?, 'ciclo_manual', 'em_andamento', ?, 'm', '2026-09-12T08:00:00+00:00')",
         CANAL, CONTA)
    esperadas.add("mente.sessao_concluida:s-ciclo")
    _sql(db, "INSERT INTO aprovacoes_pauta (id, conta_id, canal_id, revisao, pauta, fluxo_id, run_id, "
             "criada_em, origem) VALUES ('ap-criador', ?, ?, 1, ?, 'padrao', ?, '2026-09-12T09:00:00+00:00', "
             "'criador')", CONTA, CANAL, json.dumps({"titulo": "Pauta A", "tema": "t"}), ids["ok"])
    _sql(db, "INSERT INTO aprovacoes_pauta (id, conta_id, canal_id, revisao, pauta, fluxo_id, run_id, "
             "criada_em, origem, mente_sessao_id) VALUES ('ap-mente', ?, ?, 0, ?, 'padrao', ?, "
             "'2026-09-12T09:30:00+00:00', 'mente', 's-ciclo')", CONTA, CANAL,
         json.dumps({"tema": "Pauta B"}), ids["falha"])
    esperadas |= {"pauta.aprovada:ap-criador", "pauta.aprovada:ap-mente"}

    # eventos da Mente
    mente = MenteRepository(db)
    mente.ativar(CANAL, CONTA)
    mente.pausar(CANAL, CONTA)
    _sql(db, "INSERT INTO mente_canal_referencias (canal_id, ref_canal_id, titulo, estado, origem, "
             "criada_em, atualizada_em) VALUES (?, 'UCref', 'Canal Ref', 'lista', 'criador', 'x', 'x')", CANAL)
    ev_ref = _evento(db, "referencia_adicionada", "UCref")
    ev_flx = _evento(db, "fluxo_aprovado", json.dumps({"fluxo_id": "fluxo-x", "versao": "abc", "motivo": "bom"}))
    ev_dec = _evento(db, "decisao_aprovada", json.dumps({"decisao_id": "d"}))  # não é relido
    with db.connection() as conn:
        eventos = {r["id"]: r["acao"] for r in conn.execute("SELECT id, acao FROM mente_canal_eventos")}
    for evento_id, acao in eventos.items():
        if acao == "ativar":
            esperadas.add(f"mente.ativada:{evento_id}")
        elif acao == "pausar":
            esperadas.add(f"mente.pausada:{evento_id}")
    esperadas |= {f"referencia.adicionada:{ev_ref}", f"fluxo.aprovado:{ev_flx}"}
    assert ev_dec in eventos

    # decisões, fluxo da Mente e lição
    plano = PlanoRepository(db)
    pendente, _ = plano.criar_decisao(CANAL, "run_reprovada", titulo="Falhou", detalhe={}, quando=T0,
                                      run_id=ids["falha"])
    aprovada, _ = plano.criar_decisao(CANAL, "video", titulo="Vídeo", detalhe={}, quando=T0, run_id=ids["ok"])
    plano.resolver(CANAL, aprovada["id"], "aprovar", conta=CONTA, motivo=None, quando=T1)
    esperadas |= {f"decisao.criada:{pendente['id']}", f"decisao.criada:{aprovada['id']}",
                  f"decisao.aprovada:{aprovada['id']}"}
    _sql(db, "INSERT INTO mente_canal_fluxo_versoes (canal_id, fluxo_id, versao, estado, origem, sessao_id, "
             "criada_em) VALUES (?, 'fluxo-m', 'v1', 'experimental', 'mente', 's-ciclo', "
             "'2026-09-12T11:00:00+00:00')", CANAL)
    _sql(db, "INSERT INTO mente_canal_fluxo_versoes (canal_id, fluxo_id, versao, estado, origem, criada_em) "
             "VALUES (?, 'fluxo-c', 'v1', 'experimental', 'criador', '2026-09-12T11:00:00+00:00')", CANAL)
    esperadas.add(f"fluxo.criado:{CANAL}:fluxo-m")
    licao = _sql(db, "INSERT INTO mente_canal_licoes (canal_id, sessao_id, regra, confianca, amostra, "
                     "videos_json, criada_em) VALUES (?, 's-ciclo', 'regra', 'baixa', 2, '[]', "
                     "'2026-09-12T12:00:00+00:00')", CANAL)
    esperadas.add(f"licao.registrada:{licao}")

    # publicações
    _sql(db, "INSERT INTO mente_canal_publicacoes (run_id, canal_id, publicar_em, titulo, criada_em) "
             "VALUES (?, ?, '2026-12-10T21:00:00+00:00', 't', 'x')", ids["pub_agendada"], CANAL)
    _publicacao(runs, ids["pub_agendada"], publicar_em="2026-12-10T21:00:00+00:00")
    _publicacao(runs, ids["pub_cancelada"], agendamento_cancelado_em="2026-12-02T10:00:00Z")
    _publicacao(runs, ids["pub_falhou"], etapa="falhou", erro="boom", erro_codigo="youtube_erro")
    _publicacao(runs, ids["pub_enviada"])
    _publicacao(runs, ids["ok"], etapa="enviando")
    _publicacao(runs, ids["importada"], publicar_em="2026-12-10T21:00:00+00:00")
    esperadas |= {
        f"publicacao.agendada:{ids['pub_agendada']}:v-{ids['pub_agendada'][:6]}",
        f"publicacao.agendada:{ids['pub_cancelada']}:v-{ids['pub_cancelada'][:6]}",
        f"publicacao.falhou:{ids['pub_falhou']}:2026-09-13T12:00:00.000000+00:00",
        f"publicacao.enviada:{ids['pub_enviada']}:v-{ids['pub_enviada'][:6]}",
        f"publicacao.agendada:{ids['importada']}:v-{ids['importada'][:6]}",
    }
    _sql(db, "DELETE FROM atividades")
    return ids, esperadas


@pytest.fixture
def runs(tmp_path):
    pasta = tmp_path / "runs"
    pasta.mkdir()
    return pasta


def test_preencher_gera_os_marcos_de_cada_fonte(db, runs):
    ids, esperadas = _montar(db, runs)
    with capture_logs() as logs:
        n = preencher(db, runs, FUSO)
    linhas = _linhas(db)
    assert {linha["chave"] for linha in linhas} == esperadas
    assert n == len(esperadas)
    assert {linha["origem"] for linha in linhas} == {"retroativo"}
    # execução importada: publicação e lote entram, os marcos video.* não
    assert any(c.startswith("publicacao.") and ids["importada"] in c for c in esperadas)
    assert not any(c.startswith("video.") and ids["importada"] in c for c in esperadas)
    assert not any(ids["sem_canal"] in chave for chave in esperadas)
    assert {"event": "atividades_retroativas_sem_canal", "execucoes": 1, "log_level": "info"} in logs
    por_chave = {linha["chave"]: linha for linha in linhas}
    assert por_chave[f"pauta.aprovada:ap-mente"]["ator"] == "mente"
    assert por_chave["pauta.aprovada:ap-mente"]["sessao_id"] == "s-ciclo"
    assert por_chave["pauta.aprovada:ap-criador"]["conta_id"] == CONTA
    agendada = por_chave[f"publicacao.agendada:{ids['pub_agendada']}:v-{ids['pub_agendada'][:6]}"]
    assert agendada["ator"] == "mente" and "10/12 às 18:00" in agendada["titulo"]
    enviada = por_chave[f"publicacao.enviada:{ids['pub_enviada']}:v-{ids['pub_enviada'][:6]}"]
    assert enviada["ator"] is None


def test_duas_vezes_da_o_mesmo_resultado(db, runs):
    _montar(db, runs)
    n1 = preencher(db, runs, FUSO)
    antes = _linhas(db)
    assert preencher(db, runs, FUSO) == 0 and _linhas(db) == antes and n1 == len(antes)


def test_retroativo_nao_duplica_o_que_foi_gravado_ao_vivo(db, runs):
    # Caminhos reais ao vivo: fila, worker, Mente, decisão. A publicação usa o mesmo construtor.
    control_plane = ControlPlaneService(db, now=lambda: T0)
    run = control_plane.enqueue_video(
        tema="Tema", tese=None, priority=50, config_snapshot={}, workflow_version=1, git_commit="x",
        canal_id=CANAL, conta_id=CONTA)[1].id
    with db.transaction(immediate=True) as conn:
        from forge.domain.operacao import StageStatus
        from forge.repositories.operacao import OperacaoRepository
        repo = OperacaoRepository(conn)
        for etapa in repo.current_stages(run):
            if etapa.stage is not StageName.VALIDACAO:
                repo.save_stage(etapa.model_copy(update={"status": StageStatus.SUCCEEDED}))
    _worker(db, {StageName.VALIDACAO: _Executor(StageResult(gate_status="approved"))}, T1).run_once()
    MenteRepository(db).ativar(CANAL, CONTA)
    plano = PlanoRepository(db)
    decisao, _ = plano.criar_decisao(CANAL, "video", titulo="Vídeo", detalhe={}, quando=T0, run_id=run)
    plano.resolver(CANAL, decisao["id"], "aprovar", conta=CONTA, motivo=None, quando=T1)
    from forge.domain.atividade import marco_publicacao_concluida
    from forge.services.atividades import registrar
    _publicacao(runs, run, publicar_em="2026-12-10T21:00:00+00:00", atualizado_em="2026-09-13T12:00:00Z",
                video_id="vid1", titulo="Título do vídeo")
    registrar(db, marco_publicacao_concluida(
        run, CANAL, "vid1", "Título do vídeo", {}, "2026-12-10T21:00:00+00:00",
        ler_instante("2026-09-13T12:00:00Z"), FUSO, None, CONTA))

    ao_vivo = {linha["chave"]: linha for linha in _linhas(db)}
    assert {f"video.criado:{run}", f"video.concluido:{run}:{instante(T1)}", f"decisao.criada:{decisao['id']}",
            f"decisao.aprovada:{decisao['id']}", f"publicacao.agendada:{run}:vid1"} <= set(ao_vivo)
    assert any(chave.startswith("mente.ativada:") for chave in ao_vivo)
    preencher(db, runs, FUSO)
    depois = {linha["chave"]: linha for linha in _linhas(db)}
    assert set(depois) == set(ao_vivo)  # nenhuma chave nova, nenhuma duplicada
    assert depois == ao_vivo  # e as linhas ao vivo seguem intactas (origem "ao_vivo")
    assert {linha["origem"] for linha in depois.values()} == {"ao_vivo"}


def test_publicacao_com_agendamento_cancelado_entra_como_agendada(db, runs):
    sem_evento, com_evento = _run(db), _run(db)
    for run in (sem_evento, com_evento):
        _status(db, run, "completed")
        _publicacao(runs, run, agendamento_cancelado_em="2026-12-02T10:00:00Z", video_id=f"v-{run[:6]}")
    _evento(db, "agendamento_cancelado", json.dumps(
        {"run_id": com_evento, "video_id": f"v-{com_evento[:6]}", "publicar_em": "2026-12-10T21:00:00+00:00"}))
    _sql(db, "DELETE FROM atividades")
    preencher(db, runs, FUSO)
    linhas = {linha["chave"]: linha for linha in _linhas(db)}
    assert linhas[f"publicacao.agendada:{sem_evento}:v-{sem_evento[:6]}"]["titulo"] == \
        "Vídeo longo agendado no YouTube"
    assert linhas[f"publicacao.agendada:{com_evento}:v-{com_evento[:6]}"]["titulo"] == \
        "Vídeo longo agendado para 10/12 às 18:00"
    cancelamentos = [c for c in linhas if c.startswith("publicacao.agendamento_cancelado:")]
    assert len(cancelamentos) == 1
    assert linhas[cancelamentos[0]]["run_id"] == com_evento


def test_datas_em_formatos_misturados_viram_instante(db, runs):
    run = _run(db)
    _status(db, run, "completed", finished="2026-09-12T16:30:00Z")
    _sql(db, "UPDATE runs SET created_at='2026-09-12T15:30:00' WHERE id=?", run)
    _publicacao(runs, run, atualizado_em="2026-09-13T12:00:00Z", publicar_em="2026-12-10T21:00:00-03:00")
    _sql(db, "DELETE FROM atividades")
    preencher(db, runs, FUSO)
    linhas = {linha["tipo"]: linha for linha in _linhas(db)}
    assert linhas["video.criado"]["ocorrido_em"] == "2026-09-12T15:30:00.000000+00:00"
    assert linhas["video.concluido"]["ocorrido_em"] == "2026-09-12T16:30:00.000000+00:00"
    assert linhas["publicacao.agendada"]["ocorrido_em"] == "2026-09-13T12:00:00.000000+00:00"
    assert "10/12 às 21:00" in linhas["publicacao.agendada"]["titulo"]


def test_linha_ilegivel_e_pulada(db, runs):
    boa, ruim, ruim_pub = _run(db), _run(db), _run(db)
    _status(db, boa, "completed")
    _status(db, ruim_pub, "completed")
    _sql(db, "UPDATE runs SET config_snapshot_json='nao e json' WHERE id=?", ruim)
    _publicacao(runs, boa)
    (runs / ruim_pub / "video").mkdir(parents=True)
    (runs / ruim_pub / "video" / "publicacao.json").write_text("{corrompido", encoding="utf-8")
    _evento(db, "fluxo_aprovado", "isto não é json")
    _evento(db, "ativar")
    _sql(db, "INSERT INTO mente_canal_sessoes (id, canal_id, tipo, estado, modelo, iniciada_em, terminada_em) "
             "VALUES ('s-ruim', ?, 'ciclo_diario', 'concluida', 'm', 'lixo', 'lixo')", CANAL)
    _sql(db, "INSERT INTO mente_canal_sessoes (id, canal_id, tipo, estado, modelo, iniciada_em, terminada_em) "
             "VALUES ('s-sem-inicio', ?, 'ciclo_diario', 'concluida', 'm', 'lixo', '2026-09-12T06:05:00+00:00')",
         CANAL)
    _sql(db, "INSERT INTO mente_canal_decisoes (id, canal_id, tipo, estado, titulo, decidido_por, decidido_em, "
             "criada_em) VALUES ('d-ruim', ?, 'video', 'aprovada', 'T', ?, 'lixo', '2026-09-12T06:05:00+00:00')",
         CANAL, CONTA)
    _evento(db, "agendamento_cancelado", json.dumps({"run_id": "../fora", "video_id": "v"}))
    _sql(db, "DELETE FROM atividades")
    with capture_logs() as logs:
        preencher(db, runs, FUSO)
    ignoradas = {(g["fonte"], g["id"]) for g in logs if g["event"] == "atividade_retroativa_ignorada"}
    assert ("runs", ruim) in ignoradas and ("publicacao.json", ruim_pub) in ignoradas
    assert any(fonte == "mente_canal_eventos" for fonte, _ in ignoradas)
    assert ("mente_canal_sessoes", "s-ruim") not in ignoradas  # as duas datas ilegíveis: como ao vivo, grava
    assert ("mente_canal_decisoes", "d-ruim") in ignoradas
    assert sum(1 for g in logs if g["event"] == "atividade_retroativa_ignorada" and g["id"] == ruim_pub) == 1
    assert "mente.sessao_concluida:s-sem-inicio" in _chaves(db)  # iniciada_em ilegível: grava mesmo assim
    assert "decisao.criada:d-ruim" in _chaves(db) and "decisao.aprovada:d-ruim" not in _chaves(db)
    assert not any("fora" in c for c in _chaves(db))
    chaves = _chaves(db)
    assert f"video.criado:{boa}" in chaves and f"video.criado:{ruim_pub}" in chaves
    assert any(chave.startswith("publicacao.enviada:") for chave in chaves)
    assert any(chave.startswith("mente.ativada:") for chave in chaves)
    assert not any(ruim in chave for chave in chaves)


def test_uma_vez_grava_a_marca_e_nao_repete(db, runs):
    _montar(db, runs)
    n = preencher_uma_vez(db, runs, FUSO)
    assert n is not None and n > 0
    with db.connection() as conn:
        marca = conn.execute("SELECT * FROM atividades_retroativas").fetchone()
    assert marca["id"] == 1 and marca["marcos"] == n
    antes = _linhas(db)
    assert preencher_uma_vez(db, runs, FUSO) is None
    assert _linhas(db) == antes


def test_falha_no_meio_nao_grava_a_marca(db, runs, monkeypatch):
    _montar(db, runs)
    real = atividades_retroativas.registrar
    chamadas = []

    def quebra(alvo, marco):
        chamadas.append(marco.chave)
        if len(chamadas) == 3:
            raise RuntimeError("disco cheio")
        return real(alvo, marco)

    monkeypatch.setattr(atividades_retroativas, "registrar", quebra)
    with pytest.raises(RuntimeError):
        preencher_uma_vez(db, runs, FUSO)
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM atividades_retroativas").fetchone()[0] == 0
    assert _linhas(db) == []  # a transação inteira voltou
    monkeypatch.setattr(atividades_retroativas, "registrar", real)
    assert preencher_uma_vez(db, runs, FUSO) is not None


def test_sessao_sem_terminada_em_cai_na_data_de_inicio(db, runs):
    _sql(db, "INSERT INTO mente_canal_sessoes (id, canal_id, tipo, estado, modelo, iniciada_em, terminada_em) "
             "VALUES ('s-aberta', ?, 'ciclo_diario', 'falhou', 'm', '2026-09-12T06:00:00+00:00', NULL)", CANAL)
    _sql(db, "DELETE FROM atividades")
    with capture_logs() as logs:
        preencher(db, runs, FUSO)
    linha = next(r for r in _linhas(db) if r["chave"] == "mente.sessao_falhou:s-aberta")
    assert linha["ocorrido_em"].startswith("2026-09-12T06:00:00")
    assert not any(g["event"] == "atividade_retroativa_ignorada" and g["id"] == "s-aberta" for g in logs)


def test_decisao_resolvida_sem_decidido_em_mantem_a_criacao(db, runs):
    _sql(db, "INSERT INTO mente_canal_decisoes (id, canal_id, tipo, estado, titulo, decidido_por, decidido_em, "
             "criada_em) VALUES ('d-nula', ?, 'video', 'aprovada', 'T', ?, NULL, '2026-09-12T06:05:00+00:00')",
         CANAL, CONTA)
    _sql(db, "DELETE FROM atividades")
    with capture_logs() as logs:
        preencher(db, runs, FUSO)
    chaves = _chaves(db)
    assert "decisao.criada:d-nula" in chaves and "decisao.aprovada:d-nula" not in chaves
    assert any(g["event"] == "atividade_retroativa_ignorada" and g["id"] == "d-nula" for g in logs)


def test_marca_nao_e_gravada_quando_nenhum_marco_entrou_por_falha(db, runs, monkeypatch):
    _montar(db, runs)
    monkeypatch.setattr(atividades_retroativas, "registrar", lambda alvo, marco: False)
    with capture_logs() as logs:
        n = preencher_uma_vez(db, runs, FUSO)
    assert n == 0
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM atividades_retroativas").fetchone()[0] == 0
    incompleto = [g for g in logs if g["event"] == "atividades_retroativas_incompleto"]
    assert len(incompleto) == 1 and incompleto[0]["marcos"] > 0 and incompleto[0]["entraram"] == 0


def test_tudo_ja_gravado_ainda_recebe_a_marca(db, runs):
    _montar(db, runs)
    preencher(db, runs, FUSO)
    assert preencher_uma_vez(db, runs, FUSO) == 0
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM atividades_retroativas").fetchone()[0] == 1


def test_marcos_do_passado_so_le(db, runs):
    _montar(db, runs)
    marcos = marcos_do_passado(db, runs, FUSO)
    assert marcos and {m.origem for m in marcos} == {"retroativo"}
    assert _linhas(db) == []
