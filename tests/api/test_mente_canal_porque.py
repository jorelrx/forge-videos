"""Rota de referências da Mente: ids citados no texto viram título, sem rede."""
from __future__ import annotations

from fastapi.testclient import TestClient

from forge.services.control_plane import ControlPlaneService

from .conftest import autenticar

CANAL = "UC1"
BASE = f"/api/canais/{CANAL}/mente"


def _run(services, canal=CANAL, tema="tema da run"):
    with services.commands.db.transaction(immediate=True) as conn:
        _, run = ControlPlaneService.enfileirar(
            conn, tema=tema, tese=None, priority=50, config_snapshot={},
            workflow_version=1, git_commit="x", canal_id=canal)
    return run.id


def test_referencias_resolve_e_omite(client, services):
    run_id = _run(services)
    r = client.get(f"{BASE}/titulos", params={"ids": [run_id[:8], "deadbeef"]})
    assert r.status_code == 200, r.text
    assert [x["id_completo"] for x in r.json()["referencias"]] == [run_id]
    assert r.json()["referencias"][0]["titulo"] == "tema da run"


def test_referencias_do_estudos_nao_e_encoberta_pelo_resolver(client, services):
    from forge.repositories.mente_canal_estudos import EstudosRepository
    EstudosRepository(services.commands.db).salvar_referencia(
        CANAL, "UCrefcanal", titulo="Canal ref", handle=None, estado="lista",
        origem="criador", origem_detalhe=None, conta=None)
    r = client.get(f"{BASE}/referencias")
    assert r.status_code == 200, r.text
    assert [x["ref_canal_id"] for x in r.json()["referencias"]] == ["UCrefcanal"]


def test_referencias_acima_do_teto_422(client):
    r = client.get(f"{BASE}/titulos", params={"ids": [f"{i:08x}" for i in range(51)]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "muitas_referencias"


def test_referencias_de_canal_sem_acesso_recusa(api_factory, services):
    client = autenticar(TestClient(api_factory(services)), services, canais=("UC1",))
    run_id = _run(services, canal="UC2")
    r = client.get(f"/api/canais/UC2/mente/titulos", params={"ids": [run_id]})
    assert r.status_code in (403, 404)
    assert "referencias" not in r.json()


def test_porque_200_traz_pauta(client, services):
    from forge.repositories.mente_canal import MenteRepository
    sid = MenteRepository(services.commands.db).abrir_sessao(CANAL, "ciclo_diario", None, "m")
    with services.commands.db.transaction(immediate=True) as conn:
        _, run = ControlPlaneService.enfileirar(
            conn, tema="t", tese=None, priority=50, workflow_version=1, git_commit="x", canal_id=CANAL,
            config_snapshot={"mente_canal": {"sessao_id": sid}, "pauta_aprovada": {"tema": "Tema X"}})
    r = client.get(f"{BASE}/execucoes/{run.id}/porque")
    assert r.status_code == 200, r.text
    assert r.json()["pauta"]["tema"] == "Tema X"


def test_porque_traz_a_indicacao(client, services):
    from forge.repositories.mente_canal import MenteRepository
    sid = MenteRepository(services.commands.db).abrir_sessao(CANAL, "ciclo_diario", None, "m")
    with services.commands.db.transaction(immediate=True) as conn:
        _, run = ControlPlaneService.enfileirar(
            conn, tema="t", tese=None, priority=50, workflow_version=1, git_commit="x", canal_id=CANAL,
            config_snapshot={"mente_canal": {"sessao_id": sid}, "pauta_aprovada": {"tema": "Tema X"}})
    r = client.get(f"{BASE}/execucoes/{run.id}/porque")
    assert "indicacao" in r.json() and r.json()["indicacao"] is None


def test_porque_run_do_criador_404(client, services):
    run_id = _run(services)
    r = client.get(f"{BASE}/execucoes/{run_id}/porque")
    assert r.status_code == 404 and r.json()["error"]["code"] == "run_desconhecida"


def test_estado_traz_video_recente(client, services):
    assert client.get(BASE).json()["video_recente"] is None
    from forge.repositories.mente_canal import MenteRepository
    sid = MenteRepository(services.commands.db).abrir_sessao(CANAL, "ciclo_diario", None, "m")
    with services.commands.db.transaction(immediate=True) as conn:
        _, run = ControlPlaneService.enfileirar(
            conn, tema="t", tese=None, priority=50, workflow_version=1, git_commit="x", canal_id=CANAL,
            config_snapshot={"mente_canal": {"sessao_id": sid}})
    r = client.get(BASE).json()["video_recente"]
    assert r["run_id"] == run.id and r["situacao"] == "produzindo"


def test_sessoes_trazem_videos(client, services):
    from forge.repositories.mente_canal import MenteRepository
    repo = MenteRepository(services.commands.db)
    sid = repo.abrir_sessao(CANAL, "ciclo_diario", None, "m")
    run = _run(services, tema="t")
    repo.adicionar_passo(sid, "gerar_video", {}, {"run_id": run}, "ok", 1)
    sessoes = client.get(f"{BASE}/sessoes").json()["sessoes"]
    assert sessoes[0]["videos"] == [{"run_id": run, "titulo": "t"}]
