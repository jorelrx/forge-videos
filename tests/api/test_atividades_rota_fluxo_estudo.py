"""Marcos de fluxo e de referência gravados pelas rotas do criador."""
from __future__ import annotations

from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.services.mente_canal_coleta import Coleta

CANAL = "UC1"
BASE = f"/api/canais/{CANAL}/mente"
REF = "UC" + "a" * 22


class ColetorFalso:
    def canal(self, *, canal_id=None, handle=None):
        return Coleta({"id": REF, "titulo": "Canal Ref", "handle": "ref"}, 1, [("channels", 1)])


def _linhas(services, prefixo):
    with services.commands.db.connection() as conn:
        return conn.execute(
            "SELECT * FROM atividades WHERE chave LIKE ? ORDER BY id", (prefixo + "%",)
        ).fetchall()


def _eventos(services):
    with services.commands.db.connection() as conn:
        return conn.execute(
            "SELECT id, acao FROM mente_canal_eventos WHERE canal_id=? ORDER BY id", (CANAL,)
        ).fetchall()


def test_rota_de_criar_fluxo_grava_marco_com_a_conta(client, services):
    resposta = client.post("/api/fluxos-geracao", json={
        "nome": "Dilema moral", "descricao": "Uma decisão difícil.", "instrucoes": "Abra com uma decisão.",
    })
    assert resposta.status_code == 201, resposta.text
    fluxo_id = resposta.json()["id"]
    [linha] = _linhas(services, "fluxo.criado")
    assert linha["chave"] == f"fluxo.criado:{CANAL}:{fluxo_id}"
    assert linha["ator"] == "criador" and linha["conta_id"] == "pessoa" and linha["canal_id"] == CANAL


def test_quatro_acoes_de_referencia_gravam_tipo_e_titulo(client, services):
    client.app.state.coletor_mente = ColetorFalso()
    assert client.post(BASE + "/referencias", json={"entrada": f"https://www.youtube.com/channel/{REF}"}).status_code == 201
    assert client.post(f"{BASE}/referencias/{REF}/descartar").status_code == 200
    assert client.post(f"{BASE}/referencias/{REF}/aceitar").status_code == 200
    assert client.delete(f"{BASE}/referencias/{REF}").status_code == 204

    ids = [e["id"] for e in _eventos(services)]
    linhas = _linhas(services, "referencia.")
    assert [l["tipo"] for l in linhas] == [
        "referencia.adicionada", "referencia.descartada", "referencia.aceita", "referencia.removida",
    ]
    assert [l["chave"] for l in linhas] == [f"{l['tipo']}:{i}" for l, i in zip(linhas, ids)]
    assert all(l["ator"] == "criador" and l["conta_id"] == "pessoa" and l["canal_id"] == CANAL for l in linhas)
    assert all("Canal Ref" in l["detalhe_json"] for l in linhas)  # na remoção o título foi lido antes


def test_referencia_inexistente_nao_grava_marco(client, services):
    assert client.post(f"{BASE}/referencias/UCnada/aceitar").status_code == 404
    assert client.delete(f"{BASE}/referencias/UCnada").status_code == 404
    assert _linhas(services, "referencia.") == []


def test_sugestao_da_mente_nao_grava_marco(services):
    EstudosRepository(services.commands.db).salvar_referencia(
        CANAL, REF, titulo="Sugerido", handle=None, estado="sugerido", origem="destaque",
        origem_detalhe=None, conta=None,
    )
    assert _linhas(services, "referencia.") == []
