from __future__ import annotations

import json

from fastapi.testclient import TestClient


def _chamadas(settings, run_id: str):
    pasta = settings.studio_runs_dir / run_id / "chamadas"
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


def _gravar(pasta, numero: str, **extra) -> None:
    dados = {"id": numero, "no": "write", "mensagens": [{"role": "user", "content": "oi"}], **extra}
    (pasta / f"{numero}-write.json").write_text(json.dumps(dados), encoding="utf-8")


def test_lista_vazia_sem_pasta(client: TestClient, create_video) -> None:
    rid = create_video()["run"]["id"]
    resp = client.get(f"/api/runs/{rid}/chamadas")
    assert resp.status_code == 200
    assert resp.json() == []


def test_lista_sem_conteudo(client: TestClient, settings, create_video) -> None:
    rid = create_video()["run"]["id"]
    pasta = _chamadas(settings, rid)
    _gravar(pasta, "001")
    _gravar(pasta, "002")
    itens = client.get(f"/api/runs/{rid}/chamadas").json()
    assert len(itens) == 2
    assert all("mensagens" not in i for i in itens)


def test_detalhe(client: TestClient, settings, create_video) -> None:
    rid = create_video()["run"]["id"]
    _gravar(_chamadas(settings, rid), "001")
    resp = client.get(f"/api/runs/{rid}/chamadas/001")
    assert resp.status_code == 200
    assert resp.json()["mensagens"]


def test_detalhe_inexistente(client: TestClient, create_video) -> None:
    rid = create_video()["run"]["id"]
    assert client.get(f"/api/runs/{rid}/chamadas/009").status_code == 404


def test_id_invalido(client: TestClient, create_video) -> None:
    rid = create_video()["run"]["id"]
    assert client.get(f"/api/runs/{rid}/chamadas/abc").status_code == 422
    assert client.get(f"/api/runs/{rid}/chamadas/..%2F..%2Fx").status_code in (404, 422)


def test_ilegivel(client: TestClient, settings, create_video) -> None:
    rid = create_video()["run"]["id"]
    (_chamadas(settings, rid) / "001-x.json").write_text("{", encoding="utf-8")
    resp = client.get(f"/api/runs/{rid}/chamadas/001")
    assert resp.status_code == 409
    assert resp.json()["detail"] == "chamada_ilegivel"


def test_run_de_outro_canal(client: TestClient, services) -> None:
    run = services.commands.enqueue_video(
        tema="B", tese=None, priority=50, config_snapshot={},
        workflow_version=1, git_commit="teste", canal_id="B",
    )[1]
    assert client.get(f"/api/runs/{run.id}/chamadas").status_code == 404
    assert client.get(f"/api/runs/{run.id}/chamadas/001").status_code == 404
