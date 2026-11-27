"""Rotas de referências e estudos da Mente do canal, com coletor falso e sem rede."""
from __future__ import annotations

import json

import pytest

from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.services.catalogo_canal import ANALYTICS
from forge.services.mente_canal_coleta import Coleta
from forge.services.youtube import YouTubeAuthError, YouTubeQuotaError, YouTubeSessaoExpirada

CANAL = "UC1"
BASE = f"/api/canais/{CANAL}/mente"
REF = "UC" + "a" * 22


class ColetorFalso:
    def __init__(self, dados, erro=None):
        self._dados = dados
        self._erro = erro
        self.chamadas = 0

    def canal(self, *, canal_id=None, handle=None):
        self.chamadas += 1
        if self._erro is not None:
            raise self._erro
        return Coleta(self._dados, 1, [("channels", 1)])


def _coletor(client, dados="padrao", erro=None):
    if dados == "padrao":
        dados = {"id": REF, "titulo": "Canal Ref", "handle": "ref"}
    coletor = ColetorFalso(dados, erro)
    client.app.state.coletor_mente = coletor
    return coletor


def _codigo(resposta):
    return resposta.json()["error"]["code"]


def _eventos(services):
    with services.commands.db.connection() as conn:
        rows = conn.execute(
            "SELECT acao, detalhe FROM mente_canal_eventos WHERE canal_id=? ORDER BY id", (CANAL,)
        ).fetchall()
    return [(r["acao"], r["detalhe"]) for r in rows]


def _repo(services):
    return EstudosRepository(services.commands.db)


def _video(video_id, ref=REF, **extra):
    return {
        "video_id": video_id, "ref_canal_id": ref, "titulo": f"T {video_id}",
        "link": f"https://www.youtube.com/watch?v={video_id}", "publicado_em": "2026-11-01",
        "duracao_s": 600, "formato": "longo", "views": 100, "likes": 1, "comentarios": 0,
        "tags": [], **extra,
    }


def test_adicionar_referencia_por_url_grava_lista_e_evento(client, services):
    _coletor(client)
    r = client.post(BASE + "/referencias", json={"entrada": f"https://www.youtube.com/channel/{REF}"})
    assert r.status_code == 201, r.text
    assert r.json()["ref_canal_id"] == REF
    assert r.json()["estado"] == "lista"
    lista = client.get(BASE + "/referencias").json()["referencias"]
    assert [x["ref_canal_id"] for x in lista] == [REF]
    assert _eventos(services) == [("referencia_adicionada", REF)]


def test_adicionar_referencia_invalida_422_e_inexistente_404_sem_gravar(client, services):
    coletor = _coletor(client)
    r = client.post(BASE + "/referencias", json={"entrada": "isso nao e canal"})
    assert r.status_code == 422
    assert _codigo(r) == "referencia_invalida"
    assert coletor.chamadas == 0

    _coletor(client, dados=None)
    r = client.post(BASE + "/referencias", json={"entrada": "@fantasma"})
    assert r.status_code == 404
    assert _codigo(r) == "canal_nao_encontrado"

    assert client.get(BASE + "/referencias").json()["referencias"] == []
    assert _eventos(services) == []


def test_adicionar_referencia_sem_credencial_409_reconectar(client):
    r = client.post(BASE + "/referencias", json={"entrada": "@ref"})
    assert r.status_code == 409
    assert _codigo(r) == "reconectar"


@pytest.mark.parametrize("erro", [
    YouTubeAuthError("Sessão Google recusada pela API"),
    YouTubeSessaoExpirada("sessão expirada"),
])
def test_adicionar_referencia_com_token_recusado_409_reconectar(client, services, erro):
    _coletor(client, erro=erro)
    r = client.post(BASE + "/referencias", json={"entrada": "@ref"})
    assert r.status_code == 409
    assert _codigo(r) == "reconectar"
    assert client.get(BASE + "/referencias").json()["referencias"] == []
    assert _eventos(services) == []


def test_adicionar_referencia_sem_cota_do_youtube_429(client, services):
    _coletor(client, erro=YouTubeQuotaError("Cota da YouTube Data API esgotada"))
    r = client.post(BASE + "/referencias", json={"entrada": "@ref"})
    assert r.status_code == 429
    assert _codigo(r) == "cota_youtube"
    assert _eventos(services) == []


def test_adicionar_referencia_sem_escopo_de_leitura_409_reconectar(client, services, tmp_path):
    # Credencial válida, mas só com Analytics: não há como ler canais públicos.
    token = tmp_path / "credencial-local"
    token.write_text(json.dumps({"tokens": {"access_token": "t", "refresh_token": "t",
                                            "scope": ANALYTICS}}))
    with services.commands.db.transaction() as conn:
        conn.execute("UPDATE acesso_canais SET escopos=?,credencial=? WHERE canal_id=?",
                     (ANALYTICS, str(token), CANAL))
    r = client.post(BASE + "/referencias", json={"entrada": "@ref"})
    assert r.status_code == 409
    assert _codigo(r) == "reconectar"


def test_corpo_de_referencia_validado(client):
    assert client.post(BASE + "/referencias", json={"entrada": ""}).status_code == 422
    assert client.post(BASE + "/referencias", json={"entrada": "x" * 201}).status_code == 422


def test_aceitar_descartar_remover_referencia(client, services):
    _coletor(client)
    client.post(BASE + "/referencias", json={"entrada": f"https://www.youtube.com/channel/{REF}"})

    r = client.post(f"{BASE}/referencias/{REF}/descartar")
    assert r.status_code == 200
    assert r.json()["estado"] == "descartado"
    r = client.post(f"{BASE}/referencias/{REF}/aceitar")
    assert r.status_code == 200
    assert r.json()["estado"] == "lista"

    assert client.post(f"{BASE}/referencias/UCnada/aceitar").status_code == 404
    assert client.post(f"{BASE}/referencias/UCnada/descartar").status_code == 404

    assert client.delete(f"{BASE}/referencias/{REF}").status_code == 204
    assert client.get(BASE + "/referencias").json()["referencias"] == []
    # Remover o que não existe: 404 e nenhum evento novo.
    assert client.delete(f"{BASE}/referencias/{REF}").status_code == 404
    assert client.delete(f"{BASE}/referencias/UCnada").status_code == 404
    assert [e[0] for e in _eventos(services)] == [
        "referencia_adicionada", "referencia_descartada", "referencia_aceita",
        "referencia_removida",
    ]


def test_rotas_exigem_vinculo_do_canal(client):
    outro = "/api/canais/UC9/mente"
    assert client.get(outro + "/referencias").status_code == 404
    assert client.post(outro + "/referencias", json={"entrada": "@ref"}).status_code == 404
    assert client.post(f"{outro}/referencias/{REF}/aceitar").status_code == 404
    assert client.delete(f"{outro}/referencias/{REF}").status_code == 404
    assert client.get(outro + "/estudos/canais").status_code == 404
    assert client.get(outro + "/estudos/videos").status_code == 404
    assert client.get(outro + "/estudos/videos/abc").status_code == 404
    assert client.get(outro + "/estudos/videos/abc/thumbnail").status_code == 404
    assert client.get(outro + "/estudos/licoes").status_code == 404


def test_post_sem_origem_do_studio_403(client):
    _coletor(client)
    del client.headers["Origin"]
    assert client.post(BASE + "/referencias", json={"entrada": "@ref"}).status_code == 403
    assert client.delete(f"{BASE}/referencias/{REF}").status_code == 403
    assert client.get(BASE + "/referencias").json()["referencias"] == []


def test_videos_com_filtros_e_detalhe_com_retratos_e_transcricao(client, services):
    repo = _repo(services)
    repo.salvar_canal_estudado(CANAL, {"ref_canal_id": REF, "titulo": "Canal Ref"})
    repo.salvar_video(CANAL, _video("v1", outlier=3.0, transcricao_estado="ok"))
    repo.salvar_video(CANAL, _video("v2", outlier=1.0, formato="short", duracao_s=30,
                                    publicado_em="2026-10-01"))
    repo.salvar_video(CANAL, _video("v3", ref="UCoutro", outlier=2.0))
    repo.salvar_transcricao(CANAL, "v1", "pt", "texto da transcricao")
    repo.gravar_analise(CANAL, "v1", None, {"abertura": "x"})
    repo.gravar_licao(CANAL, None, "regra A", "baixa", 1, ["v1"])

    canais = client.get(BASE + "/estudos/canais").json()["canais"]
    assert [c["ref_canal_id"] for c in canais] == [REF]

    def ids(**params):
        r = client.get(BASE + "/estudos/videos", params=params)
        assert r.status_code == 200, r.text
        return [v["video_id"] for v in r.json()["videos"]]

    assert ids() == ["v1", "v3", "v2"]
    assert ids(ordem="data") == ["v1", "v3", "v2"]
    assert ids(ref=REF) == ["v1", "v2"]
    assert ids(formato="short") == ["v2"]
    assert ids(outlier_min=2.5) == ["v1"]
    assert ids(com_licao="true") == ["v1"]
    assert ids(desde="2026-10-15") == ["v1", "v3"]
    assert ids(limite=1) == ["v1"]
    assert client.get(BASE + "/estudos/videos", params={"formato": "x"}).status_code == 422
    assert client.get(BASE + "/estudos/videos", params={"limite": 101}).status_code == 422
    assert client.get(BASE + "/estudos/videos", params={"ordem": "x"}).status_code == 422

    d = client.get(BASE + "/estudos/videos/v1").json()
    assert d["video"]["video_id"] == "v1"
    assert d["analise"]["analise"] == {"abertura": "x"}
    assert [x["regra"] for x in d["licoes"]] == ["regra A"]
    assert d["transcricao"]["estado"] == "ok"
    assert d["transcricao"]["idioma"] == "pt"
    assert d["transcricao"]["texto"] == "texto da transcricao"
    assert d["retratos"] == []

    d2 = client.get(BASE + "/estudos/videos/v2").json()
    assert d2["analise"] is None
    assert d2["transcricao"]["texto"] is None
    assert client.get(BASE + "/estudos/videos/naoexiste").status_code == 404

    licoes = client.get(BASE + "/estudos/licoes").json()["licoes"]
    assert len(licoes) == 1
    assert client.get(BASE + "/estudos/licoes", params={"video_id": "v2"}).json()["licoes"] == []


def test_thumbnail_404_sem_arquivo_e_200_com_arquivo(client, services, settings, tmp_path):
    settings.mente_canal_estudos_dir = tmp_path / "estudos"
    _repo(services).salvar_video(
        CANAL, _video("v1", thumbnail_arquivo="relativo/de/outro/cwd.jpg")
    )
    assert client.get(BASE + "/estudos/videos/v1/thumbnail").status_code == 404

    pasta = tmp_path / "estudos" / CANAL / "thumbs"
    pasta.mkdir(parents=True)
    (pasta / "v1.jpg").write_bytes(b"\xff\xd8\xff jpeg")
    r = client.get(BASE + "/estudos/videos/v1/thumbnail")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/jpeg"
    assert r.content == b"\xff\xd8\xff jpeg"


def test_video_id_com_barra_ou_ponto_ponto_e_recusado(client, settings, tmp_path):
    settings.mente_canal_estudos_dir = tmp_path / "estudos"
    segredo = tmp_path / "estudos" / "segredo.jpg"
    segredo.parent.mkdir(parents=True)
    segredo.write_bytes(b"x")
    for ruim in ("..%2F..%2Fsegredo", "..", "a.b", "a%2Fb", "x" * 65):
        r = client.get(f"{BASE}/estudos/videos/{ruim}/thumbnail")
        assert r.status_code == 404, ruim
