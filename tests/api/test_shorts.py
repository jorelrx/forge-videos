"""Rotas de propostas de Short, pelo app real."""
import pytest

from forge.agents import propostas_short
from forge.agents.research import PassageEvidence, ResearchBundle
from forge.domain.models import Roteiro, Secao
from forge.domain.shorts import PropostaShort, PropostasShortDraft, TrechoBase
from forge.repositories.shorts import ShortsRepository
from forge.services.persistencia import gravar_modelo

CAMINHO = "4363/ch2/p7"
FRASES = [f"Frase numero {i} do trecho {i} com palavras suficientes para ancorar." for i in range(1, 9)]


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


def test_run_derivada_leva_o_gancho_como_tema(client, services, longo):
    """O tema da run é o rótulo nas listas do Studio; a ideia, de duas ou três frases, fica longa demais."""
    proposta = _gerar(client, longo)["propostas"][0]
    nova = client.post(f"/api/runs/{longo}/shorts/propostas/aprovar",
                       json={"proposta_ids": [proposta["id"]]}).json()["aprovadas"][proposta["id"]]
    with services.commands.db.connection() as conn:
        tema = conn.execute("SELECT v.tema FROM runs r JOIN videos v ON v.id = r.video_id WHERE r.id = ?",
                            (nova,)).fetchone()["tema"]
    assert tema == proposta["proposta"]["gancho"]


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


def _contagem(services):
    return len(_runs(services))


def test_lote_misto_com_id_inexistente_nao_cria_run(client, services, longo):
    lote = _gerar(client, longo)
    valido = lote["propostas"][0]["id"]
    antes = _contagem(services)
    r = client.post(f"/api/runs/{longo}/shorts/propostas/aprovar",
                    json={"proposta_ids": [valido, "nao-existe"]})
    assert r.status_code == 422
    assert _contagem(services) == antes
    atual = client.get(f"/api/runs/{longo}/shorts").json()["lotes"][0]["propostas"][0]
    assert atual["status"] == "proposta" and atual["short_run_id"] is None


def test_lote_misto_com_proposta_de_outra_run_nao_cria_run(
    client, services, settings, longo, create_video
):
    lote = _gerar(client, longo)
    outra = create_video(tema="Outro")["run"]["id"]
    _concluir(services, outra)
    _escrever_roteiro(settings, outra)
    estranha = _gerar(client, outra)["propostas"][0]["id"]
    valido = lote["propostas"][0]["id"]
    antes = _contagem(services)
    r = client.post(f"/api/runs/{longo}/shorts/propostas/aprovar",
                    json={"proposta_ids": [valido, estranha]})
    assert r.status_code == 422
    assert _contagem(services) == antes
    atual = client.get(f"/api/runs/{longo}/shorts").json()["lotes"][0]["propostas"][0]
    assert atual["status"] == "proposta"


def _rotas(rid, pid="x"):
    corpo = {"proposta_ids": [pid]}
    return [
        ("get", f"/api/runs/{rid}/shorts", None),
        ("post", f"/api/runs/{rid}/shorts/lotes", None),
        ("post", f"/api/runs/{rid}/shorts/propostas/aprovar", corpo),
        ("post", f"/api/runs/{rid}/shorts/propostas/descartar", corpo),
    ]


def _chamar(cliente, metodo, url, corpo):
    return getattr(cliente, metodo)(url, **({"json": corpo} if corpo else {}))


def test_sessao_sem_acesso_ao_canal_e_recusada(client, services, longo):
    from fastapi.testclient import TestClient
    from .conftest import autenticar

    pid = _gerar(client, longo)["propostas"][0]["id"]
    intruso = autenticar(TestClient(client.app), services, conta="intruso", canais=("UC2",))
    antes = _contagem(services)
    for metodo, url, corpo in _rotas(longo, pid):
        r = _chamar(intruso, metodo, url, corpo)
        assert r.status_code == 404, (url, r.status_code)
    assert _contagem(services) == antes
    with services.commands.db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM shorts_lotes").fetchone()[0] == 1
        assert conn.execute(
            "SELECT status FROM shorts_propostas WHERE id=?", (pid,)).fetchone()[0] == "proposta"


def test_sem_sessao_e_recusada(client, services, longo):
    from fastapi.testclient import TestClient

    anonimo = TestClient(client.app)
    anonimo.headers["Origin"] = services.settings.studio_public_origin
    for metodo, url, corpo in _rotas(longo):
        r = _chamar(anonimo, metodo, url, corpo)
        assert r.status_code == 401, (url, r.status_code)
