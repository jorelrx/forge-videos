from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from forge.domain.fluxo_geracao import FLUXO_PADRAO, FLUXOS_INICIAIS, versao_fluxo
from forge.domain.mente_canal_experimentos import NovoFluxoMente, TransicaoInvalida
from forge.infrastructure.config import Settings
from forge.repositories.connection import Database
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.repositories.schema import init_db
from forge.services.desempenho import Medicao, salvar_medicao
from forge.services.mente_canal_coleta import Coleta
from forge.services.mente_canal_execucao import LimitesOrcamento, Orcamento, RecusaRegra
from forge.services.mente_canal_experimentos import ExperimentosMente, versao_da_run
from forge.services.publicacao import EstadoPublicacao, _gravar
from forge.services.youtube import YouTubeAuthError, YouTubeError

C = "UC" + "c" * 22
AGORA = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
COMENTARIOS = next(f for f in FLUXOS_INICIAIS if f.id == "comentarios")


def _pub(dias: float) -> str:
    return (AGORA - timedelta(days=dias)).isoformat().replace("+00:00", "Z")


def _leitura(views=100, pct=40.0, **extras):
    """Leitura de janela com as dez métricas, como a fonte real devolve."""
    base = {
        "views": views, "views_engajadas": views, "minutos": 10, "duracao_media_s": 30,
        "percentual_assistido": pct, "curtidas": 5, "comentarios": 1, "compartilhamentos": 2,
        "inscritos_ganhos": 3, "inscritos_perdidos": 1,
    }
    return {**base, **extras}


class Fonte:
    def __init__(self, catalogo, janelas=None, duracoes=None):
        self._catalogo = catalogo
        self.janelas = janelas if janelas is not None else {}
        self.duracoes = duracoes or {}
        self.lotes: list[list[str]] = []
        self.lidas: list[tuple[str, int]] = []

    def catalogo(self):
        return self._catalogo

    def janela(self, video_id, inicio, fim):
        n = (fim - inicio).days + 1
        self.lidas.append((video_id, n))
        return self.janelas.get((video_id, n), _leitura(100, 40.0))

    def videos(self, ids):
        self.lotes.append(list(ids))
        dados = [
            {"video_id": i, "duracao_iso": self.duracoes.get(i, "PT10M")} for i in ids
        ]
        return Coleta(dados, 1, [("videos", 1)])


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "f.db")
    init_db(db)
    return db


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None, studio_runs_dir=tmp_path / "runs",
        mente_canal_estudos_dir=tmp_path / "estudos",
    )


def _svc(db, settings, **kw):
    return ExperimentosMente(db, settings, C, agora=lambda: AGORA, **kw)


def _run(db, settings, snapshot=None, *, status="completed", video_id=None, etapa="concluida",
         canal=C, pub_canal=C, publicar=True):
    """Cria a run no banco e, se pedido, o publicacao.json dela."""
    run_id = str(uuid.uuid4())
    vid = str(uuid.uuid4())
    agora = AGORA.isoformat()
    with db.transaction(immediate=True) as conn:
        conn.execute(
            "INSERT INTO videos (id, tema, tese, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (vid, "t", None, agora, agora),
        )
        pos = conn.execute("SELECT COALESCE(MAX(queue_position), 0) + 1 FROM runs").fetchone()[0]
        conn.execute(
            "INSERT INTO runs (id, video_id, status, priority, queue_position, config_snapshot_json,"
            " workflow_version, git_commit, created_at, canal_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (run_id, vid, status, 50, pos, json.dumps(snapshot or {}), 1, "t", agora, canal),
        )
    run_dir = settings.studio_runs_dir / run_id
    if publicar and video_id:
        (run_dir / "video").mkdir(parents=True)
        _gravar(run_dir, EstadoPublicacao(
            etapa=etapa, titulo="T", video_id=video_id, canal_id=pub_canal))
    return run_id, run_dir


def _catalogo(db, itens):
    with db.transaction(immediate=True) as conn:
        for vid, dias in itens:
            conn.execute(
                "INSERT INTO catalogo_canal (canal_id, video_id, titulo, thumbnail, publicado_em, run_id)"
                " VALUES (?, ?, ?, ?, ?, NULL)", (C, vid, f"T {vid}", "", _pub(dias)),
            )
    return [
        {"video_id": v, "titulo": f"T {v}", "publicado_em": _pub(d), "run_id": None}
        for v, d in itens
    ]


def test_versao_da_run_sem_fluxo_e_padrao():
    assert versao_da_run({}) == (FLUXO_PADRAO, versao_fluxo(None))
    assert versao_da_run({"fluxo_geracao": COMENTARIOS.model_dump()}) == (
        "comentarios", COMENTARIOS.versao)


def test_runs_por_versao_snapshot_antigo_e_texto_mudado(db, settings):
    antigo = {**COMENTARIOS.model_dump(), "instrucoes": "texto antigo do fluxo"}
    r_antiga, _ = _run(db, settings, {"fluxo_geracao": antigo})
    r_ruim, _ = _run(db, settings, {"fluxo_geracao": {"id": "Inválido!", "x": 1}})
    r_formato, _ = _run(db, settings, {"formato": "mp4"})
    svc = _svc(db, settings)

    runs = svc.runs_por_versao()
    assert [r["run_id"] for r in runs[("comentarios", versao_fluxo("texto antigo do fluxo"))]] == [r_antiga]
    assert all(r_ruim not in [x["run_id"] for x in lista] for lista in runs.values())
    assert all(r_formato not in [x["run_id"] for x in lista] for lista in runs.values())

    versoes = {(v["fluxo_id"], v["versao"]): v for v in svc.versoes()}
    velha = versoes[("comentarios", versao_fluxo("texto antigo do fluxo"))]
    assert velha["atual"] is False and velha["instrucoes"] == "texto antigo do fluxo"
    assert versoes[("comentarios", COMENTARIOS.versao)]["atual"] is True
    assert versoes[(FLUXO_PADRAO, versao_fluxo(None))]["origem"] == "embutido"


def test_run_sem_publicacao_fica_fora_da_amostra(db, settings):
    fluxo = {"fluxo_geracao": COMENTARIOS.model_dump()}
    ok, _ = _run(db, settings, fluxo, video_id="vOK")
    sem, _ = _run(db, settings, fluxo)
    falhou, _ = _run(db, settings, fluxo, video_id="vFAIL", etapa="falhou")
    outro, _ = _run(db, settings, fluxo, video_id="vOUTRO", pub_canal="UC" + "z" * 22)
    svc = _svc(db, settings)
    por_id = {r["run_id"]: r for r in svc.runs_por_versao()[("comentarios", COMENTARIOS.versao)]}
    assert por_id[ok]["video_id"] == "vOK"
    assert datetime.fromisoformat(por_id[ok]["criado_em"]).tzinfo is not None
    assert por_id[sem]["video_id"] is None
    assert por_id[falhou]["video_id"] is None
    assert por_id[outro]["video_id"] is None

    _catalogo(db, [("vOK", 40), ("vFAIL", 40)])
    svc._repo.salvar_formato(C, "vOK", 600, "longo", AGORA)
    svc._repo.salvar_formato(C, "vFAIL", 600, "longo", AGORA)
    comentarios = next(v for v in svc.placar() if v["fluxo_id"] == "comentarios")
    assert len(comentarios["runs"]) == 4
    assert [v for e in comentarios["placar"] for v in e["videos"]] == ["vOK"]


def test_atualizar_nao_grava_janela_aberta_ou_incompleta(db, settings):
    svc = _svc(db, settings)
    cat = _catalogo(db, [("v1", 3), ("v2", 10)])

    class Incompleta(Fonte):
        def janela(self, video_id, inicio, fim):
            self.lidas.append((video_id, (fim - inicio).days + 1))
            return None if video_id == "v2" and not getattr(self, "pronta", False) else {
                "views": 90, "percentual_assistido": None}

    fonte = Incompleta(cat)
    r = svc.atualizar_janelas(fonte)
    assert ("v1", 7) not in fonte.lidas  # janela de 7 dias ainda aberta
    assert (r["lidas"], r["gravadas"], r["pendentes"]) == (1, 0, 1)
    assert svc._repo.janelas(C) == {}

    fonte.pronta = True
    r = svc.atualizar_janelas(fonte)
    assert (r["gravadas"], r["pendentes"]) == (1, 0)
    assert svc._repo.janelas(C)[("v2", 7)]["views"] == 90


def test_atualizar_respeita_teto_e_ordem(db, settings):
    cat = _catalogo(db, [(f"v{i:02d}", 10 + i * 0.1) for i in range(25)])
    # v24 é a mais antiga (mais dias atrás): a ordem vai da mais antiga para a mais nova
    fonte = Fonte(cat)
    r = _svc(db, settings).atualizar_janelas(fonte)
    assert (r["lidas"], r["pendentes"]) == (20, 5)
    esperadas = [f"v{i:02d}" for i in range(24, 4, -1)]
    assert [v for v, _ in fonte.lidas] == esperadas


def test_atualizar_conta_cota_dos_formatos(db, settings):
    cat = _catalogo(db, [(f"v{i:02d}", 2) for i in range(60)])
    orc = Orcamento(LimitesOrcamento(
        max_ferramentas=10, max_tokens=1000, max_custo_usd=1, custo_dia_restante_usd=1,
        max_cota=100), "claude-sonnet-5-5")
    sessao = "s1"
    fonte = Fonte(cat, duracoes={"v00": "PT30S"})
    r = _svc(db, settings, sessao_id=sessao, orcamento=orc).atualizar_janelas(fonte)
    assert [len(lote) for lote in fonte.lotes] == [50, 10]
    assert r["unidades"] == 2 and orc.uso.cota == 2
    with db.connection() as conn:
        linhas = conn.execute(
            "SELECT operacao, unidades, sessao_id FROM mente_canal_cota WHERE canal_id=?", (C,)
        ).fetchall()
    assert [(x["operacao"], x["unidades"], x["sessao_id"]) for x in linhas] == [
        ("videos", 1, sessao), ("videos", 1, sessao)]
    formatos = _svc(db, settings)._repo.formatos(C)
    assert formatos["v00"] == "short" and formatos["v01"] == "longo"
    # já conhecidos: nova chamada não busca de novo
    fonte2 = Fonte(cat)
    _svc(db, settings).atualizar_janelas(fonte2)
    assert fonte2.lotes == []


def test_formato_e_duracao_cobrem_video_de_execucao(db, settings):
    fluxo = {"fluxo_geracao": COMENTARIOS.model_dump()}
    _run(db, settings, fluxo, video_id="vRUN")
    cat = _catalogo(db, [("vRUN", 40), ("vSOLTO", 40)])
    fonte = Fonte(cat, duracoes={"vRUN": "PT30S"})
    svc = _svc(db, settings)
    r = svc.atualizar_janelas(fonte)
    assert sorted(i for lote in fonte.lotes for i in lote) == ["vRUN", "vSOLTO"]
    assert r["unidades"] == 1
    with db.connection() as conn:
        dur = conn.execute(
            "SELECT * FROM mente_canal_formatos_video WHERE canal_id=? AND video_id='vRUN'", (C,)
        ).fetchone()
    assert dur is not None and svc._repo.formatos(C)["vRUN"] == "short"
    # já tem linha: não pede de novo
    fonte2 = Fonte(cat)
    _svc(db, settings).atualizar_janelas(fonte2)
    assert fonte2.lotes == []


def test_placar_de_video_de_execucao_usa_formato_do_snapshot(db, settings):
    fluxo = {"fluxo_geracao": COMENTARIOS.model_dump(), "formato": "longo"}
    _run(db, settings, fluxo, video_id="vRUN")
    cat = _catalogo(db, [("vRUN", 40)])
    svc = _svc(db, settings)
    svc.atualizar_janelas(Fonte(cat, duracoes={"vRUN": "PT30S"}))  # tabela diz short
    comentarios = next(v for v in svc.placar() if v["fluxo_id"] == "comentarios")
    assert [e["formato"] for e in comentarios["placar"] if "vRUN" in e["videos"]] == ["longo"]


def test_manual_entra_sem_analytics(db, settings):
    fluxo = {"fluxo_geracao": COMENTARIOS.model_dump()}
    _, run_dir = _run(db, settings, fluxo, video_id="vM")
    estado = EstadoPublicacao(etapa="concluida", titulo="T", video_id="vM", canal_id=C)
    salvar_medicao(run_dir, estado, Medicao(janela=7, visualizacoes=80, percentual_assistido=41.5))
    cat = _catalogo(db, [("vM", 3)])  # janela de 7 dias ainda aberta no Analytics
    svc = _svc(db, settings)
    svc.atualizar_janelas(Fonte(cat))
    linha = svc._repo.janelas(C)[("vM", 7)]
    assert (linha["origem"], linha["views"], linha["percentual_assistido"]) == ("manual", 80, 41.5)

    # a janela fecha: a leitura do Analytics sobrescreve a manual
    cat = [{**cat[0], "publicado_em": _pub(10)}]
    svc.atualizar_janelas(Fonte(cat, janelas={("vM", 7): _leitura(120, 38.0)}))
    linha = svc._repo.janelas(C)[("vM", 7)]
    assert (linha["origem"], linha["views"]) == ("analytics", 120)
    # e a manual não volta por cima
    svc.atualizar_janelas(Fonte(cat))
    assert svc._repo.janelas(C)[("vM", 7)]["origem"] == "analytics"


def test_placar_short_derivado_separa_formato(db, settings):
    base = {"fluxo_geracao": COMENTARIOS.model_dump()}
    _run(db, settings, base, video_id="vL")
    _run(db, settings, {**base, "formato": "short"}, video_id="vS")
    outros = [(f"x{i}", 40) for i in range(3)] + [(f"s{i}", 40) for i in range(3)]
    _catalogo(db, [("vL", 40), ("vS", 40), *outros])
    svc = _svc(db, settings)
    for i in range(3):
        svc._repo.salvar_formato(C, f"x{i}", 600, "longo", AGORA)
        svc._repo.salvar_formato(C, f"s{i}", 30, "short", AGORA)
    for vid, views in [("vL", 200), ("vS", 1000), *[(f"x{i}", 100) for i in range(3)],
                       *[(f"s{i}", 500) for i in range(3)]]:
        svc._repo.salvar_janela(C, vid, 7, views=views, pct=None, origem="analytics", quando=AGORA)
    versao = next(v for v in svc.placar() if v["fluxo_id"] == "comentarios")
    por_formato = {e["formato"]: e for e in versao["placar"]}
    assert set(por_formato) == {"longo", "short"}
    assert por_formato["longo"]["videos"] == ["vL"] and por_formato["short"]["videos"] == ["vS"]
    assert por_formato["longo"]["d7"]["mediana_canal"] == 100.0
    assert por_formato["short"]["d7"]["mediana_canal"] == 500.0
    assert versao["atualizado_em"] is not None


def test_criar_fluxo_recusas_e_sucesso(db, settings):
    svc = _svc(db, settings, sessao_id=None)

    def novo(instrucoes="Instruções novas do experimento.", **kw):
        return NovoFluxoMente(nome=f"Exp {instrucoes[:6]}", descricao="d", instrucoes=instrucoes,
                              raciocinio="porque sim", **kw)

    with pytest.raises(RecusaRegra) as e:
        svc.criar_fluxo(novo(licoes=[999]))
    assert e.value.codigo == "licao_desconhecida"
    with pytest.raises(RecusaRegra) as e:
        svc.criar_fluxo(novo(base_fluxo_id="nao-existe"))
    assert e.value.codigo == "fluxo_desconhecido"
    with pytest.raises(RecusaRegra) as e:
        svc.criar_fluxo(novo(instrucoes=COMENTARIOS.instrucoes))
    assert e.value.codigo == "fluxo_duplicado"
    with pytest.raises(RecusaRegra) as e:
        svc.criar_fluxo(novo(instrucoes="Outro texto qualquer.", ).model_copy(
            update={"nome": f"  {COMENTARIOS.nome.upper()} "}))
    assert e.value.codigo == "nome_duplicado"

    licao = EstudosRepository(db).gravar_licao(C, None, "regra", "baixa", 1, [])
    r = svc.criar_fluxo(novo(licoes=[licao], base_fluxo_id="comentarios"))
    assert r["estado"] == "experimental" and r["fluxo_id"].startswith("personalizado-")
    v = next(x for x in svc.versoes() if x["fluxo_id"] == r["fluxo_id"])
    assert (v["origem"], v["estado"], v["licoes"], v["base_fluxo_id"]) == (
        "mente", "experimental", [licao], "comentarios")
    assert EstudosRepository(db).licoes(C)[0]["aplicacoes"][0]["fluxo_id"] == r["fluxo_id"]

    svc.criar_fluxo(novo(instrucoes="Segundo experimento."))
    svc.criar_fluxo(novo(instrucoes="Terceiro experimento."))
    with pytest.raises(RecusaRegra) as e:
        svc.criar_fluxo(novo(instrucoes="Quarto experimento."))
    assert e.value.codigo == "limite_experimentos"


def test_decidir_valida(db, settings):
    svc = _svc(db, settings)
    with pytest.raises(KeyError):
        svc.decidir("comentarios", "000000000000", "aprovar", conta="a", motivo=None)
    with pytest.raises(ValueError):
        svc.decidir("comentarios", COMENTARIOS.versao, "rebaixar", conta="a", motivo="  ")
    v = svc.decidir("comentarios", COMENTARIOS.versao, "aprovar", conta="a", motivo=None)
    assert v["estado"] == "aprovado" and v["origem"] == "embutido" and v["decidido_por"] == "a"
    v = svc.decidir("comentarios", COMENTARIOS.versao, "rebaixar", conta="a", motivo="piorou")
    assert v["estado"] == "rebaixado" and v["motivo"] == "piorou"
    with pytest.raises(TransicaoInvalida):
        svc.decidir("comentarios", COMENTARIOS.versao, "rebaixar", conta="a", motivo="de novo")


def test_atualizar_janela_com_falha_nao_trava_as_novas(db, settings):
    cat = _catalogo(db, [("velho", 20), ("novo", 10)])

    class Falha(Fonte):
        def janela(self, video_id, inicio, fim):
            if video_id == "velho":
                raise YouTubeError("404", status=404)
            return super().janela(video_id, inicio, fim)

    svc = _svc(db, settings)
    r = svc.atualizar_janelas(Falha(cat))
    janelas = svc._repo.janelas(C)
    assert ("novo", 7) in janelas and ("velho", 7) not in janelas
    # velho: d7 e d28 pendentes (falham); novo d7 gravada
    assert r["gravadas"] == 1 and r["pendentes"] == 1


def test_atualizar_erro_de_auth_propaga(db, settings):
    cat = _catalogo(db, [("v1", 10)])

    class Auth(Fonte):
        def janela(self, video_id, inicio, fim):
            raise YouTubeAuthError("expirou", status=401)

    with pytest.raises(YouTubeAuthError):
        _svc(db, settings).atualizar_janelas(Auth(cat))


def test_janela_so_e_lida_depois_do_atraso_do_analytics(db, settings):
    # d7 fecha em publicado + 6 dias; só lê com fim < hoje - 3
    cat = _catalogo(db, [("limite", 9), ("passou", 10)])
    fonte = Fonte(cat)
    _svc(db, settings).atualizar_janelas(fonte)
    assert ("limite", 7) not in fonte.lidas  # fim = hoje - 3
    assert ("passou", 7) in fonte.lidas  # fim = hoje - 4


def test_fonte_real_sem_linha_de_total_grava_zero_views():
    from forge.services.mente_canal_experimentos import _FonteReal

    class Analytics:
        def consultar(self, canal, inicio, fim, metricas, **kw):
            return []

    class Ctx:
        analytics, canal = Analytics(), C

    from datetime import date
    r = _FonteReal(Ctx()).janela("v", date(2026, 11, 1), date(2026, 11, 7))
    assert r == {
        "views": 0, "views_engajadas": 0, "minutos": 0, "duracao_media_s": None,
        "percentual_assistido": None, "curtidas": 0, "comentarios": 0, "compartilhamentos": 0,
        "inscritos_ganhos": 0, "inscritos_perdidos": 0,
    }


def test_atualizar_prazo_para_leituras_e_conta_pendentes(db, settings):
    cat = _catalogo(db, [(f"v{i}", 10 + i) for i in range(5)])
    tempo = [0.0]

    class Lenta(Fonte):
        def janela(self, video_id, inicio, fim):
            tempo[0] += 10
            return super().janela(video_id, inicio, fim)

    fonte = Lenta(cat)
    r = _svc(db, settings).atualizar_janelas(fonte, prazo_s=25, relogio=lambda: tempo[0])
    # leituras começam em 0, 10 e 20 s; a 4a começaria em 30 s >= 25
    assert r["lidas"] == 3 and r["gravadas"] == 3
    assert r["pendentes"] == 2  # só d7 está fechada (5 vídeos): 5 - 3 lidas


def test_atualizar_prazo_vale_para_a_chamada_toda(db, settings):
    cat = _catalogo(db, [(f"v{i:02d}", 2) for i in range(120)])
    tempo = [0.0]

    class Lenta(Fonte):
        def catalogo(self):
            tempo[0] += 30  # catálogo frio estoura o prazo antes de tudo
            return super().catalogo()

    fonte = Lenta(cat)
    r = _svc(db, settings).atualizar_janelas(fonte, prazo_s=25, relogio=lambda: tempo[0])
    assert fonte.lotes == [] and fonte.lidas == []
    assert r["lidas"] == 0 and r["unidades"] == 0


def test_atualizar_prazo_interrompe_lotes_de_formato(db, settings):
    cat = _catalogo(db, [(f"v{i:03d}", 2) for i in range(120)])
    tempo = [0.0]

    class Lenta(Fonte):
        def videos(self, ids):
            tempo[0] += 10
            return super().videos(ids)

    fonte = Lenta(cat)
    _svc(db, settings).atualizar_janelas(fonte, prazo_s=15, relogio=lambda: tempo[0])
    assert len(fonte.lotes) == 2  # 0 s e 10 s; o terceiro começaria em 20 s


def test_atualizar_le_primeiro_janelas_de_videos_de_run(db, settings):
    cat = _catalogo(db, [("antigo", 20), ("meio", 15), ("daRun", 10)])
    _run(db, settings, video_id="daRun")
    fonte = Fonte(cat)
    _svc(db, settings).atualizar_janelas(fonte)
    # daRun tem 10 dias: só D+7 fechou; vem antes de antigo e meio, que são mais velhos (D+28 ainda aberta)
    assert fonte.lidas == [
        ("daRun", 7), ("antigo", 7), ("meio", 7)]


def test_base_publico_tem_as_runs_da_amostra_e_o_canal(db, settings):
    mente = {"mente_canal": {"sessao_id": "s1"}}
    r1, _ = _run(db, settings, {"fluxo_geracao": COMENTARIOS.model_dump()}, video_id="v1")
    r2, _ = _run(db, settings, {**mente, "formato": "short"}, video_id="v2")
    _run(db, settings, None)  # sem publicacao.json
    _run(db, settings, None, video_id="vX", etapa="enviando")  # nao concluida
    _run(db, settings, None, video_id="vY", pub_canal="UC" + "z" * 22)  # outro canal
    _run(db, settings, None, video_id="vZ", canal="UC" + "d" * 22)  # run de outro canal
    _catalogo(db, [("v1", 40), ("v9", 30)])
    base = _svc(db, settings).base_publico()

    por_id = {r.run_id: r for r in base.runs}
    assert set(por_id) == {r1, r2}
    a = por_id[r1]
    assert (a.fluxo_id, a.versao, a.formato, a.autor, a.video_id) == (
        "comentarios", COMENTARIOS.versao, "longo", "criador", "v1")
    assert a.criado_em == AGORA
    b = por_id[r2]
    assert (b.formato, b.autor, b.video_id, b.versao) == ("short", "mente", "v2", versao_fluxo(None))
    formatos = {v.video_id: v.formato for v in base.canal}
    assert formatos["v1"] == "longo" and formatos["v2"] == "short"


_DEZ = {
    "views", "engagedViews", "estimatedMinutesWatched", "averageViewDuration",
    "averageViewPercentage", "likes", "comments", "shares", "subscribersGained",
    "subscribersLost",
}


def test_fonte_real_pede_as_dez_metricas_numa_consulta():
    from datetime import date

    from forge.services.mente_canal_experimentos import _FonteReal

    pedidos = []

    class Analytics:
        def consultar(self, canal, inicio, fim, metricas, **kw):
            pedidos.append(set(metricas))
            return [{
                "views": 90, "views_engajadas": 80, "minutos": 12, "duracao_media": 33,
                "percentual_assistido": 41.5, "curtidas": 7, "comentarios": 2,
                "compartilhamentos": 1, "inscritos_ganhos": 4, "inscritos_perdidos": 1,
            }]

    class Ctx:
        analytics, canal = Analytics(), C

    r = _FonteReal(Ctx()).janela("v", date(2026, 11, 1), date(2026, 11, 7))
    assert pedidos == [_DEZ]
    assert r == _leitura(90, 41.5, views_engajadas=80, minutos=12, duracao_media_s=33,
                         curtidas=7, comentarios=2, compartilhamentos=1,
                         inscritos_ganhos=4, inscritos_perdidos=1)


def test_fonte_real_400_repete_sem_as_duas_medias():
    from datetime import date

    from forge.services.mente_canal_experimentos import _FonteReal

    pedidos = []

    class Analytics:
        def consultar(self, canal, inicio, fim, metricas, **kw):
            pedidos.append(set(metricas))
            if "averageViewDuration" in metricas:
                raise YouTubeError("400", status=400)
            return [{"views": 90, "views_engajadas": 80, "minutos": 12, "curtidas": 7,
                     "comentarios": 2, "compartilhamentos": 1, "inscritos_ganhos": 4,
                     "inscritos_perdidos": 1}]

    class Ctx:
        analytics, canal = Analytics(), C

    r = _FonteReal(Ctx()).janela("v", date(2026, 11, 1), date(2026, 11, 7))
    assert pedidos == [_DEZ, _DEZ - {"averageViewDuration", "averageViewPercentage"}]
    assert r["duracao_media_s"] is None and r["percentual_assistido"] is None
    assert r["views"] == 90 and r["views_engajadas"] == 80


def test_janela_lida_grava_as_dez_metricas(db, settings):
    cat = _catalogo(db, [("v1", 10)])
    svc = _svc(db, settings)
    svc.atualizar_janelas(Fonte(cat, janelas={("v1", 7): _leitura(
        90, 41.5, views_engajadas=80, minutos=12, duracao_media_s=33, curtidas=7,
        comentarios=2, compartilhamentos=1, inscritos_ganhos=4, inscritos_perdidos=1)}))
    linha = svc._repo.janelas(C)[("v1", 7)]
    assert (linha["views"], linha["views_engajadas"], linha["minutos"], linha["duracao_media_s"],
            linha["percentual_assistido"], linha["curtidas"], linha["comentarios"],
            linha["compartilhamentos"], linha["inscritos_ganhos"],
            linha["inscritos_perdidos"]) == (90, 80, 12, 33, 41.5, 7, 2, 1, 4, 1)


def test_janela_antiga_sem_as_colunas_novas_e_relida_uma_vez(db, settings):
    cat = _catalogo(db, [("v1", 10)])
    svc = _svc(db, settings)
    svc._repo.salvar_janela(C, "v1", 7, views=50, pct=None, origem="analytics", quando=AGORA)
    fonte = Fonte(cat)
    r = svc.atualizar_janelas(fonte)
    assert fonte.lidas == [("v1", 7)] and r["gravadas"] == 1
    assert svc._repo.janelas(C)[("v1", 7)]["views_engajadas"] == 100
    fonte2 = Fonte(cat)
    r = svc.atualizar_janelas(fonte2)
    assert fonte2.lidas == [] and r["pendentes"] == 0


def test_janela_manual_nao_e_candidata_de_releitura(db, settings):
    cat = _catalogo(db, [("v1", 10)])
    svc = _svc(db, settings)
    svc._repo.salvar_janela(C, "v1", 7, views=50, pct=None, origem="manual", quando=AGORA)
    fonte = Fonte(cat)
    svc.atualizar_janelas(fonte)
    # manual com janela fechada continua candidata como sempre (Analytics a substitui)
    assert fonte.lidas == [("v1", 7)]
    assert svc._repo.janelas(C)[("v1", 7)]["origem"] == "analytics"


def test_nunca_lidas_vem_antes_das_releituras_no_teto(db, settings):
    cat = _catalogo(db, [("antigo", 20), ("novo", 10)])
    svc = _svc(db, settings)
    svc.settings.mente_canal_max_janelas_atualizacao = 1
    svc._repo.salvar_janela(C, "antigo", 7, views=50, pct=None, origem="analytics", quando=AGORA)
    fonte = Fonte(cat)
    r = svc.atualizar_janelas(fonte)
    assert fonte.lidas == [("novo", 7)]
    # a releitura de antigo D+7 e a D+28 nunca lida de antigo ficam de fora do teto
    assert r["pendentes"] >= 1
    fonte2 = Fonte(cat)
    svc.atualizar_janelas(fonte2)
    assert fonte2.lidas == [("antigo", 7)]


def test_placar_nao_ganha_chaves_novas(db, settings):
    svc = _svc(db, settings)
    _run(db, settings, {"fluxo_geracao": COMENTARIOS.model_dump()}, video_id="vP")
    _catalogo(db, [("vP", 40)])
    svc._repo.salvar_janela(C, "vP", 7, views=10, pct=None, origem="analytics", quando=AGORA,
                            extras={"views_engajadas": 9})
    versao = next(v for v in svc.placar() if v["fluxo_id"] == "comentarios")
    d7 = versao["placar"][0]["d7"]
    assert not any(k in d7 for k in ("views_engajadas", "curtidas", "minutos"))


def test_base_publico_le_extras_e_abertura(db, settings):
    from forge.repositories.metricas_video import MetricasVideoRepository

    svc = _svc(db, settings)
    _run(db, settings, {"fluxo_geracao": COMENTARIOS.model_dump(), "formato": "longo"}, video_id="vA")
    _run(db, settings, {"fluxo_geracao": COMENTARIOS.model_dump(), "formato": "longo"}, video_id="vM")
    _catalogo(db, [("vA", 40), ("vM", 40)])
    svc._repo.salvar_janela(
        C, "vA", 7, views=1000, pct=42.0, origem="analytics", quando=AGORA,
        extras={"comentarios": 7, "curtidas": 30, "inscritos_ganhos": 4},
    )
    svc._repo.salvar_janela(C, "vM", 7, views=500, pct=30.0, origem="manual", quando=AGORA)
    with db.transaction(immediate=True) as conn:
        MetricasVideoRepository(db).marcar_coleta(conn, C, "vA", retencao_abertura=0.71)
    por_id = {v.video_id: v for v in svc.base_publico().canal}
    assert por_id["vA"].d7_comentarios == 7
    assert por_id["vA"].d7_curtidas == 30
    assert por_id["vA"].d7_inscritos == 4
    assert por_id["vA"].abertura == 0.71
    assert por_id["vM"].d7_comentarios is None and por_id["vM"].abertura is None
    versao = next(v for v in svc.placar() if v["fluxo_id"] == "comentarios")
    d7 = versao["placar"][0]["d7"]["metricas"]
    assert d7["comentarios_mil"]["amostra"] == 1 and d7["comentarios_mil"]["mediana"] == 7.0
    assert d7["percentual_assistido"]["amostra"] == 2


def test_placar_runs_trazem_titulo_e_da_mente(db, settings):
    _run(db, settings, {"mente_canal": {"sessao_id": "s"}, "pauta_aprovada": {"titulo": "Título da pauta"}})
    _run(db, settings, {})
    versao = next(v for v in _svc(db, settings).placar() if v["fluxo_id"] == "padrao")
    por_titulo = {r["titulo"]: r["da_mente"] for r in versao["runs"]}
    assert por_titulo == {"Título da pauta": True, "t": False}
