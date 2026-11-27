import json

import httpx
import pytest

SESSAO = "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=abc"


def cliente(handler, trecho=4):
    from forge.services.youtube import YouTubeClient
    return YouTubeClient(lambda: "tok", client=httpx.Client(
        transport=httpx.MockTransport(handler)), trecho=trecho, espera=lambda s: None)


def erro(status, reason, message="falhou"):
    return httpx.Response(status, json={"error": {
        "code": status, "message": message, "errors": [{"reason": reason}]}})


def test_perguntas_do_catalogo_sao_publicas_e_do_video_solicitado():
    def thread(id_, video_id, publico, texto):
        return {"snippet": {"videoId": video_id, "isPublic": publico, "topLevelComment": {
            "id": id_, "snippet": {"textDisplay": texto, "publishedAt": "2026-11-22", "authorDisplayName": "Autora"},
        }}}

    def handler(request):
        assert request.url.path == "/youtube/v3/commentThreads"
        assert request.url.params["videoId"] == "video"
        assert request.url.params["textFormat"] == "plainText"
        return httpx.Response(200, json={"items": [
            thread("ok", "video", True, "Como isso funciona?"),
            thread("privado", "video", False, "O que é?"),
            thread("fora", "outro", True, "O que é?"),
            thread("frase", "video", True, "Gostei do assunto."),
        ]})

    assert cliente(handler).comentarios_publicos("video") == [
        {"id": "ok", "texto": "Como isso funciona?", "publicado_em": "2026-11-22"},
    ]


def test_iniciar_upload_pede_sessao_retomavel_com_metadados():
    def handler(request):
        assert request.method == "POST"
        assert request.url.params["uploadType"] == "resumable"
        assert request.url.params["part"] == "snippet,status"
        assert request.headers["Authorization"] == "Bearer tok"
        assert request.headers["X-Upload-Content-Length"] == "10"
        assert request.headers["X-Upload-Content-Type"] == "video/mp4"
        assert json.loads(request.content)["snippet"]["title"] == "T"
        return httpx.Response(200, headers={"Location": SESSAO})

    assert cliente(handler).iniciar_upload({"snippet": {"title": "T"}}, 10) == SESSAO


def test_envio_em_trechos_com_content_range_ate_o_video(tmp_path):
    arquivo = tmp_path / "v.mp4"
    arquivo.write_bytes(b"0123456789")
    vistos, avancos = [], []

    def handler(request):
        intervalo = request.headers["Content-Range"]
        vistos.append((intervalo, request.content))
        if intervalo.endswith("/10") and intervalo.startswith("bytes 8-"):
            return httpx.Response(200, json={"id": "vid123"})
        fim = int(intervalo.split("-")[1].split("/")[0])
        return httpx.Response(308, headers={"Range": f"bytes=0-{fim}"})

    video = cliente(handler).enviar_arquivo(SESSAO, arquivo, inicio=0, ao_avancar=avancos.append)
    assert video["id"] == "vid123"
    assert vistos == [("bytes 0-3/10", b"0123"), ("bytes 4-7/10", b"4567"), ("bytes 8-9/10", b"89")]
    assert avancos == [4, 8]


def test_falha_de_rede_consulta_a_sessao_e_continua_do_offset(tmp_path):
    arquivo = tmp_path / "v.mp4"
    arquivo.write_bytes(b"0123456789")
    chamadas = []

    def handler(request):
        intervalo = request.headers["Content-Range"]
        chamadas.append(intervalo)
        if intervalo == "bytes */10":
            return httpx.Response(308, headers={"Range": "bytes=0-5"})
        if intervalo == "bytes 0-7/10":
            raise httpx.ConnectError("caiu")
        return httpx.Response(200, json={"id": "v"})

    assert cliente(handler, trecho=8).enviar_arquivo(SESSAO, arquivo, inicio=0)["id"] == "v"
    # O servidor guardou só 6 bytes do trecho cortado: continua do 6, não do 8.
    assert chamadas == ["bytes 0-7/10", "bytes */10", "bytes 6-9/10"]


def test_retomar_de_offset_salvo_consulta_antes(tmp_path):
    arquivo = tmp_path / "v.mp4"
    arquivo.write_bytes(b"0123456789")
    chamadas = []

    def handler(request):
        chamadas.append(request.headers["Content-Range"])
        if request.headers["Content-Range"] == "bytes */10":
            return httpx.Response(308)  # sem Range: nada recebido
        return httpx.Response(201, json={"id": "v"})

    cliente(handler, trecho=100).enviar_arquivo(SESSAO, arquivo, inicio=6)
    assert chamadas == ["bytes */10", "bytes 0-9/10"]


def test_erros_5xx_esgotam_tentativas_com_erro_transitorio(tmp_path):
    from forge.services.youtube import YouTubeError
    arquivo = tmp_path / "v.mp4"
    arquivo.write_bytes(b"01")
    with pytest.raises(YouTubeError, match="rede|servidor"):
        cliente(lambda r: httpx.Response(503)).enviar_arquivo(SESSAO, arquivo, inicio=0)


@pytest.mark.parametrize("resposta, tipo", [
    (erro(403, "quotaExceeded"), "YouTubeQuotaError"),
    (erro(400, "uploadLimitExceeded"), "YouTubeQuotaError"),
    (erro(401, "authError"), "YouTubeAuthError"),
    (erro(400, "invalidTitle", "título inválido"), "YouTubeError"),
])
def test_erros_tipados(resposta, tipo):
    import forge.services.youtube as yt
    with pytest.raises(getattr(yt, tipo)) as capturado:
        cliente(lambda r: resposta).iniciar_upload({}, 1)
    if tipo == "YouTubeError":
        assert "título inválido" in str(capturado.value)


def test_sessao_expirada_e_erro_proprio(tmp_path):
    from forge.services.youtube import YouTubeSessaoExpirada
    arquivo = tmp_path / "v.mp4"
    arquivo.write_bytes(b"01")
    with pytest.raises(YouTubeSessaoExpirada):
        cliente(lambda r: httpx.Response(404)).enviar_arquivo(SESSAO, arquivo, inicio=1)


def test_thumbnail_vai_como_media_jpeg(tmp_path):
    thumb = tmp_path / "t.jpg"
    thumb.write_bytes(b"\xff\xd8jpeg")

    def handler(request):
        assert request.url.path.endswith("/thumbnails/set")
        assert request.url.params["videoId"] == "vid"
        assert request.headers["Content-Type"] == "image/jpeg"
        assert request.content == b"\xff\xd8jpeg"
        return httpx.Response(200, json={})

    cliente(handler).definir_thumbnail("vid", thumb)


def test_legenda_vai_multipart_com_snippet(tmp_path):
    srt = tmp_path / "l.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nOi\n", encoding="utf-8")

    def handler(request):
        assert request.url.path.endswith("/captions")
        assert request.url.params["uploadType"] == "multipart"
        assert request.headers["Content-Type"].startswith("multipart/related; boundary=")
        corpo = request.content.decode()
        assert '"videoId": "vid"' in corpo and '"language": "pt-BR"' in corpo
        assert "Oi" in corpo
        return httpx.Response(200, json={"id": "cap"})

    cliente(handler).enviar_legenda("vid", srt, idioma="pt-BR", nome="Português")


def test_meu_canal_le_id_titulo_e_foto():
    def handler(request):
        assert request.method == "GET"
        assert request.url.path == "/youtube/v3/channels"
        assert request.url.params["mine"] == "true"
        assert request.url.params["part"] == "snippet"
        return httpx.Response(200, json={"items": [{"id": "UC1", "snippet": {
            "title": "Conquistas Cósmicas",
            "thumbnails": {"default": {"url": "https://img/d"}, "medium": {"url": "https://img/m"}},
        }}]})

    assert cliente(handler).meu_canal() == {
        "id": "UC1", "titulo": "Conquistas Cósmicas", "thumbnail": "https://img/m"}


def test_conta_sem_canal_e_erro_com_acao():
    from forge.services.youtube import YouTubeError
    with pytest.raises(YouTubeError, match="canal"):
        cliente(lambda r: httpx.Response(200, json={"items": []})).meu_canal()


def test_situacao_video_publico():
    def handler(request):
        assert request.method == "GET"
        assert request.url.path == "/youtube/v3/videos"
        assert request.url.params["id"] == "abc"
        assert request.url.params["part"] == "snippet,status"
        return httpx.Response(200, json={"items": [{"snippet": {"title": "O Longo"},
                                                    "status": {"privacyStatus": "public"}}]})

    assert cliente(handler).situacao_video("abc") == {
        "titulo": "O Longo", "privacidade": "public", "publicar_em": None}


def test_situacao_video_privado_agendado_traz_publish_at():
    resposta = {"items": [{"snippet": {"title": "O Longo"},
                           "status": {"privacyStatus": "private",
                                      "publishAt": "2026-12-01T18:00:00Z"}}]}
    assert cliente(lambda r: httpx.Response(200, json=resposta)).situacao_video("abc") == {
        "titulo": "O Longo", "privacidade": "private", "publicar_em": "2026-12-01T18:00:00Z"}


def test_situacao_video_inexistente_e_erro_claro():
    from forge.services.youtube import YouTubeError
    with pytest.raises(YouTubeError, match=r"Vídeo longo não encontrado no YouTube \(id zzz\); confira o link"):
        cliente(lambda r: httpx.Response(200, json={"items": []})).situacao_video("zzz")


def test_cancelar_agendamento_preserva_status():
    pedidos = []

    def handler(request):
        pedidos.append(request)
        if request.method == "GET":
            assert request.url.params["part"] == "status" and request.url.params["id"] == "vid1"
            return httpx.Response(200, json={"items": [{"id": "vid1", "status": {
                "privacyStatus": "private", "publishAt": "2099-12-01T18:00:00Z",
                "selfDeclaredMadeForKids": False, "license": "youtube"}}]})
        assert request.method == "PUT" and request.url.params["part"] == "status"
        return httpx.Response(200, json={"id": "vid1"})

    assert cliente(handler).cancelar_agendamento("vid1") is None
    assert json.loads(pedidos[1].content) == {"id": "vid1", "status": {
        "privacyStatus": "private", "selfDeclaredMadeForKids": False, "license": "youtube"}}


def test_cancelar_agendamento_de_video_inexistente():
    from forge.services.youtube import YouTubeError

    with pytest.raises(YouTubeError):
        cliente(lambda request: httpx.Response(200, json={"items": []})).cancelar_agendamento("x")


def _cancelar_com(status):
    pedidos = []

    def handler(request):
        pedidos.append(request.method)
        if request.method == "GET":
            return httpx.Response(200, json={"items": [{"id": "v", "status": status}]})
        return httpx.Response(200, json={"id": "v"})

    return pedidos, handler


def test_cancelar_agendamento_de_video_publico_recusa_sem_put():
    from forge.services.youtube import VideoJaPublico

    pedidos, handler = _cancelar_com({"privacyStatus": "public"})
    with pytest.raises(VideoJaPublico):
        cliente(handler).cancelar_agendamento("v")
    assert pedidos == ["GET"]


def test_cancelar_agendamento_de_nao_listado_ou_data_passada_recusa_sem_put():
    from forge.services.youtube import VideoJaPublico

    for status in ({"privacyStatus": "unlisted"},
                   {"privacyStatus": "private", "publishAt": "2020-01-01T00:00:00Z"}):
        pedidos, handler = _cancelar_com(status)
        with pytest.raises(VideoJaPublico):
            cliente(handler).cancelar_agendamento("v")
        assert pedidos == ["GET"]


def test_cancelar_agendamento_privado_sem_data_nao_faz_put():
    pedidos, handler = _cancelar_com({"privacyStatus": "private"})
    assert cliente(handler).cancelar_agendamento("v") is None
    assert pedidos == ["GET"]
