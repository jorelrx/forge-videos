"""Rotas de propostas de Short, pelo app real."""
import pytest

from forge.agents import propostas_short
from forge.agents.research import PassageEvidence, ResearchBundle
from forge.domain.models import Roteiro, Secao
from forge.domain.shorts import PropostaShort, PropostasShortDraft, TrechoBase
from forge.repositories.shorts import ShortsRepository
from forge.services.persistencia import gravar_modelo

CAMINHO = "4363/ch2/p7"
FRASES = [f"Frase numero {i} do trecho {i}." for i in range(1, 9)]


def _proposta(i: int) -> PropostaShort:
    return PropostaShort(
        gancho=f"Gancho {i}?", ideia=f"ideia {i}",
        trecho_base=TrechoBase(secao="Gancho", trecho=FRASES[i]), fontes=[CAMINHO],
    )


def _escrever_roteiro(settings, run_id, tese="tese"):
    video = settings.studio_runs_dir / run_id / "video"
    video.mkdir(parents=True, exist_ok=True)
    gravar_modelo(video / "roteiro.json", Roteiro(
        tema="t", tese=tese, secoes=[Secao(nome="Gancho", conteudo=" ".join(FRASES))]))
    gravar_modelo(video / "research.json", ResearchBundle(
        brief="brief", fontes=[], raw_markdown="",
        passages=[PassageEvidence(path=CAMINHO, title="Livro", authors=["A"], text="texto")],
        passage_count=1, canonical_paths=[CAMINHO]))


def _concluir(services, run_id):
    with services.commands.db.transaction(immediate=True) as conn:
        conn.execute("UPDATE runs SET status='completed' WHERE id=?", (run_id,))


@pytest.fixture
def longo(client, services, settings, create_video, monkeypatch):
    rid = create_video()["run"]["id"]
    _concluir(services, rid)
    _escrever_roteiro(settings, rid)
    monkeypatch.setattr(
        propostas_short, "invoke_structured",
        lambda model, schema, messages, **k: PropostasShortDraft(
            propostas=[_proposta(i) for i in range(5)]),
    )
    client.app.state.modelo_shorts = lambda: object()
    return rid


def _gerar(client, rid):
    r = client.post(f"/api/runs/{rid}/shorts/lotes")
    assert r.status_code == 202, r.text
    return client.get(f"/api/runs/{rid}/shorts").json()["lotes"][0]


def _runs(services):
    with services.commands.db.connection() as conn:
        return conn.execute("SELECT id, config_snapshot_json, canal_id FROM runs").fetchall()


def test_run_em_andamento_inelegivel(client, create_video):
    rid = create_video()["run"]["id"]
    assert client.get(f"/api/runs/{rid}/shorts").json()["elegivel"] is False
    r = client.post(f"/api/runs/{rid}/shorts/lotes")
    assert r.status_code == 409 and r.json()["detail"]["error"]["code"] == "run_inelegivel_shorts"


def test_run_short_inelegivel(client, services):
    rid = client.post("/api/videos", json={"tema": "S", "formato": "short"}).json()["run"]["id"]
    _concluir(services, rid)
    r = client.post(f"/api/runs/{rid}/shorts/lotes")
    assert r.status_code == 409 and r.json()["detail"]["error"]["code"] == "run_inelegivel_shorts"


def test_gerar_aprova_e_enfileira(client, services, longo):
    lote = _gerar(client, longo)
    assert lote["status"] == "pronto" and lote["desatualizado"] is False
    pid = lote["propostas"][0]["id"]
    r = client.post(f"/api/runs/{longo}/shorts/propostas/aprovar", json={"proposta_ids": [pid]})
    assert r.status_code == 200, r.text
    short = next(x for x in _runs(services) if x["id"] == r.json()["aprovadas"][pid])
    assert f'"origem_run_id": "{longo}"' in short["config_snapshot_json"]
    assert '"formato": "short"' in short["config_snapshot_json"]
    assert short["canal_id"] == "UC1"


def test_segundo_lote_em_andamento_409(client, services, longo):
    ShortsRepository(services.commands.db).reservar_lote(longo, "sha")
    r = client.post(f"/api/runs/{longo}/shorts/lotes")
    assert r.status_code == 409 and r.json()["detail"]["error"]["code"] == "lote_em_andamento"


def test_aprovar_duas_vezes_mesma_run(client, services, longo):
    lote = _gerar(client, longo)
    a, b = (p["id"] for p in lote["propostas"][:2])
    url = f"/api/runs/{longo}/shorts/propostas/aprovar"
    primeira = client.post(url, json={"proposta_ids": [a]}).json()["aprovadas"]
    antes = len(_runs(services))
    juntas = client.post(url, json={"proposta_ids": [a, b]}).json()["aprovadas"]
    assert juntas[a] == primeira[a] and juntas[b] != juntas[a]
    assert len(_runs(services)) == antes + 1


def test_lote_desatualizado_recusa_aprovacao(client, services, settings, longo):
    lote = _gerar(client, longo)
    _escrever_roteiro(settings, longo, tese="tese mudou")
    corpo = client.get(f"/api/runs/{longo}/shorts").json()
    assert corpo["lotes"][0]["desatualizado"] is True
    antes = len(_runs(services))
    r = client.post(f"/api/runs/{longo}/shorts/propostas/aprovar",
                    json={"proposta_ids": [lote["propostas"][0]["id"]]})
    assert r.status_code == 409 and r.json()["detail"]["error"]["code"] == "lote_desatualizado"
    assert len(_runs(services)) == antes


def test_proposta_inexistente_ou_de_outra_run_422(client, services, settings, longo, create_video):
    lote = _gerar(client, longo)
    outra = create_video(tema="Outro")["run"]["id"]
    _concluir(services, outra)
    _escrever_roteiro(settings, outra)
    url = "/api/runs/{}/shorts/propostas/aprovar"
    assert client.post(url.format(longo), json={"proposta_ids": ["nao-existe"]}).status_code == 422
    r = client.post(url.format(outra), json={"proposta_ids": [lote["propostas"][0]["id"]]})
    assert r.status_code == 422


def test_descartar_e_limites(client, longo):
    lote = _gerar(client, longo)
    pid = lote["propostas"][0]["id"]
    r = client.post(f"/api/runs/{longo}/shorts/propostas/descartar", json={"proposta_ids": [pid]})
    assert r.status_code == 200
    assert r.json()["lotes"][0]["propostas"][0]["status"] == "descartada"
    assert client.post(f"/api/runs/{longo}/shorts/propostas/aprovar",
                       json={"proposta_ids": []}).status_code == 422
