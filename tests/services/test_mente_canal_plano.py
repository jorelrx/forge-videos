from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from forge.domain.board_criativo import Pauta, RascunhoBoard
from forge.domain.mente_canal_plano import (
    AgendarPublicacao, DecisaoInvalida, NovaPautaMente, PropostaPromocao, VerificarTema,
)
from forge.services.acervo import AcervoIndisponivel, Livro, Passagem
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


def _passagem(i, texto="texto"):
    return Passagem(path=f"livro/{i}", book_id=i % 2, book_title=f"Livro {i % 2}", authors=["Autor"],
                    text=texto)


@dataclass
class Falsos:
    lotes: list = field(default_factory=list)
    publicacoes: list = field(default_factory=list)
    cancelamentos: list = field(default_factory=list)
    erro_publicar: Exception | None = None
    cancelar_erro: Exception | None = None
    acervo_erro: Exception | None = None
    passagens: dict = field(default_factory=dict)  # consulta -> passagens; o resto cai em `padrao`
    padrao: list = field(default_factory=lambda: [_passagem(i) for i in range(3)])
    consultas: list = field(default_factory=list)
    juiz: object = None  # (tema, consultas, passagens) -> aprovadas; None aprova tudo
    juiz_erro: Exception | None = None
    livros: list = field(default_factory=list)
    livros_erro: Exception | None = None
    julgamentos: list = field(default_factory=list)
    demanda: object = None  # termo -> dict; None = sem serviço de demanda
    demandas: list = field(default_factory=list)
    novidade: object = None  # (candidata, historico, janela) -> VereditoNovidade; None = sem juiz
    novidade_erro: Exception | None = None
    julgamentos_novidade: list = field(default_factory=list)
    rotulos: object = None  # (itens, familias) -> dict; None = sem rotulador
    rotulagens: list = field(default_factory=list)
    detalhes: dict = field(default_factory=dict)  # book_id -> Livro
    detalhes_pedidos: list = field(default_factory=list)

    def _novidade(self, candidata, historico, janela):
        self.julgamentos_novidade.append((candidata, historico, janela))
        if self.novidade_erro is not None:
            raise self.novidade_erro
        return self.novidade(candidata, historico, janela)

    def _rotulos(self, itens, familias):
        self.rotulagens.append((itens, familias))
        return self.rotulos(itens, familias)

    def _detalhe(self, book_id):
        self.detalhes_pedidos.append(book_id)
        if book_id not in self.detalhes:
            raise KeyError(book_id)
        return self.detalhes[book_id]

    def _demanda(self, termo) -> dict:
        self.demandas.append(termo)
        return self.demanda(termo)

    def _livros(self) -> list:
        if self.livros_erro is not None:
            raise self.livros_erro
        return self.livros

    def _julgar(self, tema, consultas, passagens) -> list:
        self.julgamentos.append((tema, consultas, len(passagens)))
        if self.juiz_erro is not None:
            raise self.juiz_erro
        return self.juiz(tema, consultas, passagens) if self.juiz else list(passagens)

    def _buscar(self, consulta) -> list:
        self.consultas.append(consulta)
        if self.acervo_erro is not None:
            raise self.acervo_erro
        return self.passagens.get(consulta, self.padrao)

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
            buscar_acervo=self._buscar,
            julgar_passagens=self._julgar,
            livros_acervo=self._livros,
            pesquisar_demanda=self._demanda if self.demanda is not None else None,
            julgar_novidade=self._novidade if self.novidade is not None else None,
            rotular_familias=self._rotulos if self.rotulos is not None else None,
            detalhe_livro=self._detalhe,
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
        for sessao in ("p1", "p2"):  # sessões de pedido de vídeo (a marca da run aponta para elas)
            conn.execute(
                "INSERT INTO mente_canal_sessoes (id, canal_id, tipo, estado, modelo, iniciada_em) "
                "VALUES (?, ?, 'pedido_video', 'concluida', 'm', 'x')", (sessao, C))
    return db


@pytest.fixture
def settings(tmp_path):
    # Teto diário alto aqui: os testes do limite diário fixam o próprio valor.
    return Settings(_env_file=None, studio_runs_dir=tmp_path / "runs", mente_canal_videos_por_dia=10)


@pytest.fixture
def falsos():
    return Falsos()


def _plano(db, settings, falsos, *, dono=CONTA, canal=C, verificar=True, **kw):
    plano = PlanoMente(db, settings, canal, dono=dono, sessao_id=kw.pop("sessao_id", "s1"),
                       executores=falsos.executores(), agora=lambda: AGORA, **kw)
    if verificar:
        _verificar(plano)
    return plano


def _verificar(plano, tema="Tema", eixo="autoconhecimento", consultas=("consulta um", "consulta dois"), **kw):
    return plano.verificar_tema(VerificarTema(eixo=eixo, tema=tema, consultas=list(consultas), **kw))


def _pauta(**kw):
    base = dict(fluxo_id="padrao", tema="Tema", promessa="Promessa", blocos=["b1"], justificativa="porque",
                origem="reserva_acervo")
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


class _FalsosQueOlhamALinha(Falsos):
    """`publicar` anota as linhas de `mente_canal_publicacoes` que vê no momento da chamada."""

    def __init__(self, db, **kw) -> None:
        super().__init__(**kw)
        self.db = db
        self.vistas: list[list[tuple[str, str]]] = []

    def _publicar(self, run_dir, titulo, quando) -> None:
        self.vistas.append([(x["run_id"], x["publicar_em"]) for x in PlanoRepository(self.db).publicacoes(C)])
        super()._publicar(run_dir, titulo, quando)


def test_linha_da_publicacao_e_gravada_antes_do_envio(db, settings):
    settings = settings.model_copy(update={"mente_canal_max_publicacoes_semana": 1})
    _estado_fluxo(db, "aprovado")
    falsos = _FalsosQueOlhamALinha(db)
    plano = _plano(db, settings, falsos)
    run_id = _run_pronta(db, settings)
    _agendar(plano, run_id, horas=30)
    # O envio começou já contado no limite: uma linha que falhasse depois não deixaria o vídeo de fora.
    assert [[rid for rid, _ in v] for v in falsos.vistas] == [[run_id]]
    assert [x["run_id"] for x in PlanoRepository(db).publicacoes(C)] == [run_id]
    assert plano.uso_semana()["publicacoes_7_dias"] == 1
    with pytest.raises(RecusaRegra) as e:
        _agendar(plano, _run_pronta(db, settings), horas=40)
    assert e.value.codigo == "limite_semanal_publicacoes"


def test_registro_que_falha_nao_envia(db, settings, falsos, monkeypatch):
    import sqlite3

    _estado_fluxo(db, "aprovado")

    def trava(*a, **kw):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(PlanoRepository, "registrar_publicacao", trava)
    with pytest.raises(sqlite3.OperationalError):
        _agendar(_plano(db, settings, falsos), _run_pronta(db, settings))
    assert falsos.publicacoes == []


@pytest.mark.parametrize("erro", [YouTubeAuthError("x"), PublicacaoEmAndamento("x"), RuntimeError("thread")])
def test_envio_recusado_na_hora_desfaz_a_linha(db, settings, erro):
    _estado_fluxo(db, "aprovado")
    falsos = _FalsosQueOlhamALinha(db, erro_publicar=erro)
    plano = _plano(db, settings, falsos)
    run_id = _run_pronta(db, settings)
    with pytest.raises((RecusaRegra, RuntimeError)):
        _agendar(plano, run_id, horas=30)
    assert [[rid for rid, _ in v] for v in falsos.vistas] == [[run_id]]
    assert PlanoRepository(db).publicacoes(C) == []
    assert plano.uso_semana()["publicacoes_7_dias"] == 0


def test_envio_recusado_na_hora_devolve_a_linha_anterior(db, settings):
    """Linha de uma tentativa anterior (talvez com envio ainda correndo) volta como estava."""
    _estado_fluxo(db, "aprovado")
    falsos = _FalsosQueOlhamALinha(db, erro_publicar=PublicacaoEmAndamento("x"))
    plano = _plano(db, settings, falsos)
    run_id = _run_pronta(db, settings)
    antes = AGORA + timedelta(hours=20)
    PlanoRepository(db).registrar_publicacao(
        C, run_id, sessao_id=None, publicar_em=antes, titulo="Antiga", quando=AGORA - timedelta(hours=1))
    linha_antes = PlanoRepository(db).publicacoes(C)
    with pytest.raises(RecusaRegra) as e:
        _agendar(plano, run_id, horas=30)
    assert e.value.codigo == "publicacao_em_andamento"
    assert PlanoRepository(db).publicacoes(C) == linha_antes


def test_falha_ao_desfazer_a_linha_loga_e_mantem_a_recusa(db, settings, monkeypatch):
    import sqlite3

    from structlog.testing import capture_logs

    _estado_fluxo(db, "aprovado")
    falsos = _FalsosQueOlhamALinha(db, erro_publicar=YouTubeQuotaError("x"))
    plano = _plano(db, settings, falsos)
    run_id = _run_pronta(db, settings)

    def trava(*a, **kw):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(PlanoRepository, "desfazer_publicacao", trava, raising=False)
    with capture_logs() as logs, pytest.raises(RecusaRegra) as e:
        _agendar(plano, run_id, horas=30)
    assert e.value.codigo == "cota_youtube"
    assert any(x["event"] == "mente_canal_publicacao_nao_desfeita" and x["run_id"] == run_id for x in logs)
    # A linha que sobra só deixa o limite mais estrito.
    assert [x["run_id"] for x in PlanoRepository(db).publicacoes(C)] == [run_id]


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


def test_calendario_usa_a_regra_unica_de_titulo(db, settings, falsos):
    pauta = {"pauta_aprovada": {"titulo": "Título da pauta"}}
    producao = _run_pronta(db, settings, status="queued", snapshot=pauta)
    pronta = _run_pronta(db, settings, snapshot=pauta)
    cal = _plano(db, settings, falsos).calendario()
    assert cal["em_producao"][0]["run_id"] == producao and cal["em_producao"][0]["titulo"] == "Título da pauta"
    assert cal["prontos"][0]["run_id"] == pronta and cal["prontos"][0]["titulo"] == "Título da pauta"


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


def test_publicacao_que_falhou_sem_video_nao_conta_no_limite(db, settings, falsos):
    plano = _plano(db, settings, falsos)
    run_id = _agendada(db, settings, horas=30, etapa="falhou", video_id=None)
    PlanoRepository(db).registrar_publicacao(
        C, run_id, sessao_id=None, publicar_em=AGORA + timedelta(hours=30), titulo="t", quando=AGORA)
    assert plano.uso_semana()["publicacoes_7_dias"] == 0
    _gravar(Path(settings.studio_runs_dir) / run_id, EstadoPublicacao(
        etapa="falhou", titulo="t", video_id="v1", canal_id=C,
        publicar_em=(AGORA + timedelta(hours=30)).strftime("%Y-%m-%dT%H:%M:%SZ")))
    assert plano.uso_semana()["publicacoes_7_dias"] == 1
    assert plano._datas_publicadas(exceto={run_id}) == []


def test_publicacao_que_falhou_com_upload_iniciado_conta_no_limite(db, settings, falsos):
    """Todos os bytes podem ter subido ("Upload terminou sem id"): retomada publica na data gravada."""
    plano = _plano(db, settings, falsos)
    run_id = _run_pronta(db, settings)
    quando = AGORA + timedelta(hours=30)
    _gravar(Path(settings.studio_runs_dir) / run_id, EstadoPublicacao(
        etapa="falhou", titulo="t", upload_uri="https://up/1", canal_id=C,
        publicar_em=quando.strftime("%Y-%m-%dT%H:%M:%SZ")))
    PlanoRepository(db).registrar_publicacao(
        C, run_id, sessao_id=None, publicar_em=quando, titulo="t", quando=AGORA)
    assert plano.uso_semana()["publicacoes_7_dias"] == 1
    assert plano._datas_publicadas() == [quando]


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
    with db.transaction(immediate=True) as conn:  # created_at é o relógio real; leva a run para o "hoje" do teste
        conn.execute("UPDATE runs SET created_at=? WHERE created_at > ?", (AGORA.isoformat(), AGORA.isoformat()))
    amanha = PlanoMente(db, settings, C, dono=CONTA, sessao_id="s1", executores=falsos.executores(),
                        agora=lambda: AGORA + timedelta(days=1))
    _verificar(amanha)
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
    assert s.mente_canal_max_geracoes_semana == 10
    assert s.mente_canal_max_verificacoes == 4
    assert s.mente_canal_max_shorts_semana == 7
    assert s.mente_canal_max_publicacoes_semana == 14


def test_meta_zero_desliga_o_teto_diario(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_videos_por_dia": 0})
    plano = _plano(db, settings, falsos)
    plano.gerar_video(_pauta())
    plano.gerar_video(_pauta())  # sem meta diária, só o teto de 7 dias vale
    assert plano.geracoes_hoje() == 2 and plano.video_do_dia_pendente() is False


# --- pedido de vídeo e verificação no acervo ---------------------------------------
def test_verificar_tema_funde(db, settings, falsos):
    falsos.passagens = {
        "aaa": [_passagem(1), _passagem(2, "x" * 500)],
        "bbb": [_passagem(2), _passagem(3)],
    }
    plano = _plano(db, settings, falsos, verificar=False)
    r = plano.verificar_tema(VerificarTema(eixo="autoconhecimento", tema="  Tema X ", consultas=["aaa", "bbb"]))
    assert r["tema"] == "Tema X" and r["consultas"] == ["aaa", "bbb"]
    assert r["fontes_distintas"] == 3 and r["minimo"] == settings.research_min_sources
    assert r["sustentado"] is True
    assert sorted(p["path"] for p in r["passagens"]) == ["livro/1", "livro/2", "livro/3"]
    longa = next(p for p in r["passagens"] if p["path"] == "livro/2")
    assert len(longa["trecho"]) <= 300 and longa["livro"] == "Livro 0" and longa["autores"] == ["Autor"]
    assert sorted(r["livros"]) == ["Livro 0", "Livro 1"]


def test_verificar_tema_sustentado_traz_demanda(db, settings, falsos):
    falsos.demanda = lambda termo: {"termo": termo, "estado": "ok", "demanda": {"total_sugestoes": 5}}
    r = _plano(db, settings, falsos, verificar=False).verificar_tema(
        VerificarTema(eixo="autoconhecimento", tema="Tema X", consultas=["aaa"]))
    assert r["sustentado"] is True and r["demanda"]["demanda"]["total_sugestoes"] == 5
    assert falsos.demandas == ["Tema X"]


def test_verificar_tema_demanda_que_falha_deixa_a_chave_de_fora(db, settings, falsos):
    def quebra(termo):
        raise RuntimeError("rede")

    falsos.demanda = quebra
    r = _plano(db, settings, falsos, verificar=False).verificar_tema(
        VerificarTema(eixo="autoconhecimento", tema="Tema X", consultas=["aaa"]))
    assert r["sustentado"] is True and "demanda" not in r


def test_verificar_tema_sem_servico_de_demanda_nao_tem_a_chave(db, settings, falsos):
    r = _plano(db, settings, falsos, verificar=False).verificar_tema(
        VerificarTema(eixo="autoconhecimento", tema="Tema X", consultas=["aaa"]))
    assert "demanda" not in r


def test_verificar_tema_nao_sustentado_nao_pesquisa(db, settings, falsos):
    falsos.padrao = [_passagem(1)]
    falsos.demanda = lambda termo: {"estado": "ok"}
    r = _plano(db, settings, falsos, verificar=False).verificar_tema(
        VerificarTema(eixo="autoconhecimento", tema="Raro", consultas=["aaa"]))
    assert r["sustentado"] is False and "demanda" not in r and falsos.demandas == []


def test_verificar_tema_poucas_fontes_nao_sustenta(db, settings, falsos):
    falsos.padrao = [_passagem(1), _passagem(2)]
    plano = _plano(db, settings, falsos, verificar=False)
    r = plano.verificar_tema(VerificarTema(eixo="autoconhecimento", tema="Raro", consultas=["aaa"]))
    assert r["sustentado"] is False and r["fontes_distintas"] == 2


def test_verificar_tema_acervo_fora_do_ar(db, settings, falsos):
    falsos.acervo_erro = AcervoIndisponivel("fora")
    with pytest.raises(RecusaRegra) as e:
        _plano(db, settings, falsos, verificar=False).verificar_tema(
            VerificarTema(eixo="autoconhecimento", tema="T", consultas=["aaa"]))
    assert e.value.codigo == "acervo_indisponivel"


def test_verificar_tema_valida_entrada():
    with pytest.raises(ValueError):
        VerificarTema(eixo="autoconhecimento", tema="", consultas=["abc"])
    with pytest.raises(ValueError):
        VerificarTema(eixo="autoconhecimento", tema="t", consultas=[])
    with pytest.raises(ValueError):
        VerificarTema(eixo="autoconhecimento", tema="t", consultas=["abc"] * 6)
    with pytest.raises(ValueError):
        VerificarTema(eixo="autoconhecimento", tema="t", consultas=["ab"])
    with pytest.raises(ValueError):
        VerificarTema(eixo="autoconhecimento", tema="t", consultas=["abc"], extra=1)
    with pytest.raises(ValueError):
        VerificarTema(tema="t", consultas=["abc"])  # eixo é obrigatório
    with pytest.raises(ValueError):
        VerificarTema(eixo="outro", tema="t", consultas=["abc"])


def test_gerar_video_sem_verificar_o_tema_e_recusado(db, settings, falsos):
    plano = _plano(db, settings, falsos, verificar=False)
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta())
    assert e.value.codigo == "tema_nao_verificado" and "verificar_tema" in str(e.value)
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM aprovacoes_pauta").fetchone()[0] == 0


def test_gerar_video_com_tema_verificado_mas_nao_sustentado_e_recusado(db, settings, falsos):
    falsos.padrao = [_passagem(1)]
    plano = _plano(db, settings, falsos, verificar=False)
    assert _verificar(plano)["sustentado"] is False
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta())
    assert e.value.codigo == "tema_nao_verificado"


def test_tema_verificado_vale_normalizado_e_so_para_o_mesmo_tema(db, settings, falsos):
    plano = _plano(db, settings, falsos, verificar=False)
    _verificar(plano, tema="  TEMA  ")
    plano.gerar_video(_pauta(tema="tema"))
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta(tema="Outro tema"))
    assert e.value.codigo == "tema_nao_verificado"


def test_fluxo_desconhecido_vem_antes_do_tema_nao_verificado(db, settings, falsos):
    plano = _plano(db, settings, falsos, verificar=False)
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta(fluxo_id="inexistente"))
    assert e.value.codigo == "fluxo_desconhecido"


def test_pedido_passa_com_o_video_do_dia_ja_gerado(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_videos_por_dia": 1})
    _run(db, snapshot={MARCA_MENTE: {"sessao_id": "antiga"}}, criada_em=AGORA - timedelta(minutes=5))
    pedido = _plano(db, settings, falsos, pedido=True, sessao_id="p1")
    with pytest.raises(RecusaRegra) as e:  # o ciclo comum continua barrado pelo teto diário
        _plano(db, settings, falsos).gerar_video(_pauta())
    assert e.value.codigo == "limite_diario_geracoes"
    r = pedido.gerar_video(_pauta())
    with db.connection() as conn:
        snap = json.loads(conn.execute("SELECT config_snapshot_json FROM runs WHERE id=?",
                                       (r["run_id"],)).fetchone()[0])
    assert snap[MARCA_MENTE] == {"sessao_id": "p1", "pedido": True}


def test_pedido_nao_conta_no_video_do_dia_mas_conta_na_semana(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_videos_por_dia": 1})
    pedido = _plano(db, settings, falsos, pedido=True, sessao_id="p1")
    pedido.gerar_video(_pauta())
    ciclo = _plano(db, settings, falsos)
    assert ciclo.geracoes_hoje() == 0 and ciclo.video_do_dia_pendente() is True
    assert ciclo.geracoes_semana() == 1
    assert ciclo.uso_semana()["geracoes"] == 1 and ciclo.uso_semana()["geracoes_hoje"] == 0
    ciclo.gerar_video(_pauta())  # o vídeo do dia ainda cabe depois do pedido
    assert ciclo.geracoes_hoje() == 1


def test_pedido_respeita_o_teto_semanal(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_max_geracoes_semana": 1})
    _run(db, snapshot={MARCA_MENTE: {"sessao_id": "x"}}, criada_em=AGORA - timedelta(days=1))
    with pytest.raises(RecusaRegra) as e:
        _plano(db, settings, falsos, pedido=True, sessao_id="p1").gerar_video(_pauta())
    assert e.value.codigo == "limite_semanal_geracoes"


def test_pedido_gera_no_maximo_um_video(db, settings, falsos):
    pedido = _plano(db, settings, falsos, pedido=True, sessao_id="p1")
    pedido.gerar_video(_pauta())
    with pytest.raises(RecusaRegra) as e:
        pedido.gerar_video(_pauta())
    assert e.value.codigo == "pedido_ja_atendido"
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1
    # outro pedido (outra sessão) é outro pedido
    _plano(db, settings, falsos, pedido=True, sessao_id="p2").gerar_video(_pauta())


# --- revisão: juiz de relevância, formato, acervo preguiçoso ---------------------
def test_verificar_tema_juiz_reprova_tudo_nao_sustenta(db, settings, falsos):
    falsos.juiz = lambda tema, consultas, passagens: []
    r = _plano(db, settings, falsos, verificar=False).verificar_tema(
        VerificarTema(eixo="autoconhecimento", tema="Tema", consultas=["aaa"]))
    assert r["sustentado"] is False and r["juiz"] == "aplicado"
    assert r["recebidas"] == 3 and r["aprovadas"] == 0 and r["passagens"] == []
    assert falsos.julgamentos == [("Tema", ["aaa"], 3)]


def test_verificar_tema_juiz_aprova_o_bastante_sustenta(db, settings, falsos):
    falsos.padrao = [_passagem(i) for i in range(5)]
    falsos.juiz = lambda tema, consultas, passagens: passagens[:3]
    plano = _plano(db, settings, falsos, verificar=False)
    r = plano.verificar_tema(VerificarTema(eixo="autoconhecimento", tema="Tema", consultas=["aaa"]))
    assert r["sustentado"] is True and r["recebidas"] == 5 and r["aprovadas"] == 3
    assert r["fontes_distintas"] == 3 and [p["path"] for p in r["passagens"]] == ["livro/0", "livro/1", "livro/2"]
    plano.gerar_video(_pauta())


def test_verificar_tema_juiz_aprova_pouco_nao_libera_a_geracao(db, settings, falsos):
    falsos.padrao = [_passagem(i) for i in range(5)]
    falsos.juiz = lambda tema, consultas, passagens: passagens[:2]
    plano = _plano(db, settings, falsos, verificar=False)
    assert plano.verificar_tema(VerificarTema(eixo="autoconhecimento", tema="Tema", consultas=["aaa"]))["sustentado"] is False
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta())
    assert e.value.codigo == "tema_nao_verificado"


def test_verificar_tema_juiz_que_falha_cai_para_o_pool_e_avisa(db, settings, falsos):
    falsos.juiz_erro = RuntimeError("modelo fora")
    r = _plano(db, settings, falsos, verificar=False).verificar_tema(
        VerificarTema(eixo="autoconhecimento", tema="Tema", consultas=["aaa"]))
    assert r["juiz"] == "falhou" and r["sustentado"] is True and r["aprovadas"] == 3


def test_verificar_tema_juiz_desligado_nao_chama_o_juiz(db, settings, falsos):
    settings = settings.model_copy(update={"juiz_relevancia": False})
    r = _plano(db, settings, falsos, verificar=False).verificar_tema(
        VerificarTema(eixo="autoconhecimento", tema="Tema", consultas=["aaa"]))
    assert r["juiz"] == "desligado" and falsos.julgamentos == [] and r["sustentado"] is True


def test_pedido_unico_conta_so_videos_longos_da_sessao(db, settings, falsos):
    _run(db, snapshot={"formato": "short", MARCA_MENTE: {"sessao_id": "p1", "pedido": True}})
    r = _plano(db, settings, falsos, pedido=True, sessao_id="p1").gerar_video(_pauta())
    assert r["run_id"]


def test_executores_reais_so_constroi_o_acervo_na_primeira_busca(db, settings, monkeypatch):
    from forge.services import mente_canal_plano as modulo

    criados = []

    class AcervoFalso:
        def __init__(self, url, *, timeout):
            criados.append((url, timeout))

        def buscar(self, consulta, *, top):
            return [_passagem(1)]

    monkeypatch.setattr(modulo, "Acervo", AcervoFalso)
    executores = modulo.executores_reais(db, settings, C, CONTA)
    assert criados == []
    assert executores.buscar_acervo("abc")[0].path == "livro/1"
    executores.buscar_acervo("def")
    assert criados == [(settings.acervo_url, settings.acervo_timeout)]


def test_juiz_real_usa_o_modelo_do_escritor_e_o_broker_no_lm_studio(db, settings, monkeypatch):
    from contextlib import contextmanager

    from forge.services import mente_canal_plano as modulo

    eventos = []

    class Broker:
        @contextmanager
        def exclusivo(self, nome):
            eventos.append(("entrou", nome))
            yield
            eventos.append(("saiu", nome))

    monkeypatch.setattr(modulo, "montar_broker", lambda s: Broker())
    monkeypatch.setattr(modulo, "build_chat_model", lambda s: "modelo")
    chamadas = []

    def julgar(model, tema, passagens, *, queries):
        chamadas.append((model, tema, queries))
        return passagens[:1], "motivo"

    monkeypatch.setattr("forge.agents.research.julgar_relevancia", julgar)
    lm = settings.model_copy(update={"provider": "lm-studio"})
    aprovadas = modulo.executores_reais(db, lm, C, CONTA).julgar_passagens("T", ["q"], [_passagem(1), _passagem(2)])
    assert [p.path for p in aprovadas] == ["livro/1"]
    assert chamadas == [("modelo", "T", ["q"])] and eventos == [("entrou", "llm"), ("saiu", "llm")]
    eventos.clear()
    modulo.executores_reais(db, settings.model_copy(update={"provider": "anthropic"}), C, CONTA).julgar_passagens(
        "T", ["q"], [_passagem(1)])
    assert eventos == []


# --- catálogo do acervo e teto de verificações --------------------------------------
def test_catalogo_acervo_mapeia_os_livros(db, settings, falsos):
    falsos.livros = [
        Livro(id=1, title="Tao Te Ching", authors=["Laozi"], languages=["en"], subjects=["Taoism", "x" * 200]),
        Livro(id=2, title="Meditationen", authors=[], languages=["de"], subjects=[]),
    ]
    r = _plano(db, settings, falsos, verificar=False).catalogo_acervo()
    assert r["total"] == 2 and r["listados"] == 2
    assert r["livros"][0] == {"titulo": "Tao Te Ching", "autores": ["Laozi"], "idiomas": ["en"],
                              "assuntos": ["Taoism", "x" * 30]}
    assert r["livros"][1]["titulo"] == "Meditationen" and r["livros"][1]["idiomas"] == ["de"]


def test_catalogo_acervo_limita_o_tamanho_da_saida_e_diz_quando_cortou(db, settings, falsos):
    import json

    falsos.livros = [
        Livro(id=i, title="T" * 300, authors=["A" * 100] * 5, languages=["en"],
              subjects=["S" * 100] * 10) for i in range(200)]
    r = _plano(db, settings, falsos, verificar=False).catalogo_acervo()
    assert len(json.dumps(r, ensure_ascii=False)) < 7500
    assert r["total"] == 200 and r["listados"] == len(r["livros"]) < r["total"]
    primeiro = r["livros"][0]
    assert len(primeiro["titulo"]) <= 80 and len(primeiro["autores"]) == 2 and len(primeiro["assuntos"]) == 3
    assert all(len(a) <= 30 for a in primeiro["assuntos"])


def test_catalogo_pequeno_vem_inteiro(db, settings, falsos):
    falsos.livros = [Livro(id=i, title=f"L{i}") for i in range(41)]
    r = _plano(db, settings, falsos, verificar=False).catalogo_acervo()
    assert r["total"] == r["listados"] == 41


def test_catalogo_acervo_fora_do_ar(db, settings, falsos):
    falsos.livros_erro = AcervoIndisponivel("fora")
    with pytest.raises(RecusaRegra) as e:
        _plano(db, settings, falsos, verificar=False).catalogo_acervo()
    assert e.value.codigo == "acervo_indisponivel"


def test_quinta_verificacao_e_recusada_sem_buscar(db, settings, falsos):
    plano = _plano(db, settings, falsos, verificar=False)
    falsos.padrao = [_passagem(1)]  # nenhuma sustenta: todas contam
    for i in range(4):
        assert plano.verificar_tema(VerificarTema(eixo="autoconhecimento", tema=f"T{i}", consultas=["aaa"]))["sustentado"] is False
    buscas = len(falsos.consultas)
    with pytest.raises(RecusaRegra) as e:
        plano.verificar_tema(VerificarTema(eixo="autoconhecimento", tema="T5", consultas=["aaa"]))
    assert e.value.codigo == "limite_verificacoes" and "pare" in str(e.value).lower()
    assert len(falsos.consultas) == buscas


def test_teto_de_verificacoes_vem_da_configuracao(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_max_verificacoes": 1})
    plano = _plano(db, settings, falsos, verificar=False)
    plano.verificar_tema(VerificarTema(eixo="autoconhecimento", tema="T", consultas=["aaa"]))
    with pytest.raises(RecusaRegra) as e:
        plano.verificar_tema(VerificarTema(eixo="autoconhecimento", tema="T", consultas=["aaa"]))
    assert e.value.codigo == "limite_verificacoes"


def test_executores_reais_tem_juiz_e_detalhe(db):
    from forge.services.mente_canal_plano import executores_reais

    ex = executores_reais(db, Settings(_env_file=None), C, CONTA)

    assert ex.julgar_novidade is not None
    assert ex.rotular_familias is not None
    assert ex.detalhe_livro is not None


# --- variedade dos longos: juiz de novidade e rodízio ----------------------------------
from forge.agents.mente_canal_novidade import VereditoNovidade  # noqa: E402
from forge.repositories.mente_canal_variedade import FamiliasRepository  # noqa: E402


def _hist(db, *, eixo=None, autores=None, familia=None, dias=1, titulo=None, status="completed"):
    """Longo no histórico: sem plano nem citações no disco, eixo e autores vêm do snapshot."""
    snap = {"variedade": {"eixo": eixo, "autores": autores or {}}}
    if titulo:
        snap["pauta_aprovada"] = {"titulo": titulo}
    rid = _run(db, snapshot=snap, status=status, criada_em=AGORA - timedelta(days=dias))
    if familia:
        FamiliasRepository(db).gravar(C, {rid: familia})
    return rid


def _veredito(eixo="autoconhecimento", familia="nova", mesmo=None, motivo="motivo do juiz"):
    return lambda candidata, historico, janela: VereditoNovidade(
        eixo=eixo, familia=familia, mesmo_assunto_de=mesmo, motivo=motivo)


def _autor(i, autor, livro=None):
    return Passagem(path=f"{autor}/{i}", book_id=i, book_title=livro or f"Livro de {autor}",
                    authors=[autor], text=f"trecho {i}")


def _snapshot(db, run_id):
    with db.connection() as conn:
        return json.loads(conn.execute("SELECT config_snapshot_json FROM runs WHERE id=?",
                                       (run_id,)).fetchone()[0])


def test_tema_parecido_recusa_antes_do_acervo(db, settings, falsos):
    rid = _hist(db, eixo="estoicismo", titulo="Voltar atrás depois de aceitar um convite")
    falsos.novidade = _veredito(mesmo=rid, motivo="mesma situação de recusar convite")
    plano = _plano(db, settings, falsos, verificar=False)
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano, tema="Voltar atrás num convite")
    assert e.value.codigo == "tema_parecido"
    assert "Voltar atrás depois de aceitar um convite" in str(e.value)
    assert "mesma situação de recusar convite" in str(e.value)
    assert falsos.consultas == [] and plano._verificacoes == 0 and plano._julgamentos == 1


def test_familia_recente_recusa_antes_do_acervo(db, settings, falsos):
    _hist(db, eixo="estoicismo", familia="lazer", dias=3)
    _hist(db, eixo="niilismo-absurdo", familia="trabalho", dias=1)
    falsos.novidade = _veredito(familia="Trabalho")
    plano = _plano(db, settings, falsos, verificar=False)
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano)
    assert e.value.codigo == "familia_repetida" and "trabalho" in str(e.value)
    assert falsos.consultas == [] and plano._verificacoes == 0


def test_eixo_do_juiz_vence_o_declarado(db, settings, falsos):
    _hist(db, eixo="estoicismo", dias=2)
    _hist(db, eixo="estoicismo", dias=1)
    falsos.novidade = _veredito(eixo="estoicismo")
    plano = _plano(db, settings, falsos, verificar=False)
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano, eixo="autoconhecimento")
    assert e.value.codigo == "eixo_repetido"
    # a recusa diz o que travou e o que está livre
    assert "estoicismo" in str(e.value) and "autoconhecimento" in str(e.value)
    assert "niilismo-absurdo" in str(e.value)
    assert falsos.consultas == [] and plano._verificacoes == 0


def test_juiz_falha_duas_vezes_usa_eixo_declarado_e_nao_trava_familia(db, settings, falsos):
    _hist(db, eixo="estoicismo", familia="trabalho", dias=1)
    falsos.novidade = _veredito(familia="trabalho")
    falsos.novidade_erro = RuntimeError("modelo fora")
    plano = _plano(db, settings, falsos, verificar=False)
    r = _verificar(plano, eixo="niilismo-absurdo")
    assert len(falsos.julgamentos_novidade) == 2 and plano._julgamentos == 2
    assert r["variedade"]["julgada"] is False and r["variedade"]["familia"] is None
    assert r["variedade"]["eixo"] == "niilismo-absurdo" and r["variedade"]["liberada"] is True
    g = plano.gerar_video(_pauta())
    assert g["novidade"] == "nao_julgada" and g["familia"] is None and g["eixo"] == "niilismo-absurdo"
    variedade = _snapshot(db, g["run_id"])["variedade"]
    assert variedade["novidade"] == "nao_julgada" and variedade["familia"] is None
    assert variedade["eixo"] == "niilismo-absurdo"


def test_sem_juiz_nao_tenta_de_novo_e_usa_o_eixo_declarado(db, settings, falsos):
    plano = _plano(db, settings, falsos, verificar=False)
    r = _verificar(plano, eixo="estoicismo")
    assert plano._julgamentos == 0 and falsos.julgamentos_novidade == []
    assert r["variedade"]["eixo"] == "estoicismo" and r["variedade"]["julgada"] is False


def test_teto_de_julgamentos(db, settings, falsos):
    rid = _hist(db, eixo="estoicismo")
    falsos.novidade = _veredito(mesmo=rid)
    plano = _plano(db, settings, falsos, verificar=False)
    for i in range(settings.mente_canal_max_julgamentos):
        with pytest.raises(RecusaRegra) as e:
            _verificar(plano, tema=f"T{i}")
        assert e.value.codigo == "tema_parecido"
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano, tema="T nona")
    assert e.value.codigo == "limite_julgamentos" and "pare" in str(e.value).lower()
    assert len(falsos.julgamentos_novidade) == settings.mente_canal_max_julgamentos
    assert falsos.consultas == [] and plano._verificacoes == 0


def _coautor(i, autor, outro):
    """Passagem de dois autores: não sai pelo filtro de autor travado (só sai quando todos estão)."""
    return Passagem(path=f"{autor}-{outro}/{i}", book_id=100 + i, book_title=f"Livro de {autor} e {outro}",
                    authors=[autor, outro], text=f"trecho {i}")


def test_autor_travado_sai_na_verificacao_e_gerar_recusa(db, settings, falsos):
    _hist(db, eixo="estoicismo", autores={"Epictetus": 5, "Seneca": 1}, dias=4)
    _hist(db, eixo="autoconhecimento", autores={"Laozi": 3}, dias=3)
    _hist(db, eixo="niilismo-absurdo", autores={"Epictetus": 2}, dias=2)
    # coautoria: o filtro não descarta, e Epictetus continua autor principal (empatado com Arrian)
    falsos.padrao = [_coautor(i, "Epictetus", "Arrian") for i in range(3)]
    plano = _plano(db, settings, falsos, verificar=False)
    r = _verificar(plano, eixo="etica-digital-ia")
    assert r["sustentado"] is True and r["descartadas_por_autor"] == 0
    assert r["variedade"]["liberada"] is False and r["variedade"]["trava"] == "autor_repetido"
    assert r["variedade"]["autores_principais"] == ["Arrian", "Epictetus"]
    assert plano._verificacoes == 1
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta())
    assert e.value.codigo == "autor_repetido" and "Epictetus" in str(e.value)
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM aprovacoes_pauta").fetchone()[0] == 0


def _epicteto_travado(db):
    _hist(db, eixo="estoicismo", autores={"Epictetus": 5}, dias=3)
    _hist(db, eixo="autoconhecimento", autores={"Epictetus": 2}, dias=2)


def test_passagens_de_autor_travado_saem_e_outras_sustentam(db, settings, falsos):
    _epicteto_travado(db)
    falsos.padrao = [_autor(i, "Epictetus") for i in range(3)] + [_autor(10 + i, "Seneca") for i in range(3)]
    plano = _plano(db, settings, falsos, verificar=False)
    r = _verificar(plano, eixo="niilismo-absurdo")
    assert r["sustentado"] is True and r["descartadas_por_autor"] == 3
    assert r["fontes_distintas"] == 3 and {a for p in r["passagens"] for a in p["autores"]} == {"Seneca"}
    assert r["variedade"]["liberada"] is True and r["variedade"]["autores_principais"] == ["Seneca"]
    g = plano.gerar_video(_pauta())
    variedade = _snapshot(db, g["run_id"])["variedade"]
    assert variedade["autores"] == {"Seneca": 3}
    assert {a for p in variedade["passagens"] for a in p["authors"]} == {"Seneca"}


def test_so_autor_travado_nao_sustenta_e_diz_quantas_sairam(db, settings, falsos):
    _epicteto_travado(db)
    falsos.padrao = [_autor(i, "Epictetus") for i in range(3)]
    plano = _plano(db, settings, falsos, verificar=False)
    r = _verificar(plano, eixo="niilismo-absurdo")
    assert r["sustentado"] is False and r["descartadas_por_autor"] == 3
    assert r["passagens"] == [] and "variedade" not in r
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta())
    assert e.value.codigo == "tema_nao_verificado"


def test_passagem_sem_autor_nao_sai_pelo_filtro(db, settings, falsos):
    _epicteto_travado(db)
    falsos.padrao = [Passagem(path=f"anon/{i}", book_id=i, book_title="Anônimo", authors=[], text="t")
                     for i in range(3)]
    r = _verificar(_plano(db, settings, falsos, verificar=False), eixo="niilismo-absurdo")
    assert r["sustentado"] is True and r["descartadas_por_autor"] == 0


def test_mesmo_tema_verificado_de_novo_vale_o_ultimo(db, settings, falsos):
    _epicteto_travado(db)
    falsos.passagens = {
        "epicteto a": [_coautor(i, "Epictetus", "Arrian") for i in range(3)],
        "seneca b": [_autor(i, "Seneca") for i in range(3)],
    }
    plano = _plano(db, settings, falsos, verificar=False)
    primeira = _verificar(plano, eixo="niilismo-absurdo", consultas=["epicteto a"])
    assert primeira["variedade"]["trava"] == "autor_repetido"
    segunda = _verificar(plano, tema=" tema ", eixo="niilismo-absurdo", consultas=["seneca b"])
    assert segunda["variedade"]["liberada"] is True
    g = plano.gerar_video(_pauta())
    assert _snapshot(db, g["run_id"])["variedade"]["autores"] == {"Seneca": 3}
    # e ao contrário: a última verificação travada vence a liberada anterior
    _verificar(plano, eixo="niilismo-absurdo", consultas=["epicteto a"])
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta())
    assert e.value.codigo == "autor_repetido"


def test_reverificacao_nao_sustentada_apaga_o_registro(db, settings, falsos):
    plano = _plano(db, settings, falsos, verificar=False)
    assert _verificar(plano)["sustentado"] is True
    falsos.padrao = [_passagem(1)]
    assert _verificar(plano)["sustentado"] is False
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta())
    assert e.value.codigo == "tema_nao_verificado"


@pytest.mark.parametrize("recusa", ["tema_parecido", "familia_repetida", "eixo_repetido"])
def test_reverificacao_recusada_pelo_juiz_apaga_o_registro(db, settings, falsos, recusa):
    rid = _hist(db, eixo="estoicismo", familia="trabalho", dias=2)
    _hist(db, eixo="estoicismo", dias=1)
    falsos.novidade = _veredito(eixo="autoconhecimento", familia="nova")
    plano = _plano(db, settings, falsos, verificar=False)
    assert _verificar(plano)["variedade"]["liberada"] is True
    falsos.novidade = {
        "tema_parecido": _veredito(eixo="autoconhecimento", mesmo=rid),
        "familia_repetida": _veredito(eixo="autoconhecimento", familia="trabalho"),
        "eixo_repetido": _veredito(eixo="estoicismo"),
    }[recusa]
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano)
    assert e.value.codigo == recusa
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta())
    assert e.value.codigo == "tema_nao_verificado"


def test_reverificacao_barrada_por_limite_ou_acervo_mantem_o_registro(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_max_verificacoes": 2, "mente_canal_max_julgamentos": 2})
    falsos.novidade = _veredito()
    plano = _plano(db, settings, falsos, verificar=False)
    _verificar(plano)
    falsos.acervo_erro = AcervoIndisponivel("fora")
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano)
    assert e.value.codigo == "acervo_indisponivel"
    falsos.acervo_erro = None
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano)
    assert e.value.codigo == "limite_verificacoes"
    plano._verificacoes = 0  # libera a verificação para chegar ao teto de julgamentos
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano)
    assert e.value.codigo == "limite_julgamentos"
    assert plano.gerar_video(_pauta())["run_id"]


def test_conversa_gera_com_as_mesmas_regras(db, settings, falsos):
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT INTO mente_canal_sessoes (id, canal_id, tipo, estado, modelo, iniciada_em) "
            "VALUES ('conv', ?, 'conversa', 'concluida', 'm', 'x')", (C,))
    _hist(db, eixo="estoicismo", dias=2)
    _hist(db, eixo="estoicismo", dias=1)
    plano = _plano(db, settings, falsos, verificar=False, sessao_id="conv")
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano, eixo="estoicismo")
    assert e.value.codigo == "eixo_repetido" and falsos.consultas == []
    _verificar(plano, eixo="autoconhecimento")
    g = plano.gerar_video(_pauta())
    snap = _snapshot(db, g["run_id"])
    assert snap[MARCA_MENTE] == {"sessao_id": "conv"} and snap["variedade"]["eixo"] == "autoconhecimento"


def test_snapshot_leva_variedade_e_passagens(db, settings, falsos):
    falsos.padrao = [_autor(1, "Seneca"), _autor(2, "Seneca"), _autor(3, "Epictetus")]
    falsos.novidade = _veredito(eixo="estoicismo", familia="Morte e finitude", motivo="assunto novo")
    plano = _plano(db, settings, falsos, verificar=False)
    r = _verificar(plano, titulo="Título candidato", promessa="Promessa candidata")
    candidata = falsos.julgamentos_novidade[0][0]
    assert (candidata.tema, candidata.titulo, candidata.promessa) == (
        "Tema", "Título candidato", "Promessa candidata")
    assert falsos.julgamentos_novidade[0][2] == settings.mente_canal_janela_familia
    assert r["variedade"] == {"eixo": "estoicismo", "familia": "morte e finitude",
                              "autores_principais": ["Seneca"], "julgada": True, "liberada": True,
                              "trava": None, "modo": "gerar"}
    g = plano.gerar_video(_pauta())
    assert (g["eixo"], g["familia"], g["novidade"]) == ("estoicismo", "morte e finitude", "julgada")
    assert g["origem"] == "reserva_acervo" and g["indicacao_id"]
    assert _snapshot(db, g["run_id"])["variedade"] == {
        "eixo": "estoicismo", "familia": "morte e finitude", "autores": {"Seneca": 2, "Epictetus": 1},
        "autores_principais": ["Seneca"], "origem": "reserva_acervo", "novidade": "julgada",
        "indicacao_id": g["indicacao_id"],
        "motivo": "assunto novo", "passagens": [p.model_dump() for p in falsos.padrao],
        "travas": {"eixos_travados": [], "autores_travados": [], "familias_recentes": []},
    }
    assert "origem" not in _snapshot(db, g["run_id"])["pauta_aprovada"]


def test_snapshot_guarda_as_travas_do_momento_da_escolha(db, settings, falsos):
    _hist(db, eixo="estoicismo", autores={"Epictetus": 5}, dias=3, familia="trabalho")
    _hist(db, eixo="estoicismo", autores={"Epictetus": 2}, dias=2)
    falsos.padrao = [_autor(i, "Seneca") for i in range(3)]
    plano = _plano(db, settings, falsos, verificar=False)
    _verificar(plano, eixo="niilismo-absurdo")
    g = plano.gerar_video(_pauta())
    assert _snapshot(db, g["run_id"])["variedade"]["travas"] == {
        "eixos_travados": ["estoicismo"], "autores_travados": ["Epictetus"], "familias_recentes": ["trabalho"]}


def test_familia_gravada_na_transacao_da_run(db, settings, falsos):
    falsos.novidade = _veredito(familia="morte")
    plano = _plano(db, settings, falsos, verificar=False)
    _verificar(plano)
    g = plano.gerar_video(_pauta())
    assert FamiliasRepository(db).familias(C)[g["run_id"]] == "morte"


def test_trava_conferida_na_transacao(db, settings, falsos):
    _hist(db, eixo="estoicismo", dias=2)
    plano = _plano(db, settings, falsos, verificar=False)
    assert _verificar(plano, eixo="estoicismo")["variedade"]["liberada"] is True
    _hist(db, eixo="estoicismo", dias=1, status="queued")  # outro longo do mesmo eixo entra antes da geração
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta())
    assert e.value.codigo == "eixo_repetido" and "autoconhecimento" in str(e.value)
    with db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM aprovacoes_pauta").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 2


def test_rotulos_ausentes_sao_preenchidos_antes_do_juiz(db, settings, falsos):
    a = _hist(db, eixo="estoicismo", dias=3)
    b = _hist(db, eixo="autoconhecimento", dias=2)
    _hist(db, eixo="niilismo-absurdo", familia="x", dias=1)
    falsos.rotulos = lambda itens, familias: {i.chave: f"familia {i.chave[:4]}" for i in itens}
    falsos.novidade = _veredito(familia="nova")
    plano = _plano(db, settings, falsos, verificar=False)
    _verificar(plano)
    assert len(falsos.rotulagens) == 1
    itens, familias = falsos.rotulagens[0]
    assert sorted(i.chave for i in itens) == sorted([a, b]) and familias == ["x"]
    historico = falsos.julgamentos_novidade[0][1]
    assert all(i.familia for i in historico)
    assert FamiliasRepository(db).familias(C)[a] == f"familia {a[:4]}"
    _verificar(plano, tema="Outro")
    assert len(falsos.rotulagens) == 1  # já rotulados: nenhuma chamada nova


def test_rotulador_que_falha_nao_impede_o_juiz_e_nao_trava_familia(db, settings, falsos):
    _hist(db, eixo="estoicismo", dias=1)

    def quebra(itens, familias):
        raise RuntimeError("modelo fora")

    falsos.rotulos = quebra
    falsos.novidade = _veredito(familia="trabalho")
    plano = _plano(db, settings, falsos, verificar=False)
    r = _verificar(plano)
    assert len(falsos.rotulagens) == 1 and len(falsos.julgamentos_novidade) == 1
    assert r["sustentado"] is True and r["variedade"]["liberada"] is True
    assert FamiliasRepository(db).familias(C) == {}


def test_teto_de_julgamentos_vem_antes_do_rotulador(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_max_julgamentos": 0})
    _hist(db, eixo="estoicismo", dias=1)
    falsos.rotulos = lambda itens, familias: {}
    falsos.novidade = _veredito()
    plano = _plano(db, settings, falsos, verificar=False)
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano)
    assert e.value.codigo == "limite_julgamentos" and falsos.rotulagens == []


def test_rotulador_que_falha_e_tentado_uma_vez_por_execucao(db, settings, falsos):
    _hist(db, eixo="estoicismo", dias=1)

    def quebra(itens, familias):
        raise RuntimeError("modelo fora")

    falsos.rotulos = quebra
    falsos.novidade = _veredito()
    falsos.livros = [Livro(id=1, title="Livro 1")]
    plano = _plano(db, settings, falsos, verificar=False)
    _verificar(plano)
    _verificar(plano, tema="Outro")
    plano.estado_variedade()
    assert len(falsos.rotulagens) == 1
    # outra execução (outra instância) tenta de novo
    _plano(db, settings, falsos, verificar=False).estado_variedade()
    assert len(falsos.rotulagens) == 2


def test_sem_verificacao_sobrando_nao_chama_o_juiz(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_max_verificacoes": 1})
    falsos.novidade = _veredito()
    plano = _plano(db, settings, falsos, verificar=False)
    _verificar(plano, tema="Primeiro")
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano, tema="Segundo")
    assert e.value.codigo == "limite_verificacoes" and len(falsos.julgamentos_novidade) == 1


# --- estado_variedade e reserva pelo acervo ---------------------------------------------
def _citar(settings, run_id, *entradas):
    """Grava `video/citacoes.json` da run: `entradas` são `(book_id, autor)`."""
    pasta = Path(settings.studio_runs_dir) / run_id / "video"
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "citacoes.json").write_text(
        json.dumps([{"book_id": b, "autores": [a]} for b, a in entradas]), encoding="utf-8")


def test_estado_variedade_canal_vazio(db, settings, falsos):
    from typing import get_args

    from forge.domain.mente_canal_variedade import EixoPauta

    falsos.livros = [Livro(id=i, title=f"Livro {i}", languages=["en"], subjects=["Filosofia"])
                     for i in (3, 1, 2)]
    r = _plano(db, settings, falsos, verificar=False).estado_variedade()
    assert r["eixos_travados"] == [] and r["autores_travados"] == []
    assert r["familias_recentes"] == [] and r["ultimos"] == []
    assert set(r["eixos_livres"]) == set(get_args(EixoPauta))
    assert [x["titulo"] for x in r["reserva"]] == ["Livro 3", "Livro 1", "Livro 2"]
    assert all(x["usado_em"] is None for x in r["reserva"])
    assert r["reserva"][0]["idiomas"] == ["en"] and r["reserva"][0]["assuntos"] == ["Filosofia"]


def test_reserva_poe_nunca_usados_primeiro_e_pula_autor_travado(db, settings, falsos):
    velho = _hist(db, eixo="estoicismo", dias=5)
    novo = _hist(db, eixo="autoconhecimento", dias=1, familia="trabalho")
    _citar(settings, velho, (2, "Epictetus"))
    _citar(settings, novo, (1, "Epictetus"))
    falsos.livros = [Livro(id=i, title=f"Livro {i}") for i in (1, 2, 3, 4)]
    falsos.detalhes = {
        1: Livro(id=1, title="Livro 1", authors=["Seneca"]),
        2: Livro(id=2, title="Livro 2", authors=["Laozi"]),
        3: Livro(id=3, title="Livro 3", authors=["Epictetus"]),  # travado: pulado
        4: Livro(id=4, title="Livro 4", authors=["Marco Aurelio"]),
    }
    r = _plano(db, settings, falsos, verificar=False).estado_variedade()
    assert r["autores_travados"] == ["Epictetus"]
    assert r["familias_recentes"] == ["trabalho"]
    assert [x["titulo"] for x in r["reserva"]] == ["Livro 4", "Livro 2", "Livro 1"]
    por_titulo = {x["titulo"]: x for x in r["reserva"]}
    assert por_titulo["Livro 4"]["usado_em"] is None and por_titulo["Livro 4"]["autores"] == ["Marco Aurelio"]
    assert datetime.fromisoformat(por_titulo["Livro 2"]["usado_em"]) == AGORA - timedelta(days=5)
    assert datetime.fromisoformat(por_titulo["Livro 1"]["usado_em"]) == AGORA - timedelta(days=1)
    assert [u["familia"] for u in r["ultimos"]] == ["trabalho", None]
    assert r["ultimos"][0]["autores"] == ["Epictetus"]


def test_reserva_respeita_teto_de_detalhes(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_reserva_livros": 2})
    _hist(db, eixo="estoicismo", autores={"Epictetus": 2}, dias=2)
    _hist(db, eixo="autoconhecimento", autores={"Epictetus": 2}, dias=1)
    falsos.livros = [Livro(id=i, title=f"Livro {i}") for i in range(20)]
    falsos.detalhes = {i: Livro(id=i, title=f"Livro {i}", authors=["Epictetus"]) for i in range(20)}
    r = _plano(db, settings, falsos, verificar=False).estado_variedade()
    assert len(falsos.detalhes_pedidos) == 6  # 3 * reserva_livros
    # passado o teto, a lista para: livro de autor desconhecido não entra
    assert r["reserva"] == []


def test_reserva_para_no_teto_de_detalhes_com_o_que_ja_achou(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_reserva_livros": 2})
    _hist(db, eixo="estoicismo", autores={"Epictetus": 2}, dias=2)
    _hist(db, eixo="autoconhecimento", autores={"Epictetus": 2}, dias=1)
    falsos.livros = [Livro(id=i, title=f"Livro {i}") for i in range(20)]
    falsos.detalhes = {i: Livro(id=i, title=f"Livro {i}", authors=["Epictetus"]) for i in range(20)}
    falsos.detalhes[3] = Livro(id=3, title="Livro 3", authors=["Seneca"])
    r = _plano(db, settings, falsos, verificar=False).estado_variedade()
    assert len(falsos.detalhes_pedidos) == 6
    assert [(x["titulo"], x["autores"]) for x in r["reserva"]] == [("Livro 3", ["Seneca"])]


def test_uso_dos_livros_cai_para_as_passagens_do_snapshot(db, settings, falsos):
    passagem = {"path": "7/a", "book_id": 7, "book_title": "Livro 7", "authors": ["Seneca"], "text": "t"}
    _run(db, snapshot={"variedade": {"eixo": "estoicismo", "autores": {"Seneca": 1}, "passagens": [passagem]}},
         status="paused", criada_em=AGORA - timedelta(days=1))
    falsos.livros = [Livro(id=i, title=f"Livro {i}") for i in (7, 8)]
    falsos.detalhes = {i: Livro(id=i, title=f"Livro {i}", authors=["Seneca"]) for i in (7, 8)}
    r = _plano(db, settings, falsos, verificar=False).estado_variedade()
    assert [x["titulo"] for x in r["reserva"]] == ["Livro 8", "Livro 7"]
    assert datetime.fromisoformat(r["reserva"][1]["usado_em"]) == AGORA - timedelta(days=1)


def test_uso_dos_livros_tolera_snapshot_sem_passagens_validas(db, settings, falsos):
    _run(db, snapshot={"variedade": {"eixo": "estoicismo", "passagens": ["lixo", {"book_id": "x"}]}},
         status="running", criada_em=AGORA - timedelta(days=1))
    _run(db, snapshot={"variedade": "lixo"}, status="running", criada_em=AGORA - timedelta(days=2))
    falsos.livros = [Livro(id=1, title="Livro 1")]
    falsos.detalhes = {1: Livro(id=1, title="Livro 1", authors=["Seneca"])}
    r = _plano(db, settings, falsos, verificar=False).estado_variedade()
    assert r["reserva"][0]["usado_em"] is None


def test_reserva_detalhe_que_falha_nao_pula_o_livro(db, settings, falsos):
    falsos.livros = [Livro(id=1, title="Livro 1")]
    r = _plano(db, settings, falsos, verificar=False).estado_variedade()  # `detalhes` vazio: KeyError
    assert [x["titulo"] for x in r["reserva"]] == ["Livro 1"] and r["reserva"][0]["autores"] == []


def test_estado_variedade_acervo_fora_do_ar(db, settings, falsos):
    falsos.livros_erro = AcervoIndisponivel("fora")
    with pytest.raises(RecusaRegra) as e:
        _plano(db, settings, falsos, verificar=False).estado_variedade()
    assert e.value.codigo == "acervo_indisponivel"


def test_estado_variedade_fica_abaixo_do_limite_de_bytes(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_reserva_livros": 100})
    falsos.livros = [Livro(id=i, title="T" * 200, languages=["en", "de", "fr", "la"],
                           subjects=["S" * 90] * 5) for i in range(100)]
    r = _plano(db, settings, falsos, verificar=False).estado_variedade()
    assert 0 < len(r["reserva"]) < 100
    assert len(json.dumps(r, ensure_ascii=False)) <= 7000


# --- Task 4: trabalho do agente Shorts ----------------------------------------
def _longo_da_mente(db, settings, *, dias=1, marca=True, formato=None):
    snap = {MARCA_MENTE: {"sessao_id": "s1"}} if marca else {}
    if formato:
        snap["formato"] = formato
    rid = _run(db, snapshot=snap, criada_em=AGORA - timedelta(days=dias))
    video = Path(settings.studio_runs_dir) / rid / "video"
    video.mkdir(parents=True)
    (video / "roteiro.json").write_text('{"x": 1}', encoding="utf-8")
    return rid


def test_trabalho_de_short_nada_no_teto(db, settings, falsos):
    _longo_da_mente(db, settings)
    settings = settings.model_copy(update={"mente_canal_max_shorts_semana": 1})
    _run(db, snapshot={MARCA_MENTE: {"sessao_id": "s1"}, "formato": "short"},
         criada_em=AGORA - timedelta(days=3))
    r = _plano(db, settings, falsos, verificar=False).trabalho_de_short()
    assert r == {"acao": "nada", "motivo": "teto_semanal"}


def test_trabalho_de_short_nada_com_short_de_hoje(db, settings, falsos):
    _longo_da_mente(db, settings)
    _run(db, snapshot={MARCA_MENTE: {"sessao_id": "s1"}, "formato": "short"},
         criada_em=AGORA - timedelta(hours=1))
    r = _plano(db, settings, falsos, verificar=False).trabalho_de_short()
    assert r == {"acao": "nada", "motivo": "short_de_hoje"}


def test_trabalho_de_short_aprova_lote_pronto(db, settings, falsos):
    rid = _longo_da_mente(db, settings)
    _lote_pronto(db, settings, rid, n=3)
    r = _plano(db, settings, falsos, verificar=False).trabalho_de_short()
    lote = ShortsRepository(db).listar(rid)[0]
    assert r == {"acao": "aprovar_proposta", "run_id": rid, "tema": "t", "lote_id": lote.id,
                 "propostas_pendentes": 3}


def test_trabalho_de_short_gera_lote_para_longo_sem_lote(db, settings, falsos):
    rid = _longo_da_mente(db, settings)
    r = _plano(db, settings, falsos, verificar=False).trabalho_de_short()
    assert r == {"acao": "gerar_lote", "run_id": rid, "tema": "t"}


def test_trabalho_de_short_pula_gerando_e_gera_para_o_proximo(db, settings, falsos):
    novo = _longo_da_mente(db, settings, dias=1)
    antigo = _longo_da_mente(db, settings, dias=2)
    ShortsRepository(db).reservar_lote(novo, sha_roteiro(Path(settings.studio_runs_dir) / novo))
    r = _plano(db, settings, falsos, verificar=False).trabalho_de_short()
    assert r["acao"] == "gerar_lote" and r["run_id"] == antigo


def test_trabalho_de_short_so_gerando_e_sem_origem_aproveitavel(db, settings, falsos):
    rid = _longo_da_mente(db, settings)
    ShortsRepository(db).reservar_lote(rid, sha_roteiro(Path(settings.studio_runs_dir) / rid))
    r = _plano(db, settings, falsos, verificar=False).trabalho_de_short()
    assert r == {"acao": "nada", "motivo": "sem_origem_aproveitavel"}


def test_trabalho_de_short_lote_falhou_gera_outro(db, settings, falsos):
    rid = _longo_da_mente(db, settings)
    repo = ShortsRepository(db)
    repo.falhar_lote(repo.reservar_lote(rid, sha_roteiro(Path(settings.studio_runs_dir) / rid)), "erro")
    r = _plano(db, settings, falsos, verificar=False).trabalho_de_short()
    assert r == {"acao": "gerar_lote", "run_id": rid, "tema": "t"}


def test_trabalho_de_short_lote_desatualizado_gera_outro(db, settings, falsos):
    rid = _longo_da_mente(db, settings)
    _lote_pronto(db, settings, rid)
    (Path(settings.studio_runs_dir) / rid / "video" / "roteiro.json").write_text('{"x": 2}', encoding="utf-8")
    r = _plano(db, settings, falsos, verificar=False).trabalho_de_short()
    assert r["acao"] == "gerar_lote" and r["run_id"] == rid


def test_trabalho_de_short_propostas_esgotadas_gera_outro(db, settings, falsos):
    rid = _longo_da_mente(db, settings)
    ShortsRepository(db).descartar(_lote_pronto(db, settings, rid))
    r = _plano(db, settings, falsos, verificar=False).trabalho_de_short()
    assert r["acao"] == "gerar_lote" and r["run_id"] == rid
    # E o lote novo é aceito para uma run que já tem lotes concluídos.
    assert _plano(db, settings, falsos, verificar=False).gerar_shorts_derivados(rid)["estado"] == "gerando"


def test_trabalho_de_short_ignora_run_do_criador_e_longo_antigo(db, settings, falsos):
    _longo_da_mente(db, settings, marca=False)
    _longo_da_mente(db, settings, dias=15)
    r = _plano(db, settings, falsos, verificar=False).trabalho_de_short()
    assert r == {"acao": "nada", "motivo": "sem_longo_concluido"}


def test_trabalho_de_short_aprova_lote_de_longo_antigo_antes_de_gerar_para_o_novo(db, settings, falsos):
    # F2-R11: o longo do dia ainda sem lote não pode esconder o lote pronto de um longo anterior,
    # senão o agente abre lote todo dia e nunca aprova.
    antigo = _longo_da_mente(db, settings, dias=3)
    _lote_pronto(db, settings, antigo, n=3)
    _longo_da_mente(db, settings, dias=1)
    r = _plano(db, settings, falsos, verificar=False).trabalho_de_short()
    lote = ShortsRepository(db).listar(antigo)[0]
    assert r == {"acao": "aprovar_proposta", "run_id": antigo, "tema": "t", "lote_id": lote.id,
                 "propostas_pendentes": 3}


# --- quadro de indicações ----------------------------------------------------------------
from forge.repositories.mente_canal_indicacoes import IndicacoesRepository  # noqa: E402


def _indicacao(db, *, tema="Tema", origem="estudo", verificada_dias=None, pedido=None, eixo="estoicismo",
               familia="lazer", passagens=None, novidade=None, evidencia=None):
    """Indicação gravada pelo repositório; `verificada_dias=None` é a nunca verificada (a do pedido)."""
    verificacao = None
    if verificada_dias is not None:
        verificacao = {
            "consultas": ["antiga"], "livros": [], "autores": {}, "autores_principais": [],
            "passagens": [p.model_dump() for p in (passagens or [_autor(90, "Antigo")])],
            "verificada_em": (AGORA - timedelta(days=verificada_dias)).isoformat(),
        }
    return IndicacoesRepository(db).criar(
        C, origem=origem, tema=tema, evidencia=evidencia or {}, verificacao=verificacao, novidade=novidade, eixo=eixo,
        familia=familia, sessao_id="s1", agente="estudos", pedido_sessao_id=pedido,
        agora=AGORA - timedelta(days=verificada_dias or 0))


def _obter(db, iid):
    return IndicacoesRepository(db).obter(C, iid)


def test_modo_indicar_nao_recusa_familia_nem_eixo_nem_tira_autor(db, settings, falsos):
    _hist(db, eixo="estoicismo", autores={"Epictetus": 5}, familia="trabalho", dias=2)
    _hist(db, eixo="estoicismo", autores={"Epictetus": 2}, dias=1)
    falsos.padrao = [_autor(i, "Epictetus") for i in range(3)]
    falsos.novidade = _veredito(eixo="estoicismo", familia="trabalho")
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="estudos")
    r = _verificar(plano)  # a finalidade padrão é "gerar", mas o Estudos sempre indica
    assert r["sustentado"] is True and r["descartadas_por_autor"] == 0
    assert r["fontes_distintas"] == 3 and len(falsos.consultas) == 2
    v = r["variedade"]
    assert v["modo"] == "indicar" and v["liberada"] is False and v["trava"] == "eixo_repetido"
    assert v["eixo"] == "estoicismo" and v["familia"] == "trabalho" and v["autores_principais"] == ["Epictetus"]
    assert "indicacao_id" not in v
    registro = plano._verificados["tema"]
    assert registro.aprovadas == falsos.padrao and registro.passagens == falsos.padrao
    assert registro.modo == "indicar" and registro.autores == {"Epictetus": 3}
    assert registro.tema == "Tema" and registro.consultas == ["consulta um", "consulta dois"]
    assert registro.julgada is True and registro.julgada_em == AGORA


def test_finalidade_indicar_vale_fora_do_estudos(db, settings, falsos):
    _hist(db, eixo="estoicismo", familia="trabalho", dias=1)
    falsos.novidade = _veredito(familia="trabalho")
    plano = _plano(db, settings, falsos, verificar=False)
    r = _verificar(plano, finalidade="indicar")
    assert r["sustentado"] is True
    assert r["variedade"]["modo"] == "indicar" and r["variedade"]["trava"] == "familia_repetida"


def test_produtor_em_modo_gerar_segue_recusando_familia(db, settings, falsos):
    _hist(db, eixo="estoicismo", familia="trabalho", dias=1)
    falsos.novidade = _veredito(familia="trabalho")
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="produtor")
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano)
    assert e.value.codigo == "familia_repetida" and falsos.consultas == []
    r = _verificar(plano, finalidade="indicar")
    assert r["sustentado"] is True and r["variedade"]["modo"] == "indicar"
    assert r["variedade"]["liberada"] is False


def test_modo_gerar_diz_o_modo(db, settings, falsos):
    r = _verificar(_plano(db, settings, falsos, verificar=False, tipo_sessao="produtor"))
    assert r["variedade"]["modo"] == "gerar"


def test_tema_parecido_no_estudos_grava_reprovada(db, settings, falsos):
    rid = _hist(db, eixo="estoicismo", titulo="Voltar atrás num convite")
    falsos.novidade = _veredito(eixo="estoicismo", familia="convites", mesmo=rid, motivo="mesmo convite")
    produtor = _plano(db, settings, falsos, verificar=False, tipo_sessao="produtor")
    with pytest.raises(RecusaRegra) as e:
        _verificar(produtor, tema="Convite desfeito")
    assert e.value.codigo == "tema_parecido"
    assert IndicacoesRepository(db).listar(C) == []
    estudos = _plano(db, settings, falsos, verificar=False, tipo_sessao="estudos")
    with pytest.raises(RecusaRegra) as e:
        _verificar(estudos, tema="Convite desfeito")
    assert e.value.codigo == "tema_parecido"
    [linha] = IndicacoesRepository(db).listar(C)
    assert linha["estado"] == "reprovada" and linha["origem"] == "estudo"
    assert linha["motivo_codigo"] == "tema_parecido" and linha["agente"] == "estudos"
    assert linha["sessao_id"] == "s1" and linha["evidencia"] == {} and linha["verificacao"] is None
    assert linha["novidade"]["mesmo_assunto_de"] == rid and linha["novidade"]["julgada"] is True
    assert linha["novidade"]["motivo"] == "mesmo convite" and linha["familia"] == "convites"
    assert linha["fechada_em"] is not None and falsos.consultas == []


def test_tema_ja_reprovado_recusa_sem_chamar_o_juiz(db, settings, falsos):
    rid = _hist(db, eixo="estoicismo")
    falsos.novidade = _veredito(mesmo=rid)
    estudos = _plano(db, settings, falsos, verificar=False, tipo_sessao="analista")
    with pytest.raises(RecusaRegra):
        _verificar(estudos)
    assert len(falsos.julgamentos_novidade) == 1
    falsos.novidade = _veredito()  # o juiz agora deixaria passar: não é chamado
    produtor = _plano(db, settings, falsos, verificar=False, tipo_sessao="produtor")
    with pytest.raises(RecusaRegra) as e:
        _verificar(produtor, tema="  TEMA ")
    assert e.value.codigo == "tema_parecido"
    assert len(falsos.julgamentos_novidade) == 1 and falsos.consultas == []
    assert produtor._julgamentos == 0 and produtor._verificacoes == 0


def test_tema_descartado_nao_volta_na_verificacao(db, settings, falsos):
    iid = _indicacao(db, verificada_dias=1)
    IndicacoesRepository(db).descartar(C, iid, CONTA, "não quero", AGORA)
    falsos.novidade = _veredito()
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="estudos")
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano)
    assert e.value.codigo == "indicacao_descartada"
    assert falsos.julgamentos_novidade == [] and falsos.consultas == []


def test_reverificar_indicacao_atualiza_verificacao(db, settings, falsos):
    iid = _indicacao(db, verificada_dias=8)
    falsos.novidade = _veredito(eixo="autoconhecimento", familia="nova", motivo="assunto novo")
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="produtor")
    r = _verificar(plano, indicacao_id=iid)
    assert r["sustentado"] is True and r["variedade"]["indicacao_id"] == iid
    ind = _obter(db, iid)
    assert ind["estado"] == "aberta"
    assert datetime.fromisoformat(ind["verificada_em"]) == AGORA
    assert datetime.fromisoformat(ind["verificacao"]["verificada_em"]) == AGORA
    assert ind["verificacao"]["passagens"] == [p.model_dump() for p in falsos.padrao]
    assert ind["verificacao"]["consultas"] == ["consulta um", "consulta dois"]
    assert ind["verificacao"]["autores"] == {"Autor": 3}
    assert ind["verificacao"]["autores_principais"] == ["Autor"]
    assert ind["verificacao"]["livros"] == [{"book_id": 0, "titulo": "Livro 0"}, {"book_id": 1, "titulo": "Livro 1"}]
    assert ind["eixo"] == "autoconhecimento" and ind["familia"] == "nova"
    assert ind["novidade"]["julgada"] is True and ind["novidade"]["motivo"] == "assunto novo"
    assert datetime.fromisoformat(ind["julgada_em"]) == AGORA and ind["novidade"]["sessao_id"] == "s1"
    assert iid in plano._indicacoes_julgadas


def test_reverificar_grava_o_instante_da_chamada_sem_reler_o_relogio(db, settings, falsos):
    iid = _indicacao(db, verificada_dias=8)
    falsos.novidade = _veredito()
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="produtor")
    passos = iter(range(100))
    plano.agora = lambda: AGORA + timedelta(seconds=next(passos))  # cada leitura do relógio avança
    _verificar(plano, indicacao_id=iid)
    ind = _obter(db, iid)
    assert ind["verificacao"]["verificada_em"] == ind["novidade"]["julgada_em"]


def test_reverificar_com_juiz_que_falha_mantem_o_veredito_gravado(db, settings, falsos):
    gravada = {"julgada": True, "motivo": "antigo", "mesmo_assunto_de": None,
               "julgada_em": (AGORA - timedelta(days=8)).isoformat(), "sessao_id": "s1"}
    iid = _indicacao(db, verificada_dias=8, novidade=gravada)
    falsos.novidade = _veredito()
    falsos.novidade_erro = RuntimeError("modelo fora")
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="produtor")
    r = _verificar(plano, indicacao_id=iid, eixo="niilismo-absurdo")
    assert r["sustentado"] is True and r["variedade"]["julgada"] is False
    # vale o veredicto gravado, não o eixo declarado: a família segue segurando o rodízio
    assert r["variedade"]["eixo"] == "estoicismo" and r["variedade"]["familia"] == "lazer"
    assert plano._verificados["tema"].familia == "lazer"
    ind = _obter(db, iid)
    assert datetime.fromisoformat(ind["verificada_em"]) == AGORA
    assert ind["eixo"] == "estoicismo" and ind["familia"] == "lazer" and ind["novidade"] == gravada
    assert iid not in plano._indicacoes_julgadas


def test_reverificar_indicacao_nao_sustentada_reprova(db, settings, falsos):
    iid = _indicacao(db, verificada_dias=8)
    falsos.padrao = [_passagem(0)]
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="produtor")
    r = _verificar(plano, indicacao_id=iid)
    assert r["sustentado"] is False
    ind = _obter(db, iid)
    assert ind["estado"] == "reprovada" and ind["motivo_codigo"] == "nao_sustentado"


def test_reverificar_tema_parecido_reprova_a_indicacao(db, settings, falsos):
    rid = _hist(db, eixo="estoicismo")
    iid = _indicacao(db, verificada_dias=2)
    falsos.novidade = _veredito(mesmo=rid)
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="estudos")
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano, indicacao_id=iid)
    assert e.value.codigo == "tema_parecido"
    [linha] = IndicacoesRepository(db).listar(C)  # fecha a própria, sem gravar outra
    assert linha["id"] == iid and linha["estado"] == "reprovada" and linha["motivo_codigo"] == "tema_parecido"



def test_reverificar_tema_ja_reprovado_fecha_a_aberta_sem_juiz(db, settings, falsos):
    iid = _indicacao(db, verificada_dias=2)  # aberta; depois o Estudos reprova o mesmo tema pelo assunto
    rid = _hist(db, eixo="estoicismo")
    falsos.novidade = _veredito(mesmo=rid)
    with pytest.raises(RecusaRegra):
        _verificar(_plano(db, settings, falsos, verificar=False, tipo_sessao="estudos"))
    assert _obter(db, iid)["estado"] == "aberta" and len(falsos.julgamentos_novidade) == 1
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="produtor")
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano, indicacao_id=iid)
    assert e.value.codigo == "tema_parecido" and len(falsos.julgamentos_novidade) == 1
    ind = _obter(db, iid)
    assert ind["estado"] == "reprovada" and ind["motivo_codigo"] == "tema_parecido"

def test_reverificar_indicacao_travada_fica_aberta(db, settings, falsos):
    _hist(db, eixo="estoicismo", familia="trabalho", dias=1)
    iid = _indicacao(db, verificada_dias=8)
    falsos.novidade = _veredito(familia="trabalho")
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="produtor")
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano, indicacao_id=iid)
    assert e.value.codigo == "familia_repetida" and falsos.consultas == []
    assert _obter(db, iid)["estado"] == "aberta"


def test_reverificar_autor_travado_no_modo_gerar_fica_aberta_com_todas_as_passagens(db, settings, falsos):
    _epicteto_travado(db)
    iid = _indicacao(db, verificada_dias=8)
    falsos.padrao = [_autor(i, "Epictetus") for i in range(3)]
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="produtor")
    r = _verificar(plano, indicacao_id=iid, eixo="niilismo-absurdo")
    assert r["sustentado"] is False and r["descartadas_por_autor"] == 3
    assert "tema" not in plano._verificados
    ind = _obter(db, iid)
    assert ind["estado"] == "aberta" and datetime.fromisoformat(ind["verificada_em"]) == AGORA
    assert ind["verificacao"]["passagens"] == [p.model_dump() for p in falsos.padrao]
    assert ind["verificacao"]["autores"] == {"Epictetus": 3}


def test_reverificar_com_tema_diferente_recusa(db, settings, falsos):
    iid = _indicacao(db, tema="Outro assunto", verificada_dias=1)
    falsos.novidade = _veredito()
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="produtor")
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano, indicacao_id=iid)
    assert e.value.codigo == "tema_diferente_da_indicacao"
    assert falsos.julgamentos_novidade == [] and falsos.consultas == []
    assert _obter(db, iid)["estado"] == "aberta"


def test_reverificar_indicacao_fechada_recusa_indisponivel(db, settings, falsos):
    iid = _indicacao(db, verificada_dias=1)
    IndicacoesRepository(db).fechar(C, iid, "vencida", codigo="vencida", motivo=None, agora=AGORA)
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="produtor")
    for alvo in (iid, "f" * 32):
        with pytest.raises(RecusaRegra) as e:
            _verificar(plano, indicacao_id=alvo)
        assert e.value.codigo == "indicacao_indisponivel"
    assert falsos.consultas == [] and plano._verificacoes == 0


def test_reverificar_indicacao_de_outro_pedido_recusa(db, settings, falsos):
    iid = _indicacao(db, origem="criador", pedido="p2")
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="pedido_video", sessao_id="p1")
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano, indicacao_id=iid)
    assert e.value.codigo == "indicacao_do_pedido" and falsos.consultas == []


def test_reverificar_o_proprio_pedido_adota_o_tema_da_entrada(db, settings, falsos):
    iid = _indicacao(db, tema="um vídeo sobre convites", origem="criador", pedido="p1")
    falsos.novidade = _veredito(familia="convites")
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="pedido_video", sessao_id="p1")
    r = _verificar(plano, tema="Recusar convites", titulo="Dizer não", promessa="Sem culpa",
                   indicacao_id=iid)
    assert r["sustentado"] is True and r["variedade"]["indicacao_id"] == iid
    ind = _obter(db, iid)
    assert ind["tema"] == "Recusar convites" and ind["tema_chave"] == "recusar convites"
    assert ind["titulo"] == "Dizer não" and ind["promessa"] == "Sem culpa"
    assert ind["familia"] == "convites" and ind["estado"] == "aberta"


def test_verificar_tema_valida_finalidade_e_indicacao():
    with pytest.raises(ValueError):
        VerificarTema(tema="t", eixo="estoicismo", consultas=["abc"], finalidade="outra")
    with pytest.raises(ValueError):
        VerificarTema(tema="t", eixo="estoicismo", consultas=["abc"], indicacao_id="nao-e-hex")
    e = VerificarTema(tema="t", eixo="estoicismo", consultas=["abc"])
    assert e.finalidade == "gerar" and e.indicacao_id is None


# --- indicar_pauta --------------------------------------------------------------------------
from forge.domain.board_criativo import Ideia, PautaInicial  # noqa: E402
from forge.domain.mente_canal_indicacoes import DadoCanal, IndicarPauta  # noqa: E402

IDEIA = "a" * 32
VID = "vid00000001"


def _estudar(db, video_id=VID):
    EstudosRepository(db).salvar_video(C, {
        "video_id": video_id, "ref_canal_id": "UC" + "r" * 22, "titulo": "T", "link": "l",
        "publicado_em": "2026-11-01", "duracao_s": 600, "formato": "longo", "views": 1, "likes": 0,
        "comentarios": 0, "tags": [],
    })


def _catalogo(db, video_id=VID, canal=C):
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO catalogo_canal (canal_id,video_id,titulo,thumbnail,publicado_em,run_id) "
                     "VALUES (?,?,?,?,?,?)", (canal, video_id, "Título", "t", "2026-11-01", None))


def _guardar(db, ideia_id=IDEIA, conta=CONTA):
    ideia = Ideia(id=ideia_id, tipo="publico", pauta=PautaInicial(titulo="Ideia guardada"), diferenca="d",
                  justificativa="j", referencias=[], hipotese=False)
    board = RascunhoBoard(guardadas=[ideia])
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO boards_criativos (conta_id, canal_id, dados) VALUES (?, ?, ?)",
                     (conta, C, board.model_dump_json()))


def _licao(db, canal=C):
    return EstudosRepository(db).gravar_licao(canal, "s1", "regra", "baixa", 1, [])


def _quadro(db, **kw):
    return IndicacoesRepository(db).listar(C, **kw)


def _estudos(db, settings, falsos, tema="Tema", **kw):
    falsos.novidade = falsos.novidade or _veredito(eixo="estoicismo", familia="lazer")
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao=kw.pop("tipo", "estudos"), **kw)
    _verificar(plano, tema=tema)
    return plano


def _indicar(plano, **kw):
    base = dict(tema="Tema", origem="estudo", videos=[VID])
    return plano.indicar_pauta(IndicarPauta(**{**base, **kw}))


def test_indicar_exige_tema_verificado_nesta_execucao(db, settings, falsos):
    _estudar(db)
    _estudos(db, settings, falsos)
    outra = _plano(db, settings, falsos, verificar=False, tipo_sessao="estudos")
    with pytest.raises(RecusaRegra) as e:
        _indicar(outra)
    assert e.value.codigo == "tema_nao_verificado" and _quadro(db) == []


def test_indicar_estudo_exige_licao_ou_video_estudado(db, settings, falsos):
    plano = _estudos(db, settings, falsos)
    with pytest.raises(RecusaRegra) as e:
        _indicar(plano, videos=[])
    assert e.value.codigo == "evidencia_obrigatoria"
    with pytest.raises(RecusaRegra) as e:
        _indicar(plano)
    assert e.value.codigo == "video_nao_estudado"
    licao_alheia = _licao(db, canal=OUTRO)
    with pytest.raises(RecusaRegra) as e:
        _indicar(plano, videos=[], licoes=[licao_alheia])
    assert e.value.codigo == "licao_desconhecida"
    _estudar(db)
    r = _indicar(plano)
    assert r["estado"] == "aberta" and r["origem"] == "estudo" and r["novidade"] == "julgada"
    ind = _obter(db, r["indicacao_id"])
    assert ind["estado"] == "aberta" and ind["evidencia"]["videos"] == [VID] and ind["agente"] == "estudos"
    assert ind["sessao_id"] == "s1"


def test_indicar_analise_exige_dado_do_canal(db, settings, falsos):
    plano = _estudos(db, settings, falsos, tipo="analista")
    dado = DadoCanal(video_id=VID, medida="views", periodo="D+7", amostra=3, valor="120")
    with pytest.raises(RecusaRegra) as e:
        _indicar(plano, origem="analise", videos=[])
    assert e.value.codigo == "evidencia_obrigatoria"
    with pytest.raises(RecusaRegra) as e:
        _indicar(plano, origem="analise", videos=[], dado_canal=dado)
    assert e.value.codigo == "video_desconhecido"
    _catalogo(db)
    r = _indicar(plano, origem="analise", videos=[], dado_canal=dado)
    ind = _obter(db, r["indicacao_id"])
    assert ind["estado"] == "aberta" and ind["evidencia"]["dado_canal"]["video_id"] == VID
    assert ind["agente"] == "analista"


def test_origem_presa_ao_agente(db, settings, falsos):
    _estudar(db)
    plano = _estudos(db, settings, falsos)
    with pytest.raises(RecusaRegra) as e:
        _indicar(plano, origem="analise", videos=[], dado_canal=DadoCanal(medida="m", periodo="p", amostra=1))
    assert e.value.codigo == "origem_nao_permitida"
    produtor = _plano(db, settings, falsos, tipo_sessao="produtor")
    with pytest.raises(RecusaRegra) as e:
        _indicar(produtor)
    assert e.value.codigo == "origem_nao_permitida" and _quadro(db) == []


def test_ideia_do_board_tem_de_estar_guardada(db, settings, falsos):
    plano = _plano(db, settings, falsos, tipo_sessao="produtor")
    with pytest.raises(RecusaRegra) as e:
        _indicar(plano, origem="criador", videos=[], ideia_board=IDEIA)
    assert e.value.codigo == "ideia_desconhecida"
    _guardar(db)
    r = _indicar(plano, origem="criador", videos=[], ideia_board=IDEIA)
    ind = _obter(db, r["indicacao_id"])
    assert ind["evidencia"]["ideia_board"] == {"id": IDEIA, "titulo": "Ideia guardada"}
    assert ind["agente"] == "produtor"


def test_tetos_por_rodada_e_de_abertas(db, settings, falsos):
    _estudar(db)
    settings.mente_canal_max_indicacoes_rodada = 3
    falsos.novidade = _veredito(eixo="estoicismo", familia="lazer")
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="estudos")
    for i in range(4):
        _verificar(plano, tema=f"Tema {i}")
    for i in range(3):
        _indicar(plano, tema=f"Tema {i}")
    with pytest.raises(RecusaRegra) as e:
        _indicar(plano, tema="Tema 3")
    assert e.value.codigo == "limite_indicacoes_rodada"
    for i in range(17):
        _indicacao(db, tema=f"Aberta {i}", verificada_dias=1)
    nova = _plano(db, settings, falsos, verificar=False, tipo_sessao="estudos")
    _verificar(nova, tema="Tema 9")
    with pytest.raises(RecusaRegra) as e:
        _indicar(nova, tema="Tema 9")
    assert e.value.codigo == "limite_indicacoes_abertas"


def test_reserva_passa_com_quadro_cheio(db, settings, falsos):
    for i in range(20):
        _indicacao(db, tema=f"Aberta {i}", verificada_dias=1)
    plano = _plano(db, settings, falsos, tipo_sessao="produtor")
    r = _indicar(plano, origem="reserva_acervo", videos=[])
    assert r["estado"] == "aberta" and r["origem"] == "reserva_acervo"
    assert _obter(db, r["indicacao_id"])["agente"] == "produtor"


def test_mesmo_tema_aberto_vira_indicacao_duplicada(db, settings, falsos):
    _estudar(db)
    existente = _indicacao(db, tema="Tema", verificada_dias=1)
    plano = _estudos(db, settings, falsos)
    with pytest.raises(RecusaRegra) as e:
        _indicar(plano)
    assert e.value.codigo == "indicacao_duplicada" and existente in str(e.value)


def test_tema_descartado_nao_volta_na_indicacao(db, settings, falsos):
    _estudar(db)
    plano = _estudos(db, settings, falsos)
    iid = _indicacao(db, tema="Tema", verificada_dias=1)
    IndicacoesRepository(db).descartar(C, iid, CONTA, None, AGORA)
    with pytest.raises(RecusaRegra) as e:
        _indicar(plano)
    assert e.value.codigo == "indicacao_descartada"
    assert [i["estado"] for i in _quadro(db)] == ["descartada"]


def test_indicacao_leva_verificacao_e_veredito(db, settings, falsos):
    _estudar(db)
    falsos.demanda = lambda termo: {"termo": termo, "estado": "ok", "demanda": {"total_sugestoes": 5}}
    falsos.novidade = _veredito(eixo="estoicismo", familia="lazer", motivo="ineditismo")
    plano = _estudos(db, settings, falsos)
    chamadas = len(falsos.julgamentos_novidade)
    r = _indicar(plano, titulo="Um título", promessa="Uma promessa")
    assert len(falsos.julgamentos_novidade) == chamadas  # nenhuma chamada nova ao juiz
    ind = _obter(db, r["indicacao_id"])
    assert ind["eixo"] == "estoicismo" and ind["familia"] == "lazer"
    assert ind["titulo"] == "Um título" and ind["promessa"] == "Uma promessa"
    assert ind["verificacao"]["verificada_em"] == AGORA.isoformat()
    assert len(ind["verificacao"]["passagens"]) == 3 and ind["verificacao"]["autores"] == {"Autor": 3}
    assert ind["verificacao"]["consultas"] == ["consulta um", "consulta dois"]
    assert ind["novidade"]["julgada"] is True and ind["novidade"]["motivo"] == "ineditismo"
    assert ind["evidencia"]["demanda"]["estado"] == "ok"
    assert (r["eixo"], r["familia"]) == ("estoicismo", "lazer") and r["autores_principais"] == ["Autor"]


def test_indicacao_travada_pela_familia_fica_aberta(db, settings, falsos):
    _estudar(db)
    _hist(db, eixo="niilismo-absurdo", familia="lazer", dias=1)
    plano = _estudos(db, settings, falsos)
    r = _indicar(plano)
    assert r["trava_agora"] == "familia_repetida" and r["estado"] == "aberta"
    assert _obter(db, r["indicacao_id"])["estado"] == "aberta"


# --- quadro filtrado pelas travas e varredura ---------------------------------------------
def _aberta(db, *, tema, eixo=None, familia=None, dias=0, verificada=True, **kw):
    kw.setdefault("passagens", [_autor(i, "Livre") for i in range(3)])
    iid = _indicacao(db, tema=tema, eixo=eixo, familia=familia,
                     verificada_dias=0 if verificada else None, **kw)
    if dias:
        quando = (AGORA - timedelta(days=dias)).isoformat(timespec="microseconds")
        with db.transaction(immediate=True) as c:
            c.execute("UPDATE mente_canal_indicacoes SET criada_em=? WHERE id=?", (quando, iid))
    return iid


def _quadro_do(db, settings, falsos, **kw):
    return _plano(db, settings, falsos, verificar=False, tipo_sessao="produtor").quadro_de_indicacoes(**kw)


def test_quadro_filtra_as_travadas_e_conta(db, settings, falsos):
    falsos.rotulos = lambda itens, familias: {}
    _hist(db, eixo="estoicismo", familia="lazer", dias=1)
    _hist(db, eixo="estoicismo", dias=2)
    a = _aberta(db, tema="a", eixo="estoicismo", familia="x", passagens=[_autor(i, "Livre") for i in range(3)])
    b = _aberta(db, tema="b", eixo="niilismo", familia="lazer", passagens=[_autor(i, "Livre") for i in range(3)])
    c = _aberta(db, tema="c", eixo="niilismo", familia="y", passagens=[_autor(i, "Livre") for i in range(3)])
    r = _quadro_do(db, settings, falsos)
    assert [i["id"] for i in r["indicacoes"]] == [c]
    assert (r["abertas"], r["travadas"], r["listadas"], r["cortadas"]) == (3, 2, 1, 0)
    r = _quadro_do(db, settings, falsos, liberadas=False)
    assert {i["id"]: i["trava"] and i["trava"]["codigo"] for i in r["indicacoes"]} == {
        a: "eixo_repetido", b: "familia_repetida", c: None}
    assert r["indicacoes"][0]["trava"] is None and "mensagem" in next(
        i for i in r["indicacoes"] if i["id"] == a)["trava"]


def test_quadro_aplica_o_filtro_de_autor_no_consumo(db, settings, falsos):
    _hist(db, autores={"A": 3}, dias=2)
    _hist(db, autores={"A": 3}, dias=1)
    passagens = [_autor(0, "A"), _autor(1, "A"), _autor(2, "B"), _autor(3, "A")]
    iid = _aberta(db, tema="t", eixo="niilismo", passagens=passagens)
    pouco = settings.model_copy(update={"research_min_sources": 2})
    r = _quadro_do(db, pouco, falsos, liberadas=False)
    assert r["indicacoes"][0]["trava"]["codigo"] == "autor_repetido"
    pouco = settings.model_copy(update={"research_min_sources": 1})
    r = _quadro_do(db, pouco, falsos)
    assert r["indicacoes"][0]["id"] == iid and r["indicacoes"][0]["autores_principais"] == ["B"]
    for _ in range(7):  # A sai da janela de autores
        _hist(db, autores={"Z": 1}, dias=0)
    r = _quadro_do(db, settings.model_copy(update={"research_min_sources": 2}), falsos)
    assert [i["id"] for i in r["indicacoes"]] == [iid]


def test_quadro_nao_lista_pedido_nem_sem_verificacao_nem_velha(db, settings, falsos):
    ok = _aberta(db, tema="ok")
    _aberta(db, tema="sem", verificada=False)
    _aberta(db, tema="pedido", pedido="p1")
    _aberta(db, tema="velha", dias=30)
    quase = _aberta(db, tema="quase", dias=29)
    r = _quadro_do(db, settings, falsos, liberadas=False)
    assert {i["id"] for i in r["indicacoes"]} == {ok, quase} and r["abertas"] == 2


def test_quadro_marca_verificacao_vencida(db, settings, falsos):
    iid = _indicacao(db, tema="v", verificada_dias=8, passagens=[_autor(i, "Livre") for i in range(3)])
    r = _quadro_do(db, settings, falsos)
    item = r["indicacoes"][0]
    assert item["id"] == iid and item["verificacao_valida"] is False
    assert item["verificada_em"] and item["criada_em"]
    nova = _indicacao(db, tema="n", verificada_dias=1, passagens=[_autor(i, "Livre") for i in range(3)])
    assert next(i for i in _quadro_do(db, settings, falsos)["indicacoes"]
                if i["id"] == nova)["verificacao_valida"] is True


def test_quadro_nao_chama_o_rotulador(db, settings, falsos):
    falsos.rotulos = lambda itens, familias: {}
    _hist(db, eixo="estoicismo", dias=1)  # sem família: o rotulador seria chamado
    _aberta(db, tema="t")
    _quadro_do(db, settings, falsos)
    assert falsos.rotulagens == []


def test_quadro_fica_abaixo_do_limite(db, settings, falsos):
    longo = "x" * 150
    for i in range(25):
        iid = _aberta(db, tema=f"tema {i} {longo}")
        with db.transaction(immediate=True) as c:
            c.execute("UPDATE mente_canal_indicacoes SET titulo=?, promessa=?, angulo=? WHERE id=?",
                      (longo, longo * 2, longo * 3, iid))
    r = _quadro_do(db, settings, falsos, limite=20)
    assert len(json.dumps(r, ensure_ascii=False)) <= 7000
    assert r["cortadas"] > 0 and r["listadas"] == len(r["indicacoes"]) and r["abertas"] == 25
    # As cortadas pelo `limite` contam também: listadas + cortadas fecha com o total filtrado.
    assert r["listadas"] + r["cortadas"] == 25
    # descarta as mais antigas: a mais nova fica
    assert r["indicacoes"][0]["tema"].startswith("tema 24")


def test_manter_quadro_vence_e_fecha_pedidos_orfaos(db, settings, falsos):
    velha = _aberta(db, tema="velha", dias=31)
    nova = _aberta(db, tema="nova", dias=2)
    viva = _aberta(db, tema="viva", pedido="p1", verificada=False)
    with db.transaction(immediate=True) as c:
        c.execute("UPDATE mente_canal_sessoes SET estado='na_fila' WHERE id='p1'")
    orfa = _aberta(db, tema="orfa", pedido="p2", verificada=False)
    r = _plano(db, settings, falsos, verificar=False).manter_quadro()
    assert r == {"vencidas": 1, "pedidos_fechados": 1}
    assert _obter(db, velha)["estado"] == "vencida" and _obter(db, nova)["estado"] == "aberta"
    assert _obter(db, viva)["estado"] == "aberta"
    o = _obter(db, orfa)
    assert o["estado"] == "reprovada" and o["motivo_codigo"] == "pedido_encerrado"


def test_quadro_conta_as_cortadas_pelo_limite(db, settings, falsos):
    for i in range(5):
        _aberta(db, tema=f"t{i}")
    r = _quadro_do(db, settings, falsos, limite=2)
    assert (r["listadas"], r["cortadas"], r["abertas"]) == (2, 3, 5)


def _passagens_ilegiveis(db, iid, valor):
    with db.connection() as conn:
        verificacao = json.loads(conn.execute(
            "SELECT verificacao_json FROM mente_canal_indicacoes WHERE id=?", (iid,)).fetchone()[0])
    verificacao["passagens"] = valor(verificacao["passagens"])
    with db.transaction(immediate=True) as c:
        c.execute("UPDATE mente_canal_indicacoes SET verificacao_json=? WHERE id=?", (json.dumps(verificacao), iid))


def test_passagem_ilegivel_e_pulada_no_quadro_e_no_gerar(db, settings, falsos):
    iid = _aberta(db, tema="Tema", eixo="niilismo", familia="x")
    _passagens_ilegiveis(db, iid, lambda ps: [*ps, {"path": "ruim"}, 7])
    r = _quadro_do(db, settings, falsos)
    assert [i["id"] for i in r["indicacoes"]] == [iid]
    g = _produtor(db, settings, falsos).gerar_video(_pauta(origem=None, indicacao_id=iid))
    assert len(_snapshot(db, g["run_id"])["variedade"]["passagens"]) == 3


def test_passagens_que_nao_sao_lista_nao_quebram(db, settings, falsos):
    iid = _aberta(db, tema="Tema", eixo="niilismo")
    _passagens_ilegiveis(db, iid, lambda ps: {"x": 1})
    plano = _plano(db, settings, falsos, verificar=False)
    trava = plano.trava_da_indicacao(_obter(db, iid), plano.travas_agora())
    assert trava is not None and trava[0] == "autor_repetido"


def test_indicacao_nunca_verificada_nao_tem_trava(db, settings, falsos):
    _hist(db, eixo="estoicismo", autores={"A": 5}, dias=1)
    iid = _aberta(db, tema="pedido", pedido="p1", verificada=False)
    plano = _plano(db, settings, falsos, verificar=False)
    assert plano.trava_da_indicacao(_obter(db, iid), plano.travas_agora()) is None


def test_reverificar_indicacao_com_gemea_descartada_reprova(db, settings, falsos):
    repo = IndicacoesRepository(db)
    gemea = _indicacao(db, verificada_dias=1)
    repo.descartar(C, gemea, CONTA, "não quero", AGORA)
    alvo = _indicacao(db, verificada_dias=1)  # mesmo tema, aberta depois do descarte
    falsos.novidade = _veredito()
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="produtor")
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano, indicacao_id=alvo)
    assert e.value.codigo == "indicacao_descartada"
    ind = _obter(db, alvo)
    assert ind["estado"] == "reprovada" and ind["motivo_codigo"] == "indicacao_descartada"


def test_falha_do_banco_ao_fechar_nao_troca_a_recusa(db, settings, falsos, monkeypatch):
    import sqlite3

    repo = IndicacoesRepository(db)
    gemea = _indicacao(db, verificada_dias=1)
    repo.fechar(C, gemea, "reprovada", codigo="tema_parecido", motivo="repete", agora=AGORA)
    alvo = _indicacao(db, verificada_dias=1)

    def travado(*a, **kw):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(IndicacoesRepository, "fechar", travado)
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="produtor")
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano, indicacao_id=alvo)
    assert e.value.codigo == "tema_parecido"
    assert _obter(db, alvo)["estado"] == "aberta"


def test_pedido_aberto_so_enquanto_a_indicacao_do_pedido_esta_aberta(db, settings, falsos):
    sem = _plano(db, settings, falsos, verificar=False, tipo_sessao="pedido_video", sessao_id="p2", pedido=True)
    assert sem.pedido_aberto() is False
    plano, iid = _plano_do_pedido(db, settings, falsos)
    assert plano.pedido_aberto() is True
    plano.fechar_indicacao_do_pedido("nao_sustentado", "x")
    assert plano.pedido_aberto() is False


# --- gerar_video consome uma indicação ------------------------------------------------------
LIVRES = [_autor(i, "Livre") for i in range(3)]


def _sessao(db, sessao_id, tipo="produtor"):
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT INTO mente_canal_sessoes (id, canal_id, tipo, estado, modelo, iniciada_em) "
            "VALUES (?, ?, ?, 'concluida', 'm', 'x')", (sessao_id, C, tipo))  # só s1 em andamento


def _produtor(db, settings, falsos, **kw):
    _sessao(db, kw.setdefault("sessao_id", "s2"), kw.get("tipo_sessao", "produtor"))
    kw.setdefault("tipo_sessao", "produtor")
    return _plano(db, settings, falsos, verificar=False, **kw)


def _julgada(motivo="antigo"):
    return {"julgada": True, "motivo": motivo, "mesmo_assunto_de": None,
            "julgada_em": (AGORA - timedelta(days=1)).isoformat(), "sessao_id": "s1"}


def _runs(db):
    with db.connection() as conn:
        return (conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0],
                conn.execute("SELECT COUNT(*) FROM aprovacoes_pauta").fetchone()[0])


def _indicada_pelo_estudos(db, settings, falsos):
    """Plano A (Estudos) verifica e indica o tema; devolve o id da indicação."""
    _estudar(db)
    falsos.padrao = list(LIVRES)
    a = _estudos(db, settings, falsos)
    return _indicar(a)["indicacao_id"]


def test_gerar_com_indicacao_de_outra_execucao(db, settings, falsos):
    iid = _indicada_pelo_estudos(db, settings, falsos)
    assert len(falsos.julgamentos_novidade) == 1
    b = _produtor(db, settings, falsos)
    g = b.gerar_video(_pauta(origem=None, indicacao_id=iid))
    assert g["indicacao_id"] == iid and g["origem"] == "estudo" and g["novidade"] == "julgada"
    ind = _obter(db, iid)
    assert ind["estado"] == "usada" and ind["run_id"] == g["run_id"]
    variedade = _snapshot(db, g["run_id"])["variedade"]
    assert variedade["indicacao_id"] == iid and variedade["origem"] == "estudo"
    assert variedade["passagens"] == [p.model_dump() for p in LIVRES] and variedade["autores"] == {"Livre": 3}
    assert len(falsos.julgamentos_novidade) == 2 and b._verificacoes == 0 and b._julgamentos == 1
    assert falsos.julgamentos_novidade[1][0].tema == "Tema"
    assert iid in b._indicacoes_julgadas


def test_gerar_rejulga_e_reprova_o_mesmo_assunto(db, settings, falsos):
    iid = _indicada_pelo_estudos(db, settings, falsos)
    rid = _hist(db, eixo="estoicismo", titulo="O mesmo assunto")
    falsos.novidade = _veredito(mesmo=rid, motivo="mesmo assunto")
    b = _produtor(db, settings, falsos)
    with pytest.raises(RecusaRegra) as e:
        b.gerar_video(_pauta(origem=None, indicacao_id=iid))
    assert e.value.codigo == "tema_parecido" and "O mesmo assunto" in str(e.value)
    ind = _obter(db, iid)
    assert ind["estado"] == "reprovada" and ind["motivo_codigo"] == "tema_parecido"
    assert ind["novidade"]["mesmo_assunto_de"] == rid
    assert _runs(db) == (1, 0)


def test_rejulgamento_que_falha_segue_sem_julgar(db, settings, falsos):
    iid = _indicacao(db, verificada_dias=1, passagens=LIVRES, familia="lazer", novidade=_julgada())
    falsos.novidade = _veredito(familia="outra")
    falsos.novidade_erro = RuntimeError("modelo fora")
    b = _produtor(db, settings, falsos)
    g = b.gerar_video(_pauta(origem=None, indicacao_id=iid))
    assert g["novidade"] == "nao_julgada" and g["familia"] == "lazer" and g["eixo"] == "estoicismo"
    assert len(falsos.julgamentos_novidade) == 2 and iid not in b._indicacoes_julgadas
    variedade = _snapshot(db, g["run_id"])["variedade"]
    assert variedade["novidade"] == "nao_julgada" and variedade["familia"] == "lazer"
    assert variedade["motivo"] == ""
    assert FamiliasRepository(db).familias(C)[g["run_id"]] == "lazer"
    # a família gravada segura a trava: outra indicação da mesma família agora é recusada
    outra = _indicacao(db, tema="Outro", verificada_dias=1, passagens=LIVRES, familia="lazer",
                       eixo="niilismo-absurdo", novidade=_julgada())
    with pytest.raises(RecusaRegra) as e:
        _produtor(db, settings, falsos, sessao_id="s3").gerar_video(_pauta(tema="Outro", indicacao_id=outra))
    assert e.value.codigo == "familia_repetida"
    assert _obter(db, outra)["estado"] == "aberta"


def test_rejulgamento_atualiza_a_familia_e_a_trava_usa_a_nova(db, settings, falsos):
    iid = _indicada_pelo_estudos(db, settings, falsos)  # família "lazer"
    _hist(db, eixo="niilismo-absurdo", familia="trabalho", dias=1)
    falsos.novidade = _veredito(eixo="autoconhecimento", familia="trabalho", motivo="novo")
    b = _produtor(db, settings, falsos)
    with pytest.raises(RecusaRegra) as e:
        b.gerar_video(_pauta(origem=None, indicacao_id=iid))
    assert e.value.codigo == "familia_repetida"
    ind = _obter(db, iid)
    assert ind["estado"] == "aberta" and ind["familia"] == "trabalho" and ind["eixo"] == "autoconhecimento"
    assert ind["novidade"]["motivo"] == "novo" and ind["novidade"]["sessao_id"] == "s2"
    assert _runs(db) == (1, 0)


def test_rejulgamento_rotula_o_longo_novo_do_criador(db, settings, falsos):
    iid = _indicada_pelo_estudos(db, settings, falsos)
    novo = _hist(db, eixo="niilismo-absurdo", dias=1)  # longo do criador, ainda sem família
    falsos.rotulos = lambda itens, familias: {i.chave: "trabalho" for i in itens}
    vistos = []

    def juiz(candidata, historico, janela):
        vistos.append(len(falsos.rotulagens))
        return VereditoNovidade(eixo="autoconhecimento", familia="trabalho", motivo="m")

    falsos.novidade = juiz
    b = _produtor(db, settings, falsos)
    with pytest.raises(RecusaRegra) as e:
        b.gerar_video(_pauta(origem=None, indicacao_id=iid))
    assert e.value.codigo == "familia_repetida"
    assert vistos == [1] and [i.chave for i in falsos.rotulagens[0][0]] == [novo]
    assert FamiliasRepository(db).familias(C)[novo] == "trabalho"


def test_verificado_nesta_execucao_nao_rejulga(db, settings, falsos):
    iid = _indicacao(db, verificada_dias=1, passagens=LIVRES, novidade=_julgada())
    falsos.padrao = list(LIVRES)
    falsos.novidade = _veredito()
    falsos.novidade_erro = RuntimeError("modelo fora")
    b = _produtor(db, settings, falsos)
    _verificar(b, eixo="niilismo-absurdo")
    g = b.gerar_video(_pauta(origem=None, indicacao_id=iid))
    assert len(falsos.julgamentos_novidade) == 2  # só os da verificação
    assert g["novidade"] == "nao_julgada"
    # sem juiz nesta execução, o motivo de um julgamento antigo não vai para o snapshot
    variedade = _snapshot(db, g["run_id"])["variedade"]
    assert variedade["novidade"] == "nao_julgada" and variedade["motivo"] == ""
    # o juiz que falhou não apaga o veredicto gravado; a verificação nova vai para a indicação
    ind = _obter(db, iid)
    assert ind["estado"] == "usada" and ind["familia"] == "lazer" and ind["novidade"] == _julgada()
    assert datetime.fromisoformat(ind["verificada_em"]) == AGORA


def test_sem_registro_rejulga_mesmo_depois_de_julgar_a_indicacao_nesta_execucao(db, settings, falsos):
    iid = _indicacao(db, verificada_dias=1, passagens=LIVRES, eixo="autoconhecimento", familia="nova",
                     novidade=_julgada())
    _hist(db, eixo="niilismo-absurdo", familia="trabalho", dias=2)
    rid = _hist(db, eixo="estoicismo", titulo="O mesmo assunto", dias=1)
    falsos.padrao = list(LIVRES)
    # 1) a reverificação julga bem, mas trava pela família: a indicação entra em _indicacoes_julgadas
    falsos.novidade = _veredito(eixo="autoconhecimento", familia="trabalho")
    b = _produtor(db, settings, falsos)
    with pytest.raises(RecusaRegra) as e:
        _verificar(b, indicacao_id=iid)
    assert e.value.codigo == "familia_repetida" and iid in b._indicacoes_julgadas
    # 2) a verificação do mesmo tema sem indicacao_id acha o mesmo assunto; nada é gravado
    falsos.novidade = _veredito(eixo="autoconhecimento", familia="trabalho", mesmo=rid)
    with pytest.raises(RecusaRegra) as e:
        _verificar(b)
    assert e.value.codigo == "tema_parecido" and _obter(db, iid)["estado"] == "aberta"
    # 3) sem registro do tema, gerar rejulga e reprova
    with pytest.raises(RecusaRegra) as e:
        b.gerar_video(_pauta(origem=None, indicacao_id=iid))
    assert e.value.codigo == "tema_parecido" and len(falsos.julgamentos_novidade) == 3
    ind = _obter(db, iid)
    assert ind["estado"] == "reprovada" and ind["motivo_codigo"] == "tema_parecido"
    assert _runs(db) == (2, 0)


def test_reserva_implicita_travada_na_transacao_fica_aberta(db, settings, falsos):
    _hist(db, eixo="estoicismo", dias=2)
    plano = _produtor(db, settings, falsos)
    assert _verificar(plano, eixo="estoicismo")["variedade"]["liberada"] is True
    _hist(db, eixo="estoicismo", dias=1, status="queued")
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta())
    assert e.value.codigo == "eixo_repetido"
    [linha] = _quadro(db)
    assert linha["estado"] == "aberta" and linha["origem"] == "reserva_acervo"
    assert _runs(db) == (2, 0)


def test_sem_verificacao_vem_antes_da_origem(db, settings, falsos):
    plano = _produtor(db, settings, falsos)
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta(origem="criador"))
    assert e.value.codigo == "tema_nao_verificado"
    assert _quadro(db) == []


def test_verificacao_vencida_recusa_e_reverificar_libera(db, settings, falsos):
    iid = _indicacao(db, verificada_dias=8, passagens=LIVRES)
    falsos.padrao = list(LIVRES)
    b = _produtor(db, settings, falsos)
    with pytest.raises(RecusaRegra) as e:
        b.gerar_video(_pauta(origem=None, indicacao_id=iid))
    assert e.value.codigo == "verificacao_vencida" and _obter(db, iid)["estado"] == "aberta"
    _verificar(b, indicacao_id=iid, eixo="niilismo-absurdo")
    g = b.gerar_video(_pauta(origem=None, indicacao_id=iid))
    assert _obter(db, iid)["run_id"] == g["run_id"]


def test_indicacao_nunca_verificada_recusa_tema_nao_verificado(db, settings, falsos):
    iid = _indicacao(db, origem="criador")
    with pytest.raises(RecusaRegra) as e:
        _produtor(db, settings, falsos).gerar_video(_pauta(origem=None, indicacao_id=iid))
    assert e.value.codigo == "tema_nao_verificado"


def test_indicacao_com_tema_diferente_recusa(db, settings, falsos):
    iid = _indicacao(db, tema="Outro assunto", verificada_dias=1, passagens=LIVRES)
    with pytest.raises(RecusaRegra) as e:
        _produtor(db, settings, falsos).gerar_video(_pauta(indicacao_id=iid))
    assert e.value.codigo == "tema_diferente_da_indicacao"
    assert _obter(db, iid)["estado"] == "aberta"


def test_indicacao_fechada_ou_de_outro_canal_recusa(db, settings, falsos):
    iid = _indicacao(db, verificada_dias=1, passagens=LIVRES)
    IndicacoesRepository(db).descartar(C, iid, CONTA, None, AGORA)
    b = _produtor(db, settings, falsos)
    for alvo in (iid, "f" * 32):
        with pytest.raises(RecusaRegra) as e:
            b.gerar_video(_pauta(origem=None, indicacao_id=alvo))
        assert e.value.codigo == "indicacao_indisponivel"


def test_limite_de_julgamentos_no_rejulgamento(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_max_julgamentos": 1})
    iid = _indicacao(db, verificada_dias=1, passagens=LIVRES)
    falsos.novidade = _veredito()
    b = _produtor(db, settings, falsos)
    b._julgamentos = 1
    with pytest.raises(RecusaRegra) as e:
        b.gerar_video(_pauta(origem=None, indicacao_id=iid))
    assert e.value.codigo == "limite_julgamentos" and falsos.julgamentos_novidade == []


def test_estudo_sem_indicacao_e_obrigatoria(db, settings, falsos):
    with pytest.raises(RecusaRegra) as e:
        _plano(db, settings, falsos).gerar_video(_pauta(origem="estudo"))
    assert e.value.codigo == "indicacao_obrigatoria" and _quadro(db) == []


def test_reserva_sem_indicacao_cria_a_implicita(db, settings, falsos):
    plano = _produtor(db, settings, falsos)
    _verificar(plano)
    g = plano.gerar_video(_pauta())
    [linha] = _quadro(db)
    assert linha["id"] == g["indicacao_id"] and linha["estado"] == "usada" and linha["run_id"] == g["run_id"]
    assert linha["origem"] == "reserva_acervo" and linha["agente"] == "produtor" and linha["sessao_id"] == "s2"
    assert len(linha["verificacao"]["passagens"]) == 3


def test_implicita_usa_a_aberta_do_mesmo_tema(db, settings, falsos):
    iid = _indicacao(db, verificada_dias=1, passagens=LIVRES, eixo="estoicismo", familia="lazer")
    with db.transaction(immediate=True) as c:
        c.execute("UPDATE mente_canal_indicacoes SET titulo='Do Estudos' WHERE id=?", (iid,))
    plano = _produtor(db, settings, falsos)
    _verificar(plano, tema="  TEMA ")
    g = plano.gerar_video(_pauta())
    assert g["indicacao_id"] == iid and g["origem"] == "estudo"
    [linha] = _quadro(db)
    assert linha["estado"] == "usada" and linha["titulo"] == "Do Estudos"
    assert _snapshot(db, g["run_id"])["variedade"]["origem"] == "estudo"


def test_conversa_gera_com_origem_criador_implicita(db, settings, falsos):
    _sessao(db, "conv", "conversa")
    plano = _plano(db, settings, falsos, sessao_id="conv", tipo_sessao="conversa")
    g = plano.gerar_video(_pauta(origem="criador"))
    linha = _obter(db, g["indicacao_id"])
    assert linha["origem"] == "criador" and linha["estado"] == "usada"
    assert linha["evidencia"]["conversa"] == "conv"
    assert _snapshot(db, g["run_id"])["variedade"]["origem"] == "criador"


def test_produtor_nao_gera_criador_implicito(db, settings, falsos):
    plano = _produtor(db, settings, falsos)
    _verificar(plano)
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta(origem="criador"))
    assert e.value.codigo == "indicacao_obrigatoria" and _quadro(db) == []


def test_descarte_entre_a_conferencia_e_a_transacao(db, settings, falsos):
    iid = _indicacao(db, verificada_dias=1, passagens=LIVRES)
    b = _produtor(db, settings, falsos)
    original = b._indicacao_para_gerar

    def e_descarta(e):
        resultado = original(e)
        IndicacoesRepository(db).descartar(C, iid, CONTA, "mudei de ideia", AGORA)
        return resultado

    b._indicacao_para_gerar = e_descarta
    with pytest.raises(RecusaRegra) as e:
        b.gerar_video(_pauta(origem=None, indicacao_id=iid))
    assert e.value.codigo == "indicacao_indisponivel"
    assert _runs(db) == (0, 0) and _obter(db, iid)["estado"] == "descartada"


def test_indicacao_vencida_na_transacao(db, settings, falsos):
    iid = _aberta(db, tema="Tema", dias=30, passagens=LIVRES)
    with pytest.raises(RecusaRegra) as e:
        _produtor(db, settings, falsos).gerar_video(_pauta(origem=None, indicacao_id=iid))
    assert e.value.codigo == "indicacao_indisponivel"
    assert _obter(db, iid)["estado"] == "vencida" and _runs(db) == (0, 0)
    # vencida entre a conferência e a transação: a transação recusa e a linha fecha depois
    outra = _aberta(db, tema="Outro", dias=29, passagens=LIVRES)
    b = _produtor(db, settings, falsos, sessao_id="s3")
    original = b._indicacao_para_gerar

    def envelhece(e):
        resultado = original(e)
        with db.transaction(immediate=True) as c:
            c.execute("UPDATE mente_canal_indicacoes SET criada_em=? WHERE id=?",
                      ((AGORA - timedelta(days=31)).isoformat(timespec="microseconds"), outra))
        return resultado

    b._indicacao_para_gerar = envelhece
    with pytest.raises(RecusaRegra) as e:
        b.gerar_video(_pauta(tema="Outro", indicacao_id=outra))
    assert e.value.codigo == "indicacao_indisponivel"
    assert _obter(db, outra)["estado"] == "vencida" and _runs(db) == (0, 0)


def test_gerar_semeia_so_as_passagens_liberadas(db, settings, falsos):
    settings = settings.model_copy(update={"research_min_sources": 2})
    passagens = [_autor(0, "A"), _autor(1, "B"), _autor(2, "B")]
    iid = _indicacao(db, verificada_dias=1, passagens=passagens, eixo="niilismo-absurdo")
    _hist(db, autores={"A": 3}, dias=2)  # A trava depois de indicar
    _hist(db, autores={"A": 3}, dias=1)
    g = _produtor(db, settings, falsos).gerar_video(_pauta(origem=None, indicacao_id=iid))
    variedade = _snapshot(db, g["run_id"])["variedade"]
    assert variedade["passagens"] == [p.model_dump() for p in passagens[1:]]
    assert variedade["autores"] == {"B": 2} and variedade["autores_principais"] == ["B"]
    assert variedade["travas"]["autores_travados"] == ["A"]


def test_conversa_que_verifica_para_indicar_semeia_filtrado(db, settings, falsos):
    _epicteto_travado(db)
    falsos.padrao = [_autor(i, "Epictetus") for i in range(3)] + [_autor(10 + i, "Seneca") for i in range(3)]
    _sessao(db, "conv", "conversa")
    plano = _plano(db, settings, falsos, verificar=False, sessao_id="conv", tipo_sessao="conversa")
    _verificar(plano, eixo="niilismo-absurdo", finalidade="indicar")
    assert len(plano._verificados["tema"].passagens) == 6  # o registro do modo indicar não filtra
    g = plano.gerar_video(_pauta())
    variedade = _snapshot(db, g["run_id"])["variedade"]
    assert variedade["autores"] == {"Seneca": 3}
    assert {a for p in variedade["passagens"] for a in p["authors"]} == {"Seneca"}


def test_licoes_da_indicacao_ganham_a_aplicacao(db, settings, falsos):
    da_indicacao, da_pauta = _licao(db), _licao(db)
    iid = _indicacao(db, verificada_dias=1, passagens=LIVRES,
                     evidencia={"licoes": [da_indicacao], "videos": []})
    b = _produtor(db, settings, falsos)
    g = b.gerar_video(_pauta(origem=None, indicacao_id=iid, licoes=[da_indicacao, da_pauta]))
    aplicacoes = {l["id"]: l["aplicacoes"] for l in EstudosRepository(db).licoes(C)}
    for licao in (da_indicacao, da_pauta):
        [ap] = aplicacoes[licao]
        assert ap["tipo"] == "video" and ap["run_id"] == g["run_id"] and ap["indicacao_id"] == iid
        assert ap["sessao_id"] == "s2"


def test_gerar_pela_reserva_com_quadro_cheio(db, settings, falsos):
    _hist(db, eixo="niilismo-absurdo", familia="lazer", dias=1)
    for i in range(20):
        _aberta(db, tema=f"Aberta {i}", eixo="estoicismo", familia="lazer", origem="estudo")
    assert _quadro_do(db, settings, falsos)["listadas"] == 0  # todas travadas pela família
    plano = _produtor(db, settings, falsos)
    _verificar(plano)
    g = plano.gerar_video(_pauta())
    assert g["origem"] == "reserva_acervo" and _obter(db, g["indicacao_id"])["estado"] == "usada"


def test_indicacao_do_pedido_de_outra_sessao_recusa(db, settings, falsos):
    iid = _indicacao(db, origem="criador", pedido="p2", verificada_dias=1, passagens=LIVRES)
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="pedido_video", sessao_id="p1")
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta(origem=None, indicacao_id=iid))
    assert e.value.codigo == "indicacao_do_pedido" and _obter(db, iid)["estado"] == "aberta"


# --- pedido com tema vira indicação do criador ---------------------------------------------
TEXTO_PEDIDO = "um vídeo sobre convites"


def _plano_do_pedido(db, settings, falsos, texto=TEXTO_PEDIDO):
    plano = _plano(db, settings, falsos, verificar=False, tipo_sessao="pedido_video", sessao_id="p1", pedido=True)
    return plano, plano.abrir_indicacao_do_pedido(texto)


def test_pedido_com_tema_gera_pela_indicacao_do_pedido(db, settings, falsos):
    plano, iid = _plano_do_pedido(db, settings, falsos)
    ind = _obter(db, iid)
    assert ind["origem"] == "criador" and ind["pedido_sessao_id"] == "p1" and ind["verificacao"] is None
    assert ind["evidencia"]["pedido"] == TEXTO_PEDIDO and plano.indicacao_pedido == iid
    assert plano.abrir_indicacao_do_pedido(TEXTO_PEDIDO) == iid  # idempotente
    _verificar(plano, tema="Recusar convites")
    r = plano.gerar_video(_pauta(tema="Recusar convites", origem="criador"))
    ind = _obter(db, iid)
    assert r["indicacao_id"] == iid and ind["estado"] == "usada" and ind["run_id"] == r["run_id"]
    assert ind["tema"] == "Recusar convites" and ind["origem"] == "criador"


def test_pedido_recusado_pela_familia_reprova_na_hora(db, settings, falsos):
    _hist(db, eixo="estoicismo", familia="lazer", dias=3)
    _hist(db, eixo="niilismo-absurdo", familia="trabalho", dias=1)
    falsos.novidade = _veredito(familia="Trabalho")
    estudos = _indicacao(db, tema="Do Estudos", origem="estudo", verificada_dias=1, passagens=LIVRES)
    plano, iid = _plano_do_pedido(db, settings, falsos)
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano, tema="Recusar convites")
    assert e.value.codigo == "familia_repetida"
    ind = _obter(db, iid)
    assert ind["estado"] == "reprovada" and ind["motivo_codigo"] == "familia_repetida"
    assert "trabalho" in ind["motivo"]
    abertas = [i["id"] for i in IndicacoesRepository(db).listar(C, estados=["aberta"])]
    assert iid not in abertas
    with pytest.raises(RecusaRegra) as e2:  # com a do Estudos: o pedido não escolhe outra
        plano.gerar_video(_pauta(tema="Do Estudos", indicacao_id=estudos, origem="criador"))
    assert e2.value.codigo == "indicacao_do_pedido"


def test_pedido_nao_sustentado_reprova(db, settings, falsos):
    falsos.padrao = [_passagem(0)]
    plano, iid = _plano_do_pedido(db, settings, falsos)
    r = _verificar(plano, tema="Recusar convites")
    assert r["sustentado"] is False
    ind = _obter(db, iid)
    assert ind["estado"] == "reprovada" and ind["motivo_codigo"] == "nao_sustentado"


def test_pedido_sustentado_mas_travado_reprova_com_o_codigo_da_trava(db, settings, falsos):
    _hist(db, eixo="estoicismo", autores={"Autor": 5}, familia="lazer", dias=2)
    _hist(db, eixo="estoicismo", autores={"Autor": 2}, dias=1)
    falsos.novidade = _veredito(eixo="estoicismo", familia="nova")
    plano, iid = _plano_do_pedido(db, settings, falsos)
    with pytest.raises(RecusaRegra) as e:  # a trava do eixo recusa antes do acervo (modo gerar)
        _verificar(plano, tema="Recusar convites")
    assert e.value.codigo == "eixo_repetido" and falsos.consultas == []
    ind = _obter(db, iid)
    assert ind["estado"] == "reprovada" and ind["motivo_codigo"] == "eixo_repetido"


def test_pedido_sustentado_mas_travado_pelo_autor_depois_do_acervo_reprova(db, settings, falsos):
    _hist(db, eixo="estoicismo", autores={"Epictetus": 5, "Seneca": 1}, dias=4)
    _hist(db, eixo="autoconhecimento", autores={"Laozi": 3}, dias=3)
    _hist(db, eixo="niilismo-absurdo", autores={"Epictetus": 2}, dias=2)
    falsos.padrao = [_coautor(i, "Epictetus", "Arrian") for i in range(3)]
    plano, iid = _plano_do_pedido(db, settings, falsos)
    r = _verificar(plano, tema="Recusar convites", eixo="etica-digital-ia")
    assert r["sustentado"] is True and r["variedade"]["trava"] == "autor_repetido"
    ind = _obter(db, iid)
    assert ind["estado"] == "reprovada" and ind["motivo_codigo"] == "autor_repetido"


def test_pedido_so_de_autor_travado_reprova_com_autor_repetido(db, settings, falsos):
    _epicteto_travado(db)
    falsos.padrao = [_autor(i, "Epictetus") for i in range(3)]
    plano, iid = _plano_do_pedido(db, settings, falsos)
    r = _verificar(plano, tema="Recusar convites", eixo="niilismo-absurdo")
    assert r["sustentado"] is False
    ind = _obter(db, iid)
    assert ind["estado"] == "reprovada" and ind["motivo_codigo"] == "autor_repetido"


def test_recusa_de_forma_nao_fecha_o_pedido(db, settings, falsos):
    plano, iid = _plano_do_pedido(db, settings, falsos)
    _verificar(plano, tema="Recusar convites")
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta(tema="Recusar convites", origem="criador", fluxo_id="nao-existe"))
    assert e.value.codigo == "fluxo_desconhecido" and _obter(db, iid)["estado"] == "aberta"
    r = plano.gerar_video(_pauta(tema="Recusar convites", origem="criador"))
    assert _obter(db, iid)["estado"] == "usada" and _obter(db, iid)["run_id"] == r["run_id"]


def test_gerar_antes_de_verificar_nao_mata_o_pedido(db, settings, falsos):
    plano, iid = _plano_do_pedido(db, settings, falsos)
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta(tema=TEXTO_PEDIDO, origem="criador"))
    assert e.value.codigo == "tema_nao_verificado" and _obter(db, iid)["estado"] == "aberta"
    _verificar(plano, tema=TEXTO_PEDIDO)
    r = plano.gerar_video(_pauta(tema=TEXTO_PEDIDO, origem="criador"))
    assert _obter(db, iid)["estado"] == "usada" and r["run_id"]


def test_pedido_no_teto_semanal_reprova_com_o_codigo(db, settings, falsos):
    settings = settings.model_copy(update={"mente_canal_max_geracoes_semana": 1})
    _run(db, snapshot={MARCA_MENTE: {"sessao_id": "s1"}})
    plano, iid = _plano_do_pedido(db, settings, falsos)
    _verificar(plano, tema="Recusar convites")
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta(tema="Recusar convites", origem="criador"))
    assert e.value.codigo == "limite_semanal_geracoes"
    ind = _obter(db, iid)
    assert ind["estado"] == "reprovada" and ind["motivo_codigo"] == "limite_semanal_geracoes"


def test_indicar_criador_no_pedido_com_tema_recusa(db, settings, falsos):
    plano, iid = _plano_do_pedido(db, settings, falsos)
    _verificar(plano, tema="Outro tema")
    with pytest.raises(RecusaRegra) as e:
        plano.indicar_pauta(IndicarPauta(tema="Outro tema", origem="criador", ideia_board=IDEIA))
    assert e.value.codigo == "indicacao_do_pedido"


def test_fechar_indicacao_do_pedido(db, settings, falsos):
    plano, iid = _plano_do_pedido(db, settings, falsos)
    assert plano.fechar_indicacao_do_pedido("pedido_sem_video", "sem vídeo") is True
    ind = _obter(db, iid)
    assert ind["estado"] == "reprovada" and ind["motivo_codigo"] == "pedido_sem_video"
    assert plano.fechar_indicacao_do_pedido("outro", "x") is False
    sem = _plano(db, settings, falsos, verificar=False, tipo_sessao="pedido_video", sessao_id="p2", pedido=True)
    assert sem.fechar_indicacao_do_pedido("pedido_sem_video", "x") is False  # sem tema: nada a fechar


def test_verificar_outro_tema_sem_id_no_pedido_recusa_e_mantem_aberta(db, settings, falsos):
    plano, iid = _plano_do_pedido(db, settings, falsos)
    _verificar(plano, tema="Recusar convites")
    consultas = len(falsos.consultas)
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano, tema="Outro tema totalmente diferente")
    assert e.value.codigo == "tema_diferente_da_indicacao"
    assert _obter(db, iid)["estado"] == "aberta" and _obter(db, iid)["tema"] == "Recusar convites"
    assert len(falsos.consultas) == consultas


def test_verificar_outra_indicacao_no_pedido_recusa(db, settings, falsos):
    outra = _indicacao(db, tema="Do Estudos", origem="estudo", verificada_dias=1, passagens=LIVRES)
    plano, iid = _plano_do_pedido(db, settings, falsos)
    with pytest.raises(RecusaRegra) as e:
        _verificar(plano, tema="Do Estudos", indicacao_id=outra)
    assert e.value.codigo == "indicacao_do_pedido" and falsos.consultas == []
    assert _obter(db, outra)["estado"] == "aberta" and _obter(db, iid)["estado"] == "aberta"


# --- carry-in da Fase 3 (F3-R7) ---------------------------------------------------------------
def _travar_escrita(monkeypatch):
    import sqlite3

    def travado(*a, **kw):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(IndicacoesRepository, "atualizar_verificacao", travado)


def test_gerar_com_banco_travado_na_reverificacao_nao_diz_que_a_indicacao_saiu(db, settings, falsos, monkeypatch):
    import sqlite3

    iid = _indicacao(db, verificada_dias=1, passagens=LIVRES)
    plano = _produtor(db, settings, falsos)
    _verificar(plano, indicacao_id=iid)
    _travar_escrita(monkeypatch)
    with pytest.raises(sqlite3.OperationalError):
        plano.gerar_video(_pauta(origem=None, indicacao_id=iid))
    assert _obter(db, iid)["estado"] == "aberta" and _runs(db) == (0, 0)


def test_gerar_com_indicacao_que_saiu_na_reverificacao_continua_recusando(db, settings, falsos):
    iid = _indicacao(db, verificada_dias=1, passagens=LIVRES)
    plano = _produtor(db, settings, falsos)
    _verificar(plano, indicacao_id=iid)
    IndicacoesRepository(db).descartar(C, iid, CONTA, None, AGORA)
    with pytest.raises(RecusaRegra) as e:
        plano.gerar_video(_pauta(origem=None, indicacao_id=iid))
    assert e.value.codigo == "indicacao_indisponivel"


def test_pedido_verificado_cuja_escrita_se_perdeu_ainda_gera(db, settings, falsos, monkeypatch):
    plano, iid = _plano_do_pedido(db, settings, falsos)
    with monkeypatch.context() as m:
        _travar_escrita(m)
        _verificar(plano, tema="Recusar convites")  # a escrita no quadro se perde (log), o registro fica
    assert _obter(db, iid)["verificacao"] is None
    r = plano.gerar_video(_pauta(tema="Recusar convites", origem="criador"))
    assert r["indicacao_id"] == iid and _obter(db, iid)["estado"] == "usada"


@pytest.mark.parametrize("lixo", [None, 7, 1.5, "licoes", {"a": 1}])
def test_licoes_da_evidencia_que_nao_sao_lista_nao_derrubam_a_geracao(db, settings, falsos, lixo):
    iid = _indicacao(db, verificada_dias=1, passagens=LIVRES, evidencia={"licoes": lixo})
    plano = _produtor(db, settings, falsos)
    _verificar(plano, indicacao_id=iid)
    r = plano.gerar_video(_pauta(origem=None, indicacao_id=iid))
    assert _obter(db, iid)["estado"] == "usada" and r["indicacao_id"] == iid
