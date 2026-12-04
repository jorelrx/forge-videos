from __future__ import annotations

import json

from forge.domain.atividade import instante, ler_instante
from forge.services.desempenho import ler_desempenho
from forge.services.publicacao import ler_estado

from .test_publication import cliente_api, run_pronta


def _linhas(services, prefixo):
    with services.commands.db.connection() as conn:
        return conn.execute(
            "SELECT * FROM atividades WHERE tipo LIKE ? ORDER BY id", (prefixo + "%",)
        ).fetchall()


def test_rota_de_publicar_passa_ator_criador_e_a_conta(services, settings):
    run_pronta(settings)
    api = cliente_api(services, settings)
    resposta = api.post("/api/runs/run-1/publication", json={"titulo": "Título A"})
    assert resposta.status_code == 202, resposta.text
    (linha,) = _linhas(services, "publicacao.")
    assert linha["chave"] == "publicacao.enviada:run-1:vid9"
    assert linha["ator"] == "criador" and linha["conta_id"] == "pessoa"
    assert linha["run_id"] == "run-1" and linha["canal_id"] == "UC1"


def test_registrar_desempenho_grava_marco(services, settings):
    run = run_pronta(settings)
    api = cliente_api(services, settings)
    assert api.post("/api/runs/run-1/publication", json={"titulo": "Título A"}).status_code == 202
    resposta = api.put("/api/runs/run-1/desempenho", json={"janela": 7, "visualizacoes": 1234})
    assert resposta.status_code == 200, resposta.text
    (linha,) = _linhas(services, "desempenho.")
    estado = ler_estado(run)
    medicao = next(m for m in ler_desempenho(run, estado).medicoes if m.janela == 7)
    # Instante: o `registrado_em` gravado na medição, não um relógio novo.
    quando = instante(ler_instante(medicao.registrado_em))
    assert linha["chave"] == f"desempenho.registrado:run-1:7:{quando}"
    assert linha["ocorrido_em"] == quando
    assert linha["ator"] == "criador" and linha["conta_id"] == "pessoa"
    assert linha["run_id"] == "run-1" and linha["canal_id"] == "UC1"
    assert "1.234" in linha["titulo"] or "1.234" in linha["detalhe_json"]
    assert json.loads(linha["detalhe_json"])["visualizacoes"] == 1234


def test_medicao_recusada_nao_grava_marco(services, settings):
    run_pronta(settings)
    api = cliente_api(services, settings)
    # Sem vídeo enviado a medição é recusada (409) e nada entra no diário.
    assert api.put("/api/runs/run-1/desempenho", json={"janela": 7, "visualizacoes": 5}).status_code == 409
    assert _linhas(services, "desempenho.") == []
