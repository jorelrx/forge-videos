"""Rota da análise por fluxo: produção das execuções e público dos vídeos publicados."""
from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from forge.domain.fluxo_geracao import FLUXOS_INICIAIS
from forge.repositories.mente_canal_experimentos import ExperimentosRepository
from forge.services.publicacao import EstadoPublicacao, _gravar

CANAL = "UC1"
URL = f"/api/canais/{CANAL}/fluxos/analise"
COMENTARIOS = next(f for f in FLUXOS_INICIAIS if f.id == "comentarios")
GANCHO = next(f for f in FLUXOS_INICIAIS if f.id == "gancho-inicial")
BASE = datetime(2026, 12, 1, 13, 0, tzinfo=UTC)  # 10:00 em São Paulo


def _execucao(
    services, settings, *, fluxo=None, formato=None, mente=False, status="completed",
    criado=BASE, video_id=None, importada=False,
):
    run_id = str(uuid.uuid4())
    snapshot: dict = {}
    if fluxo is not None:
        snapshot["fluxo_geracao"] = fluxo.model_dump()
    if formato:
        snapshot["formato"] = formato
    if mente:
        snapshot["mente_canal"] = {"sessao_id": "s1"}
    db = services.commands.db
    with db.transaction(immediate=True) as conn:
        conn.execute("INSERT INTO videos (id, tema, created_at, updated_at) VALUES (?, 't', ?, ?)",
                     (f"v-{run_id}", criado.isoformat(), criado.isoformat()))
        pos = conn.execute("SELECT COALESCE(MAX(queue_position), 0) + 1 FROM runs").fetchone()[0]
        conn.execute(
            "INSERT INTO runs (id, video_id, status, priority, queue_position, config_snapshot_json,"
            " workflow_version, git_commit, created_at, finished_at, is_read_only, canal_id)"
            " VALUES (?, ?, ?, 50, ?, ?, 1, 'x', ?, ?, ?, ?)",
            (run_id, f"v-{run_id}", status, pos, json.dumps(snapshot), criado.isoformat(),
             (criado + timedelta(hours=1)).isoformat(), int(importada), CANAL),
        )
    if video_id:
        pasta = settings.studio_runs_dir / run_id / "video"
        pasta.mkdir(parents=True)
        _gravar(pasta.parent, EstadoPublicacao(etapa="concluida", titulo="T", video_id=video_id,
                                               canal_id=CANAL))
    return run_id


def _janela(services, video_id, views, formato="longo", n=7):
    repo = ExperimentosRepository(services.commands.db)
    agora = datetime.now(UTC)
    repo.salvar_formato(CANAL, video_id, 600, formato, agora)
    repo.salvar_janela(CANAL, video_id, n, views=views, pct=40.0, origem="analytics", quando=agora)


def _catalogo(services, video_id, publicado="2026-11-20T12:00:00Z"):
    with services.commands.db.transaction() as conn:
        conn.execute(
            "INSERT INTO catalogo_canal (canal_id, video_id, titulo, thumbnail, publicado_em, run_id)"
            " VALUES (?, ?, 'T', '', ?, NULL)", (CANAL, video_id, publicado))


def _cenario(services, settings):
    p1 = _execucao(services, settings, video_id="vp1")
    p2 = _execucao(services, settings, video_id="vp2")
    _execucao(services, settings, status="failed")
    c1 = _execucao(services, settings, fluxo=COMENTARIOS, video_id="vc1")
    g1 = _execucao(services, settings, fluxo=GANCHO)
    for vid, views in (("vp1", 10), ("vp2", 30), ("vc1", 100)):
        _janela(services, vid, views)
    _catalogo(services, "vp1")
    return p1, p2, c1, g1


def _por_fluxo(corpo):
    return {f["fluxo_id"]: f for f in corpo["fluxos"]}


def test_analise_com_tres_fluxos(client, services, settings):
    p1, p2, c1, _ = _cenario(services, settings)
    r = client.get(URL)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["formato"] == "longo" and corpo["fuso"] == "America/Sao_Paulo"
    assert corpo["resumo"]["gerados"] == 5
    assert corpo["resumo"]["concluidos"] == 4 and corpo["resumo"]["falhas"] == 1
    assert corpo["resumo"]["fluxos_em_uso"] == 3
    assert {k: corpo["canal"][k] for k in ("mediana_d7", "n_d7")} == {"mediana_d7": 30, "n_d7": 3}
    fluxos = _por_fluxo(corpo)
    assert set(fluxos) == {"padrao", "comentarios", "gancho-inicial"}
    assert [f["fluxo_id"] for f in corpo["fluxos"]] == ["padrao", "comentarios", "gancho-inicial"]
    padrao = fluxos["padrao"]
    assert padrao["producao"]["gerados"] == 3 and padrao["producao"]["concluidos"] == 2
    assert "pontos" not in padrao["producao"] and len(padrao["pontos"]) == 3
    assert padrao["pontos"][0]["criado_em"].endswith("+00:00")
    assert padrao["estado"] == "experimental" and padrao["origem"] == "embutido"
    assert padrao["versoes_do_fluxo"] == 1
    assert padrao["publico"]["d7"]["amostra"] == 2 and padrao["publico"]["d7"]["mediana"] == 20
    assert padrao["publico"]["confianca_maxima"] == "baixa"
    pontos = {p["run_id"]: p for p in padrao["publico"]["pontos"]}
    assert set(pontos) == {p1, p2}
    assert {k: v for k, v in pontos[p1].items() if k != "valores"} == {
        "run_id": p1, "video_id": "vp1", "views_d7": 10,
        "publicado_em": "2026-11-20T12:00:00.000000+00:00"}
    assert pontos[p1]["valores"]["views_d7"] == 10
    assert pontos[p2]["publicado_em"] is None  # fora do catálogo
    com = fluxos["comentarios"]
    assert com["versao"] == COMENTARIOS.versao and com["nome"] == COMENTARIOS.nome
    assert com["publico"]["d7"]["razao"] == round(100 / 30, 2)
    gancho = fluxos["gancho-inicial"]
    assert gancho["publico"]["d7"]["amostra"] == 0 and gancho["publico"]["pontos"] == []
    assert gancho["publico"]["d7"]["mediana"] is None


def test_filtro_de_formato_nunca_mistura(client, services, settings):
    _cenario(services, settings)
    s = _execucao(services, settings, formato="short", video_id="vs1")
    _janela(services, "vs1", 7, formato="short")
    corpo = client.get(URL, params={"formato": "short"}).json()
    assert corpo["formato"] == "short"
    assert corpo["resumo"]["gerados"] == 1
    assert [f["fluxo_id"] for f in corpo["fluxos"]] == ["padrao"]
    assert [p["run_id"] for p in corpo["fluxos"][0]["publico"]["pontos"]] == [s]
    assert {k: corpo["canal"][k] for k in ("mediana_d7", "n_d7")} == {"mediana_d7": None, "n_d7": 1}
    longo = client.get(URL).json()
    assert longo["resumo"]["gerados"] == 5
    assert all(p["views_d7"] != 7 for f in longo["fluxos"] for p in f["publico"]["pontos"])


def test_periodo_usa_o_dia_local(client, services, settings):
    # 02:00 UTC de 2 de dezembro ainda é 1 de dezembro (23:00) em São Paulo
    _execucao(services, settings, criado=datetime(2026, 12, 2, 2, 0, tzinfo=UTC), video_id="vx")
    _janela(services, "vx", 5)
    dia1 = client.get(URL, params={"de": "2026-12-01", "ate": "2026-12-01"}).json()
    dia2 = client.get(URL, params={"de": "2026-12-02", "ate": "2026-12-02"}).json()
    assert dia1["resumo"]["gerados"] == 1 and len(dia1["fluxos"][0]["publico"]["pontos"]) == 1
    assert dia2["resumo"]["gerados"] == 0 and dia2["fluxos"] == []
    assert client.get(URL, params={"de": "2026-12-02"}).json()["resumo"]["gerados"] == 0
    assert client.get(URL, params={"ate": "2026-12-01"}).json()["resumo"]["gerados"] == 1
    assert client.get(URL, params={"de": "2026-12-03", "ate": "2026-12-01"}).status_code == 422


def test_autor_filtra_producao_e_publico(client, services, settings):
    criador = _execucao(services, settings, video_id="va")
    mente = _execucao(services, settings, mente=True, video_id="vb")
    _janela(services, "va", 10)
    _janela(services, "vb", 20)
    c = client.get(URL, params={"autor": "criador"}).json()
    m = client.get(URL, params={"autor": "mente"}).json()
    assert c["resumo"]["gerados"] == 1 and m["resumo"]["gerados"] == 1
    assert [p["run_id"] for p in c["fluxos"][0]["publico"]["pontos"]] == [criador]
    assert [p["run_id"] for p in m["fluxos"][0]["publico"]["pontos"]] == [mente]
    assert client.get(URL).json()["resumo"]["gerados"] == 2
    assert client.get(URL, params={"autor": "x"}).status_code == 422


def test_sem_filtros_o_publico_bate_com_experimentos(client, services, settings):
    _cenario(services, settings)
    importada = _execucao(services, settings, importada=True, video_id="vi")
    _janela(services, "vi", 50)
    corpo = client.get(URL).json()
    padrao = _por_fluxo(corpo)["padrao"]
    assert importada in {p["run_id"] for p in padrao["publico"]["pontos"]}
    assert padrao["producao"]["gerados"] == 3  # a importada não entra na produção
    exp = client.get(f"/api/canais/{CANAL}/mente/experimentos").json()["versoes"]
    comparados = 0
    for v in exp:
        placar = [e for e in v["placar"] if e["formato"] == "longo"]
        if not placar:
            continue
        achado = [f for f in corpo["fluxos"] if (f["fluxo_id"], f["versao"]) == (v["fluxo_id"], v["versao"])]
        assert achado, v["fluxo_id"]
        for j in ("d7", "d28"):
            for chave in ("amostra", "mediana", "mediana_canal", "razao"):
                assert achado[0]["publico"][j][chave] == placar[0][j][chave], (v["fluxo_id"], j, chave)
        assert achado[0]["publico"]["confianca_maxima"] == placar[0]["confianca_maxima"]
        comparados += 1
    assert comparados == 2


def test_fluxo_so_com_publico_entra_com_producao_zerada(client, services, settings):
    _execucao(services, settings, fluxo=COMENTARIOS, importada=True, video_id="vi")
    _janela(services, "vi", 50)
    f = client.get(URL).json()["fluxos"][0]
    assert f["fluxo_id"] == "comentarios"
    assert f["producao"]["gerados"] == 0 and f["pontos"] == []
    assert f["publico"]["d7"]["amostra"] == 1


def test_filtro_vazio_devolve_zeros_e_lista_vazia(client, services):
    corpo = client.get(URL).json()
    assert corpo["fluxos"] == []
    vazio = {"mediana": None, "n": 0}
    assert corpo["resumo"] == {"gerados": 0, "concluidos": 0, "falhas": 0, "fluxos_em_uso": 0,
                               "rodadas": vazio, "minutos_maquina": vazio}
    assert {k: corpo["canal"][k] for k in ("mediana_d7", "n_d7")} == {"mediana_d7": None, "n_d7": 0}
    assert corpo["lido_em"].endswith("+00:00")


def test_canal_sem_acesso_e_404(client):
    assert client.get("/api/canais/UC-outro/fluxos/analise").status_code == 404


def test_nao_chama_o_youtube(client, services, settings, monkeypatch):
    import httpx

    from forge.services import catalogo_canal, mente_canal_experimentos, youtube

    def proibido(*a, **k):
        raise AssertionError("a análise não pode falar com o YouTube")

    monkeypatch.setattr(youtube.YouTubeClient, "__init__", proibido)
    monkeypatch.setattr(catalogo_canal.ContextoCanal, "__init__", proibido)
    monkeypatch.setattr(mente_canal_experimentos, "fonte_real", proibido)
    monkeypatch.setattr(mente_canal_experimentos, "coletor_real", proibido)
    original = httpx.Client.send

    def so_o_cliente_de_teste(self, request, **kw):
        if request.url.host != "testserver":  # o TestClient também passa por aqui
            proibido()
        return original(self, request, **kw)

    monkeypatch.setattr(httpx.Client, "send", so_o_cliente_de_teste)
    monkeypatch.setattr(httpx.AsyncClient, "send", proibido)
    _cenario(services, settings)
    r = client.get(URL)
    assert r.status_code == 200
    # credencial sem escopos: a rota nem constrói o contexto, só informa o estado
    assert r.json()["coleta_metricas"] == {"estado": "reconectar", "lida_em": None}


def _conectar_com_escopos(services, tmp_path, escopos):
    from forge.services.catalogo_canal import ANALYTICS, LEITURA  # noqa: F401

    token = tmp_path / "credencial-local"
    token.write_text(json.dumps({"tokens": {"access_token": "t", "refresh_token": "t",
                                            "scope": " ".join(escopos)}}))
    with services.commands.db.transaction() as conn:
        conn.execute("UPDATE acesso_canais SET escopos=?,credencial=? WHERE canal_id=?",
                     (" ".join(escopos), str(token), CANAL))


def test_com_escopos_a_rota_agenda_a_coleta_e_nao_chama_o_analytics(
        client, services, settings, tmp_path, monkeypatch):
    from fastapi import BackgroundTasks

    from forge.services.catalogo_canal import ANALYTICS, LEITURA

    class Proibido:
        def __getattr__(self, nome):
            raise AssertionError("a requisição não pode falar com o YouTube")

    guardadas = []
    monkeypatch.setattr(BackgroundTasks, "add_task", lambda self, f, *a, **k: guardadas.append(f))
    chamadas = []
    monkeypatch.setattr("forge.services.coleta_metricas.coletar",
                        lambda *a, **k: chamadas.append(a) or {"videos": 0})
    monkeypatch.setattr("forge.services.mente_canal_experimentos.ExperimentosMente.completar_formatos",
                        lambda *a, **k: 0)
    client.app.state.clientes_insights = lambda cred: (Proibido(), Proibido())
    _conectar_com_escopos(services, tmp_path, [LEITURA, ANALYTICS])
    _cenario(services, settings)
    r = client.get(URL)
    assert r.status_code == 200
    assert r.json()["coleta_metricas"] == {"estado": "sincronizando", "lida_em": None}
    assert chamadas == [] and len(guardadas) == 1
    guardadas[0]()
    assert len(chamadas) == 1
    assert client.get(URL).json()["coleta_metricas"]["estado"] == "atualizado"


def test_so_com_leitura_a_rota_nao_agenda(client, services, settings, tmp_path, monkeypatch):
    from forge.services.catalogo_canal import LEITURA

    chamadas = []
    monkeypatch.setattr("forge.services.coleta_metricas.coletar",
                        lambda *a, **k: chamadas.append(a) or {})
    _conectar_com_escopos(services, tmp_path, [LEITURA])
    r = client.get(URL)
    assert r.json()["coleta_metricas"] == {"estado": "sem_autorizacao", "lida_em": None}
    assert chamadas == []


def test_trava_do_banco_nao_derruba_a_analise(client, services, settings, tmp_path):
    import sqlite3

    from forge.services.catalogo_canal import ANALYTICS, LEITURA

    _conectar_com_escopos(services, tmp_path, [LEITURA, ANALYTICS])
    _cenario(services, settings)
    db = services.commands.db
    db.busy_timeout_ms = 100
    trava = sqlite3.connect(db.path, timeout=0.1)
    trava.execute("BEGIN IMMEDIATE")
    try:
        r = client.get(URL)
    finally:
        trava.rollback()
        trava.close()
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["resumo"]["gerados"] == 5
    assert corpo["coleta_metricas"] == {"estado": "falha_temporaria", "lida_em": None}


def _janela_completa(services, video_id, views, *, comentarios=None, curtidas=None, inscritos=None, pct=40.0):
    repo = ExperimentosRepository(services.commands.db)
    agora = datetime.now(UTC)
    repo.salvar_formato(CANAL, video_id, 600, "longo", agora)
    repo.salvar_janela(
        CANAL, video_id, 7, views=views, pct=pct, origem="analytics", quando=agora,
        extras={"comentarios": comentarios, "curtidas": curtidas, "inscritos_ganhos": inscritos},
    )
    if not _no_catalogo(services, video_id):
        _catalogo(services, video_id)


def _no_catalogo(services, video_id):
    with services.commands.db.connection() as conn:
        return conn.execute(
            "SELECT 1 FROM catalogo_canal WHERE canal_id=? AND video_id=?", (CANAL, video_id)
        ).fetchone() is not None


def _abertura(services, video_id, valor):
    from forge.repositories.metricas_video import MetricasVideoRepository

    db = services.commands.db
    with db.transaction(immediate=True) as conn:
        MetricasVideoRepository(db).marcar_coleta(conn, CANAL, video_id, retencao_abertura=valor)


def _curva(services, video_id, base):
    with services.commands.db.transaction(immediate=True) as conn:
        for ponto in range(1, 101):
            conn.execute(
                "INSERT INTO retencao_video (canal_id, video_id, ponto, proporcao, relativa, lido_em)"
                " VALUES (?, ?, ?, ?, NULL, '2026-12-05T00:00:00+00:00')",
                (CANAL, video_id, ponto, base - ponto / 1000),
            )


def test_publico_pontos_tem_todas_as_metricas(client, services, settings):
    _execucao(services, settings, video_id="va")
    _execucao(services, settings, video_id="vb")
    _janela_completa(services, "va", 1000, comentarios=5, curtidas=20, inscritos=10)
    _abertura(services, "va", 0.8)
    repo = ExperimentosRepository(services.commands.db)
    repo.salvar_formato(CANAL, "vb", 600, "longo", datetime.now(UTC))
    _abertura(services, "vb", 0.7)
    padrao = _por_fluxo(client.get(URL).json())["padrao"]
    pontos = {p["video_id"]: p for p in padrao["publico"]["pontos"]}
    assert pontos["va"]["valores"] == {
        "views_d7": 1000, "percentual_assistido": 40.0, "retencao_abertura": 0.8,
        "comentarios_mil": 5.0, "curtidas_mil": 20.0, "inscritos_mil": 10.0,
    }
    assert pontos["va"]["views_d7"] == 1000
    assert pontos["vb"]["views_d7"] is None
    assert pontos["vb"]["valores"]["retencao_abertura"] == 0.7
    assert pontos["vb"]["valores"]["views_d7"] is None


def test_canal_metricas_mediana_so_com_3(client, services, settings):
    for i, c in enumerate((10, 20), start=1):
        _janela_completa(services, f"c{i}", 1000, comentarios=c)
    canal = client.get(URL).json()["canal"]
    assert canal["metricas"]["comentarios_mil"] == {"mediana": None, "n": 2}
    _janela_completa(services, "c3", 1000, comentarios=30)
    canal = client.get(URL).json()["canal"]
    assert canal["metricas"]["comentarios_mil"] == {"mediana": 20.0, "n": 3}
    assert set(canal["metricas"]) == {
        "views_d7", "percentual_assistido", "retencao_abertura",
        "comentarios_mil", "curtidas_mil", "inscritos_mil",
    }
    assert canal["mediana_d7"] == 1000


def test_retencao_por_fluxo_longo(client, services, settings):
    for i in range(3):
        _execucao(services, settings, fluxo=COMENTARIOS, video_id=f"k{i}")
        _janela(services, f"k{i}", 100)
        _curva(services, f"k{i}", 0.9 - i * 0.1)
    for i in range(2):
        _execucao(services, settings, fluxo=GANCHO, video_id=f"g{i}")
        _janela(services, f"g{i}", 100)
        _curva(services, f"g{i}", 0.5)
    corpo = client.get(URL).json()
    fluxos = {f["fluxo_id"]: f for f in corpo["fluxos"]}
    por = corpo["retencao"]["fluxos"]
    kc = f"comentarios:{fluxos['comentarios']['versao']}"
    kg = f"gancho-inicial:{fluxos['gancho-inicial']['versao']}"
    assert por[kc]["n"] == 3 and len(por[kc]["mediana"]) == 100
    assert "videos" not in por[kc]
    assert por[kc]["mediana"][0] == pytest.approx(0.799)
    assert por[kc]["mediana"][99] == pytest.approx(0.7)
    assert por[kg]["n"] == 2 and por[kg]["mediana"] is None
    assert len(por[kg]["videos"]) == 2 and len(por[kg]["videos"][0]["pontos"]) == 100
    assert corpo["retencao"]["canal"]["n"] == 5
    assert len(corpo["retencao"]["canal"]["mediana"]) == 100
    assert client.get(URL, params={"formato": "short"}).json()["retencao"] is None


def test_fluxo_traz_alvo_efetivo(client, services, settings):
    _cenario(services, settings)
    fluxos = _por_fluxo(client.get(URL).json())
    assert fluxos["comentarios"]["metrica_alvo_efetiva"] == "comentarios_mil"
    assert fluxos["comentarios"]["metrica_alvo"] is None
    assert fluxos["gancho-inicial"]["metrica_alvo_efetiva"] == "retencao_abertura"
    assert fluxos["padrao"]["metrica_alvo_efetiva"] is None
    assert "abertura" in fluxos["padrao"]["publico"]


def test_canal_metricas_iguais_ao_placar(client, services, settings):
    dados = ((1000, 7, 13, 3, 0.8123), (1300, 11, 17, 4, 0.7011), (900, 5, 29, 2, 0.6377))
    for i, (views, com, cur, ins, ab) in enumerate(dados):
        _execucao(services, settings, video_id=f"q{i}")
        _janela_completa(services, f"q{i}", views, comentarios=com, curtidas=cur, inscritos=ins,
                         pct=41.337 + i)
        _abertura(services, f"q{i}", ab)
    canal = client.get(URL).json()["canal"]["metricas"]
    entrada = next(
        e for v in client.get(f"/api/canais/{CANAL}/mente/experimentos").json()["versoes"]
        for e in v["placar"] if e["formato"] == "longo"
    )
    assert canal["curtidas_mil"]["mediana"] not in (None, round(canal["curtidas_mil"]["mediana"], 1))
    assert canal["views_d7"]["mediana"] == entrada["d7"]["mediana_canal"]
    for m in ("percentual_assistido", "comentarios_mil", "curtidas_mil", "inscritos_mil"):
        assert canal[m]["mediana"] == entrada["d7"]["metricas"][m]["mediana_canal"], m
    assert canal["retencao_abertura"]["mediana"] == entrada["abertura"]["mediana_canal"]
