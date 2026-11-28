from types import SimpleNamespace

import httpx

from forge.services.mente_canal_coleta import coletor_real
from forge.services.youtube import YouTubeClient


def youtube(handler=None):
    handler = handler or (lambda r: httpx.Response(200, json={"items": []}))
    return YouTubeClient(lambda: "tok", client=httpx.Client(
        transport=httpx.MockTransport(handler)), espera=lambda s: None)


def test_coletor_conta_unidades():
    coletor = coletor_real(youtube())
    coleta = coletor.videos([f"v{i}" for i in range(60)])
    assert coleta.unidades == 2 and coleta.operacoes == [("videos", 1), ("videos", 1)]
    busca = coletor.buscar("cosmos", 5)
    assert busca.unidades == 100 and busca.operacoes == [("search", 100)]


def test_coletor_canais_conta_uma_unidade_por_lote():
    def handler(request):
        ids = request.url.params["id"].split(",")
        return httpx.Response(200, json={"items": [{"id": i, "snippet": {"title": i}} for i in ids]})

    coleta = coletor_real(youtube(handler)).canais_publicos([f"UC{i}" for i in range(51)])
    assert coleta.unidades == 2 and coleta.operacoes == [("channels", 1), ("channels", 1)]
    assert len(coleta.dados) == 51 and coleta.dados[0]["handle"] is None


class Transcritor:
    def __init__(self, resultado=None, erro=None):
        self.resultado, self.erro, self.chamado = resultado, erro, None

    def fetch(self, video_id, languages=("en",)):
        self.chamado = (video_id, tuple(languages))
        if self.erro:
            raise self.erro
        return self.resultado


def test_transcricao_falha_vira_sem_transcricao():
    r = coletor_real(youtube(), transcritor=Transcritor(erro=RuntimeError("x"))).transcricao("v1")
    assert r.estado == "sem_transcricao" and r.motivo == "RuntimeError" and r.texto is None


def test_transcricao_junta_trechos():
    class Buscada(list):
        language_code = "pt"

    buscada = Buscada([SimpleNamespace(text="olá"), SimpleNamespace(text="mundo")])
    t = Transcritor(buscada)
    r = coletor_real(youtube(), transcritor=t).transcricao("v1")
    assert (r.estado, r.idioma, r.texto) == ("ok", "pt", "olá mundo")
    assert t.chamado == ("v1", ("pt", "pt-BR", "en", "de", "es"))


def test_transcricao_guarda_segmentos():
    class Buscada(list):
        language_code = "pt"

    buscada = Buscada([SimpleNamespace(text="olá", start=0.0, duration=2.0),
                       SimpleNamespace(text="mundo", start=2.0, duration=1.5)])
    r = coletor_real(youtube(), transcritor=Transcritor(buscada)).transcricao("v1")
    assert r.segmentos[0] == {"start": 0.0, "duration": 2.0, "text": "olá"}
    assert r.segmentos[1]["start"] == 2.0


def test_thumbnail_recusa_host_fora_do_cdn(tmp_path):
    chamadas = []
    http = httpx.Client(transport=httpx.MockTransport(
        lambda r: chamadas.append(r) or httpx.Response(200, content=b"x")))
    coletor = coletor_real(youtube(), http=http)
    assert coletor.baixar_thumbnail("https://evil.example/a.jpg", tmp_path / "a.jpg") is False
    assert coletor.baixar_thumbnail("http://i.ytimg.com/a.jpg", tmp_path / "a.jpg") is False
    assert chamadas == [] and not (tmp_path / "a.jpg").exists()


def test_thumbnail_grava_arquivo(tmp_path):
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(
        200, content=b"\xff\xd8jpg", headers={"content-type": "image/jpeg"})))
    coletor = coletor_real(youtube(), http=http)
    destino = tmp_path / "sub" / "a.jpg"
    assert coletor.baixar_thumbnail("https://i.ytimg.com/vi/x/maxresdefault.jpg", destino) is True
    assert destino.read_bytes() == b"\xff\xd8jpg" and not list(destino.parent.glob("*.tmp"))


def test_thumbnail_nao_imagem_devolve_false(tmp_path):
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(
        200, content=b"<html>", headers={"content-type": "text/html"})))
    assert coletor_real(youtube(), http=http).baixar_thumbnail(
        "https://i9.ytimg.com/a.jpg", tmp_path / "a.jpg") is False
