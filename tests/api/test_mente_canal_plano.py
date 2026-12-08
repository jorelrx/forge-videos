"""Rotas da fila de decisões e do calendário da Mente, com executores falsos e sem rede."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from forge.repositories.mente_canal_plano import PlanoRepository
from forge.services.control_plane import ControlPlaneService
from forge.services.mente_canal_plano import MARCA_MENTE, ExecutoresMente
from forge.services.persistencia import gravar_modelo
from forge.services.publicacao import CanalDesconhecido, EstadoPublicacao
from forge.services.youtube import YouTubeAuthError, YouTubeError, YouTubeQuotaError, YouTubeSessaoExpirada

from .conftest import autenticar
from .test_board_aprovacao import aprovar, pauta_pronta
from .test_board_criativo import estado as estado_do_board

CANAL = "UC1"
BASE = f"/api/canais/{CANAL}/mente"


def _agora():
    return datetime.now(UTC)


def _codigo(r):
    return r.json()["error"]["code"]


class Cancelamentos:
    def __init__(self, erro=None):
        self.ids: list[str] = []
        self.erro = erro

    def executores(self):
        def cancelar(video_id):
            if self.erro:
                raise self.erro
            self.ids.append(video_id)

        return ExecutoresMente(gerar_lote=lambda *a: None, publicar=lambda *a: None,
                               cancelar_agendamento=cancelar,
                               buscar_acervo=lambda q: [],
                               julgar_passagens=lambda t, c, p: p,
                               livros_acervo=lambda: [])


def _run(services, *, canal=CANAL, snapshot=None, status="completed"):
    with services.commands.db.transaction(immediate=True) as conn:
        _, run = ControlPlaneService.enfileirar(
            conn, tema="t", tese=None, priority=50, config_snapshot=snapshot or {},
            workflow_version=1, git_commit="x", canal_id=canal)
        conn.execute("UPDATE runs SET status=? WHERE id=?", (status, run.id))
    return run.id


def _agendada(services, *, horas=30, canal=CANAL):
    run_id = _run(services, canal=canal, snapshot={MARCA_MENTE: {"sessao_id": None}})
    gravar_modelo(services.settings.studio_runs_dir / run_id / "video" / "publicacao.json", EstadoPublicacao(
        etapa="concluida", titulo="Agendado", video_id="v1", canal_id=canal,
        publicar_em=(_agora() + timedelta(hours=horas)).strftime("%Y-%m-%dT%H:%M:%SZ")))
    return run_id


def _versao_embutida(client):
    return client.get(BASE + "/experimentos").json()["versoes"][0]


def _promocao(services, client, canal=CANAL, versao=None):
    v = _versao_embutida(client)
    d, _ = PlanoRepository(services.commands.db).criar_decisao(
        canal, "promocao", titulo="Promover", detalhe={}, quando=_agora(),
        fluxo_id=v["fluxo_id"], versao=versao or v["versao"])
    return d, v


def test_lista_sincroniza_e_conta_pendentes(client, services):
    run_id = _run(services, snapshot={MARCA_MENTE: {"sessao_id": None}}, status="failed")
    r = client.get(BASE + "/decisoes")
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["pendentes"] == 1
    assert [(d["tipo"], d["run_id"], d["estado"]) for d in corpo["decisoes"]] == [
        ("run_reprovada", run_id, "pendente")]
    assert client.get(BASE + "/decisoes?estado=aprovada").json() == {"decisoes": [], "pendentes": 1}


def test_lista_sobrevive_a_sincronizacao_que_falha(client, services, monkeypatch):
    _promocao(services, client)

    def quebrar(self):
        raise RuntimeError("falhou")

    monkeypatch.setattr("forge.services.mente_canal_plano.PlanoMente.sincronizar_decisoes", quebrar)
    r = client.get(BASE + "/decisoes")
    assert r.status_code == 200
    assert r.json()["pendentes"] == 1


def test_recusar_sem_motivo_422(client, services):
    d, _ = _promocao(services, client)
    r = client.post(f"{BASE}/decisoes/{d['id']}/recusar", json={})
    assert r.status_code == 422
    assert client.post(f"{BASE}/decisoes/{d['id']}/recusar", json={"motivo": "   "}).status_code == 422
    r = client.post(f"{BASE}/decisoes/{d['id']}/recusar", json={"motivo": "agora não"})
    assert r.status_code == 200 and r.json()["estado"] == "recusada"


def test_aprovar_promocao_muda_estado_da_versao_e_grava_eventos(api_factory, services):
    client = autenticar(TestClient(api_factory(services)), services, conta="ana-revisora")
    d, v = _promocao(services, client)
    r = client.post(f"{BASE}/decisoes/{d['id']}/aprovar", json={"motivo": None})
    assert r.status_code == 200, r.text
    assert r.json()["estado"] == "aprovada"
    versoes = client.get(BASE + "/experimentos").json()["versoes"]
    atual = next(x for x in versoes if x["fluxo_id"] == v["fluxo_id"] and x["versao"] == v["versao"])
    assert atual["estado"] == "aprovado"
    eventos = client.get(BASE + "/eventos").json()["eventos"]
    acoes = {e["acao"]: e for e in eventos}
    assert acoes["fluxo_aprovado"]["conta_id"] == "ana-revisora"
    decisao = [e for e in eventos if e["acao"].startswith("decisao")]
    assert decisao and all(e["conta_id"] == "ana-revisora" for e in decisao)


def test_resolver_duas_vezes_409(client, services):
    d, _ = _promocao(services, client)
    assert client.post(f"{BASE}/decisoes/{d['id']}/recusar", json={"motivo": "x"}).status_code == 200
    r = client.post(f"{BASE}/decisoes/{d['id']}/aprovar")
    assert r.status_code == 409 and _codigo(r) == "decisao_invalida"


def test_decisao_de_outro_canal_404(api_factory, services):
    client = autenticar(TestClient(api_factory(services)), services, canais=("UC1", "UC2"))
    d, _ = _promocao(services, client, canal="UC2")
    r = client.post(f"{BASE}/decisoes/{d['id']}/aprovar")
    assert r.status_code == 404 and _codigo(r) == "decisao_desconhecida"
    assert client.post(f"{BASE}/decisoes/naoexiste/aprovar").status_code == 404


def test_promocao_de_versao_sumida_409_e_segue_pendente(client, services):
    d, _ = _promocao(services, client, versao="0" * 12)
    r = client.post(f"{BASE}/decisoes/{d['id']}/aprovar")
    assert r.status_code == 409 and _codigo(r) == "versao_inexistente"
    assert PlanoRepository(services.commands.db).decisao(CANAL, d["id"])["estado"] == "pendente"


def test_calendario_traz_uso_semana(client, services):
    _agendada(services)
    r = client.get(BASE + "/calendario")
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert len(corpo["agendados"]) == 1
    assert set(corpo["uso_semana"]) == {
        "geracoes", "max_geracoes", "geracoes_hoje", "meta_dia", "shorts", "max_shorts",
        "publicacoes_7_dias", "max_publicacoes"}


def test_cancelar_com_executor_falso(client, services):
    falso = Cancelamentos()
    client.app.state.executores_mente = falso.executores()
    run_id = _agendada(services)
    r = client.post(f"{BASE}/calendario/{run_id}/cancelar")
    assert r.status_code == 200, r.text
    assert r.json()["agendados"] == [] and "uso_semana" in r.json()
    assert falso.ids == ["v1"]
    r = client.post(f"{BASE}/calendario/{run_id}/cancelar")
    assert r.status_code == 409 and _codigo(r) == "sem_agendamento"


def test_cancelar_run_de_outro_canal_404(client, services):
    client.app.state.executores_mente = Cancelamentos().executores()
    run_id = _agendada(services, canal="UC2")
    assert client.post(f"{BASE}/calendario/{run_id}/cancelar").status_code == 404
    assert client.post(f"{BASE}/calendario/inexistente/cancelar").status_code == 404


@pytest.mark.parametrize("erro,status,codigo", [
    (YouTubeAuthError("x"), 409, "reconectar"),
    (YouTubeSessaoExpirada("x"), 409, "reconectar"),
    (CanalDesconhecido("x"), 409, "reconectar"),
    (YouTubeQuotaError("x"), 429, "cota_youtube"),
])
def test_cancelar_erros_do_youtube(client, services, erro, status, codigo):
    client.app.state.executores_mente = Cancelamentos(erro).executores()
    run_id = _agendada(services)
    r = client.post(f"{BASE}/calendario/{run_id}/cancelar")
    assert r.status_code == status and _codigo(r) == codigo


def test_estado_traz_uso_semana_e_pendentes(client, services):
    _promocao(services, client)
    corpo = client.get(BASE).json()
    assert corpo["decisoes_pendentes"] == 1
    assert corpo["uso_semana"]["max_geracoes"] == services.settings.mente_canal_max_geracoes_semana


def test_fluxos_geracao_trazem_estado(client, services):
    d, v = _promocao(services, client)
    client.post(f"{BASE}/decisoes/{d['id']}/aprovar")
    fluxos = client.get("/api/fluxos-geracao").json()
    por_id = {f["id"]: f for f in fluxos}
    assert por_id[v["fluxo_id"]]["estado"] == "aprovado"
    assert {f["estado"] for f in fluxos if f["id"] != v["fluxo_id"]} == {"experimental"}


def test_board_traz_estado_do_fluxo(client):
    board = estado_do_board(client)
    assert board["fluxos"] and all(f["estado"] == "experimental" for f in board["fluxos"])


def test_episodio_expoe_origem(client, services):
    aprovar(client, pauta_pronta(client))
    [item] = estado_do_board(client)["episodios"]
    assert item["origem"] == "criador"


def test_cancelar_erro_generico_do_youtube_502_sem_gravar(client, services):
    client.app.state.executores_mente = Cancelamentos(YouTubeError("falha no youtube")).executores()
    run_id = _agendada(services)
    r = client.post(f"{BASE}/calendario/{run_id}/cancelar")
    assert r.status_code == 502 and _codigo(r) == "youtube_erro"
    assert "falha no youtube" in r.json()["error"]["message"]
    from forge.services.publicacao import ler_estado
    estado = ler_estado(services.settings.studio_runs_dir / run_id)
    assert estado.publicar_em is not None and estado.agendamento_cancelado_em is None


def test_conta_sem_acesso_ao_canal_recusada_sem_gravar(api_factory, services):
    client = autenticar(TestClient(api_factory(services)), services, conta="intrusa", canais=("UC9",))
    run_id = _agendada(services)
    d, _ = PlanoRepository(services.commands.db).criar_decisao(
        CANAL, "promocao", titulo="Promover", detalhe={}, quando=_agora(),
        fluxo_id="padrao", versao="0" * 12)
    falso = Cancelamentos()
    client.app.state.executores_mente = falso.executores()
    chamadas = [
        client.get(BASE + "/decisoes"),
        client.post(f"{BASE}/decisoes/{d['id']}/aprovar"),
        client.get(BASE + "/calendario"),
        client.post(f"{BASE}/calendario/{run_id}/cancelar"),
    ]
    assert [r.status_code for r in chamadas] == [404, 404, 404, 404]
    assert PlanoRepository(services.commands.db).decisao(CANAL, d["id"])["estado"] == "pendente"
    from forge.services.publicacao import ler_estado
    assert ler_estado(services.settings.studio_runs_dir / run_id).agendamento_cancelado_em is None
    assert falso.ids == []


def test_cancelar_video_ja_publico_409(client, services):
    from forge.services.youtube import VideoJaPublico

    client.app.state.executores_mente = Cancelamentos(VideoJaPublico("já público")).executores()
    run_id = _agendada(services)
    r = client.post(f"{BASE}/calendario/{run_id}/cancelar")
    assert r.status_code == 409 and _codigo(r) == "ja_publico"
    assert "publicado" in r.json()["error"]["message"].lower()


def test_cancelar_membro_sem_credencial_vira_reconectar(client, services):
    client.app.state.executores_mente = Cancelamentos(KeyError("UC1")).executores()
    run_id = _agendada(services)
    r = client.post(f"{BASE}/calendario/{run_id}/cancelar")
    assert r.status_code == 409 and _codigo(r) == "reconectar"


def test_lista_traz_todas_as_pendentes_e_limita_o_historico(client, services):
    repo = PlanoRepository(services.commands.db)
    antiga, _ = _promocao(services, client)
    for i in range(55):
        d, _ = repo.criar_decisao(
            CANAL, "run_reprovada", titulo=f"r{i}", detalhe={}, quando=_agora() + timedelta(minutes=i + 1),
            run_id=_run(services))
        repo.resolver(CANAL, d["id"], "dispensar", conta="pessoa", motivo=None, quando=_agora())
    corpo = client.get(BASE + "/decisoes").json()
    ids = [d["id"] for d in corpo["decisoes"]]
    assert antiga["id"] in ids and corpo["pendentes"] == 1
    assert len([d for d in corpo["decisoes"] if d["estado"] != "pendente"]) == 50


def test_decisao_traz_nome_de_quem_decidiu(client, services):
    with services.commands.db.transaction(immediate=True) as conn:
        conn.execute("UPDATE contas SET nome='Ana Souza' WHERE id='pessoa'")
    d, _ = _promocao(services, client)
    client.post(f"{BASE}/decisoes/{d['id']}/recusar", json={"motivo": "não agora"})
    [feita] = [x for x in client.get(BASE + "/decisoes").json()["decisoes"] if x["id"] == d["id"]]
    assert feita["decidido_por"] == "pessoa" and feita["decidido_por_nome"] == "Ana Souza"
    pendente, _ = _promocao(services, client, versao="f" * 12)
    [x] = [x for x in client.get(BASE + "/decisoes?estado=pendente").json()["decisoes"] if x["id"] == pendente["id"]]
    assert x["decidido_por_nome"] is None


# --- quadro de indicações ----------------------------------------------------------------
import json  # noqa: E402

from forge.repositories.mente_canal_indicacoes import IndicacoesRepository  # noqa: E402
from forge.repositories.mente_canal_variedade import FamiliasRepository  # noqa: E402

AGORA_REAL = datetime.now(UTC)


def _passagens(n=3):
    return [{"path": f"A/{i}", "book_id": i, "book_title": "Livro", "authors": [f"Autor{i}"], "text": "t",
             "score": 0.5} for i in range(n)]


def _indicar(services, *, tema="Tema A", dias=0, eixo="estoicismo", familia="lazer", evidencia=None,
             novidade=None, canal=CANAL):
    quando = AGORA_REAL - timedelta(days=dias)
    verificacao = {"consultas": ["q"], "livros": [{"book_id": 1, "titulo": "Livro Um"}], "autores": {},
                   "autores_principais": ["Autor0"], "passagens": _passagens(),
                   "verificada_em": quando.isoformat()}
    return IndicacoesRepository(services.commands.db).criar(
        canal, origem="estudo", tema=tema, titulo="T", promessa="P", evidencia=evidencia or {},
        verificacao=verificacao, novidade=novidade, eixo=eixo, familia=familia, sessao_id=None,
        agente="estudos", agora=quando)


def _por_id(r):
    return {i["id"]: i for i in r.json()["indicacoes"]}


def test_lista_indicacoes_com_evidencia_resolvida(client, services):
    db = services.commands.db
    with db.transaction() as c:
        c.execute("INSERT INTO mente_canal_licoes (canal_id, regra, confianca, amostra, videos_json, criada_em) "
                  "VALUES (?,?,?,?,?,?)", (CANAL, "Gancho curto vence", "media", 3, "[]", "2026-01-01T00:00:00+00:00"))
        lid = c.execute("SELECT id FROM mente_canal_licoes").fetchone()[0]
        c.execute("INSERT INTO mente_canal_videos_estudados (canal_id, video_id, ref_canal_id, titulo, formato, "
                  "estudado_em) VALUES (?,?,?,?,?,?)",
                  (CANAL, "abcdefghijk", "UCx", "Vídeo Estudado", "longo", "2026-01-01T00:00:00+00:00"))
        c.execute("INSERT INTO catalogo_canal (canal_id, video_id, titulo, publicado_em) VALUES (?,?,?,?)",
                  (CANAL, "zzzzzzzzzzz", "Vídeo do Canal", "2026-01-01T00:00:00+00:00"))
    iid = _indicar(services, evidencia={
        "licoes": [lid], "videos": ["abcdefghijk"],
        "dado_canal": {"video_id": "zzzzzzzzzzz", "medida": "views", "periodo": "d7", "amostra": 3, "valor": 9}})
    r = client.get(BASE + "/indicacoes")
    assert r.status_code == 200
    item = _por_id(r)[iid]
    assert item["evidencia"]["licoes"] == [{"id": lid, "texto": "Gancho curto vence"}]
    assert item["evidencia"]["videos"] == [{"video_id": "abcdefghijk", "titulo": "Vídeo Estudado"}]
    assert item["evidencia"]["dado_canal"]["video_titulo"] == "Vídeo do Canal"
    assert item["livros"] == ["Livro Um"] and item["agente"] == "estudos"
    assert r.json()["abertas"] == 1


def test_lista_mostra_a_trava_da_aberta(client, services):
    db = services.commands.db
    with db.transaction(immediate=True) as conn:
        _, run = ControlPlaneService.enfileirar(
            conn, tema="t", tese=None, priority=50,
            config_snapshot={"variedade": {"eixo": "outro", "autores": {}}},
            workflow_version=1, git_commit="x", canal_id=CANAL)
        conn.execute("UPDATE runs SET status='completed', created_at=? WHERE id=?",
                     ((AGORA_REAL - timedelta(days=1)).isoformat(), run.id))
    FamiliasRepository(db).gravar(CANAL, {run.id: "trabalho"})
    travada = _indicar(services, tema="Travada", familia="trabalho")
    livre = _indicar(services, tema="Livre")
    fechada = _indicar(services, tema="Fechada", familia="trabalho")
    IndicacoesRepository(db).fechar(CANAL, fechada, "reprovada", codigo="nao_sustentado", motivo=None,
                                    agora=AGORA_REAL)
    itens = _por_id(client.get(BASE + "/indicacoes"))
    assert itens[travada]["trava"]["codigo"] == "familia_repetida"
    assert itens[livre]["trava"] is None
    assert itens[fechada]["trava"] is None and itens[fechada]["estado"] == "reprovada"


def test_lista_filtra_por_estado_e_vence_as_antigas(client, services):
    velha = _indicar(services, tema="Velha", dias=31)
    nova = _indicar(services, tema="Nova")
    todas = _por_id(client.get(BASE + "/indicacoes"))
    assert todas[velha]["estado"] == "vencida" and todas[nova]["estado"] == "aberta"
    abertas = client.get(BASE + "/indicacoes?estado=aberta").json()
    assert [i["id"] for i in abertas["indicacoes"]] == [nova] and abertas["abertas"] == 1
    assert [i["id"] for i in client.get(BASE + "/indicacoes?estado=vencida").json()["indicacoes"]] == [velha]
    assert client.get(BASE + "/indicacoes?estado=xis").status_code == 422
    assert client.get(BASE + "/indicacoes?limite=0").status_code == 422


def test_descartar_grava_evento_com_a_conta(client, services):
    iid = _indicar(services)
    r = client.post(f"{BASE}/indicacoes/{iid}/descartar", json={"motivo": "não quero"})
    assert r.status_code == 200
    assert r.json()["estado"] == "descartada" and r.json()["decidida_por"] == "pessoa"
    assert r.json()["motivo"] == "não quero"
    ev = [e for e in client.get(BASE + "/eventos").json()["eventos"] if e["acao"] == "indicacao_descartada"]
    assert len(ev) == 1 and ev[0]["conta_id"] == "pessoa" and iid in json.dumps(ev[0])


def test_descartar_nao_aberta_409_e_desconhecida_404(client, services):
    iid = _indicar(services)
    assert client.post(f"{BASE}/indicacoes/{iid}/descartar").status_code == 200
    r = client.post(f"{BASE}/indicacoes/{iid}/descartar")
    assert r.status_code == 409 and _codigo(r) == "indicacao_nao_aberta"
    r = client.post(f"{BASE}/indicacoes/naoexiste/descartar")
    assert r.status_code == 404 and _codigo(r) == "indicacao_desconhecida"
    outro = _indicar(services, tema="Outro", canal="UC2")
    r = client.post(f"{BASE}/indicacoes/{outro}/descartar")
    assert r.status_code == 404 and _codigo(r) == "indicacao_desconhecida"


def test_lista_usada_traz_a_run(client, services):
    iid = _indicar(services)
    run_id = _run(services, snapshot={MARCA_MENTE: {"sessao_id": None}})
    with services.commands.db.transaction(immediate=True) as conn:
        assert IndicacoesRepository.marcar_usada(conn, CANAL, iid, run_id, AGORA_REAL)
    item = _por_id(client.get(BASE + "/indicacoes?estado=usada"))[iid]
    assert item["estado"] == "usada" and item["trava"] is None
    assert item["run"] == {"id": run_id, "titulo": "t"}


def _sessao_pedido(services, sid, estado):
    with services.commands.db.transaction(immediate=True) as c:
        c.execute("INSERT INTO mente_canal_sessoes (id, canal_id, tipo, estado, modelo, iniciada_em) "
                  "VALUES (?, ?, 'pedido_video', ?, 'm', 'x')", (sid, CANAL, estado))


def _indicacao_do_pedido(services, sid, tema):
    return IndicacoesRepository(services.commands.db).criar(
        CANAL, origem="criador", tema=tema, evidencia={"pedido": tema}, verificacao=None, novidade=None,
        eixo=None, familia=None, sessao_id=sid, agente="pedido_video", pedido_sessao_id=sid, agora=AGORA_REAL)


def test_lista_marca_o_pedido_em_andamento_sem_trava_e_fora_das_abertas(client, services):
    _sessao_pedido(services, "pf", "na_fila")
    _sessao_pedido(services, "pa", "em_andamento")
    na_fila = _indicacao_do_pedido(services, "pf", "Pedido na fila")
    rodando = _indicacao_do_pedido(services, "pa", "Pedido rodando")
    livre = _indicar(services, tema="Livre")
    r = client.get(BASE + "/indicacoes")
    itens = _por_id(r)
    assert itens[na_fila]["pedido_em_andamento"] is True and itens[rodando]["pedido_em_andamento"] is True
    # Nunca verificada: sem trava falsa de autor.
    assert itens[na_fila]["trava"] is None and itens[rodando]["trava"] is None
    assert itens[livre]["pedido_em_andamento"] is False
    assert r.json()["abertas"] == 1


def test_lista_com_passagem_ilegivel_nao_quebra(client, services):
    iid = _indicar(services, tema="Ilegível")
    db = services.commands.db
    with db.connection() as conn:
        verificacao = json.loads(conn.execute(
            "SELECT verificacao_json FROM mente_canal_indicacoes WHERE id=?", (iid,)).fetchone()[0])
    verificacao["passagens"] = [*verificacao["passagens"], {"path": "ruim"}, 7]
    with db.transaction(immediate=True) as c:
        c.execute("UPDATE mente_canal_indicacoes SET verificacao_json=? WHERE id=?",
                  (json.dumps(verificacao), iid))
    r = client.get(BASE + "/indicacoes")
    assert r.status_code == 200 and _por_id(r)[iid]["trava"] is None


def test_lista_diz_quando_a_reprovada_e_do_mesmo_assunto(client, services):
    mesmo = _indicar(services, tema="Mesmo", novidade={
        "julgada": True, "motivo": "repete", "mesmo_assunto_de": "yt:zzzzzzzzzzz", "julgada_em": None})
    novo = _indicar(services, tema="Novo", novidade={
        "julgada": True, "motivo": "novo", "mesmo_assunto_de": None, "julgada_em": None})
    itens = _por_id(client.get(BASE + "/indicacoes"))
    assert itens[mesmo]["novidade"]["mesmo_assunto"] is True
    assert itens[novo]["novidade"]["mesmo_assunto"] is False


# --- Agenda de publicação ------------------------------------------------------------------


class _AgendaFalsa:
    def __init__(self) -> None:
        self.acordou = 0

    def acordar(self) -> None:
        self.acordou += 1


def _ativa(services, *, pausada=False):
    from forge.repositories.mente_canal import MenteRepository

    repo = MenteRepository(services.commands.db)
    repo.ativar(CANAL, "pessoa")
    if pausada:
        repo.pausar(CANAL, "pessoa")


def _liberada(services, minutos):
    """Run da Mente concluída, com embalagem e fluxo aprovado: candidata da Agenda."""
    import json

    from forge.domain.fluxo_geracao import versao_fluxo

    run_id = _run(services, snapshot={MARCA_MENTE: {"sessao_id": "s1"}})
    video = services.settings.studio_runs_dir / run_id / "video"
    video.mkdir(parents=True)
    (video / "embalagem.json").write_text(json.dumps({
        "titulos": [{"texto": f"Título {run_id[-4:]}", "angulo": "pergunta"}],
        "thumbnail": {"texto": "x", "prompt": "y"}, "descricao": "d", "tags": ["a"],
        "comentario_fixado": "?",
    }), encoding="utf-8")
    with services.commands.db.transaction(immediate=True) as conn:
        conn.execute("UPDATE runs SET created_at=? WHERE id=?",
                     ((_agora() - timedelta(days=1) + timedelta(minutes=minutos)).isoformat(), run_id))
        conn.execute(
            "INSERT OR REPLACE INTO mente_canal_fluxo_versoes (canal_id, fluxo_id, versao, estado, origem, "
            "criada_em) VALUES (?, 'padrao', ?, 'aprovado', 'embutido', 'x')", (CANAL, versao_fluxo(None)))
    return run_id


def _eventos_da_mente(services, acao):
    with services.commands.db.connection() as conn:
        return conn.execute("SELECT * FROM mente_canal_eventos WHERE acao=?", (acao,)).fetchall()


def test_agenda_previa_antes_de_ligar(client, services):
    _ativa(services)
    ids = [_liberada(services, 0), _liberada(services, 1)]
    r = client.get(BASE + "/agenda")
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["ligada"] is False
    assert [i["run_id"] for i in corpo["itens"]] == ids
    dias = []
    for item in corpo["itens"]:
        local = datetime.fromisoformat(item["publicar_em"]).astimezone(
            __import__("zoneinfo").ZoneInfo(services.settings.mente_canal_fuso))
        assert local.hour == 18
        dias.append(local.date())
    assert dias[1] - dias[0] == timedelta(days=1)
    for run_id in ids:  # nada publicado
        assert not (services.settings.studio_runs_dir / run_id / "video" / "publicacao.json").exists()


def test_ligar_grava_evento_e_acorda(client, services):
    _ativa(services)
    ids = [_liberada(services, 0), _liberada(services, 1)]
    falsa = _AgendaFalsa()
    client.app.state.agenda_publicacao = falsa
    r = client.put(BASE + "/agenda", json={"ligada": True})
    assert r.status_code == 200, r.text
    assert r.json()["ligada"] is True
    assert falsa.acordou == 1
    [evento] = _eventos_da_mente(services, "agenda_ligada")
    assert evento["conta_id"] == "pessoa"
    import json
    assert json.loads(evento["detalhe"]) == {"previa": ids}
    for run_id in ids:
        assert not (services.settings.studio_runs_dir / run_id / "video" / "publicacao.json").exists()


def test_ligar_sem_mente_404(client):
    r = client.put(BASE + "/agenda", json={"ligada": True})
    assert r.status_code == 404


def test_desligar_sem_mente_404(client):
    assert client.put(BASE + "/agenda", json={"ligada": False}).status_code == 404


def test_desligar_nao_depende_do_plano(client, services, monkeypatch):
    from forge.repositories.mente_canal import MenteRepository
    from forge.services.mente_canal_agenda import AgendaMente

    _ativa(services)
    _liberada(services, 0)
    client.app.state.agenda_publicacao = _AgendaFalsa()
    assert client.put(BASE + "/agenda", json={"ligada": True}).status_code == 200

    def quebrado(self):
        raise RuntimeError("plano quebrado")

    monkeypatch.setattr(AgendaMente, "plano", quebrado)
    r = client.put(BASE + "/agenda", json={"ligada": False})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["ligada"] is False and corpo["itens"] == [] and corpo["pendencias"] == []
    assert MenteRepository(services.commands.db).estado(CANAL).agenda_ligada is False
    assert len(_eventos_da_mente(services, "agenda_desligada")) == 1


def test_ligar_corpo_invalido_422(client, services):
    _ativa(services)
    assert client.put(BASE + "/agenda", json={"ligada": "sim"}).status_code == 422
    assert client.put(BASE + "/agenda", json={"ligada": True, "extra": 1}).status_code == 422


def test_agenda_pausada_mostra_suspensa(client, services):
    _ativa(services, pausada=True)
    client.app.state.agenda_publicacao = _AgendaFalsa()
    assert client.put(BASE + "/agenda", json={"ligada": True}).status_code == 200
    corpo = client.get(BASE + "/agenda").json()
    assert corpo["suspensa"] == "pausada"
    assert corpo["ligada"] is True


def test_estado_traz_pendencias_da_agenda(client, services):
    from forge.repositories.mente_canal_agenda import AgendaRepository

    _ativa(services)
    run_id = _liberada(services, 0)
    quando = _agora()
    AgendaRepository(services.commands.db).registrar_tentativa(
        CANAL, run_id, titulo="Meu título", publicar_em=quando + timedelta(days=1), quando=quando,
        codigo="reconectar", mensagem="Reconecte o canal.")
    client.app.state.agenda_publicacao = _AgendaFalsa()
    client.put(BASE + "/agenda", json={"ligada": True})
    agenda = client.get(BASE).json()["agenda"]
    assert agenda["ligada"] is True
    [p] = agenda["pendencias"]
    assert p["run_id"] == run_id and p["titulo"] == "Meu título"
    assert p["codigo"] == "reconectar" and p["mensagem"] == "Reconecte o canal."
    assert p["proxima_em"]
    # Publicada à mão: a run deixa de ser candidata e a pendência some.
    gravar_modelo(services.settings.studio_runs_dir / run_id / "video" / "publicacao.json", EstadoPublicacao(
        etapa="concluida", titulo="x", video_id="v9", canal_id=CANAL,
        publicar_em=(_agora() + timedelta(hours=30)).strftime("%Y-%m-%dT%H:%M:%SZ")))
    assert client.get(BASE).json()["agenda"]["pendencias"] == []


def _pendencia_reconectar(services):
    from forge.repositories.mente_canal_agenda import AgendaRepository

    run_id = _liberada(services, 0)
    quando = _agora()
    AgendaRepository(services.commands.db).registrar_tentativa(
        CANAL, run_id, titulo="Meu título", publicar_em=quando + timedelta(days=1), quando=quando,
        codigo="reconectar", mensagem="Reconecte o canal.")
    return run_id


def test_suspensa_nao_promete_proxima_tentativa(client, services):
    from forge.repositories.mente_canal import MenteRepository

    _ativa(services)
    run_id = _pendencia_reconectar(services)
    client.app.state.agenda_publicacao = _AgendaFalsa()
    client.put(BASE + "/agenda", json={"ligada": True})
    MenteRepository(services.commands.db).pausar(CANAL, "pessoa")
    for agenda in (client.get(BASE).json()["agenda"], client.get(BASE + "/agenda").json()):
        assert agenda["suspensa"] == "pausada"
        [p] = agenda["pendencias"]
        assert p["run_id"] == run_id and p["codigo"] == "reconectar"
        assert p["proxima_em"] is None


def test_sem_agendador_agenda_suspensa(client, services):
    _ativa(services)
    _pendencia_reconectar(services)
    client.app.state.agenda_publicacao = _AgendaFalsa()
    client.put(BASE + "/agenda", json={"ligada": True})
    client.app.state.services.settings.mente_canal_agendador = False
    for agenda in (client.get(BASE).json()["agenda"], client.get(BASE + "/agenda").json()):
        assert agenda["suspensa"] == "sem_agendador"
        assert agenda["ligada"] is True
        assert [p["proxima_em"] for p in agenda["pendencias"]] == [None]


def test_estado_sem_mente_agenda_inativa(client):
    assert client.get(BASE).json()["agenda"] == {"ligada": False, "suspensa": "inativa", "pendencias": []}
