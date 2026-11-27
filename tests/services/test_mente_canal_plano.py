from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from forge.domain.board_criativo import Pauta, RascunhoBoard
from forge.domain.mente_canal_plano import AgendarPublicacao, DecisaoInvalida, NovaPautaMente, PropostaPromocao
from forge.domain.shorts import PropostaShort, TrechoBase
from forge.infrastructure.config import Settings
from forge.repositories.board_criativo import BoardRepository, aprovacoes_do_canal
from forge.repositories.connection import Database
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.repositories.schema import init_db
from forge.repositories.shorts import ShortsRepository
from forge.services.control_plane import ControlPlaneService
from forge.services.mente_canal_execucao import RecusaRegra
from forge.services.mente_canal_plano import MARCA_MENTE, ExecutoresMente, PlanoMente
from forge.domain.fluxo_geracao import versao_fluxo
from forge.repositories.mente_canal_experimentos import ExperimentosRepository
from forge.repositories.mente_canal_plano import PlanoRepository
from forge.services.publicacao import (
    CanalDesconhecido, EstadoPublicacao, JaPublicado, OrdemDoShortRecusada, PublicacaoEmAndamento,
    PublicacaoRecusada, _gravar, ler_estado,
)
from forge.services.shorts import sha_roteiro
from forge.services.youtube import YouTubeAuthError, YouTubeError, YouTubeQuotaError

C = "UC" + "c" * 22
OUTRO = "UC" + "o" * 22
CONTA = "dono"
AGORA = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


@dataclass
class Falsos:
    lotes: list = field(default_factory=list)
    publicacoes: list = field(default_factory=list)
    cancelamentos: list = field(default_factory=list)
    erro_publicar: Exception | None = None
    cancelar_erro: Exception | None = None

    def _cancelar(self, video_id) -> None:
        if self.cancelar_erro is not None:
            raise self.cancelar_erro
        self.cancelamentos.append(video_id)

    def _publicar(self, run_dir, titulo, quando) -> None:
        if self.erro_publicar is not None:
            raise self.erro_publicar
        self.publicacoes.append((run_dir, titulo, quando))

    def executores(self) -> ExecutoresMente:
        return ExecutoresMente(
            gerar_lote=lambda lote, run_dir, sha: self.lotes.append((lote, run_dir, sha)),
            publicar=self._publicar,
            cancelar_agendamento=self._cancelar,
        )


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "p.db")
    init_db(db)
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO contas (id, nome) VALUES (?, 'n')", (CONTA,))
        conn.execute("INSERT INTO contas (id, nome) VALUES ('outra', 'n')")
        conn.execute("INSERT INTO acesso_canais (conta_id, canal_id, titulo) VALUES (?, ?, 't')", (CONTA, C))
        conn.execute("INSERT INTO acesso_canais (conta_id, canal_id, titulo) VALUES ('outra', ?, 't')", (OUTRO,))
        conn.execute(
            "INSERT INTO mente_canal_sessoes (id, canal_id, tipo, estado, modelo, iniciada_em) "
            "VALUES ('s1', ?, 'ciclo_diario', 'em_andamento', 'm', 'x')", (C,))
    return db


@pytest.fixture
def settings(tmp_path):
    # Teto diário alto aqui: os testes do limite diário fixam o próprio valor.
    return Settings(_env_file=None, studio_runs_dir=tmp_path / "runs", mente_canal_videos_por_dia=10)


@pytest.fixture
def falsos():
    return Falsos()


def _plano(db, settings, falsos, *, dono=CONTA, canal=C, **kw):
    return PlanoMente(db, settings, canal, dono=dono, sessao_id="s1", executores=falsos.executores(),
                      agora=lambda: AGORA, **kw)


def _pauta(**kw):
    base = dict(fluxo_id="padrao", tema="Tema", promessa="Promessa", blocos=["b1"], justificativa="porque")
    return NovaPautaMente(**{**base, **kw})


def _run(db, *, canal=C, snapshot=None, status="completed", criada_em=None):
    with db.transaction(immediate=True) as conn:
        _, run = ControlPlaneService.enfileirar(
            conn, tema="t", tese=None, priority=50, config_snapshot=snapshot or {},
            workflow_version=1, git_commit="x", canal_id=canal)
        conn.execute("UPDATE runs SET status=? WHERE id=?", (status, run.id))
        if criada_em:
            conn.execute("UPDATE runs SET created_at=? WHERE id=?", (criada_em.isoformat(), run.id))
    return run.id


def test_gerar_video_enfileira_sem_tocar_board(db, settings, falsos):
    board = RascunhoBoard(revisao=2, pauta=Pauta(tema="do dono", blocos=["x"]))
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO boards_criativos (conta_id, canal_id, dados) VALUES (?, ?, ?)",
                     (CONTA, C, board.model_dump_json()))
        antes = conn.execute("SELECT dados FROM boards_criativos").fetchone()[0]
    r = _plano(db, settings, falsos).gerar_video(_pauta())
    assert r["publicacao"] == "requer_aprovacao" and r["estado_fluxo"] == "experimental"
    assert r["fluxo_id"] == "padrao"
    with db.connection() as conn:
        snap = json.loads(conn.execute("SELECT config_snapshot_json FROM runs WHERE id=?",
                                       (r["run_id"],)).fetchone()[0])
        assert conn.execute("SELECT dados FROM boards_criativos").fetchone()[0] == antes
        ap = conn.execute("SELECT * FROM aprovacoes_pauta WHERE id=?", (r["aprovacao_id"],)).fetchone()
    assert {"fluxo_geracao", "pauta_aprovada", MARCA_MENTE} <= set(snap)
    assert "revisao_editorial" not in snap
    assert snap[MARCA_MENTE] == {"sessao_id": "s1"}
    assert snap["pauta_aprovada"]["aprovacao_id"] == r["aprovacao_id"]
    assert ap["origem"] == "mente" and ap["mente_sessao_id"] == "s1"
    assert [a["id"] for a in aprovacoes_do_canal(db, CONTA, C)] == [r["aprovacao_id"]]
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO mente_canal_fluxo_versoes (canal_id, fluxo_id, versao, estado, origem, criada_em) "
            "VALUES (?, 'padrao', ?, 'aprovado', 'embutido', 'x')", (C, r["versao"]))
    r2 = _plano(db, settings, falsos).gerar_video(_pauta())
    assert r2["publicacao"] == "automatica" and r2["estado_fluxo"] == "aprovado"


def test_gerar_video_recusas(db, settings, falsos):
    with pytest.raises(RecusaRegra) as e:
        _plano(db, settings, falsos).gerar_video(_pauta(fluxo_id="inexistente"))
    assert e.value.codigo == "fluxo_desconhecido"
    with pytest.raises(RecusaRegra) as e:
        _plano(db, settings, falsos).gerar_video(_pauta(licoes=[999]))
    assert e.value.codigo == "licao_desconhecida"
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
    with pytest.raises(RecusaRegra) as e:
        _plano(db, settings, falsos, dono="outra").gerar_video(_pauta())
    assert e.value.codigo == "sem_acesso"


def test_gerar_video_marca_licao(db, settings, falsos):
    repo = EstudosRepository(db)
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT INTO mente_canal_licoes (canal_id, regra, confianca, amostra, videos_json, criada_em) "
            "VALUES (?, 'l', 'baixa', 1, '[]', 'x')", (C,))
    lid = repo.licoes(C)[0]["id"]
    r = _plano(db, settings, falsos).gerar_video(_pauta(licoes=[lid]))
    ap = repo.licoes(C)[0]["aplicacoes"]
    assert ap[0]["tipo"] == "video" and ap[0]["run_id"] == r["run_id"] and ap[0]["sessao_id"] == "s1"


def test_limite_de_geracoes(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_max_geracoes_semana": 1})
    _run(db, snapshot={MARCA_MENTE: {"sessao_id": None}}, criada_em=AGORA - timedelta(days=8))
    plano = _plano(db, settings, falsos)
    assert plano.geracoes_semana() == 0
    plano.gerar_video(_pauta())
    assert plano.geracoes_semana() == 1
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta())
    assert e.value.codigo == "limite_semanal_geracoes"


def _longo(db, settings, canal=C, formato=None):
    rid = _run(db, canal=canal, snapshot={"formato": formato} if formato else {})
    video = Path(settings.studio_runs_dir) / rid / "video"
    video.mkdir(parents=True)
    (video / "roteiro.json").write_text('{"x": 1}', encoding="utf-8")
    return rid


def test_gerar_shorts_derivados(db, settings, falsos):
    rid = _longo(db, settings)
    plano = _plano(db, settings, falsos)
    r = plano.gerar_shorts_derivados(rid)
    assert r["estado"] == "gerando"
    lote, run_dir, sha = falsos.lotes[0]
    assert lote == r["lote_id"] and run_dir == Path(settings.studio_runs_dir) / rid and len(sha) == 64
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_shorts_derivados(rid)
    assert e.value.codigo == "lote_em_andamento"
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_shorts_derivados(_longo(db, settings, canal=OUTRO))
    assert e.value.codigo == "run_desconhecida"
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_shorts_derivados(_longo(db, settings, formato="short"))
    assert e.value.codigo == "run_inelegivel_shorts"
    assert plano.propostas_short(rid)["lotes"][0]["desatualizado"] is False
    with pytest.raises(RecusaRegra) as e:
        plano.propostas_short(_longo(db, settings, canal=OUTRO))
    assert e.value.codigo == "run_desconhecida"


def _lote_pronto(db, settings, rid, n=2):
    repo = ShortsRepository(db)
    lote = repo.reservar_lote(rid, sha_roteiro(Path(settings.studio_runs_dir) / rid))
    repo.concluir_lote(lote, [
        PropostaShort(gancho=f"G{i}?", ideia="i", trecho_base=TrechoBase(secao="Gancho", trecho="t"),
                      fontes=["a/b"]) for i in range(n)], [])
    return [p.id for p in repo.listar(rid)[0].propostas]


def test_aprovar_short_marca_e_conta(db, settings, falsos):
    rid = _longo(db, settings)
    ids = _lote_pronto(db, settings, rid)
    plano = _plano(db, settings, falsos)
    r = plano.aprovar_short(ids[0])
    with db.connection() as conn:
        snap = json.loads(conn.execute("SELECT config_snapshot_json FROM runs WHERE id=?",
                                       (r["run_id"],)).fetchone()[0])
    assert snap["formato"] == "short" and snap[MARCA_MENTE]["sessao_id"] == "s1"
    assert plano.shorts_semana() == 1 and plano.geracoes_semana() == 0
    ShortsRepository(db).descartar([ids[1]])
    with pytest.raises(RecusaRegra) as e:
        plano.aprovar_short(ids[1])
    assert e.value.codigo == "proposta_descartada"
    with pytest.raises(RecusaRegra) as e:
        plano.aprovar_short("nao-existe")
    assert e.value.codigo == "proposta_desconhecida"
    outro_ids = _lote_pronto(db, settings, _longo(db, settings, canal=OUTRO))
    with pytest.raises(RecusaRegra) as e:
        plano.aprovar_short(outro_ids[0])
    assert e.value.codigo == "proposta_desconhecida"


def test_aprovacao_do_criador_na_revisao_0_apos_a_mente(db, settings, falsos):
    mente = _plano(db, settings, falsos).gerar_video(_pauta())
    board = RascunhoBoard(revisao=0, pauta=Pauta(tema="C", promessa="P", blocos=["b"]), fluxo_id="padrao")
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO boards_criativos (conta_id, canal_id, dados) VALUES (?, ?, ?)",
                     (CONTA, C, board.model_dump_json()))
    runs = []

    def criar_run(conn, _board, _id):
        runs.append(_run_na(conn))
        return runs[-1]

    repo = BoardRepository(db, CONTA, C)
    ap, criada = repo.aprovar(0, lambda b: None, criar_run)
    assert criada and ap["id"] != mente["aprovacao_id"] and ap["run_id"] != mente["run_id"]
    ap2, criada2 = repo.aprovar(0, lambda b: None, criar_run)
    assert not criada2 and ap2["id"] == ap["id"] and len(runs) == 1


def _run_na(conn):
    _, run = ControlPlaneService.enfileirar(
        conn, tema="t", tese=None, priority=50, config_snapshot={},
        workflow_version=1, git_commit="x", canal_id=C)
    return run.id


def test_aprovar_short_repetido_no_limite_devolve_a_mesma_run(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_max_shorts_semana": 1})
    ids = _lote_pronto(db, settings, _longo(db, settings))
    plano = _plano(db, settings, falsos)
    primeira = plano.aprovar_short(ids[0])
    assert plano.shorts_semana() == 1
    assert plano.aprovar_short(ids[0]) == primeira
    with pytest.raises(RecusaRegra) as e:
        plano.aprovar_short(ids[1])
    assert e.value.codigo == "limite_semanal_shorts"
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 2  # longo + 1 short


def test_limite_conferido_na_transacao_que_cria_a_run(db, settings, falsos):
    """Entre a checagem rápida e a criação outra geração chega: a checagem da transação recusa."""
    settings = settings.model_copy(update={"mente_canal_max_geracoes_semana": 1})
    plano = _plano(db, settings, falsos)
    original = plano._conferir_limite
    chamadas = []

    def rapida_cega(conn=None):
        chamadas.append(conn)
        if conn is None:
            _run(db, snapshot={MARCA_MENTE: {"sessao_id": None}})  # concorrente grava depois da checagem rápida
            return
        original(conn)

    plano._conferir_limite = rapida_cega
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta())
    assert e.value.codigo == "limite_semanal_geracoes" and chamadas[-1] is not None
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM aprovacoes_pauta").fetchone()[0] == 0


# --- Task 3: publicação, fila, calendário, cancelamento --------------------
VERSAO = versao_fluxo(None)


def _run_pronta(db, settings, *, marca=True, status="completed", snapshot=None, titulos=3):
    snap = dict(snapshot or {})
    if marca:
        snap[MARCA_MENTE] = {"sessao_id": "s1"}
    run_id = _run(db, snapshot=snap, status=status)
    video = Path(settings.studio_runs_dir) / run_id / "video"
    video.mkdir(parents=True)
    (video / "embalagem.json").write_text(json.dumps({
        "titulos": [{"texto": f"Título {i}", "angulo": "pergunta"} for i in range(1, titulos + 1)],
        "thumbnail": {"texto": "x", "prompt": "y"}, "descricao": "d", "tags": ["a"],
        "comentario_fixado": "?",
    }), encoding="utf-8")
    return run_id


def _estado_fluxo(db, estado, versao=VERSAO):
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO mente_canal_fluxo_versoes (canal_id, fluxo_id, versao, estado, origem, "
            "criada_em) VALUES (?, 'padrao', ?, ?, 'embutido', 'x')", (C, versao, estado))


def _agendar(plano, run_id, horas=13, **kw):
    return plano.agendar_publicacao(
        AgendarPublicacao(run_id=run_id, publicar_em=AGORA + timedelta(hours=horas), **kw))


def _eventos(db, acao):
    with db.connection() as conn:
        return conn.execute("SELECT * FROM mente_canal_eventos WHERE acao=?", (acao,)).fetchall()


def test_fluxo_aprovado_agenda_sozinho(db, settings, falsos):
    _estado_fluxo(db, "aprovado")
    run_id = _run_pronta(db, settings)
    r = _agendar(_plano(db, settings, falsos), run_id)
    assert r == {"run_id": run_id, "publicar_em": (AGORA + timedelta(hours=13)).isoformat(),
                 "titulo": "Título 1", "estado": "enviando"}
    assert falsos.publicacoes == [(Path(settings.studio_runs_dir) / run_id, "Título 1",
                                   AGORA + timedelta(hours=13))]
    linhas = PlanoRepository(db).publicacoes(C)
    assert [(x["run_id"], x["titulo"], x["sessao_id"]) for x in linhas] == [(run_id, "Título 1", "s1")]


def test_experimental_vai_para_fila(db, settings, falsos):
    run_id = _run_pronta(db, settings)
    plano = _plano(db, settings, falsos)
    with pytest.raises(RecusaRegra) as e:
        _agendar(plano, run_id)
    assert e.value.codigo == "requer_aprovacao" and falsos.publicacoes == []
    decisao = PlanoRepository(db).decisao_da_run(C, run_id, "video")
    assert decisao["estado"] == "pendente" and decisao["id"] in str(e.value)
    assert decisao["detalhe"] == {"fluxo_id": "padrao", "versao": VERSAO,
                                  "estado_fluxo": "experimental", "formato": "longo"}
    assert decisao["titulo"] == "Título 1"
    plano.resolver_decisao(decisao["id"], "aprovar", conta="X", motivo=None)
    assert _agendar(plano, run_id)["estado"] == "enviando"
    assert len(falsos.publicacoes) == 1


def test_rebaixado_depois_de_gerar(db, settings, falsos):
    _estado_fluxo(db, "aprovado")
    run_id = _run_pronta(db, settings)
    _estado_fluxo(db, "rebaixado")
    with pytest.raises(RecusaRegra) as e:
        _agendar(_plano(db, settings, falsos), run_id)
    assert e.value.codigo == "requer_aprovacao" and falsos.publicacoes == []


def test_recusas_de_agenda(db, settings, falsos):
    _estado_fluxo(db, "aprovado")
    plano = _plano(db, settings, falsos)

    def recusa(run_id, **kw):
        with pytest.raises(RecusaRegra) as e:
            _agendar(plano, run_id, **kw)
        return e.value

    assert recusa("nao-existe").codigo == "run_desconhecida"
    assert recusa(_run_pronta(db, settings, marca=False)).codigo == "run_de_outro_autor"
    assert recusa(_run_pronta(db, settings, status="failed")).codigo == "run_nao_concluida"
    pronta = _run_pronta(db, settings)
    assert recusa(pronta, horas=11).codigo == "antecedencia_minima"
    recusada = _run_pronta(db, settings)
    d, _ = PlanoRepository(db).criar_decisao(
        C, "video", titulo="t", detalhe={}, quando=AGORA, run_id=recusada)
    PlanoRepository(db).resolver(C, d["id"], "recusar", conta="X", motivo="tema fraco", quando=AGORA)
    erro = recusa(recusada)
    assert erro.codigo == "recusada_pelo_criador" and "tema fraco" in str(erro)
    assert recusa(pronta, titulo=9).codigo == "titulo_invalido"
    falsos.erro_publicar = OrdemDoShortRecusada("antes do longo")
    assert recusa(pronta).codigo == "ordem_do_short"
    assert PlanoRepository(db).publicacoes(C) == []


@pytest.mark.parametrize("erro, esperado", [
    (YouTubeAuthError("x"), "reconectar"), (CanalDesconhecido("x"), "reconectar"),
    (YouTubeQuotaError("x"), "cota_youtube"), (YouTubeError("x"), "youtube_erro"),
    (JaPublicado("x"), "ja_publicado"), (PublicacaoEmAndamento("x"), "publicacao_em_andamento"),
    (PublicacaoRecusada("x"), "publicacao_recusada"),
])
def test_erros_do_executor_viram_recusa(db, settings, falsos, erro, esperado):
    _estado_fluxo(db, "aprovado")
    falsos.erro_publicar = erro
    with pytest.raises(RecusaRegra) as e:
        _agendar(_plano(db, settings, falsos), _run_pronta(db, settings))
    assert e.value.codigo == esperado and PlanoRepository(db).publicacoes(C) == []


def test_limite_de_publicacoes_por_semana_de_publicacao(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_max_publicacoes_semana": 2})
    _estado_fluxo(db, "aprovado")
    plano = _plano(db, settings, falsos)
    seg, qua = datetime(2026, 11, 30, 18, tzinfo=UTC), datetime(2026, 12, 2, 18, tzinfo=UTC)
    for quando in (seg, qua):
        PlanoRepository(db).registrar_publicacao(
            C, _run_pronta(db, settings), sessao_id="s1", publicar_em=quando, titulo="t", quando=AGORA)
    with pytest.raises(RecusaRegra) as e:
        plano.agendar_publicacao(AgendarPublicacao(
            run_id=_run_pronta(db, settings), publicar_em=datetime(2026, 12, 4, 18, tzinfo=UTC)))
    assert e.value.codigo == "limite_semanal_publicacoes"
    r = plano.agendar_publicacao(AgendarPublicacao(
        run_id=_run_pronta(db, settings), publicar_em=datetime(2026, 12, 8, 18, tzinfo=UTC)))
    assert r["estado"] == "enviando"


def test_sincronizar_e_idempotente(db, settings, falsos):
    _run_pronta(db, settings, status="failed")
    _run_pronta(db, settings)  # completed, experimental
    _run_pronta(db, settings, marca=False, status="failed")
    plano = _plano(db, settings, falsos)
    assert plano.sincronizar_decisoes() == 2
    assert plano.sincronizar_decisoes() == 0
    assert sorted(d["tipo"] for d in plano.decisoes()) == ["run_reprovada", "video"]
    reprovada = next(d for d in plano.decisoes() if d["tipo"] == "run_reprovada")
    assert reprovada["titulo"] == "t" and reprovada["detalhe"] == {"status": "failed"}


def _medir(db, settings, *, views=100):
    run_id = _run_pronta(db, settings)
    _gravar(Path(settings.studio_runs_dir) / run_id, EstadoPublicacao(
        etapa="concluida", titulo="t", video_id="vid1", canal_id=C))
    ExperimentosRepository(db).salvar_janela(
        C, "vid1", 7, views=views, pct=40.0, origem="analytics", quando=AGORA)
    return run_id


def test_propor_promocao(db, settings, falsos):
    plano = _plano(db, settings, falsos)
    proposta = PropostaPromocao(fluxo_id="padrao", versao=VERSAO, argumento="rende bem")
    with pytest.raises(RecusaRegra) as e:
        plano.propor_promocao(PropostaPromocao(fluxo_id="padrao", versao="0" * 12, argumento="x"))
    assert e.value.codigo == "fluxo_desconhecido"
    with pytest.raises(RecusaRegra) as e:
        plano.propor_promocao(proposta)
    assert e.value.codigo == "sem_amostra"
    _medir(db, settings)
    r = plano.propor_promocao(proposta)
    decisao = PlanoRepository(db).decisao(C, r["decisao_id"])
    assert decisao["tipo"] == "promocao" and decisao["detalhe"]["argumento"] == "rende bem"
    assert decisao["detalhe"]["placar"][0]["d7"]["amostra"] == 1
    with pytest.raises(RecusaRegra) as e:
        plano.propor_promocao(proposta)
    assert e.value.codigo == "proposta_pendente"
    plano.resolver_decisao(r["decisao_id"], "aprovar", conta="X", motivo=None)
    assert ExperimentosRepository(db).versao(C, "padrao", VERSAO)["estado"] == "aprovado"
    assert [dict(x)["conta_id"] for x in _eventos(db, "fluxo_aprovado")] == ["X"]
    with pytest.raises(RecusaRegra) as e:
        plano.propor_promocao(proposta)
    assert e.value.codigo == "ja_aprovado"


def test_aprovar_promocao_ja_aprovada_por_outro_caminho_nao_falha(db, settings, falsos):
    plano = _plano(db, settings, falsos)
    _medir(db, settings)
    r = plano.propor_promocao(PropostaPromocao(fluxo_id="padrao", versao=VERSAO, argumento="x"))
    _estado_fluxo(db, "aprovado")
    assert plano.resolver_decisao(r["decisao_id"], "aprovar", conta="X", motivo=None)["estado"] == "aprovada"


def test_resolver_decisao_valida_motivo(db, settings, falsos):
    plano = _plano(db, settings, falsos)
    d, _ = PlanoRepository(db).criar_decisao(
        C, "video", titulo="t", detalhe={}, quando=AGORA, run_id=_run_pronta(db, settings))
    with pytest.raises(ValueError):
        plano.resolver_decisao(d["id"], "recusar", conta="X", motivo="   ")
    with pytest.raises(ValueError):
        plano.resolver_decisao(d["id"], "aprovar", conta="X", motivo="a" * 501)
    r = plano.resolver_decisao(d["id"], "recusar", conta="X", motivo="  não  ")
    assert r["estado"] == "recusada" and r["motivo"] == "não"
    assert [x["id"] for x in plano.recusas_recentes()] == [d["id"]]
    with pytest.raises(DecisaoInvalida):
        plano.resolver_decisao(d["id"], "aprovar", conta="X", motivo=None)


def _agendada(db, settings, *, horas, marca=True, etapa="concluida", video_id="v1"):
    run_id = _run_pronta(db, settings, marca=marca)
    _gravar(Path(settings.studio_runs_dir) / run_id, EstadoPublicacao(
        etapa=etapa, titulo="Agendado", video_id=video_id, canal_id=C,
        publicar_em=(AGORA + timedelta(hours=horas)).strftime("%Y-%m-%dT%H:%M:%SZ")))
    return run_id


def test_calendario(db, settings, falsos):
    futuro = _agendada(db, settings, horas=30, marca=False)
    _agendada(db, settings, horas=-5)
    _agendada(db, settings, horas=40, etapa="falhou")
    producao = _run_pronta(db, settings, status="queued")
    pronta = _run_pronta(db, settings)
    plano = _plano(db, settings, falsos)
    plano.sincronizar_decisoes()
    cal = plano.calendario()
    assert [a["run_id"] for a in cal["agendados"]] == [futuro]
    a = cal["agendados"][0]
    assert a["origem"] == "criador" and a["pode_cancelar"] is True and a["video_id"] == "v1"
    assert a["titulo"] == "Agendado" and a["etapa"] == "concluida" and a["formato"] == "longo"
    assert a["fluxo"]["id"] == "padrao" and a["fluxo"]["estado"] == "experimental"
    assert [r["run_id"] for r in cal["em_producao"]] == [producao]
    assert [r["run_id"] for r in cal["prontos"]] == [pronta]
    assert cal["prontos"][0]["decisao"]["estado"] == "pendente"


def test_cancelar_agendamento(db, settings, falsos):
    run_id = _agendada(db, settings, horas=30)
    plano = _plano(db, settings, falsos)
    r = plano.cancelar_agendamento(run_id, conta="X")
    assert falsos.cancelamentos == ["v1"]
    estado = ler_estado(Path(settings.studio_runs_dir) / run_id)
    assert estado.publicar_em is None and estado.agendamento_cancelado_em == AGORA.isoformat()
    ev = _eventos(db, "agendamento_cancelado")
    assert len(ev) == 1 and ev[0]["conta_id"] == "X"
    assert json.loads(ev[0]["detalhe"])["run_id"] == run_id and r["video_id"] == "v1"
    assert plano.calendario()["agendados"] == []
    with pytest.raises(DecisaoInvalida):
        plano.cancelar_agendamento(run_id, conta="X")
    with pytest.raises(DecisaoInvalida):
        plano.cancelar_agendamento(_run_pronta(db, settings), conta="X")
    assert falsos.cancelamentos == ["v1"]


def test_uso_semana_ignora_cancelados(db, settings, falsos):
    plano = _plano(db, settings, falsos)
    ativa = _agendada(db, settings, horas=30)
    cancelada = _agendada(db, settings, horas=40)
    longe = _agendada(db, settings, horas=24 * 9)
    for run_id, horas in ((ativa, 30), (cancelada, 40), (longe, 24 * 9)):
        PlanoRepository(db).registrar_publicacao(
            C, run_id, sessao_id="s1", publicar_em=AGORA + timedelta(hours=horas), titulo="t", quando=AGORA)
    plano.cancelar_agendamento(cancelada, conta="X")
    uso = plano.uso_semana()
    assert uso["publicacoes_7_dias"] == 1
    assert uso["max_publicacoes"] == settings.mente_canal_max_publicacoes_semana


def test_upload_ja_iniciado_nao_e_reagendado(db, settings, falsos):
    _estado_fluxo(db, "aprovado")
    run_id = _run_pronta(db, settings)
    _gravar(Path(settings.studio_runs_dir) / run_id, EstadoPublicacao(
        etapa="falhou", titulo="Antigo", upload_uri="https://up/1", publicar_em="2026-11-26T10:00:00Z"))
    with pytest.raises(RecusaRegra) as e:
        _agendar(_plano(db, settings, falsos), run_id)
    assert e.value.codigo == "publicacao_em_andamento" and "2026-11-26T10:00:00Z" in str(e.value)
    assert falsos.publicacoes == [] and PlanoRepository(db).publicacoes(C) == []


def test_promocao_de_versao_inexistente_nao_resolve_a_decisao(db, settings, falsos):
    plano = _plano(db, settings, falsos)
    d, _ = PlanoRepository(db).criar_decisao(
        C, "promocao", titulo="p", detalhe={}, quando=AGORA, fluxo_id="padrao", versao="0" * 12)
    with pytest.raises(KeyError):
        plano.resolver_decisao(d["id"], "aprovar", conta="X", motivo=None)
    assert PlanoRepository(db).decisao(C, d["id"])["estado"] == "pendente"


def test_cancelar_video_ja_publico_recusa_sem_marcar(db, settings, falsos):
    from forge.services.youtube import VideoJaPublico

    run_id = _agendada(db, settings, horas=30)
    falsos.cancelar_erro = VideoJaPublico("público")
    with pytest.raises(DecisaoInvalida, match="ja_publico"):
        _plano(db, settings, falsos).cancelar_agendamento(run_id, conta="X")
    estado = ler_estado(Path(settings.studio_runs_dir) / run_id)
    assert estado.publicar_em is not None and estado.agendamento_cancelado_em is None
    assert _eventos(db, "agendamento_cancelado") == []


def test_envio_iniciado_sem_upload_uri_nao_e_reagendado(db, settings, falsos):
    _estado_fluxo(db, "aprovado")
    run_id = _run_pronta(db, settings)
    _gravar(Path(settings.studio_runs_dir) / run_id, EstadoPublicacao(
        etapa="enviando", titulo="Começando", publicar_em="2026-11-30T10:00:00Z"))
    with pytest.raises(RecusaRegra) as e:
        _agendar(_plano(db, settings, falsos), run_id)
    assert e.value.codigo == "publicacao_em_andamento"
    assert falsos.publicacoes == []


def test_publicar_em_ilegivel_nao_quebra_calendario_nem_cancelamento(db, settings, falsos):
    bom = _agendada(db, settings, horas=30)
    ruim = _agendada(db, settings, horas=30)
    arquivo = Path(settings.studio_runs_dir) / ruim / "video" / "publicacao.json"
    arquivo.write_text(arquivo.read_text(encoding="utf-8").replace(
        ler_estado(arquivo.parent.parent).publicar_em, "lixo"), encoding="utf-8")
    plano = _plano(db, settings, falsos)
    assert [a["run_id"] for a in plano.calendario()["agendados"]] == [bom]
    with pytest.raises(DecisaoInvalida, match="sem_agendamento"):
        plano.cancelar_agendamento(ruim, conta="X")


# --- um vídeo longo por dia -------------------------------------------------
SP_MEIA_NOITE = datetime(2026, 11, 27, 3, 0, tzinfo=UTC)  # 00:00 em America/Sao_Paulo


def test_limite_diario_de_video_longo(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_videos_por_dia": 1})
    _run(db, snapshot={MARCA_MENTE: {"sessao_id": None}}, criada_em=SP_MEIA_NOITE - timedelta(minutes=1))
    plano = _plano(db, settings, falsos)
    assert plano.geracoes_hoje() == 0  # a de ontem, 23:59 em São Paulo, não conta hoje
    assert plano.video_do_dia_pendente() is True
    plano.gerar_video(_pauta())
    assert plano.geracoes_hoje() == 1 and plano.video_do_dia_pendente() is False
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta())
    assert e.value.codigo == "limite_diario_geracoes"
    amanha = PlanoMente(db, settings, C, dono=CONTA, sessao_id="s1", executores=falsos.executores(),
                        agora=lambda: AGORA + timedelta(days=1))
    assert amanha.video_do_dia_pendente() is True
    amanha.gerar_video(_pauta())


def test_short_nao_conta_como_video_do_dia(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_videos_por_dia": 1, "mente_canal_max_shorts_semana": 1,
                                           "mente_canal_max_geracoes_semana": 1})
    ids = _lote_pronto(db, settings, _longo(db, settings))
    plano = _plano(db, settings, falsos)
    plano.aprovar_short(ids[0])
    assert plano.geracoes_hoje() == 0 and plano.video_do_dia_pendente() is True
    plano.gerar_video(_pauta())  # o Short não bloqueou o longo
    with pytest.raises(RecusaRegra) as e:
        plano.aprovar_short(ids[1])
    assert e.value.codigo == "limite_semanal_shorts"


def test_video_do_dia_nao_pendente_sem_meta_ou_no_teto_semanal(db, settings, falsos):
    assert _plano(db, settings.model_copy(update={"mente_canal_videos_por_dia": 0}), falsos)         .video_do_dia_pendente() is False
    _run(db, snapshot={MARCA_MENTE: {"sessao_id": None}}, criada_em=AGORA - timedelta(days=2))
    cheio = settings.model_copy(update={"mente_canal_videos_por_dia": 1, "mente_canal_max_geracoes_semana": 1})
    assert _plano(db, cheio, falsos).video_do_dia_pendente() is False


def test_uso_semana_traz_meta_do_dia_e_shorts(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_videos_por_dia": 1, "mente_canal_max_shorts_semana": 7})
    plano = _plano(db, settings, falsos)
    plano.gerar_video(_pauta())
    uso = plano.uso_semana()
    assert uso["geracoes_hoje"] == 1 and uso["meta_dia"] == 1
    assert uso["geracoes"] == 1 and uso["shorts"] == 0 and uso["max_shorts"] == 7


def test_padroes_de_um_video_por_dia():
    s = Settings(_env_file=None)
    assert s.mente_canal_videos_por_dia == 1
    assert s.mente_canal_max_geracoes_semana == 7
    assert s.mente_canal_max_shorts_semana == 7
    assert s.mente_canal_max_publicacoes_semana == 14


def test_meta_zero_desliga_o_teto_diario(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_videos_por_dia": 0})
    plano = _plano(db, settings, falsos)
    plano.gerar_video(_pauta())
    plano.gerar_video(_pauta())  # sem meta diária, só o teto de 7 dias vale
    assert plano.geracoes_hoje() == 2 and plano.video_do_dia_pendente() is False
