import httpx

from forge.services.youtube import YouTubeClient


def cliente(handler):
    return YouTubeClient(lambda: "tok", client=httpx.Client(
        transport=httpx.MockTransport(handler)), espera=lambda s: None)


def canal_json(**stats):
    return {"items": [{"id": "UC1", "snippet": {"title": "Canal", "customUrl": "@canal"},
                       "statistics": {"videoCount": "40", **stats},
                       "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]}


def test_canal_publico_por_handle_envia_forHandle_e_normaliza():
    vistos = []

    def handler(request):
        vistos.append(request.url.params)
        return httpx.Response(200, json=canal_json(subscriberCount="1200"))

    canal = cliente(handler).canal_publico(handle="canal")
    assert vistos[0]["forHandle"] == "canal" and "id" not in vistos[0]
    assert vistos[0]["part"] == "snippet,statistics,contentDetails"
    # O handle sai sem "@": quem mostra põe o prefixo.
    assert canal == {"id": "UC1", "titulo": "Canal", "handle": "canal", "inscritos": 1200,
                     "total_videos": 40, "playlist_uploads": "UU1"}


def test_canal_publico_inexistente_devolve_none():
    assert cliente(lambda r: httpx.Response(200, json={})).canal_publico(canal_id="UCx") is None


def test_inscritos_ocultos_viram_none():
    c = cliente(lambda r: httpx.Response(200, json=canal_json(
        hiddenSubscriberCount=True, subscriberCount="0")))
    assert c.canal_publico(canal_id="UC1")["inscritos"] is None


def test_uploads_pagina_ate_o_maximo():
    chamadas = []

    def handler(request):
        chamadas.append(request.url.params.get("pageToken"))
        base = 0 if not chamadas[-1] else 50
        return httpx.Response(200, json={
            "items": [{"contentDetails": {"videoId": f"v{base + i}"}} for i in range(50)],
            "nextPageToken": "p2"})

    ids = cliente(handler).uploads("UU1", 70)
    assert len(ids) == 70 and ids[0] == "v0" and ids[-1] == "v69"
    assert chamadas == [None, "p2"]


def test_videos_publicos_em_lotes_de_50_e_estatistica_ausente():
    chamadas = []

    def handler(request):
        ids = request.url.params["id"].split(",")
        chamadas.append(len(ids))
        return httpx.Response(200, json={"items": [{
            "id": i, "snippet": {"channelId": "UC1", "title": "T", "publishedAt": "2026-01-01T00:00:00Z",
                                 "thumbnails": {"default": {"url": "d"}, "high": {"url": "h"}}},
            "contentDetails": {"duration": "PT5M"},
            "statistics": {"viewCount": "10"}} for i in ids]})

    videos = cliente(handler).videos_publicos([f"v{i}" for i in range(60)])
    assert chamadas == [50, 10] and len(videos) == 60
    assert videos[0]["likes"] is None and videos[0]["views"] == 10
    assert videos[0]["thumbnail_url"] == "h" and videos[0]["duracao_iso"] == "PT5M"
    assert videos[0]["tags"] == [] and videos[0]["ref_canal_id"] == "UC1"


def test_destaques_e_busca():
    def handler(request):
        if request.url.path.endswith("channelSections"):
            return httpx.Response(200, json={"items": [
                {"contentDetails": {"channels": ["UCa", "UCb"]}}, {"contentDetails": {}}]})
        assert request.url.params["type"] == "channel"
        return httpx.Response(200, json={"items": [
            {"id": {"channelId": "UCz"}, "snippet": {"title": "Z"}}]})

    c = cliente(handler)
    assert c.canais_em_destaque("UC1") == ["UCa", "UCb"]
    assert c.buscar_canais("cosmos", 5) == [{"id": "UCz", "titulo": "Z"}]


def test_canais_publicos_em_lotes_de_50_com_titulo_e_handle_sem_arroba():
    chamadas = []

    def handler(request):
        ids = request.url.params["id"].split(",")
        chamadas.append((request.url.path, request.url.params["part"], len(ids)))
        return httpx.Response(200, json={"items": [
            {"id": i, "snippet": {"title": f"Canal {i}", "customUrl": f"@h{i}"}} for i in ids]})

    c = cliente(handler)
    canais = c.canais_publicos([f"UC{i}" for i in range(60)])
    assert [n for _, _, n in chamadas] == [50, 10]
    assert all(path.endswith("/channels") and part == "snippet" for path, part, _ in chamadas)
    assert canais[0] == {"id": "UC0", "titulo": "Canal UC0", "handle": "hUC0"}
    assert len(canais) == 60
    assert c.chamadas_publicas == ["channels", "channels"]


def test_canais_publicos_sem_ids_nao_chama_a_api():
    c = cliente(lambda r: (_ for _ in ()).throw(AssertionError("não devia chamar")))
    assert c.canais_publicos([]) == [] and c.chamadas_publicas == []
