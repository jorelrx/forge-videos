from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from forge.api.contracts import CreateVideoRequest
from forge.domain.operacao import RunStatus


def test_create_video_returns_video_and_run(client: TestClient) -> None:
    resp = client.post(
        "/api/videos",
        json={"tema": "meu tema", "priority": 50, "preset": "local-recomendado-v1"},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert "video" in data
    assert "run" in data
    assert data["video"]["tema"] == "meu tema"
    assert data["run"]["status"] == RunStatus.QUEUED.value
    assert "fluxo_geracao" not in data["run"]["config_snapshot"]


def test_custom_flow_is_listed_and_frozen_in_the_run(client: TestClient) -> None:
    path = "/api/fluxos-geracao"
    catalog = client.get(path).json()
    assert [flow["id"] for flow in catalog] == ["padrao", "comentarios", "gancho-inicial"]
    created = client.post(path, json={
        "nome": "  Dilema moral  ",
        "descricao": "Uma decisão difícil.",
        "instrucoes": "Abra com uma decisão que tem duas respostas plausíveis.",
    })
    assert created.status_code == 201, created.text
    flow = created.json()
    assert flow["nome"] == "Dilema moral"
    assert {**flow, "estado": "experimental"} in client.get(path).json()

    queued = client.post("/api/videos", json={"tema": "Coragem", "fluxo_geracao": flow["id"]})
    assert queued.status_code == 201, queued.text
    run = queued.json()["run"]
    detail = client.get(f"/api/runs/{run['id']}").json()
    assert detail["run"]["config_snapshot"]["fluxo_geracao"] == flow


def test_unknown_flow_cannot_enqueue_a_video(client: TestClient) -> None:
    response = client.post("/api/videos", json={"tema": "Coragem", "fluxo_geracao": "outro"})
    assert response.status_code == 422
    assert client.get("/api/queue").json() == []


def test_get_run_not_found(client: TestClient) -> None:
    resp = client.get("/api/runs/nao-existe")
    assert resp.status_code == 404


def test_get_run_ok(client: TestClient) -> None:
    _, rid = _create_video(client, "acesso")
    resp = client.get(f"/api/runs/{rid}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["run"]["id"] == rid
    assert data["run"]["status"] == RunStatus.QUEUED.value
    assert data["video"]["tema"] == "acesso"
    assert data["progress"] == 0
    assert data["current_stage"] == "preparacao"
    assert set(data["stages"]) == {
        "preparacao",
        "pesquisa",
        "roteiro",
        "plano_midia",
        "audio",
        "imagens",
        "montagem",
        "validacao",
    }


def test_list_runs_empty(client: TestClient) -> None:
    resp = client.get("/api/runs")
    assert resp.status_code == 200
    data = resp.json()
    assert data["items"] == []
    assert data["total"] == 0


def test_list_runs_after_create(client: TestClient) -> None:
    _create_video(client, "r1")
    _create_video(client, "r2")
    resp = client.get("/api/runs?limit=10")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] >= 2


def test_pause_requires_idempotency_key(client: TestClient) -> None:
    _, rid = _create_video(client, "pause-test")
    resp = client.post(f"/api/runs/{rid}/pause")
    assert resp.status_code == 422


def test_pause_unknown_run(client: TestClient) -> None:
    # O fixture client já está configurado com o app correto
    # O teste apenas verifica se a rota retorna 404 para run desconhecido
    resp = client.post(
        "/api/runs/unknown/pause",
        headers={"Idempotency-Key": "key-1"},
    )
    assert resp.status_code == 404


def test_retry_stage_invalid_name(client: TestClient) -> None:
    _, rid = _create_video(client)
    resp = client.post(
        f"/api/runs/{rid}/stages/estagio-invalido/retry",
        headers={"Idempotency-Key": "key-retry"},
    )
    assert resp.status_code == 422


def test_retry_stage_unknown_run(client: TestClient, settings) -> None:
    # Precisa criar um run real primeiro para o FK constraint não falhar
    # mas o teste deve ser sobre run desconhecido
    # Usar um UUID que não existe no banco
    fake_rid = "00000000-0000-0000-0000-000000000000"
    resp = client.post(
        f"/api/runs/{fake_rid}/stages/preparacao/retry",
        headers={"Idempotency-Key": "key-rr"},
    )
    assert resp.status_code == 404


def test_retry_stage_requires_idempotency_key(client: TestClient) -> None:
    _, rid = _create_video(client)
    resp = client.post(f"/api/runs/{rid}/stages/preparacao/retry")
    assert resp.status_code == 422


def _create_video(client: TestClient, tema: str = "teste", priority: int = 50):
    resp = client.post(
        "/api/videos",
        json=CreateVideoRequest(tema=tema, priority=priority).model_dump(),
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    return body["video"]["id"], body["run"]["id"]


def test_criar_short_grava_formato(client: TestClient) -> None:
    resp = client.post("/api/videos", json={"tema": "t", "formato": "short"})
    assert resp.status_code == 201, resp.text
    assert resp.json()["run"]["config_snapshot"]["formato"] == "short"


def test_criar_longo_nao_grava_formato(client: TestClient) -> None:
    for corpo in ({"tema": "t"}, {"tema": "t", "formato": "longo"}):
        resp = client.post("/api/videos", json=corpo)
        assert resp.status_code == 201, resp.text
        assert "formato" not in resp.json()["run"]["config_snapshot"]


def test_formato_desconhecido_recusa(client: TestClient) -> None:
    assert client.post("/api/videos", json={"tema": "t", "formato": "reels"}).status_code == 422


def test_short_aceita_revisao_editorial_com_referencias(client: TestClient) -> None:
    """Spec §4: no do zero, a revisão editorial segue opcional, como no longo."""
    resp = client.post("/api/videos", json={
        "tema": "t", "formato": "short", "revisao_editorial": True, "referencias_editoriais": " x ",
    })
    assert resp.status_code == 201, resp.text
    snapshot = resp.json()["run"]["config_snapshot"]
    assert snapshot["formato"] == "short"
    assert snapshot["revisao_editorial"] is True
    assert snapshot["referencias_editoriais"] == "x"


def test_short_sem_revisao_ignora_referencias_como_o_longo(client: TestClient) -> None:
    resp = client.post("/api/videos", json={"tema": "t", "formato": "short", "referencias_editoriais": "x"})
    assert resp.status_code == 201, resp.text
    snapshot = resp.json()["run"]["config_snapshot"]
    assert "revisao_editorial" not in snapshot and "referencias_editoriais" not in snapshot


def test_list_and_detail_carry_the_youtube_publication(client: TestClient, settings) -> None:
    _, enviada = _create_video(client, "enviada")
    _, nova = _create_video(client, "nova")
    _, quebrada = _create_video(client, "quebrada")
    video = settings.studio_runs_dir / enviada / "video"
    video.mkdir(parents=True)
    (video / "publicacao.json").write_text(json.dumps({
        "etapa": "concluida", "titulo": "T", "video_id": "abc123def45",
        "publicar_em": "2026-12-01T18:00:00-03:00", "atualizado_em": "2026-11-25T10:00:00Z",
    }), encoding="utf-8")
    # Upload que não chegou a devolver video_id não conta como enviado.
    (settings.studio_runs_dir / nova / "video").mkdir(parents=True)
    (settings.studio_runs_dir / nova / "video" / "publicacao.json").write_text(json.dumps({
        "etapa": "enviando", "titulo": "T", "atualizado_em": "2026-11-25T10:00:00Z",
    }), encoding="utf-8")
    # Arquivo corrompido não derruba a lista.
    (settings.studio_runs_dir / quebrada / "video").mkdir(parents=True)
    (settings.studio_runs_dir / quebrada / "video" / "publicacao.json").write_text("{", encoding="utf-8")

    por_id = {item["run"]["id"]: item for item in client.get("/api/runs").json()["items"]}
    assert por_id[enviada]["publicacao"] == {
        "video_id": "abc123def45",
        "publicar_em": "2026-12-01T18:00:00-03:00",
        "enviado_em": "2026-11-25T10:00:00Z",
    }
    assert por_id[nova]["publicacao"] is None
    assert por_id[quebrada]["publicacao"] is None
    assert client.get(f"/api/runs/{enviada}").json()["publicacao"]["video_id"] == "abc123def45"


def test_fluxos_sem_canal_omitem_o_estado(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr("forge.api.routes.runs.canal_da_consulta", lambda request: None)
    fluxos = client.get("/api/fluxos-geracao").json()
    assert fluxos and all("estado" not in f for f in fluxos)


# --- Edição da run -----------------------------------------------------------


def _concluir_run(services, run_id: str, *, com_plano: bool = True, beats=("b01", "b02")) -> None:
    from forge.domain.midia import Beat, PlanoMidia
    from forge.domain.operacao import StageStatus
    from forge.repositories.operacao import OperacaoRepository
    from forge.services.persistencia import gravar_modelo

    with services.commands.db.transaction(immediate=True) as conn:
        repo = OperacaoRepository(conn)
        run = repo.get_run(run_id)
        repo.save_run(run.model_copy(update={"status": RunStatus.COMPLETED}))
        for etapa in repo.current_stages(run_id):
            repo.save_stage(etapa.model_copy(update={"status": StageStatus.SUCCEEDED}))
    if com_plano:
        plano = PlanoMidia(beats=[Beat(id=b, bloco_id="x", prompt="p") for b in beats])
        gravar_modelo(services.settings.studio_runs_dir / run_id / "video" / "midia.json", plano)


def _editar(client, rid, corpo, chave="ed-1"):
    return client.post(f"/api/runs/{rid}/edicao", json=corpo, headers={"Idempotency-Key": chave})


def test_edicao_sem_midia_json_responde_409_sem_plano_midia(client, services) -> None:
    _, rid = _create_video(client)
    _concluir_run(services, rid, com_plano=False)
    resp = _editar(client, rid, {"palavras_legenda": 2})
    assert resp.status_code == 409
    assert resp.json()["detail"]["error"]["code"] == "sem_plano_midia"


def test_edicao_run_desconhecida_responde_404(client) -> None:
    resp = _editar(client, "00000000-0000-0000-0000-000000000000", {"palavras_legenda": 2})
    assert resp.status_code == 404


def test_edicao_com_beat_desconhecido_responde_422(client, services) -> None:
    _, rid = _create_video(client)
    _concluir_run(services, rid)
    resp = _editar(client, rid, {"beats": [{"id": "zzz"}]})
    assert resp.status_code == 422
    assert resp.json()["detail"]["error"]["code"] == "beat_desconhecido"


def test_edicao_vazia_responde_422(client, services) -> None:
    _, rid = _create_video(client)
    _concluir_run(services, rid)
    resp = _editar(client, rid, {})
    assert resp.status_code == 422
    assert resp.json()["detail"]["error"]["code"] == "edicao_vazia"


def test_edicao_legenda_responde_comando_e_enfileira(client, services) -> None:
    _, rid = _create_video(client)
    _concluir_run(services, rid)
    resp = _editar(client, rid, {"palavras_legenda": 2})
    assert resp.status_code == 200, resp.text
    assert resp.json()["run_id"] == rid
    run = client.get(f"/api/runs/{rid}").json()["run"]
    assert run["status"] == "queued"
    assert run["config_snapshot"]["palavras_legenda"] == 2


def test_edicao_sem_idempotency_key_responde_422(client) -> None:
    _, rid = _create_video(client)
    resp = client.post(f"/api/runs/{rid}/edicao", json={"palavras_legenda": 2})
    assert resp.status_code == 422


def test_edicao_repetida_mesma_chave_devolve_mesmo_comando(client, services) -> None:
    _, rid = _create_video(client)
    _concluir_run(services, rid)
    primeira = _editar(client, rid, {"palavras_legenda": 2}, chave="igual")
    segunda = _editar(client, rid, {"palavras_legenda": 2}, chave="igual")
    assert segunda.status_code == 200
    assert segunda.json()["id"] == primeira.json()["id"]
