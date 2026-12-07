import json

import pytest
from fastapi.testclient import TestClient

from forge.services.catalogo_canal import ANALYTICS, LEITURA
from forge.services.youtube import YouTubeAuthError, YouTubeError


class CanalTeste:
    visiveis = ("a", "b", "antigo", "sem-medida")
    falha = False
    ranking = {"a": 70, "antigo": 50, "b": 0}
    erro_ranking = None
    novas = False

    def catalogo_publico(self, canal):
        for i in self.visiveis:
            yield dict(video_id=i, titulo="Externo " + i, thumbnail=None,
                       publicado_em="2025-01-05T12:00:00+00:00")
            if self.falha:
                raise RuntimeError("segunda página")

    def consultar(self, canal, inicio, fim, metricas, *, dimensao=None, video=None):
        if dimensao == "video":
            if self.erro_ranking:
                raise self.erro_ranking
            return [dict(video_id=video_id, views=views) for video_id, views in self.ranking.items()]
        if metricas[0] != "views":
            return []
        total = 120 if not video else 70
        extra = {}
        if self.novas:
            extra = dict(views_engajadas=110, curtidas=7, comentarios=2, inscritos_ganhos=4, inscritos_perdidos=1)
        if dimensao == "day":
            return [dict(dia=str(inicio), views=total, minutos=0, **extra)]
        return [dict(views=total, minutos=0, **extra)]


@pytest.fixture
def fonte(client, services, tmp_path):
    token = tmp_path / "credencial-local"
    token.write_text(json.dumps({"tokens": {"access_token": "teste", "refresh_token": "teste",
                                            "scope": " ".join([LEITURA, ANALYTICS])}}))
    with services.commands.db.transaction() as conn:
        conn.execute("UPDATE acesso_canais SET escopos=?,credencial=? WHERE canal_id='UC1'",
                     (" ".join([ANALYTICS, LEITURA]), str(token)))
    fonte = CanalTeste()
    client.app.state.clientes_insights = lambda cred: (fonte, fonte)
    return fonte


BASE = "/api/canais/UC1"
JANELA = {"inicio": "2026-01-01", "fim": "2026-01-01"}


@pytest.fixture
def coletas(monkeypatch):
    chamadas = []
    monkeypatch.setattr("forge.services.coleta_metricas.coletar",
                        lambda *a, **k: chamadas.append(a) or {"videos": 1})
    monkeypatch.setattr("forge.services.mente_canal_experimentos.ExperimentosMente.completar_formatos",
                        lambda *a, **k: 0)
    return chamadas


def test_abrir_o_resumo_agenda_a_coleta_sem_esperar_o_analytics(client, fonte, coletas, monkeypatch):
    from fastapi import BackgroundTasks

    guardadas = []
    monkeypatch.setattr(BackgroundTasks, "add_task", lambda self, f, *a, **k: guardadas.append(f))
    corpo = client.get(BASE+"/resumo", params=JANELA).json()
    assert corpo["coleta_metricas"] == {"estado": "sincronizando", "lida_em": None}
    assert coletas == []  # a requisição devolveu o que estava guardado
    for tarefa in guardadas:
        tarefa()
    assert len(coletas) == 1


def test_coleta_vale_um_dia_e_a_sincronizacao_forca(client, fonte, coletas):
    client.get(BASE+"/resumo", params=JANELA)
    assert len(coletas) == 1
    corpo = client.get(BASE+"/resumo", params=JANELA).json()
    assert len(coletas) == 1
    assert corpo["coleta_metricas"]["estado"] == "atualizado" and corpo["coleta_metricas"]["lida_em"]
    assert client.post(BASE+"/sincronizacoes", params=JANELA).status_code == 202
    assert len(coletas) == 2
    detalhe = client.get(BASE+"/videos/a", params=JANELA).json()
    assert detalhe["coleta_metricas"]["estado"] == "atualizado"
    assert len(coletas) == 2


def test_sem_escopo_de_analytics_a_coleta_nao_e_agendada(client, services, fonte, coletas):
    with services.commands.db.transaction() as conn:
        conn.execute("UPDATE acesso_canais SET escopos=? WHERE canal_id='UC1'", (LEITURA,))
    corpo = client.get(BASE+"/resumo", params=JANELA).json()
    assert corpo["coleta_metricas"] == {"estado": "sem_autorizacao", "lida_em": None}
    assert coletas == []


def test_fluxo_publicado_externo_e_paginacao(client, fonte):
    r = client.post(BASE+"/sincronizacoes", params=JANELA)
    assert r.status_code == 202, r.text
    resumo = client.get(BASE+"/resumo", params=JANELA).json()
    assert resumo["views"] == 120
    assert {item["titulo"] for item in resumo["contribuicoes"]} == {
        "Externo a", "Externo b", "Externo antigo",
    }
    params = dict(**JANELA, limite=1, ordem="resultado", busca="Externo")
    ids = []
    while True:
        resposta = client.get(BASE+"/videos", params=params).json()
        item, = resposta["videos"]
        ids.append((item["video_id"], item["views"]))
        if not resposta["proximo_cursor"]:
            break
        params["cursor"] = resposta["proximo_cursor"]
    assert ids == [("a", 70), ("antigo", 50), ("b", 0), ("sem-medida", None)]
    assert client.get(BASE+"/resumo", params=JANELA).json()["views"] == 120
    client.get(BASE+"/videos/a", params=JANELA)
    detalhe = client.get(BASE+"/videos/a", params=JANELA).json()
    assert detalhe["video"]["run_id"] is None
    assert detalhe["observacoes"][0]["evidencia"].startswith("/canais/UC1/videos/a?")
    assert client.get(BASE+"/videos", params={**params, "busca": "diferente"}).status_code == 422
    assert client.get("/api/canais/B/videos/a", params=JANELA).status_code == 404
    assert TestClient(client.app).get(BASE+"/resumo").status_code == 401


def test_falha_preserva_geracao_e_retry_remove_videos(client, fonte):
    client.post(BASE+"/sincronizacoes", params=JANELA)
    anterior = client.get(BASE+"/resumo", params=JANELA).json()["ultima_atualizacao_catalogo"]
    fonte.visiveis = ("novo",)
    fonte.falha = True
    client.post(BASE+"/sincronizacoes", params=JANELA)
    resumo = client.get(BASE+"/resumo", params=JANELA).json()
    assert resumo["estado_catalogo"] == "falha_temporaria"
    assert resumo["ultima_atualizacao_catalogo"] == anterior
    assert len(client.get(BASE+"/videos", params=JANELA).json()["videos"]) == 4
    fonte.falha = False
    client.post(BASE+"/sincronizacoes", params=JANELA)
    assert [v["video_id"] for v in client.get(BASE+"/videos", params=JANELA).json()["videos"]] == ["novo"]
    assert client.get(BASE+"/videos/a", params=JANELA).status_code == 404


@pytest.mark.parametrize("ordem, primeira_esperada", [("resultado", "antigo"), ("data", "b")])
def test_cursor_rejeita_catalogo_ou_ordem_atualizados(client, fonte, ordem, primeira_esperada):
    client.post(BASE+"/sincronizacoes", params=JANELA)
    params = dict(**JANELA, ordem=ordem, limite=1)
    primeira = client.get(BASE+"/videos", params=params).json()
    assert primeira["videos"][0]["video_id"] == "a"

    if ordem == "resultado":
        # Atualiza só o Analytics após expirar seu cache. O catálogo fica intacto.
        with client.app.state.services.commands.db.transaction() as conn:
            conn.execute("UPDATE leituras_canal SET proxima=0 WHERE tipo='relatorio'")
        fonte.ranking = {"antigo": 100, "b": 20}
        client.get(BASE+"/resumo", params=JANELA)
    else:
        fonte.visiveis = ("b", "novo")
        client.post(BASE+"/sincronizacoes", params=JANELA)

    antiga = client.get(BASE+"/videos", params={**params, "cursor": primeira["proximo_cursor"]})
    assert antiga.status_code == 409
    assert antiga.json()["error"]["code"] == "cursor_desatualizado"
    atual = client.get(BASE+"/videos", params=params).json()
    assert atual["videos"][0]["video_id"] == primeira_esperada


def test_erro_do_ranking_preserva_resumo_e_atualizacao_recupera_ranking(client, fonte):
    fonte.erro_ranking = YouTubeError("Ranking indisponível", status=503)
    client.post(BASE+"/sincronizacoes", params=JANELA)

    parcial = client.get(BASE+"/resumo", params=JANELA).json()
    assert parcial["views"] == 120 and parcial["minutos"] == 0
    assert parcial["serie"] == [{"dia": JANELA["inicio"], "views": 120, "minutos": 0}]
    assert parcial["estado"] == "atualizado"
    assert parcial["estado_ranking"] == "falha_temporaria"
    assert parcial["contribuicoes"] == []

    fonte.erro_ranking = None
    client.post(BASE+"/sincronizacoes", params=JANELA)
    atual = client.get(BASE+"/resumo", params=JANELA).json()
    assert atual["estado_ranking"] == "atualizado"
    assert atual["contribuicoes"][0]["views"] == 70


def test_revogacao_limita_cache_e_recusa_preserva_catalogo(client, fonte, services):
    client.post(BASE+"/sincronizacoes", params=JANELA)
    client.get(BASE+"/videos/a", params=JANELA)
    fonte.erro_ranking = YouTubeAuthError("Revogado")
    client.post(BASE+"/sincronizacoes", params=JANELA)
    assert client.get(BASE+"/resumo", params=JANELA).json()["views"] is None
    assert client.get(BASE+"/videos/a", params=JANELA).json()["views"] is None
    with services.commands.db.transaction() as conn:
        conn.execute("UPDATE acesso_canais SET escopos=? WHERE canal_id='UC1'", (LEITURA,))
    s = client.get(BASE+"/resumo", params=JANELA).json()
    assert s["estado"] == "sem_autorizacao" and s["views"] is None
    itens = client.get(BASE+"/videos", params=JANELA).json()["videos"]
    assert len(itens) == 4 and all(v["views"] is None for v in itens)


def test_entrada_direta_a_frio_completa_leitura_em_segundo_plano(client, fonte):
    primeira = client.get(BASE+"/videos/a", params=JANELA)
    assert primeira.status_code == 503 and primeira.headers["retry-after"] == "3"
    assert client.get(BASE+"/videos/a", params=JANELA).status_code == 200


def test_reconciliacao_historico_com_medicao_manual(client, fonte, create_video, services):
    from forge.services.desempenho import Medicao, salvar_medicao
    from forge.services.publicacao import EstadoPublicacao

    run = create_video()["run"]["id"]
    raiz = services.settings.studio_runs_dir / run
    pasta = raiz / "video"
    pasta.mkdir(parents=True, exist_ok=True)
    estado = EstadoPublicacao(etapa="concluida", titulo="Externo a", video_id="a")
    (pasta / "publicacao.json").write_text(estado.model_dump_json(), encoding="utf-8")
    salvar_medicao(raiz, estado, Medicao(janela=7, visualizacoes=15, impressoes=20))
    with services.commands.db.transaction() as conn:
        conn.execute("UPDATE runs SET canal_id=NULL WHERE id=?", (run,))
    client.post(BASE+"/sincronizacoes", params=JANELA)
    client.get(BASE+"/videos/a", params=JANELA)
    resposta = client.get(BASE+"/videos/a", params=JANELA).json()
    assert resposta["video"]["run_id"] == run
    manual = resposta["janelas"]["d7"][0]
    assert manual["valor"] == 15 and manual["origem"] == "Medição manual"
    assert manual["cobertura"] is None and manual["inicio"] == "2025-01-05"
    with services.commands.db.connection() as conn:
        assert conn.execute("SELECT canal_id FROM runs WHERE id=?", (run,)).fetchone()[0] == "UC1"


def test_resumo_expoe_metricas_novas_e_relatorio_antigo_em_cache_continua_valido(client, fonte, services):
    fonte.novas = True
    client.post(BASE+"/sincronizacoes", params=JANELA)
    corpo = client.get(BASE+"/resumo", params=JANELA).json()
    assert (corpo["views_engajadas"], corpo["curtidas"], corpo["comentarios"]) == (110, 7, 2)
    assert (corpo["inscritos_ganhos"], corpo["inscritos_perdidos"]) == (4, 1)
    assert corpo["serie"][0]["inscritos_ganhos"] == 4 and corpo["serie"][0]["views"] == 120
    assert "curtidas" in {o["medida"] for o in corpo["observacoes_metricas"]}
    assert [o["medida"] for o in corpo["observacoes"]] == ["views", "minutos"]
    # Relatório gravado antes da mudança: sem as chaves novas, e lido sem erro.
    with services.commands.db.transaction() as conn:
        for chave, dados in conn.execute("SELECT chave, dados FROM leituras_canal WHERE tipo='relatorio'").fetchall():
            antigo = json.loads(dados)
            for nome in ("views_engajadas", "curtidas", "comentarios", "inscritos_ganhos", "inscritos_perdidos"):
                antigo.pop(nome, None)
                for dia in antigo["serie"]:
                    dia.pop(nome, None)
            antigo.pop("observacoes_metricas", None)
            conn.execute("UPDATE leituras_canal SET dados=? WHERE chave=?", (json.dumps(antigo), chave))
    resposta = client.get(BASE+"/resumo", params=JANELA)
    assert resposta.status_code == 200
    antigo = resposta.json()
    assert antigo["views"] == 120 and "curtidas" not in antigo
    assert antigo["serie"] == [{"dia": JANELA["inicio"], "views": 120, "minutos": 0}]



class FonteFormatos:
    """Fonte de janelas falsa: só o catálogo e a Data API de `videos`."""

    def __init__(self, erro=None):
        self.erro = erro
        self.pedidos = []

    def catalogo(self):
        return [dict(video_id="a", titulo="a", publicado_em="2026-11-20T12:00:00Z", run_id=None)]

    def videos(self, ids):
        from forge.services.mente_canal_coleta import Coleta

        self.pedidos.append(list(ids))
        if self.erro:
            raise self.erro
        return Coleta([dict(video_id="a", duracao_iso="PT45S")], 1, [("videos", 1)])


def _agendar_e_rodar(client, monkeypatch):
    from fastapi import BackgroundTasks

    guardadas = []
    monkeypatch.setattr(BackgroundTasks, "add_task", lambda self, f, *a, **k: guardadas.append(f))
    client.get(BASE+"/resumo", params=JANELA)
    for tarefa in guardadas:
        tarefa()


def test_coleta_das_telas_completa_formatos_antes(client, services, fonte, monkeypatch):
    origem = FonteFormatos()
    monkeypatch.setattr("forge.services.mente_canal_experimentos.fonte_real", lambda ctx: origem)
    vistos = []

    def coletar(db, settings, canal, f, **_kw):
        with db.connection() as conn:
            vistos.append(conn.execute("SELECT formato, duracao_s FROM mente_canal_formatos_video "
                                       "WHERE video_id='a'").fetchone())
        return {"videos": 1}

    monkeypatch.setattr("forge.services.coleta_metricas.coletar", coletar)
    _agendar_e_rodar(client, monkeypatch)
    assert origem.pedidos == [["a"]]
    assert len(vistos) == 1 and vistos[0]["formato"] == "short" and vistos[0]["duracao_s"] == 45
    with services.commands.db.connection() as conn:
        cota = conn.execute("SELECT SUM(unidades) FROM mente_canal_cota WHERE operacao='videos'").fetchone()[0]
    assert cota == 1


def test_falha_nos_formatos_nao_impede_a_coleta(client, fonte, monkeypatch):
    origem = FonteFormatos(erro=YouTubeError("falha", status=500))
    monkeypatch.setattr("forge.services.mente_canal_experimentos.fonte_real", lambda ctx: origem)
    chamadas = []
    monkeypatch.setattr("forge.services.coleta_metricas.coletar",
                        lambda *a, **k: chamadas.append(a) or {"videos": 1})
    _agendar_e_rodar(client, monkeypatch)
    assert origem.pedidos == [["a"]] and len(chamadas) == 1


def test_erro_fatal_nos_formatos_sobe_ao_leitura(client, fonte, monkeypatch):
    monkeypatch.setattr("forge.services.mente_canal_experimentos.fonte_real",
                        lambda ctx: FonteFormatos(erro=YouTubeAuthError("revogado")))
    chamadas = []
    monkeypatch.setattr("forge.services.coleta_metricas.coletar",
                        lambda *a, **k: chamadas.append(a) or {"videos": 1})
    _agendar_e_rodar(client, monkeypatch)
    assert chamadas == []
    assert client.get(BASE+"/resumo", params=JANELA).json()["coleta_metricas"]["estado"] == "reconectar"


class FonteQueFalha:
    def __getattr__(self, nome):
        def chamar(*args, **kwargs):
            raise AssertionError("o histórico não pode chamar o YouTube: " + nome)

        return chamar


def test_historico_nao_chama_o_youtube(client, services, fonte, monkeypatch):
    with services.commands.db.transaction() as conn:
        conn.execute(
            "INSERT INTO catalogo_canal (canal_id, video_id, titulo, thumbnail, publicado_em, run_id)"
            " VALUES ('UC1', 'a', 'Externo a', '', '2026-11-20T18:00:00+00:00', NULL)")
    client.app.state.clientes_insights = lambda cred: (FonteQueFalha(), FonteQueFalha())

    def proibida(*a, **k):
        raise AssertionError("o histórico não agenda coleta")

    monkeypatch.setattr("forge.services.coleta_metricas.coletar", proibida)
    resposta = client.get(BASE+"/videos/a/historico")
    assert resposta.status_code == 200, resposta.text
    corpo = resposta.json()
    assert (corpo["video_id"], corpo["periodo"], corpo["inicio"], corpo["fim"]) == (
        "a", "d7", "2026-11-20", "2026-11-26")
    assert client.get(BASE+"/videos/a/historico", params={"periodo": "tudo"}).json()["periodo"] == "tudo"
    assert client.get(BASE+"/videos/a/historico", params={"periodo": "x"}).status_code == 422


def test_historico_fora_do_catalogo_404(client, fonte):
    assert client.get(BASE+"/videos/inexistente/historico").status_code == 404
    assert client.get("/api/canais/B/videos/a/historico").status_code == 404
    assert TestClient(client.app).get(BASE+"/videos/a/historico").status_code == 401


# --- catálogo com formato, fluxo, D+7 e abertura (Projeto 5, tarefa 6) -----------------------------

from datetime import UTC, datetime  # noqa: E402

from forge.domain.fluxo_geracao import FLUXOS_INICIAIS  # noqa: E402
from forge.repositories.mente_canal_experimentos import ExperimentosRepository  # noqa: E402
from forge.repositories.metricas_video import MetricasVideoRepository  # noqa: E402

_COMENTARIOS = next(f for f in FLUXOS_INICIAIS if f.id == "comentarios")
_GANCHO = next(f for f in FLUXOS_INICIAIS if f.id == "gancho-inicial")
_PADRAO = next(f for f in FLUXOS_INICIAIS if f.id == "padrao")
_SEIS = ("v1", "v2", "v3", "v4", "v5", "v6")


def _rodar(services, settings, video_id, *, fluxo=None, formato=None):
    """Execução do canal com publicação concluída para `video_id` (a sincronização a liga ao catálogo)."""
    import uuid

    from forge.services.publicacao import EstadoPublicacao, _gravar

    run_id = str(uuid.uuid4())
    snapshot: dict = {}
    if fluxo is not None:
        snapshot["fluxo_geracao"] = fluxo.model_dump()
    if formato:
        snapshot["formato"] = formato
    agora = datetime(2026, 12, 1, 13, 0, tzinfo=UTC).isoformat()
    with services.commands.db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO videos (id, tema, created_at, updated_at) VALUES (?, 't', ?, ?)",
                     (f"v-{run_id}", agora, agora))
        pos = conn.execute("SELECT COALESCE(MAX(queue_position), 0) + 1 FROM runs").fetchone()[0]
        conn.execute(
            "INSERT INTO runs (id, video_id, status, priority, queue_position, config_snapshot_json,"
            " workflow_version, git_commit, created_at, finished_at, is_read_only, canal_id)"
            " VALUES (?, ?, 'completed', 50, ?, ?, 1, 'x', ?, ?, 0, 'UC1')",
            (run_id, f"v-{run_id}", pos, json.dumps(snapshot), agora, agora))
    (settings.studio_runs_dir / run_id / "video").mkdir(parents=True)
    _gravar(settings.studio_runs_dir / run_id,
            EstadoPublicacao(etapa="concluida", titulo="T", video_id=video_id, canal_id="UC1"))
    return run_id


def _d7(services, video_id, views, pct=None, *, formato=None, origem="analytics", **extras):
    repo = ExperimentosRepository(services.commands.db)
    agora = datetime.now(UTC)
    if formato:
        repo.salvar_formato("UC1", video_id, 600, formato, agora)
    repo.salvar_janela("UC1", video_id, 7, views=views, pct=pct, origem=origem, quando=agora,
                       extras=extras or None)


def _abertura(services, video_id, valor):
    db = services.commands.db
    with db.transaction(immediate=True) as conn:
        MetricasVideoRepository(db).marcar_coleta(conn, "UC1", video_id, retencao_abertura=valor)


@pytest.fixture
def seis(client, services, settings, fonte):
    fonte.visiveis = _SEIS
    _rodar(services, settings, "v1", fluxo=_COMENTARIOS, formato="short")
    _rodar(services, settings, "v2")
    _rodar(services, settings, "v5", fluxo=_GANCHO)
    _d7(services, "v1", 100, 50.0)
    _d7(services, "v2", 300, 30.0)
    _d7(services, "v3", 200, 40.0, formato="longo")
    _d7(services, "v6", 50, None, formato="short")
    _abertura(services, "v1", 0.9)
    _abertura(services, "v5", 0.5)
    _abertura(services, "v3", 0.7)
    client.post(BASE+"/sincronizacoes", params=JANELA)
    with services.commands.db.transaction() as conn:
        for vid, n in (("v1", 5), ("v2", 50), ("v3", 7), ("v6", 1)):
            conn.execute("UPDATE catalogo_canal SET comentarios_total=? WHERE video_id=?", (n, vid))
    return fonte


def _ids(client, **params):
    corpo = client.get(BASE+"/videos", params={**JANELA, **params}).json()
    return [v["video_id"] for v in corpo["videos"]]


def test_linha_do_catalogo_traz_formato_fluxo_d7_e_abertura(client, seis):
    por_id = {v["video_id"]: v for v in client.get(BASE+"/videos", params=JANELA).json()["videos"]}
    v1 = por_id["v1"]
    assert (v1["formato"], v1["fluxo_id"], v1["fluxo_nome"]) == ("short", "comentarios", _COMENTARIOS.nome)
    assert (v1["views_d7"], v1["percentual_assistido"], v1["retencao_abertura"]) == (100, 50.0, 0.9)
    v2 = por_id["v2"]
    assert (v2["formato"], v2["fluxo_id"], v2["fluxo_nome"]) == ("longo", "padrao", _PADRAO.nome)
    v3 = por_id["v3"]
    assert (v3["formato"], v3["fluxo_id"], v3["fluxo_nome"]) == ("longo", None, None)
    assert por_id["v4"]["formato"] is None and por_id["v4"]["views_d7"] is None


def test_ordem_views_d7_com_nulos_no_fim(client, seis):
    assert _ids(client, ordem="views_d7") == ["v2", "v3", "v1", "v6", "v4", "v5"]


def test_ordem_retencao_abertura_com_nulos_no_fim(client, seis):
    assert _ids(client, ordem="retencao_abertura") == ["v1", "v3", "v5", "v2", "v4", "v6"]


def test_ordem_percentual_e_comentarios(client, seis):
    assert _ids(client, ordem="percentual_assistido")[:3] == ["v1", "v3", "v2"]
    assert _ids(client, ordem="comentarios") == ["v2", "v3", "v1", "v6", "v4", "v5"]


def test_filtro_formato_e_fluxo(client, seis):
    assert sorted(_ids(client, formato="short")) == ["v1", "v6"]
    assert sorted(_ids(client, formato="longo")) == ["v2", "v3", "v5"]  # v4 sem formato fica fora
    assert len(_ids(client)) == 6
    assert _ids(client, fluxo="comentarios") == ["v1"]
    assert sorted(_ids(client, fluxo="padrao")) == ["v2"]  # só vídeo com execução
    assert _ids(client, formato="longo", fluxo="comentarios") == []


def test_cursor_de_outro_filtro_e_recusado(client, seis):
    primeira = client.get(BASE+"/videos", params={**JANELA, "ordem": "views_d7", "limite": 1,
                                                  "formato": "longo"}).json()
    assert primeira["proximo_cursor"]
    for outro in ({"formato": "short"}, {"fluxo": "padrao", "formato": "longo"}, {}):
        r = client.get(BASE+"/videos", params={**JANELA, "ordem": "views_d7", "limite": 1,
                                               "cursor": primeira["proximo_cursor"], **outro})
        assert r.status_code in (409, 422), outro


@pytest.mark.parametrize("ordem", ["views_d7", "percentual_assistido", "retencao_abertura", "comentarios"])
def test_paginacao_ordem_nova_sem_buraco(client, seis, ordem):
    esperado = _ids(client, ordem=ordem, limite=100)
    vistos, params = [], {**JANELA, "ordem": ordem, "limite": 2}
    for _ in range(3):
        corpo = client.get(BASE+"/videos", params=params).json()
        assert len(corpo["videos"]) == 2
        vistos += [v["video_id"] for v in corpo["videos"]]
        if corpo["proximo_cursor"]:
            params["cursor"] = corpo["proximo_cursor"]
    assert vistos == esperado and sorted(vistos) == sorted(_SEIS)


def test_videos_lista_fluxos_para_o_filtro(client, seis):
    corpo = client.get(BASE+"/videos", params=JANELA).json()
    assert sorted(corpo["fluxos"], key=lambda f: f["id"]) == sorted(
        [{"id": "comentarios", "nome": _COMENTARIOS.nome}, {"id": "gancho-inicial", "nome": _GANCHO.nome},
         {"id": "padrao", "nome": _PADRAO.nome}], key=lambda f: f["id"])


def test_cursor_sobrevive_a_coleta_em_andamento(client, services, seis):
    params = {**JANELA, "ordem": "views_d7", "limite": 2}
    primeira = client.get(BASE+"/videos", params=params).json()
    db = services.commands.db
    with db.transaction(immediate=True) as conn:  # a coleta passa por um vídeo entre as páginas
        MetricasVideoRepository(db).marcar_coleta(conn, "UC1", "v4", coletado_em="2026-12-05T12:00:00+00:00")
    segunda = client.get(BASE+"/videos", params={**params, "cursor": primeira["proximo_cursor"]})
    assert segunda.status_code == 200
    # Já o carimbo da coleta inteira muda o resultado: o cursor antigo é recusado.
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT OR REPLACE INTO leituras_canal (chave, canal_id, tipo, sucesso)"
                     " VALUES ('m', 'UC1', 'metricas', 123.0)")
    velha = client.get(BASE+"/videos", params={**params, "cursor": primeira["proximo_cursor"]})
    assert velha.status_code == 409


def test_resumo_em_cache_antigo_sem_as_chaves(client, fonte, services):
    fonte.novas = True
    client.post(BASE+"/sincronizacoes", params=JANELA)
    corpo = client.get(BASE+"/resumo", params=JANELA).json()
    assert corpo["inscritos_liquidos"] == 3
    with services.commands.db.transaction() as conn:
        for chave, dados in conn.execute("SELECT chave, dados FROM leituras_canal WHERE tipo='relatorio'").fetchall():
            antigo = json.loads(dados)
            antigo.pop("inscritos_liquidos", None)
            if antigo.get("comparacao"):
                antigo["comparacao"] = {"views": 1, "minutos": 0}
            conn.execute("UPDATE leituras_canal SET dados=? WHERE chave=?", (json.dumps(antigo), chave))
    resposta = client.get(BASE+"/resumo", params=JANELA)
    assert resposta.status_code == 200 and "inscritos_liquidos" not in resposta.json()


def test_mesmo_d7_em_todas_as_telas(client, services, settings, fonte, coletas):
    fonte.visiveis = ("a1", "a2", "a3")
    runs = {v: _rodar(services, settings, v) for v in fonte.visiveis}
    _d7(services, "a1", 100, 40.0, formato="longo")
    _d7(services, "a2", 200, 40.0, formato="longo", origem="manual")
    _d7(services, "a3", 300, 40.0, formato="longo")
    client.post(BASE+"/sincronizacoes", params=JANELA)
    catalogo = {v["video_id"]: v for v in client.get(BASE+"/videos", params=JANELA).json()["videos"]}
    analise = client.get(BASE+"/fluxos/analise").json()
    pontos = {p["video_id"]: p for f in analise["fluxos"] for p in f["publico"]["pontos"]}
    placar = next(e for v in client.get(BASE+"/mente/experimentos").json()["versoes"]
                  for e in v["placar"] if e["formato"] == "longo")
    medianas = set()
    for vid, views in (("a1", 100), ("a2", 200), ("a3", 300)):
        historico = client.get(BASE+f"/videos/{vid}/historico", params={"periodo": "d7"}).json()
        assert catalogo[vid]["views_d7"] == historico["totais"]["views"] == views
        assert pontos[vid]["valores"]["views_d7"] == views and pontos[vid]["run_id"] == runs[vid]
        medianas.add(historico["mediana_formato"]["valor"])
    assert medianas == {200} == {analise["canal"]["mediana_d7"]} == {placar["d7"]["mediana_canal"]}
