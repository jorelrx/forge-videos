from __future__ import annotations

def test_rota_de_criar_video_passa_a_conta(client, services):
    resposta = client.post(
        "/api/videos", json={"tema": "Tema", "priority": 50, "preset": "local-recomendado-v1"}
    )
    assert resposta.status_code == 201, resposta.text
    run_id = resposta.json()["run"]["id"]
    with services.commands.db.connection() as conn:
        linha = conn.execute(
            "SELECT * FROM atividades WHERE chave=?", (f"video.criado:{run_id}",)
        ).fetchone()
    assert linha["conta_id"] == "pessoa" and linha["canal_id"] == "UC1"
