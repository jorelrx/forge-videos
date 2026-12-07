"""Rotas da Mente do canal, pelo app real, com modelo roteirizado e leitores falsos."""
from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from agents.modelo_roteirizado import ModeloRoteirizado
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from forge.domain.mente_canal import Uso
from forge.domain.mente_canal_agentes import AGENTES
from forge.repositories.mente_canal import MenteRepository
from forge.services.mente_canal_ferramentas import LeitoresMente

from .conftest import autenticar

CANAL = "UC1"
BASE = f"/api/canais/{CANAL}/mente"

RELATORIO = {
    "resumo": "O canal cresceu.",
    "achados": [{"titulo": "A", "evidencia": "e", "confianca": "alta", "amostra": 1}],
}


def _leitores() -> LeitoresMente:
    return LeitoresMente(
        conexao=lambda: "ok",
        resumo_canal=lambda inicio, fim: {"views": 10},
        listar_videos=lambda ordem, limite: {"videos": []},
        detalhe_video=lambda video_id, inicio, fim: {"video": {"video_id": video_id}},
        listar_execucoes=lambda limite: [],
        publicacoes=lambda: [],
        fluxos=lambda: [],
        board=lambda: {"posicionamento": "", "pauta": None, "ideias": [], "aprovacoes": []},
    )


def _chamada(nome, args=None, cid="c1"):
    return {"name": nome, "args": args or {}, "id": cid, "type": "tool_call"}


def _roteirizar(client, respostas):
    modelo = ModeloRoteirizado(respostas=respostas)
    client.app.state.modelo_mente = modelo
    client.app.state.leitores_mente = _leitores()
    return modelo


def _ciclo_ok():
    return [
        AIMessage(content="", tool_calls=[_chamada("resumo_canal")]),
        AIMessage(content="", tool_calls=[_chamada("emitir_relatorio", RELATORIO, "c2")]),
        AIMessage(content="feito"),
    ]


def _codigo(resposta):
    return resposta.json()["error"]["code"]


def test_estado_inicial_desligada(client):
    r = client.get(BASE)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["ativa"] is False
    assert corpo["pausada"] is False
    assert corpo["dono"] is None
    assert corpo["proximo_ciclo"] is None
    assert corpo["custo_hoje_usd"] == 0
    assert corpo["sessao_em_andamento"] is None
    assert corpo["ultimo_relatorio"] is None
    assert corpo["limite_dia_usd"] == 5.0
    assert corpo["modelo"] == "claude-sonnet-5-5"
    assert corpo["fila"] == {"rodando": None, "na_fila": []}


def test_estado_sobrevive_a_falha_do_video_recente(client, monkeypatch):
    import sqlite3

    def estoura(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr("forge.api.routes.mente_canal.video_recente", estoura)
    r = client.get(BASE)
    assert r.status_code == 200, r.text
    assert r.json()["video_recente"] is None


def test_estado_diz_a_conexao_atual_do_dono(client, tmp_path):
    import json

    from forge.services.youtube_auth import ESCOPOS_CANAL
    assert client.get(BASE).json()["conexao_dono"] is None  # desligada: sem dono
    client.post(BASE + "/ativar")
    # Vínculo sem credencial (ciclo falharia com `reconectar`).
    assert client.get(BASE).json()["conexao_dono"] == "reconectar"
    token = tmp_path / "token.json"
    token.write_text(json.dumps({"cliente": "studio", "tokens": {
        "access_token": "a", "refresh_token": "r"}}), encoding="utf-8")
    with client.app.state.services.commands.db.transaction() as conn:
        conn.execute("UPDATE acesso_canais SET credencial=?, escopos=? WHERE canal_id=?",
                     (str(token), " ".join(ESCOPOS_CANAL), CANAL))
    # Reconectado: o aviso de uma falha de conexão anterior deixa de valer.
    assert client.get(BASE).json()["conexao_dono"] == "ok"


def test_ativar_e_rodar_o_analista_grava_sessao(client):
    _roteirizar(client, _ciclo_ok())
    ativada = client.post(BASE + "/ativar")
    assert ativada.status_code == 200, ativada.text
    assert ativada.json()["ativa"] is True
    assert ativada.json()["dono"] == "pessoa"
    assert ativada.json()["proximo_ciclo"] is not None

    r = client.post(BASE + "/agentes/analista/rodar")
    assert r.status_code == 202, r.text
    sid = r.json()["sessao_id"]

    sessao = client.get(f"{BASE}/sessoes/{sid}").json()
    assert sessao["estado"] == "concluida"
    assert sessao["tipo"] == "analista"
    assert [p["ferramenta"] for p in sessao["passos"]] == ["resumo_canal", "emitir_relatorio"]
    assert [m["papel"] for m in sessao["mensagens"]] == ["mente"]

    estado = client.get(BASE).json()
    assert estado["sessao_em_andamento"] is None
    assert estado["ultimo_relatorio"]["sessao_id"] == sid
    assert estado["ultimo_relatorio"]["relatorio"]["resumo"] == "O canal cresceu."

    lista = client.get(BASE + "/sessoes").json()
    assert [s["id"] for s in lista["sessoes"]] == [sid]
    assert lista["proximo"] is None


def test_ciclo_com_mente_inativa_409(client):
    r = client.post(BASE + "/ciclos")
    assert r.status_code == 409
    assert _codigo(r) == "mente_inativa"
    r = client.post(BASE + "/conversas", json={"pergunta": "Oi?"})
    assert r.status_code == 409
    assert _codigo(r) == "mente_inativa"


def test_ciclo_pausada_409(client):
    client.post(BASE + "/ativar")
    pausada = client.post(BASE + "/pausar")
    assert pausada.status_code == 200
    assert pausada.json()["pausada"] is True
    assert pausada.json()["proximo_ciclo"] is None
    for caminho in ("/ciclos", "/agentes/analista/rodar"):
        r = client.post(BASE + caminho)
        assert r.status_code == 409
        assert _codigo(r) == "mente_pausada"
    retomada = client.post(BASE + "/retomar")
    assert retomada.json()["pausada"] is False


def test_pausar_e_retomar_sem_mente_404(client):
    assert client.post(BASE + "/pausar").status_code == 404
    assert client.post(BASE + "/retomar").status_code == 404


def test_pedidos_com_sessao_em_andamento_entram_na_fila(client, services):
    client.post(BASE + "/ativar")
    repo = MenteRepository(services.commands.db)
    sid = repo.abrir_sessao(CANAL, "ciclo_diario", None, "claude-sonnet-5-5")
    rodando = {"id": sid, "tipo": "ciclo_diario"}
    r = client.post(BASE + "/agentes/analista/rodar")
    assert r.status_code == 202, r.text
    ciclo = r.json()["sessao_id"]
    assert r.json() == {"sessao_id": ciclo, "estado": "na_fila", "posicao": 1, "rodando": rodando,
                        "existente": False}
    r = client.post(BASE + "/conversas", json={"pergunta": "Oi?"})
    assert r.status_code == 202, r.text
    conversa = r.json()["sessao_id"]
    # A conversa do criador passa à frente do ciclo.
    assert r.json() == {"sessao_id": conversa, "estado": "na_fila", "posicao": 1, "rodando": rodando}
    r = client.post(BASE + "/pedidos-video", json={"tema": "Tema"})
    assert r.status_code == 202, r.text
    pedido = r.json()["sessao_id"]
    assert r.json() == {"sessao_id": pedido, "estado": "na_fila", "posicao": 2, "rodando": rodando}
    estado = client.get(BASE).json()
    assert estado["sessao_em_andamento"] == rodando
    assert estado["fila"] == {"rodando": rodando, "na_fila": [
        {"id": conversa, "tipo": "conversa", "posicao": 1},
        {"id": pedido, "tipo": "pedido_video", "posicao": 2},
        {"id": ciclo, "tipo": "analista", "posicao": 3},
    ]}


class _FilaFalsa:
    def __init__(self) -> None:
        self.acordados: list[str] = []

    def acordar(self, canal: str) -> None:
        self.acordados.append(canal)


def test_rota_acorda_o_executor_quando_existe(client):
    modelo = _roteirizar(client, [])
    fila = _FilaFalsa()
    client.app.state.fila_mente = fila
    client.post(BASE + "/ativar")
    ids = []
    for caminho, corpo in [
        ("/agentes/produtor/rodar", None), ("/pedidos-video", {"tema": None}),
        ("/conversas", {"pergunta": "Oi?"}),
    ]:
        r = client.post(BASE + caminho, json=corpo)
        assert r.status_code == 202, r.text
        ids.append(r.json()["sessao_id"])
    conversa = ids[-1]
    r = client.post(f"{BASE}/conversas/{conversa}", json={"pergunta": "E mais?"})
    assert r.status_code == 202, r.text
    assert r.json()["sessao_id"] == conversa
    assert fila.acordados == [CANAL] * 4
    # Ninguém rodou na requisição: quem roda é o executor.
    assert modelo.recebidas == []
    for sid in ids:
        assert client.get(f"{BASE}/sessoes/{sid}").json()["estado"] == "na_fila"


def test_detalhe_da_sessao_na_fila_traz_posicao(client, services):
    client.post(BASE + "/ativar")
    repo = MenteRepository(services.commands.db)
    sid = repo.abrir_sessao(CANAL, "conversa", "pessoa", "claude-sonnet-5-5")
    rodando = {"id": sid, "tipo": "conversa"}
    ciclo = client.post(BASE + "/agentes/analista/rodar").json()["sessao_id"]
    conversa = client.post(BASE + "/conversas", json={"pergunta": "Oi?"}).json()["sessao_id"]
    assert client.get(f"{BASE}/sessoes/{conversa}").json()["fila"] == {"posicao": 1, "rodando": rodando}
    assert client.get(f"{BASE}/sessoes/{ciclo}").json()["fila"] == {"posicao": 2, "rodando": rodando}
    assert client.get(f"{BASE}/sessoes/{sid}").json()["fila"] is None
    # A conversa ainda rodando não recebe outra pergunta: o painel já trava o envio.
    r = client.post(f"{BASE}/conversas/{sid}", json={"pergunta": "Oi?"})
    assert r.status_code == 409 and _codigo(r) == "mente_ocupada"


def test_conversa_continua_na_mesma_sessao(client):
    modelo = _roteirizar(client, [AIMessage(content="Resposta 1"), AIMessage(content="Resposta 2")])
    client.post(BASE + "/ativar")
    r = client.post(BASE + "/conversas", json={"pergunta": "Pergunta 1"})
    assert r.status_code == 202, r.text
    sid = r.json()["sessao_id"]
    r = client.post(f"{BASE}/conversas/{sid}", json={"pergunta": "Pergunta 2"})
    assert r.status_code == 202, r.text
    assert r.json()["sessao_id"] == sid

    sessao = client.get(f"{BASE}/sessoes/{sid}").json()
    assert sessao["tipo"] == "conversa"
    assert sessao["estado"] == "concluida"
    assert [(m["papel"], m["texto"]) for m in sessao["mensagens"]] == [
        ("criador", "Pergunta 1"), ("mente", "Resposta 1"),
        ("criador", "Pergunta 2"), ("mente", "Resposta 2"),
    ]
    assert len(modelo.recebidas) == 2
    assert client.get(BASE + "/sessoes", params={"tipo": "conversa"}).json()["sessoes"][0]["id"] == sid
    assert client.get(BASE + "/sessoes", params={"tipo": "analista"}).json()["sessoes"] == []
    # Tipo legado continua filtrável no Histórico.
    assert client.get(BASE + "/sessoes", params={"tipo": "ciclo_manual"}).json()["sessoes"] == []


def test_conversa_valida_pergunta_e_sessao(client, services):
    client.post(BASE + "/ativar")
    assert client.post(BASE + "/conversas", json={"pergunta": ""}).status_code == 422
    assert client.post(BASE + "/conversas", json={"pergunta": "x" * 4001}).status_code == 422
    assert client.post(f"{BASE}/conversas/nada", json={"pergunta": "Oi?"}).status_code == 404
    repo = MenteRepository(services.commands.db)
    ciclo = repo.abrir_sessao(CANAL, "ciclo_manual", "pessoa", "claude-sonnet-5-5")
    assert client.post(f"{BASE}/conversas/{ciclo}", json={"pergunta": "Oi?"}).status_code == 404


def test_modelo_mal_configurado_409(client):
    client.post(BASE + "/ativar")
    settings = client.app.state.services.settings
    settings.mente_canal_provider = "openai"
    settings.mente_canal_model = None
    assert client.get(BASE).json()["modelo"] is None
    for caminho in ("/ciclos", "/agentes/produtor/rodar"):
        r = client.post(BASE + caminho)
        assert r.status_code == 409
        assert _codigo(r) == "configuracao"
    r = client.post(BASE + "/conversas", json={"pergunta": "Oi?"})
    assert r.status_code == 409
    assert _codigo(r) == "configuracao"


def test_sessoes_paginam(client, services):
    client.post(BASE + "/ativar")
    repo = MenteRepository(services.commands.db)
    ids = []
    for _ in range(3):
        sid = repo.abrir_sessao(CANAL, "ciclo_manual", "pessoa", "m")
        repo.fechar_sessao(sid, "concluida", Uso())
        ids.append(sid)
    primeira = client.get(BASE + "/sessoes", params={"limite": 2}).json()
    assert [s["id"] for s in primeira["sessoes"]] == ids[::-1][:2]
    assert primeira["proximo"] is not None
    segunda = client.get(BASE + "/sessoes", params={"limite": 2, "antes": primeira["proximo"]}).json()
    assert [s["id"] for s in segunda["sessoes"]] == [ids[0]]
    assert segunda["proximo"] is None
    assert client.get(BASE + "/sessoes", params={"limite": 0}).status_code == 422
    assert client.get(BASE + "/sessoes", params={"limite": 101}).status_code == 422


def test_canal_sem_acesso_recusado(client):
    fora = "/api/canais/UC9/mente"
    insights = client.get("/api/canais/UC9/resumo")
    assert insights.status_code == 404
    for metodo, caminho in [
        ("get", ""), ("post", "/ativar"), ("post", "/pausar"), ("post", "/retomar"),
        ("post", "/ciclos"), ("get", "/sessoes"), ("get", "/sessoes/x"), ("get", "/eventos"),
        ("post", "/agentes/produtor/rodar"),
    ]:
        r = getattr(client, metodo)(fora + caminho)
        assert r.status_code == insights.status_code, (metodo, caminho, r.text)
    r = client.post(fora + "/conversas", json={"pergunta": "Oi?"})
    assert r.status_code == insights.status_code
    r = client.put(fora + "/agentes/produtor", json={"ligado": False})
    assert r.status_code == insights.status_code


def test_sessao_de_outro_canal_404(client, services):
    autenticar(client, services, canais=("UC1", "UC2"))
    repo = MenteRepository(services.commands.db)
    repo.ativar("UC2", "pessoa")
    sid = repo.abrir_sessao("UC2", "ciclo_manual", "pessoa", "m")
    assert client.get(f"/api/canais/UC2/mente/sessoes/{sid}").status_code == 200
    assert client.get(f"{BASE}/sessoes/{sid}").status_code == 404
    assert client.post(f"{BASE}/conversas/{sid}", json={"pergunta": "Oi?"}).status_code == 404


def test_orfa_liberada_na_subida(services, api_factory):
    repo = MenteRepository(services.commands.db)
    repo.ativar(CANAL, "pessoa")
    sid = repo.abrir_sessao(CANAL, "ciclo_diario", None, "m")
    client = autenticar(TestClient(api_factory(services)), services)
    sessao = client.get(f"{BASE}/sessoes/{sid}").json()
    assert sessao["estado"] == "falhou"
    assert sessao["erro_codigo"] == "interrompida"
    _roteirizar(client, _ciclo_ok())
    assert client.post(BASE + "/agentes/analista/rodar").status_code == 202


def test_post_sem_origem_403(client):
    del client.headers["Origin"]
    assert client.post(BASE + "/ativar").status_code == 403
    assert client.get(BASE).json()["ativa"] is False


def test_eventos_registram_quem_pausou(client):
    client.post(BASE + "/ativar")
    client.post(BASE + "/pausar")
    eventos = client.get(BASE + "/eventos").json()["eventos"]
    assert eventos[0]["conta_id"] == "pessoa"
    assert eventos[0]["acao"] == "pausar"
    assert eventos[1]["acao"] == "ativar"
    assert "criado_em" in eventos[0]


def test_modelo_sem_preco_409_configuracao(client):
    client.post(BASE + "/ativar")
    settings = client.app.state.services.settings
    settings.mente_canal_provider = "openai"
    settings.mente_canal_model = "gpt-x"
    settings.openai_api_key = "k-teste"
    for caminho, corpo in [
        ("/ciclos", None), ("/agentes/analista/rodar", None), ("/conversas", {"pergunta": "Oi?"}),
    ]:
        r = client.post(BASE + caminho, json=corpo)
        assert r.status_code == 409, r.text
        assert _codigo(r) == "configuracao"
        assert "FORGE_MENTE_CANAL_PRECO_ENTRADA_USD_MTOK" in r.json()["error"]["message"]
    assert client.get(BASE).json()["sessao_em_andamento"] is None


def test_estado_com_sessao_em_andamento_nao_carrega_mensagens_nem_passos(
    client, services, monkeypatch
):
    client.post(BASE + "/ativar")
    repo = MenteRepository(services.commands.db)
    sid = repo.abrir_sessao(CANAL, "conversa", "pessoa", "claude-sonnet-5-5")
    repo.adicionar_mensagem(sid, "criador", "Oi?")

    def proibido(self, sessao_id):
        raise AssertionError("o estado não deve ler mensagens nem passos")

    monkeypatch.setattr(MenteRepository, "mensagens", proibido)
    monkeypatch.setattr(MenteRepository, "passos", proibido)
    r = client.get(BASE)
    assert r.status_code == 200, r.text
    assert r.json()["sessao_em_andamento"] == {"id": sid, "tipo": "conversa"}


def test_sem_agendador_nao_promete_proximo_ciclo(client):
    client.app.state.services.settings.mente_canal_agendador = False
    ativada = client.post(BASE + "/ativar")
    assert ativada.status_code == 200, ativada.text
    assert ativada.json()["ativa"] is True
    assert ativada.json()["proximo_ciclo"] is None
    assert client.get(BASE).json()["proximo_ciclo"] is None


# --- pedido de vídeo -------------------------------------------------------
def test_pedido_de_video_202_roda_e_filtra_por_tipo(client):
    _roteirizar(client, [AIMessage(content="O acervo não sustenta.")])
    client.post(BASE + "/ativar")
    r = client.post(BASE + "/pedidos-video", json={"tema": "  Buracos negros  "})
    assert r.status_code == 202, r.text
    sid = r.json()["sessao_id"]
    sessao = client.get(f"{BASE}/sessoes/{sid}").json()
    assert sessao["tipo"] == "pedido_video" and sessao["estado"] == "concluida"
    assert sessao["mensagens"][0]["texto"] == "Pedido de vídeo: Buracos negros"
    filtradas = client.get(BASE + "/sessoes", params={"tipo": "pedido_video"}).json()["sessoes"]
    assert [s["id"] for s in filtradas] == [sid]


def test_pedido_de_video_sem_corpo_de_tema_vale_tema_livre(client):
    _roteirizar(client, [AIMessage(content="ok")])
    client.post(BASE + "/ativar")
    for corpo in ({"tema": None}, {"tema": "   "}):
        r = client.post(BASE + "/pedidos-video", json=corpo)
        assert r.status_code == 202, r.text
        sessao = client.get(f"{BASE}/sessoes/{r.json()['sessao_id']}").json()
        assert sessao["mensagens"][0]["texto"] == "Pedido de vídeo, tema livre"
        _roteirizar(client, [AIMessage(content="ok")])


def test_pedido_de_video_tema_longo_422(client):
    client.post(BASE + "/ativar")
    assert client.post(BASE + "/pedidos-video", json={"tema": "x" * 501}).status_code == 422
    assert client.post(BASE + "/pedidos-video", json={"tema": "x" * 500}).status_code in (202, 409)


def test_pedido_de_video_recusas_409(client, services):
    r = client.post(BASE + "/pedidos-video", json={"tema": None})
    assert r.status_code == 409 and _codigo(r) == "mente_inativa"
    client.post(BASE + "/ativar")
    client.post(BASE + "/pausar")
    r = client.post(BASE + "/pedidos-video", json={"tema": None})
    assert r.status_code == 409 and _codigo(r) == "mente_pausada"
    client.post(BASE + "/retomar")
    MenteRepository(services.commands.db).abrir_sessao(CANAL, "ciclo_diario", None, "claude-sonnet-5-5")
    r = client.post(BASE + "/pedidos-video", json={"tema": None})
    assert r.status_code == 202 and r.json()["estado"] == "na_fila"


def test_pedido_de_video_canal_sem_acesso_404(client, services):
    insights = client.get("/api/canais/UC9/resumo")
    r = client.post("/api/canais/UC9/mente/pedidos-video", json={"tema": None})
    assert r.status_code == insights.status_code == 404


# --- agentes: rodar agora, ligar e desligar, /ciclos -------------------------------

SEGUNDA = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)  # segunda, 09:00 em São Paulo
DOMINGO = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)


def _com_fila_falsa(client) -> _FilaFalsa:
    fila = _FilaFalsa()
    client.app.state.fila_mente = fila
    return fila


def _relogio(monkeypatch, agora: datetime) -> None:
    monkeypatch.setattr("forge.api.routes.mente_canal._agora", lambda: agora)


def test_rodar_agora_enfileira_o_agente(client, services):
    fila = _com_fila_falsa(client)
    client.post(BASE + "/ativar")
    r = client.post(BASE + "/agentes/produtor/rodar")
    assert r.status_code == 202, r.text
    corpo = r.json()
    assert corpo == {"sessao_id": corpo["sessao_id"], "estado": "na_fila", "posicao": 1, "rodando": None,
                     "existente": False}
    repo = MenteRepository(services.commands.db)
    linha = repo.sessao(CANAL, corpo["sessao_id"])
    assert (linha["tipo"], linha["prioridade"], linha["conta_id"]) == ("produtor", 1, "pessoa")
    assert fila.acordados == [CANAL]
    # "Rodar agora" não marca o dia: a marca é só do agendador.
    assert repo.agentes(CANAL)["produtor"]["ultimo_dia"] is None
    assert client.post(BASE + "/agentes/nenhum/rodar").status_code == 422


def test_rodar_agora_duas_vezes_devolve_a_mesma(client):
    fila = _com_fila_falsa(client)
    client.post(BASE + "/ativar")
    primeira = client.post(BASE + "/agentes/analista/rodar").json()
    segunda = client.post(BASE + "/agentes/analista/rodar")
    assert segunda.status_code == 202, segunda.text
    assert segunda.json()["sessao_id"] == primeira["sessao_id"]
    assert (primeira["existente"], segunda.json()["existente"]) == (False, True)
    assert [s["tipo"] for s in client.get(BASE).json()["fila"]["na_fila"]] == ["analista"]
    assert fila.acordados == [CANAL, CANAL]


def test_rodar_agora_pausada_409(client):
    r = client.post(BASE + "/agentes/produtor/rodar")
    assert r.status_code == 409 and _codigo(r) == "mente_inativa"
    client.post(BASE + "/ativar")
    client.post(BASE + "/pausar")
    r = client.post(BASE + "/agentes/produtor/rodar")
    assert r.status_code == 409 and _codigo(r) == "mente_pausada"
    client.post(BASE + "/retomar")
    settings = client.app.state.services.settings
    settings.mente_canal_provider = "openai"
    settings.mente_canal_model = None
    r = client.post(BASE + "/agentes/produtor/rodar")
    assert r.status_code == 409 and _codigo(r) == "configuracao"


def test_rodar_agora_com_agente_desligado_roda(client):
    _com_fila_falsa(client)
    client.post(BASE + "/ativar")
    assert client.put(BASE + "/agentes/estudos", json={"ligado": False}).status_code == 200
    r = client.post(BASE + "/agentes/estudos/rodar")
    assert r.status_code == 202, r.text
    assert r.json()["estado"] == "na_fila"
    assert client.get(f"{BASE}/sessoes/{r.json()['sessao_id']}").json()["tipo"] == "estudos"


def test_desligar_agente_grava_evento_e_some_do_agendamento(client, monkeypatch):
    _com_fila_falsa(client)
    _relogio(monkeypatch, SEGUNDA)
    assert client.put(BASE + "/agentes/shorts", json={"ligado": False}).status_code == 404  # sem Mente
    client.post(BASE + "/ativar")
    na_fila = client.post(BASE + "/agentes/shorts/rodar").json()["sessao_id"]
    r = client.put(BASE + "/agentes/shorts", json={"ligado": False})
    assert r.status_code == 200, r.text
    assert r.json()["agente"] == "shorts" and r.json()["ligado"] is False and r.json()["proximo"] is None
    # A rodada que estava na fila expira ao desligar.
    assert r.json()["rodada"]["sessao_id"] == na_fila
    assert r.json()["rodada"]["estado"] == "expirada"
    eventos = client.get(BASE + "/eventos").json()["eventos"]
    assert (eventos[0]["acao"], eventos[0]["detalhe"], eventos[0]["conta_id"]) == (
        "agente_desligado", "shorts", "pessoa")
    agentes = {a["agente"]: a for a in client.get(BASE).json()["agentes"]}
    assert agentes["shorts"]["proximo"] is None and agentes["produtor"]["proximo"] is not None
    # Desligado sai do /ciclos (e do agendador, que lê a mesma marca).
    tipos = [s["tipo"] for s in client.post(BASE + "/ciclos").json()["sessoes"]]
    assert "shorts" not in tipos
    ligado = client.put(BASE + "/agentes/shorts", json={"ligado": True})
    assert ligado.json()["ligado"] is True and ligado.json()["proximo"] is not None
    assert client.put(BASE + "/agentes/nenhum", json={"ligado": True}).status_code == 422
    assert client.put(BASE + "/agentes/shorts", json={}).status_code == 422


def test_ciclos_enfileira_os_agentes_do_dia(client, services, monkeypatch):
    fila = _com_fila_falsa(client)
    _relogio(monkeypatch, SEGUNDA)
    client.post(BASE + "/ativar")
    r = client.post(BASE + "/ciclos")
    assert r.status_code == 202, r.text
    corpo = r.json()
    tipos = [s["tipo"] for s in corpo["sessoes"]]
    assert tipos == ["produtor", "shorts", "estudos", "analista"]
    assert corpo["sessao_id"] == corpo["sessoes"][0]["sessao_id"]
    assert (corpo["estado"], corpo["posicao"], corpo["rodando"]) == ("na_fila", 1, None)
    assert [s["posicao"] for s in corpo["sessoes"]] == [1, 2, 3, 4]
    assert fila.acordados == [CANAL]
    repo = MenteRepository(services.commands.db)
    for s in corpo["sessoes"]:
        linha = repo.sessao(CANAL, s["sessao_id"])
        assert linha["enfileirada_em"] == SEGUNDA.isoformat(timespec="microseconds")
    # Como "Rodar agora": não marca o dia.
    assert all(m["ultimo_dia"] is None for m in repo.agentes(CANAL).values())
    # Repetido, devolve as mesmas sessões (índice único por agente).
    de_novo = client.post(BASE + "/ciclos").json()
    assert [s["sessao_id"] for s in de_novo["sessoes"]] == [s["sessao_id"] for s in corpo["sessoes"]]


def test_ciclos_no_domingo_inclui_o_experimentos(client, monkeypatch):
    _com_fila_falsa(client)
    _relogio(monkeypatch, DOMINGO)
    client.post(BASE + "/ativar")
    assert [s["tipo"] for s in client.post(BASE + "/ciclos").json()["sessoes"]] == list(AGENTES)


def test_ciclos_pausada_409_mesmo_sem_agente_ligado(client):
    _com_fila_falsa(client)
    client.post(BASE + "/ativar")
    for agente in AGENTES:
        client.put(f"{BASE}/agentes/{agente}", json={"ligado": False})
    vazio = client.post(BASE + "/ciclos")
    assert vazio.status_code == 202, vazio.text
    assert vazio.json()["sessao_id"] is None and vazio.json()["sessoes"] == []
    client.post(BASE + "/pausar")
    r = client.post(BASE + "/ciclos")
    assert r.status_code == 409 and _codigo(r) == "mente_pausada"


class _FilaQuebrada:
    def acordar(self, canal: str) -> None:
        raise RuntimeError("can't start new thread")


def test_falha_ao_acordar_a_fila_nao_vira_500(client, services):
    # A sessão já entrou na fila; a varredura de segurança do executor a acorda depois.
    client.app.state.fila_mente = _FilaQuebrada()
    client.post(BASE + "/ativar")
    r = client.post(BASE + "/agentes/produtor/rodar")
    assert r.status_code == 202, r.text
    sid = r.json()["sessao_id"]
    assert MenteRepository(services.commands.db).sessao(CANAL, sid)["estado"] == "na_fila"
    assert client.post(BASE + "/ciclos").status_code == 202


def test_ciclos_com_erro_no_meio_acorda_a_fila_do_que_entrou(client, services, monkeypatch):
    import forge.api.routes.mente_canal as rotas

    fila = _com_fila_falsa(client)
    _relogio(monkeypatch, SEGUNDA)
    client.post(BASE + "/ativar")
    original = rotas.enfileirar_agente

    def quebra_no_segundo(repo, settings, canal, agente, conta, **kw):
        if agente == "shorts":
            raise ValueError("sem preço")
        return original(repo, settings, canal, agente, conta, **kw)

    monkeypatch.setattr(rotas, "enfileirar_agente", quebra_no_segundo)
    r = client.post(BASE + "/ciclos")
    assert r.status_code == 409 and _codigo(r) == "configuracao"
    assert MenteRepository(services.commands.db).fila(CANAL)["na_fila"][0]["tipo"] == "produtor"
    assert fila.acordados == [CANAL]


def test_estado_traz_os_agentes_com_a_rodada_de_hoje(client, services, monkeypatch):
    from forge.domain.mente_canal import Uso

    _com_fila_falsa(client)
    corpo = client.get(BASE).json()
    assert [a["agente"] for a in corpo["agentes"]] == list(AGENTES)
    assert all(a["ligado"] and a["proximo"] is None and a["rodada"] is None for a in corpo["agentes"])

    client.post(BASE + "/ativar")
    repo = MenteRepository(services.commands.db)
    # Uma rodada do Produtor já fechada hoje (com o resultado) e uma do Analista na fila.
    agora = datetime.now(UTC)
    feita, _ = repo.enfileirar_sessao(CANAL, "produtor", None, "m", agora=agora)
    sp = ZoneInfo("America/Sao_Paulo")
    assert repo.iniciar_sessao(CANAL, feita, hoje=agora.astimezone(sp).date(), fuso=sp, agora=agora) == "iniciada"
    repo.adicionar_mensagem(feita, "mente", "Vídeo do dia gerado.")
    repo.fechar_sessao(feita, "concluida", Uso())
    analista = client.post(BASE + "/agentes/analista/rodar").json()["sessao_id"]
    corpo = client.get(BASE).json()
    agentes = {a["agente"]: a for a in corpo["agentes"]}
    assert [a["agente"] for a in corpo["agentes"]] == list(AGENTES)
    produtor = agentes["produtor"]["rodada"]
    assert produtor["sessao_id"] == feita and produtor["estado"] == "concluida"
    assert produtor["resultado"] == "Vídeo do dia gerado." and produtor["posicao"] is None
    assert produtor["terminada_em"] is not None and produtor["iniciada_em"] is not None
    assert set(produtor) == {"sessao_id", "estado", "iniciada_em", "terminada_em", "resultado",
                             "erro_codigo", "posicao"}
    assert agentes["analista"]["rodada"]["sessao_id"] == analista
    assert agentes["analista"]["rodada"]["posicao"] == 1
    assert agentes["shorts"]["rodada"] is None
    proximos = [a["proximo"] for a in corpo["agentes"] if a["proximo"]]
    assert corpo["proximo_ciclo"] == min(proximos, key=datetime.fromisoformat)


def test_estado_traz_a_rodada_mais_recente_do_mesmo_agente(client, services):
    from forge.domain.mente_canal import Uso

    _com_fila_falsa(client)
    client.post(BASE + "/ativar")
    repo = MenteRepository(services.commands.db)
    sp = ZoneInfo("America/Sao_Paulo")
    agora = datetime.now(UTC)
    primeira, _ = repo.enfileirar_sessao(CANAL, "analista", None, "m", agora=agora)
    assert repo.iniciar_sessao(CANAL, primeira, hoje=agora.astimezone(sp).date(), fuso=sp, agora=agora) == "iniciada"
    repo.fechar_sessao(primeira, "concluida", Uso())
    segunda = client.post(BASE + "/agentes/analista/rodar").json()["sessao_id"]
    rodada = {a["agente"]: a for a in client.get(BASE).json()["agentes"]}["analista"]["rodada"]
    assert (rodada["sessao_id"], rodada["estado"], rodada["posicao"]) == (segunda, "na_fila", 1)


def test_estado_traz_a_rodada_de_outro_dia_ainda_na_fila(client, services):
    from datetime import timedelta

    _com_fila_falsa(client)
    client.post(BASE + "/ativar")
    repo = MenteRepository(services.commands.db)
    ontem = datetime.now(UTC) - timedelta(days=2)
    sid, _ = repo.enfileirar_sessao(CANAL, "estudos", None, "m", agora=ontem)
    rodada = {a["agente"]: a for a in client.get(BASE).json()["agentes"]}["estudos"]["rodada"]
    assert (rodada["sessao_id"], rodada["estado"], rodada["posicao"]) == (sid, "na_fila", 1)


def test_estado_sem_agendador_nao_promete_proximo_de_agente(client):
    client.app.state.services.settings.mente_canal_agendador = False
    client.post(BASE + "/ativar")
    corpo = client.get(BASE).json()
    assert corpo["proximo_ciclo"] is None
    assert all(a["proximo"] is None for a in corpo["agentes"])
