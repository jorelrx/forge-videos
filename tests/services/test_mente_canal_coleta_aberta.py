import json
import sys
from datetime import UTC, datetime, timedelta

import httpx

from forge.infrastructure.config import Settings
from forge.services.mente_canal_coleta_aberta import classificar_erro, coletor_aberto_real

T0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


class Relogio:
    def __init__(self):
        self.t = T0

    def __call__(self):
        return self.t


class Dormir:
    def __init__(self, relogio=None):
        self.chamadas = []
        self.relogio = relogio

    def __call__(self, s):
        self.chamadas.append(s)
        if self.relogio:
            self.relogio.t += timedelta(seconds=s)


class YdlFalso:
    def __init__(self, opts, info=None, erro=None, registro=None):
        self.opts, self.info, self.erro = opts, info, erro
        if registro is not None:
            registro.append(self)
        self.url = None

    def extract_info(self, url, download=False):
        self.url = url
        assert download is False
        if self.erro:
            raise self.erro
        return self.info


def settings(**kw):
    kw.setdefault("mente_canal_aberta_pausa_s", 0)
    # A suíte desliga a coleta por ambiente; aqui ela é o objeto do teste (rede é falsa).
    kw.setdefault("mente_canal_coleta_aberta", True)
    return Settings(_env_file=None, anthropic_api_key="k", **kw)


def coletor(tmp_path, info=None, erro=None, registro=None, agora=None, dormir=None, http=None,
            fabrica=None, **kw):
    return coletor_aberto_real(
        settings(**kw),
        ydl_factory=fabrica or (lambda o: YdlFalso(o, info=info, erro=erro, registro=registro)),
        http=http, agora=agora or Relogio(), dormir=dormir or Dormir(),
        estado_path=tmp_path / "estado.json")


INFO_VIDEO = {
    "heatmap": [{"start_time": 0.0, "end_time": 5.0, "value": 1.0}],
    "chapters": [{"start_time": 0.0, "title": "Abertura", "end_time": 30.0}],
    "tags": ["cosmos"], "duration": 600,
}


def test_video_devolve_heatmap_e_capitulos_sem_baixar(tmp_path):
    reg = []
    r = coletor(tmp_path, info=INFO_VIDEO, registro=reg).video("abc12345678")
    opts = reg[0].opts
    assert opts["skip_download"] and opts["ignoreconfig"] and "cookiefile" not in opts
    assert "cookiesfrombrowser" not in opts
    assert r.estado == "ok" and r.dados["heatmap"][0]["value"] == 1.0
    assert r.operacao == "aberta.video"
    assert r.dados["capitulos"][0]["title"] == "Abertura"
    assert r.dados["tags"] == ["cosmos"] and r.dados["duracao"] == 600
    assert r.dados["video_id"] == "abc12345678"


def test_video_sem_heatmap_devolve_none(tmp_path):
    info = {k: v for k, v in INFO_VIDEO.items() if k != "heatmap"}
    r = coletor(tmp_path, info=info).video("abc12345678")
    assert r.estado == "ok" and r.dados["heatmap"] is None


def test_comentarios_sem_autor(tmp_path):
    reg = []
    info = {"comments": [
        {"id": "c1", "text": "ótimo", "like_count": 3, "parent": "root", "timestamp": 1764331200,
         "author": "Fulano", "author_id": "UC1", "author_thumbnail": "http://x"},
        {"id": "c1.r", "text": "sim", "like_count": 0, "parent": "c1", "author": "Beltrano"},
    ]}
    r = coletor(tmp_path, info=info, registro=reg).comentarios("abc12345678", 50)
    assert reg[0].opts["getcomments"] is True
    assert reg[0].opts["extractor_args"] == {
        "youtube": {"max_comments": ["50"], "comment_sort": ["top"]}}
    primeiro, segundo = r.dados
    assert "author" not in primeiro and "autor" not in primeiro
    assert not any("author" in k or "autor" in k for c in r.dados for k in c)
    assert primeiro["resposta"] is False and segundo["resposta"] is True
    assert primeiro["comentario_id"] == "c1" and primeiro["curtidas"] == 3
    assert primeiro["publicado_em"] == datetime.fromtimestamp(1764331200, UTC).isoformat()
    assert segundo["publicado_em"] is None
    assert r.operacao == "aberta.comentarios"


def test_comentarios_sem_id_ficam_de_fora_e_parent_nulo_nao_e_resposta(tmp_path):
    info = {"comments": [
        {"text": "sem id", "like_count": 1, "parent": "root"},
        {"id": None, "text": "id nulo", "parent": "root"},
        {"id": "c2", "text": "sem parent"},
        {"id": "c3", "text": "parent nulo", "parent": None},
        {"id": "c4", "text": "resposta", "parent": "c2"},
    ]}
    r = coletor(tmp_path, info=info).comentarios("abc12345678", 50)
    assert [c["comentario_id"] for c in r.dados] == ["c2", "c3", "c4"]
    assert [c["resposta"] for c in r.dados] == [False, False, True]


def test_trava_do_disjuntor_que_falha_nao_levanta(tmp_path, monkeypatch):
    from forge.services import mente_canal_coleta_aberta as mod

    c = coletor(tmp_path, info=INFO_VIDEO)

    class TravaQuebrada:
        def __enter__(self):
            raise PermissionError("trava inacessível")

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(c, "_lock", TravaQuebrada())
    assert c.video("abc12345678").estado == "ok"
    assert c.estado()["bloqueado_ate"] is None
    assert mod.ler_estado_disjuntor(tmp_path / "nao-existe.json") is None


def test_disjuntor_padrao_mora_ao_lado_do_gpu_lock(tmp_path):
    from forge.services.mente_canal_coleta_aberta import caminho_estado

    s = settings(output_dir=tmp_path / "saida" / "roteiros")
    assert caminho_estado(s) == tmp_path / "saida" / ".coleta-aberta.json"
    c = coletor_aberto_real(s, ydl_factory=lambda o: YdlFalso(o, info=INFO_VIDEO),
                            agora=Relogio(), dormir=Dormir())
    assert c._estado_path == tmp_path / "saida" / ".coleta-aberta.json"


def test_busca_modo_plano(tmp_path):
    reg = []
    info = {"entries": [{"id": "v1", "title": "T", "channel_id": "UC1", "view_count": 10,
                         "duration": 90, "timestamp": None, "upload_date": None}]}
    r = coletor(tmp_path, info=info, registro=reg).buscar_videos("cosmos", 10)
    assert reg[0].opts["extract_flat"] == "in_playlist"
    assert reg[0].url.startswith("ytsearch10:")
    assert r.dados == [{"video_id": "v1", "titulo": "T", "canal_id": "UC1", "views": 10,
                        "duracao": 90, "publicado_em": None}]
    assert r.operacao == "aberta.busca"


class YdlSequencia:
    """Fábrica que devolve um `info` diferente a cada extração."""

    def __init__(self, infos):
        self.infos = list(infos)
        self.registro = []

    def __call__(self, opts):
        return YdlFalso(opts, info=self.infos.pop(0), registro=self.registro)


def _entradas(n, *, views):
    return {"entries": [{"id": f"v{i}", "title": f"T{i}",
                         "channel_id": f"UC{i}" if views else None,
                         "view_count": 100 * (i + 1) if views else None, "duration": 90}
                        for i in range(n)]}


def test_busca_sem_views_tenta_de_novo_uma_vez(tmp_path):
    fabrica = YdlSequencia([_entradas(3, views=False), _entradas(3, views=True)])
    c = coletor(tmp_path, fabrica=fabrica)
    r = c.buscar_videos("cosmos", 3)
    assert len(fabrica.registro) == 2
    assert r.estado == "ok" and r.motivo is None
    assert [x["views"] for x in r.dados] == [100, 200, 300]
    assert c.estado()["chamadas"] == 2


def test_busca_sem_views_duas_vezes_marca_incompleta(tmp_path):
    fabrica = YdlSequencia([_entradas(3, views=False), _entradas(3, views=False)])
    r = coletor(tmp_path, fabrica=fabrica).buscar_videos("cosmos", 3)
    assert len(fabrica.registro) == 2
    assert r.estado == "ok" and r.motivo == "busca_incompleta"
    assert [x["video_id"] for x in r.dados] == ["v0", "v1", "v2"]


def test_busca_sem_views_respeita_teto_na_nova_tentativa(tmp_path):
    fabrica = YdlSequencia([_entradas(3, views=False)])
    r = coletor(tmp_path, fabrica=fabrica, mente_canal_max_chamadas_abertas=1).buscar_videos(
        "cosmos", 3)
    assert len(fabrica.registro) == 1
    assert r.estado == "ok" and r.motivo == "busca_incompleta"


def test_busca_com_alguma_view_nao_repete(tmp_path):
    info = _entradas(3, views=True)
    info["entries"][0]["view_count"] = None
    fabrica = YdlSequencia([info])
    r = coletor(tmp_path, fabrica=fabrica).buscar_videos("cosmos", 3)
    assert len(fabrica.registro) == 1 and r.motivo is None


def http_sugestoes(corpo: bytes, status=200, vistos=None):
    def handler(request):
        if vistos is not None:
            vistos.append(request)
        return httpx.Response(status, content=corpo,
                              headers={"content-type": "text/javascript; charset=UTF-8"})

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_sugestoes_le_json_firefox(tmp_path):
    vistos = []
    corpo = json.dumps(["buraco", ["buraco negro", "buraco de minhoca"], [], {}]).encode()
    r = coletor(tmp_path, http=http_sugestoes(corpo, vistos=vistos)).sugestoes("buraco")
    p = vistos[0].url.params
    assert (p["client"], p["ds"], p["hl"], p["gl"], p["q"]) == ("firefox", "yt", "pt", "BR", "buraco")
    assert vistos[0].url.host == "suggestqueries.google.com"
    assert r.estado == "ok" and r.dados == ["buraco negro", "buraco de minhoca"]
    assert r.operacao == "aberta.sugestoes"


def test_sugestoes_cai_para_latin1(tmp_path):
    corpo = json.dumps(["ação", ["ação rápida"], [], {}], ensure_ascii=False).encode("latin-1")
    r = coletor(tmp_path, http=http_sugestoes(corpo)).sugestoes("ação")
    assert r.dados == ["ação rápida"]


def test_sugestoes_corpo_invalido_e_429(tmp_path):
    assert coletor(tmp_path, http=http_sugestoes(b"<html>")).sugestoes("x").estado == "erro"
    r = coletor(tmp_path, http=http_sugestoes(b"", status=429)).sugestoes("x")
    assert r.estado == "bloqueado"


def test_bloqueio_abre_disjuntor_e_para_de_ir_a_rede(tmp_path):
    reg = []
    erro = RuntimeError("ERROR: Sign in to confirm you're not a bot")
    c = coletor(tmp_path, erro=erro, registro=reg)
    assert c.video("abc12345678").estado == "bloqueado"
    assert len(reg) == 1
    r = c.video("abc12345678")
    assert r.estado == "bloqueado" and r.operacao is None
    assert len(reg) == 1
    assert c.estado()["bloqueado_ate"] == (T0 + timedelta(hours=6)).isoformat()


def test_disjuntor_lido_do_arquivo_por_outra_instancia(tmp_path):
    erro = RuntimeError("HTTP Error 429: Too Many Requests")
    assert coletor(tmp_path, erro=erro).video("abc12345678").estado == "bloqueado"
    reg = []
    r = coletor(tmp_path, info=INFO_VIDEO, registro=reg).video("abc12345678")
    assert r.estado == "bloqueado" and reg == []


def test_disjuntor_expira(tmp_path):
    relogio = Relogio()
    erro = RuntimeError("Sign in to confirm you're not a bot")
    assert coletor(tmp_path, erro=erro, agora=relogio).video("abc12345678").estado == "bloqueado"
    relogio.t = T0 + timedelta(hours=6, minutes=1)
    reg = []
    r = coletor(tmp_path, info=INFO_VIDEO, registro=reg, agora=relogio).video("abc12345678")
    assert r.estado == "ok" and len(reg) == 1


def test_teto_por_instancia(tmp_path):
    reg = []
    c = coletor(tmp_path, info=INFO_VIDEO, registro=reg, mente_canal_max_chamadas_abertas=2)
    assert c.video("a").estado == "ok" and c.video("b").estado == "ok"
    r = c.video("c")
    assert r.estado == "limite" and r.motivo == "limite_coleta_aberta" and r.operacao is None
    assert len(reg) == 2
    assert c.estado()["chamadas"] == 2 and c.estado()["max_chamadas"] == 2


def test_pausa_entre_chamadas(tmp_path):
    relogio = Relogio()
    dormir = Dormir(relogio)
    c = coletor(tmp_path, info=INFO_VIDEO, agora=relogio, dormir=dormir,
                mente_canal_aberta_pausa_s=2.0)
    c.video("a")
    assert dormir.chamadas == []
    c.video("b")
    assert dormir.chamadas == [2.0]
    relogio.t += timedelta(seconds=5)
    c.video("c")
    assert dormir.chamadas == [2.0]


def test_coletor_sem_yt_dlp_fica_indisponivel(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "yt_dlp", None)
    c = coletor_aberto_real(
        settings(), agora=Relogio(), dormir=Dormir(), estado_path=tmp_path / "estado.json")
    r = c.video("abc12345678")
    assert r.estado == "indisponivel" and r.motivo == "yt_dlp_ausente"
    assert c.estado()["chamadas"] == 0


def test_coleta_desligada(tmp_path):
    reg = []
    c = coletor(tmp_path, info=INFO_VIDEO, registro=reg, mente_canal_coleta_aberta=False)
    r = c.video("abc12345678")
    assert r.estado == "indisponivel" and r.motivo == "coleta_aberta_desligada" and reg == []
    assert c.estado()["ligada"] is False


def test_erro_generico_nao_levanta(tmp_path):
    def fabrica(opts):
        raise RuntimeError("boom")

    r = coletor(tmp_path, fabrica=fabrica).video("abc12345678")
    assert r.estado == "erro" and r.operacao == "aberta.video"
    assert coletor(tmp_path, erro=ValueError("x")).comentarios("a", 5).estado == "erro"


def test_sem_dado_quando_extracao_vazia(tmp_path):
    assert coletor(tmp_path, info=None).video("a").estado == "sem_dado"
    assert coletor(tmp_path, info={"comments": []}).comentarios("a", 5).estado == "sem_dado"


def test_classificar_erro():
    assert classificar_erro("Sign in to confirm you're not a bot") == "bloqueado"
    assert classificar_erro("HTTP Error 429: Too Many Requests") == "bloqueado"
    assert classificar_erro("WARNING: No supported JavaScript runtime could be found") == "erro"
    assert classificar_erro("A JavaScript runtime is required to extract") == "indisponivel"
    assert classificar_erro("Video unavailable") == "erro"
