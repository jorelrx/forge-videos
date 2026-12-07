from __future__ import annotations

import copy
import json
import statistics
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from forge.domain.mente_canal_estudos import Analise, Licao
from forge.infrastructure.config import Settings
from forge.repositories.connection import Database
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.repositories.schema import init_db
from forge.services.mente_canal_coleta import Coleta, ResultadoTranscricao
from forge.services.mente_canal_estudos import EstudosMente
from forge.services.mente_canal_execucao import LimitesOrcamento, Orcamento, RecusaRegra

C = "UC" + "c" * 22  # o canal dono da Mente
REF = "UC" + "a" * 22
OUTRO = "UC" + "b" * 22
AGORA = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)
FUSO = ZoneInfo("America/Sao_Paulo")


def _publicado(dias: float) -> str:
    return (AGORA - timedelta(days=dias)).isoformat().replace("+00:00", "Z")


def _video_api(video_id, dias, views, duracao="PT8M", canal=REF, **kw):
    base = {
        "video_id": video_id, "ref_canal_id": canal, "titulo": f"Título {video_id}",
        "descricao": "desc", "tags": ["a"], "categoria": "27", "publicado_em": _publicado(dias),
        "duracao_iso": duracao, "views": views, "likes": 10, "comentarios": 2,
        "thumbnail_url": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
    }
    return {**base, **kw}


VIDEOS = {
    "v1": _video_api("v1", 2, 1000),
    "v2": _video_api("v2", 10, 500, duracao="PT45S"),
    "v3": _video_api("v3", 40, 2000),
    "v4": _video_api("v4", 100, 3000),
}


class Coletor:
    """Coletor falso: conta chamadas e devolve unidades como o real."""

    def __init__(self, videos=None, transcricoes=None, busca=None):
        self.canais = {
            REF: {"id": REF, "titulo": "Referência", "handle": "ref", "inscritos": 1000,
                  "total_videos": 4, "playlist_uploads": "UUref"},
        }
        self.nomes = {OUTRO: {"id": OUTRO, "titulo": "Outro canal", "handle": "outro"}}
        self.pedidos_canais: list[list[str]] = []
        self.uploads = {"UUref": ["v1", "v2", "v3", "v4"]}
        self.dados_videos = copy.deepcopy(videos if videos is not None else VIDEOS)
        self.lista_destaques = {REF: [OUTRO, REF, C]}
        self.transcricoes = transcricoes or {}
        self.resultado_busca = busca or [{"id": OUTRO, "titulo": "Outro"}]
        self.chamadas: list[str] = []

    def canal(self, *, canal_id=None, handle=None):
        self.chamadas.append("canal")
        achado = None
        for c in self.canais.values():
            if c["id"] == canal_id or (handle and c["handle"] == handle):
                achado = dict(c)
        return Coleta(achado, 1, [("channels", 1)])

    def canais_publicos(self, ids):
        self.chamadas.append("canais_publicos")
        self.pedidos_canais.append(list(ids))
        return Coleta([dict(self.nomes[i]) for i in ids if i in self.nomes], 1, [("channels", 1)])

    def videos_recentes(self, playlist_id, maximo):
        self.chamadas.append("videos_recentes")
        return Coleta(list(self.uploads.get(playlist_id, []))[:maximo], 1, [("playlistItems", 1)])

    def videos(self, ids):
        self.chamadas.append("videos")
        return Coleta([dict(self.dados_videos[i]) for i in ids if i in self.dados_videos], 1,
                      [("videos", 1)])

    def destaques(self, canal_id):
        self.chamadas.append("destaques")
        return Coleta(list(self.lista_destaques.get(canal_id, [])), 1, [("channelSections", 1)])

    def buscar(self, consulta, maximo):
        self.chamadas.append("buscar")
        return Coleta(list(self.resultado_busca)[:maximo], 100, [("search", 100)])

    def transcricao(self, video_id):
        self.chamadas.append("transcricao")
        return self.transcricoes.get(
            video_id, ResultadoTranscricao("sem_transcricao", motivo="TranscriptsDisabled"))

    def baixar_thumbnail(self, url, destino: Path):
        self.chamadas.append("baixar_thumbnail")
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(b"jpg")
        return True


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path / "f.db")
    init_db(db)
    return db


@pytest.fixture
def repo(db):
    return EstudosRepository(db)


@pytest.fixture
def relogio():
    return [AGORA]


def _settings(tmp_path, **kw):
    return Settings(_env_file=None, mente_canal_estudos_dir=tmp_path / "estudos", **kw)


def _estudos(repo, coletor, relogio, tmp_path, *, sessao_id=None, orcamento=None, **kw):
    return EstudosMente(
        repo, coletor, C, sessao_id=sessao_id, orcamento=orcamento,
        settings=_settings(tmp_path, **kw), agora=lambda: relogio[0],
    )


def _total_cota(repo):
    return repo.cota_do_dia(C, AGORA.astimezone(FUSO).date(), FUSO)


def test_estudar_canal_grava_canal_videos_outliers_e_sugere_destaques(repo, relogio, tmp_path):
    coletor = Coletor()
    r = _estudos(repo, coletor, relogio, tmp_path).estudar_canal(REF, None)

    canal = repo.canal_estudado(C, REF)
    assert canal["titulo"] == "Referência" and canal["inscritos"] == 1000
    assert canal["mediana_views"] is not None and canal["frequencia_dias"] is not None
    videos = {v["video_id"]: v for v in repo.videos_do_canal(C, REF)}
    assert set(videos) == {"v1", "v2", "v3", "v4"}
    assert videos["v1"]["link"] == "https://www.youtube.com/watch?v=v1"
    assert videos["v1"]["formato"] == "longo" and videos["v2"]["formato"] == "short"
    assert videos["v1"]["duracao_s"] == 480
    assert all(v["transcricao_estado"] == "pendente" for v in videos.values())
    # Outlier é por formato: os três longos têm pontuação; o Short sozinho, não.
    assert all(videos[v]["outlier"] is not None for v in ("v1", "v3", "v4"))
    assert videos["v2"]["outlier"] is None

    sugerido = repo.referencia(C, OUTRO)
    assert (sugerido["estado"], sugerido["origem"], sugerido["origem_detalhe"]) == (
        "sugerido", "destaque", REF)
    # O destaque novo chega com nome e handle, buscados numa chamada só.
    assert (sugerido["titulo"], sugerido["handle"]) == ("Outro canal", "outro")
    assert coletor.pedidos_canais == [[OUTRO]]
    proprio = repo.referencia(C, REF)
    assert (proprio["estado"], proprio["origem"]) == ("sugerido", "estudo")
    assert repo.referencia(C, C) is None  # o próprio canal nunca vira referência

    assert r["videos_coletados"] == 4
    assert set(r["sugeridos_novos"]) == {OUTRO, REF}
    outliers = [v["outlier"] for v in r["top_outliers"]]
    assert outliers == sorted(outliers, reverse=True) and len(outliers) == 3
    assert set(r["top_outliers"][0]) == {"video_id", "titulo", "views", "outlier", "formato"}
    assert r["cota_usada"] == 5  # channels, playlistItems, videos, channelSections, channels
    assert r["canal"]["ref_canal_id"] == REF


def test_estudar_canal_sem_destaque_novo_nao_busca_nomes(repo, relogio, tmp_path):
    coletor = Coletor()
    repo.salvar_referencia(C, OUTRO, titulo="Já", handle=None, estado="descartado",
                           origem="busca", origem_detalhe="x", conta=None)
    r = _estudos(repo, coletor, relogio, tmp_path).estudar_canal(REF, None)
    assert "canais_publicos" not in coletor.chamadas and r["cota_usada"] == 4
    assert repo.referencia(C, OUTRO)["titulo"] == "Já"


def test_estudar_canal_misto_compara_cada_formato_com_o_seu(repo, relogio, tmp_path):
    videos = {
        "s1": _video_api("s1", 20, 90_000, duracao="PT40S"),
        "s2": _video_api("s2", 20, 100_000, duracao="PT50S"),
        "s3": _video_api("s3", 20, 110_000, duracao="PT55S"),
        "l1": _video_api("l1", 20, 900),
        "l2": _video_api("l2", 20, 1000),
        "l3": _video_api("l3", 20, 1100),
    }
    coletor = Coletor(videos=videos)
    coletor.uploads["UUref"] = list(videos)
    _estudos(repo, coletor, relogio, tmp_path).estudar_canal(REF, None)

    pontuacao = {v["video_id"]: v["outlier"] for v in repo.videos_do_canal(C, REF)}
    assert all(p is not None and p < 1.2 for p in pontuacao.values())
    # A mediana do canal é a dos longos: os Shorts não a puxam para cima.
    assert repo.canal_estudado(C, REF)["mediana_views"] == 1000


def test_estudar_canal_respeita_max_videos_e_padrao_do_settings(repo, relogio, tmp_path):
    r = _estudos(repo, Coletor(), relogio, tmp_path).estudar_canal(REF, 2)
    assert r["videos_coletados"] == 2
    r = _estudos(repo, Coletor(), relogio, tmp_path, mente_canal_videos_por_canal=3).estudar_canal(
        REF, None)
    assert r["videos_coletados"] == 3


def test_estudar_canal_lista_nao_e_rebaixada(repo, relogio, tmp_path):
    repo.salvar_referencia(C, REF, titulo="Ref", handle="ref", estado="lista",
                           origem="criador", origem_detalhe=None, conta="pessoa")
    r = _estudos(repo, Coletor(), relogio, tmp_path).estudar_canal(REF, None)
    assert repo.referencia(C, REF)["estado"] == "lista"
    assert r["sugeridos_novos"] == [OUTRO]


def test_estudar_canal_desconhecido_e_recusado(repo, relogio, tmp_path):
    with pytest.raises(RecusaRegra) as e:
        _estudos(repo, Coletor(), relogio, tmp_path).estudar_canal(OUTRO, None)
    assert e.value.codigo == "canal_desconhecido"
    assert repo.canal_estudado(C, OUTRO) is None


def test_estudar_canal_duas_vezes_nao_duplica_e_respeita_regra_de_retrato(
    repo, relogio, tmp_path
):
    coletor = Coletor()
    estudos = _estudos(repo, coletor, relogio, tmp_path)

    def retratos():
        return {v: len(repo.retratos(C, v)) for v in ("v1", "v2", "v3", "v4")}

    estudos.estudar_canal(REF, None)
    assert retratos() == {"v1": 1, "v2": 1, "v3": 0, "v4": 0}  # só com menos de 30 dias

    repo.marcar_transcricao(C, "v1", "ok", None)
    coletor.dados_videos["v1"]["views"] = 1500
    relogio[0] = AGORA + timedelta(hours=2)
    estudos.estudar_canal(REF, None)
    assert retratos() == {"v1": 1, "v2": 1, "v3": 0, "v4": 0}
    assert len(repo.videos_do_canal(C, REF)) == 4
    v1 = repo.video(C, "v1")
    assert v1["views"] == 1500  # upsert atualiza a estatística
    assert v1["transcricao_estado"] == "ok"  # 'pendente' só para vídeo novo

    relogio[0] = AGORA + timedelta(hours=21)
    estudos.estudar_canal(REF, None)
    assert retratos() == {"v1": 2, "v2": 2, "v3": 0, "v4": 0}
    assert repo.retratos(C, "v1")[-1]["views"] == 1500


def test_estatistica_oculta_nao_derruba_estudo(repo, relogio, tmp_path):
    videos = copy.deepcopy(VIDEOS)
    videos["v2"].update(views=None, likes=None, comentarios=None)
    r = _estudos(repo, Coletor(videos=videos), relogio, tmp_path).estudar_canal(REF, None)

    assert r["videos_coletados"] == 4
    v2 = repo.video(C, "v2")
    assert (v2["views"], v2["likes"], v2["comentarios"]) == (None, None, None)
    assert v2["outlier"] is None
    # fora da mediana: só v3 e v4 têm 7+ dias com views, então vale a de todos com views
    assert repo.canal_estudado(C, REF)["mediana_views"] == statistics.median([1000, 2000, 3000])
    assert all(v["video_id"] != "v2" for v in r["top_outliers"])


def test_busca_alem_do_teto_e_recusada_sem_chamar_coletor(repo, relogio, tmp_path):
    coletor = Coletor()
    estudos = _estudos(repo, coletor, relogio, tmp_path, mente_canal_max_buscas_dia=1)

    r = estudos.buscar_canais("astronomia antiga", 10)
    assert r == {"canais": [{"id": OUTRO, "titulo": "Outro", "estado": "sugerido"}],
                 "cota_usada": 100}
    ref = repo.referencia(C, OUTRO)
    assert (ref["origem"], ref["origem_detalhe"]) == ("busca", "astronomia antiga")

    with pytest.raises(RecusaRegra) as e:
        estudos.buscar_canais("outra coisa", 10)
    assert e.value.codigo == "cota_busca_esgotada"
    assert coletor.chamadas.count("buscar") == 1

    relogio[0] = AGORA + timedelta(days=1)  # dia local novo: o teto recomeça
    estudos.buscar_canais("outra coisa", 10)
    assert coletor.chamadas.count("buscar") == 2


def test_busca_com_teto_zero_nunca_chama_coletor(repo, relogio, tmp_path):
    coletor = Coletor()
    with pytest.raises(RecusaRegra):
        _estudos(repo, coletor, relogio, tmp_path, mente_canal_max_buscas_dia=0).buscar_canais(
            "x", 5)
    assert coletor.chamadas == []


def test_estudar_video_sem_transcricao_grava_motivo_e_segue(repo, relogio, tmp_path):
    coletor = Coletor()
    estudos = _estudos(repo, coletor, relogio, tmp_path)

    r = estudos.estudar_video("v1")

    v = repo.video(C, "v1")
    assert v["transcricao_estado"] == "sem_transcricao"
    assert v["transcricao_motivo"] == "TranscriptsDisabled"
    assert v["outlier"] is None  # canal dele não foi estudado
    destino = tmp_path / "estudos" / C / "thumbs" / "v1.jpg"
    assert v["thumbnail_arquivo"] == str(destino) and destino.exists()
    assert len(repo.retratos(C, "v1")) == 1
    assert r["transcricao"] == {"estado": "sem_transcricao", "idioma": None, "trecho": None,
                                "caracteres_total": 0, "motivo": "TranscriptsDisabled"}
    assert r["video"]["video_id"] == "v1"
    assert r["analise_anterior"] is None and r["licoes"] == []
    assert r["cota_usada"] == 1

    # A legenda apareceu depois: o motivo antigo some.
    coletor.transcricoes["v1"] = ResultadoTranscricao("ok", idioma="en", texto="olá mundo")
    r = estudos.estudar_video("v1")
    v = repo.video(C, "v1")
    assert (v["transcricao_estado"], v["transcricao_motivo"]) == ("ok", None)
    assert r["transcricao"]["estado"] == "ok" and r["transcricao"]["trecho"] == "olá mundo"


def test_estudar_video_trecho_de_transcricao_cortado_em_6000(repo, relogio, tmp_path):
    texto = "x" * 9000
    coletor = Coletor(transcricoes={"v1": ResultadoTranscricao("ok", idioma="en", texto=texto)})
    estudos = _estudos(repo, coletor, relogio, tmp_path)

    r = estudos.estudar_video("v1")
    assert r["transcricao"] == {"estado": "ok", "idioma": "en", "trecho": "x" * 6000,
                                "caracteres_total": 9000, "motivo": None}
    assert repo.transcricao(C, "v1")["texto"] == texto  # a íntegra fica guardada

    # Segunda vez: já tem transcrição e thumbnail; só a estatística é relida.
    antes = list(coletor.chamadas)
    r = estudos.estudar_video("v1")
    assert coletor.chamadas[len(antes):] == ["videos"]
    assert r["transcricao"]["trecho"] == "x" * 6000 and r["cota_usada"] == 1


def test_estudar_video_de_canal_estudado_ganha_outlier(repo, relogio, tmp_path):
    coletor = Coletor()
    coletor.dados_videos["v5"] = _video_api("v5", 5, 9000)
    estudos = _estudos(repo, coletor, relogio, tmp_path)
    estudos.estudar_canal(REF, None)

    estudos.estudar_video("v5")
    assert repo.video(C, "v5")["outlier"] is not None


def test_estudar_video_inexistente_e_recusado(repo, relogio, tmp_path):
    with pytest.raises(RecusaRegra) as e:
        _estudos(repo, Coletor(), relogio, tmp_path).estudar_video("nao-existe")
    assert e.value.codigo == "video_desconhecido"
    assert repo.video(C, "nao-existe") is None


def test_licao_amostra_contada_pelo_codigo(repo, relogio, tmp_path):
    estudos = _estudos(repo, Coletor(), relogio, tmp_path)
    estudos.estudar_canal(REF, None)

    r = estudos.registrar_licao(Licao(regra="Gancho com pergunta", confianca="alta",
                                      videos=["v1", "v1", "v2"]))
    assert r["amostra"] == 2 and r["confianca"] == "baixa"
    licao = repo.licoes(C)[0]
    assert licao["id"] == r["licao_id"]
    assert (licao["amostra"], licao["confianca"], licao["videos"]) == (2, "baixa", ["v1", "v2"])


def test_licao_com_video_nao_estudado_e_recusada(repo, relogio, tmp_path):
    estudos = _estudos(repo, Coletor(), relogio, tmp_path)
    estudos.estudar_canal(REF, None)

    with pytest.raises(RecusaRegra) as e:
        estudos.registrar_licao(Licao(regra="r", confianca="media", videos=["v1", "vx", "vy"]))
    assert e.value.codigo == "video_nao_estudado"
    assert "vx" in str(e.value) and "vy" in str(e.value) and "v1" not in str(e.value)
    assert repo.licoes(C) == []


def test_analise_exige_video_estudado(repo, relogio, tmp_path):
    estudos = _estudos(repo, Coletor(), relogio, tmp_path)
    analise = Analise(video_id="v1", abertura="a", estrutura="e", padrao_titulo="p",
                      por_que_funcionou="w")
    with pytest.raises(RecusaRegra) as e:
        estudos.registrar_analise(analise)
    assert e.value.codigo == "video_nao_estudado"

    estudos.estudar_video("v1")
    estudos.registrar_analise(analise)
    assert repo.ultima_analise(C, "v1")["analise"]["abertura"] == "a"
    assert estudos.estudar_video("v1")["analise_anterior"]["analise"]["abertura"] == "a"


def test_resolver_referencia_invalida_e_inexistente(repo, relogio, tmp_path):
    coletor = Coletor()
    estudos = _estudos(repo, coletor, relogio, tmp_path)

    with pytest.raises(ValueError, match="referencia_invalida"):
        estudos.resolver_referencia("https://vimeo.com/x", "pessoa")
    assert coletor.chamadas == []  # texto que não é canal não gasta cota

    with pytest.raises(KeyError, match="canal_nao_encontrado"):
        estudos.resolver_referencia("@naoexiste", "pessoa")
    assert repo.referencias(C) == []
    assert _total_cota(repo) == 1  # a consulta gastou cota, e ela fica registrada

    ref = estudos.resolver_referencia(" https://www.youtube.com/@ref/ ", "pessoa")
    assert (ref["ref_canal_id"], ref["estado"], ref["origem"], ref["conta_id"]) == (
        REF, "lista", "criador", "pessoa")
    assert estudos.resolver_referencia(f"youtube.com/channel/{REF}", "pessoa")[
        "ref_canal_id"] == REF
    assert len(repo.referencias(C)) == 1


def test_toda_unidade_vai_para_a_tabela_e_o_orcamento(db, repo, relogio, tmp_path):
    orcamento = Orcamento(
        LimitesOrcamento(max_ferramentas=100, max_tokens=10**9, max_custo_usd=100.0,
                         custo_dia_restante_usd=100.0, max_cota=10_000),
        "claude-sonnet-5-5",
    )
    estudos = _estudos(repo, Coletor(), relogio, tmp_path, sessao_id="s1", orcamento=orcamento)

    usadas = [
        estudos.estudar_canal(REF, None)["cota_usada"],
        estudos.buscar_canais("tema", 5)["cota_usada"],
        estudos.estudar_video("v1")["cota_usada"],
        estudos.estudar_video("v1")["cota_usada"],
    ]
    estudos.listar_estudos(None, None, None, 10)
    estudos.listar_referencias()

    assert usadas == [5, 100, 1, 1]  # o 5º é o channels dos nomes dos destaques novos
    assert _total_cota(repo) == orcamento.uso.cota == sum(usadas)
    with db.connection() as conn:
        linhas = conn.execute(
            "SELECT sessao_id, operacao, unidades FROM mente_canal_cota").fetchall()
    assert {r["sessao_id"] for r in linhas} == {"s1"}
    assert sum(r["unidades"] for r in linhas if r["operacao"] == "search") == 100


def test_listagens_sem_cota(repo, relogio, tmp_path):
    coletor = Coletor()
    estudos = _estudos(repo, coletor, relogio, tmp_path)
    estudos.estudar_canal(REF, None)
    antes = len(coletor.chamadas)

    r = estudos.listar_estudos(REF, "short", None, 10)
    assert [v["video_id"] for v in r["videos"]] == ["v2"]
    assert [c["ref_canal_id"] for c in r["canais"]] == [REF]
    assert {x["ref_canal_id"] for x in estudos.listar_referencias()["referencias"]} == {REF, OUTRO}
    assert len(coletor.chamadas) == antes


# --- coleta aberta ----------------------------------------------------------
from forge.domain.mente_canal_demanda import ROTULO_HEATMAP  # noqa: E402
from forge.repositories.demanda import DemandaRepository  # noqa: E402
from forge.services.demanda import DemandaService  # noqa: E402
from forge.services.mente_canal_coleta_aberta import ResultadoAberto  # noqa: E402

PONTOS = [{"start_time": float(i * 10), "end_time": float(i * 10 + 10),
           "value": 1.0 if i != 3 else 5.0} for i in range(10)]
SEGMENTOS = [{"start": 30.0, "duration": 8.0, "text": "fala do pico"},
             {"start": 0.0, "duration": 5.0, "text": "abertura"}]
TRANSCRICAO_OK = ResultadoTranscricao(
    "ok", idioma="pt", texto="abertura fala do pico", segmentos=SEGMENTOS)


class Aberto:
    def __init__(self, video=None, comentarios=None, busca=None):
        self.r_video = video or ResultadoAberto(
            "ok", {"video_id": "v1", "heatmap": PONTOS, "capitulos": [{"title": "c"}]},
            operacao="aberta.video")
        self.r_comentarios = comentarios or ResultadoAberto(
            "ok", [{"comentario_id": "c1", "texto": "Como funciona?", "curtidas": 3,
                    "resposta": False, "publicado_em": None},
                   {"comentario_id": "c2", "texto": "x" * 400, "curtidas": 9,
                    "resposta": False, "publicado_em": None}],
            operacao="aberta.comentarios")
        self.r_busca = busca or ResultadoAberto(
            "ok", [{"video_id": "b1", "titulo": "t", "channel_id": "x", "views": 10,
                    "duracao": 60, "publicado_em": None}], operacao="aberta.busca")
        self.chamadas: list[str] = []

    def video(self, video_id):
        self.chamadas.append("video")
        return self.r_video

    def comentarios(self, video_id, maximo):
        self.chamadas.append("comentarios")
        self.maximo = maximo
        return self.r_comentarios

    def buscar_videos(self, consulta, maximo):
        self.chamadas.append("busca")
        return self.r_busca

    def sugestoes(self, termo):
        return ResultadoAberto("ok", [termo + " a"], operacao="aberta.sugestoes")

    def estado(self):
        return {"bloqueado_ate": "2026-11-26T18:00:00+00:00"}


def _com_aberto(repo, relogio, tmp_path, aberto, coletor=None, **kw):
    coletor = coletor or Coletor(transcricoes={"v1": TRANSCRICAO_OK})
    return coletor, EstudosMente(
        repo, coletor, C, sessao_id=None, orcamento=None,
        settings=_settings(tmp_path), agora=lambda: relogio[0], aberto=aberto, **kw)


def test_estudar_video_traz_picos_com_trecho(repo, relogio, tmp_path):
    _, estudos = _com_aberto(repo, relogio, tmp_path, Aberto())
    r = estudos.estudar_video("v1")
    heat = r["aberto"]["heatmap"]
    assert heat["rotulo"] == ROTULO_HEATMAP
    assert heat["picos"][0]["trecho"] == "fala do pico"
    assert r["aberto"]["estado"] == "ok" and r["aberto"]["capitulos"] == [{"title": "c"}]


def test_estudar_video_leva_os_picos_dentro_do_limite_de_saida(repo, relogio, tmp_path):
    from forge.services.mente_canal_execucao import LIMITE_SAIDA, _normalizar, _texto_para_modelo

    longa = ResultadoTranscricao("ok", idioma="pt", texto="palavra " * 1000, segmentos=SEGMENTOS)
    coletor = Coletor(videos={"v1": _video_api("v1", 2, 1000, descricao="d" * 3000)},
                      transcricoes={"v1": longa})
    _, estudos = _com_aberto(repo, relogio, tmp_path, Aberto(), coletor=coletor)
    saida = _normalizar(estudos.estudar_video("v1"))
    texto = _texto_para_modelo(saida)
    assert len(json.dumps(saida, ensure_ascii=False)) > LIMITE_SAIDA  # o corte acontece
    assert "…[truncado:" in texto and '"picos"' in texto and "fala do pico" in texto


def test_estudar_video_limita_capitulos_ao_modelo(repo, relogio, tmp_path):
    capitulos = [{"start_time": float(i), "title": f"{i}-" + "t" * 200, "end_time": float(i + 1)}
                 for i in range(30)]
    aberto = Aberto(video=ResultadoAberto(
        "ok", {"video_id": "v1", "heatmap": PONTOS, "capitulos": capitulos}, operacao="aberta.video"))
    _, estudos = _com_aberto(repo, relogio, tmp_path, aberto)
    devolvidos = estudos.estudar_video("v1")["aberto"]["capitulos"]
    assert len(devolvidos) == 20 and all(len(c["title"]) == 80 for c in devolvidos)
    assert devolvidos[0]["start_time"] == 0.0
    assert len(repo.heatmap(C, "v1")["capitulos"]) == 30  # o gravado fica inteiro


def test_estudar_video_com_heatmap_quebrado_segue_o_estudo(repo, relogio, tmp_path):
    class Quebrado(Aberto):
        def video(self, video_id):
            raise RuntimeError("extração inesperada")

    _, estudos = _com_aberto(repo, relogio, tmp_path, Quebrado())
    r = estudos.estudar_video("v1")
    assert r["aberto"]["estado"] == "erro" and r["aberto"]["heatmap"] is None
    assert r["video"]["video_id"] == "v1" and r["transcricao"]["estado"] == "ok"


def test_estudar_video_sem_aberto_devolve_none(repo, relogio, tmp_path):
    r = _estudos(repo, Coletor(), relogio, tmp_path).estudar_video("v1")
    assert r["aberto"] is None


def test_estudar_video_sem_heatmap_grava_estado(repo, relogio, tmp_path):
    aberto = Aberto(video=ResultadoAberto("sem_dado", operacao="aberta.video"))
    _, estudos = _com_aberto(repo, relogio, tmp_path, aberto)
    r = estudos.estudar_video("v1")
    assert repo.heatmap(C, "v1")["estado"] == "sem_heatmap"
    assert r["aberto"]["estado"] == "sem_dado" and r["aberto"]["heatmap"] is None
    estudos.estudar_video("v1")
    assert aberto.chamadas == ["video"]


def test_estudar_video_bloqueado_segue_sem_aberto(repo, relogio, tmp_path):
    aberto = Aberto(video=ResultadoAberto("bloqueado", motivo="disjuntor_aberto"))
    _, estudos = _com_aberto(repo, relogio, tmp_path, aberto)
    r = estudos.estudar_video("v1")
    assert r["aberto"]["estado"] == "bloqueado" and r["aberto"]["heatmap"] is None
    assert r["video"]["video_id"] == "v1" and r["transcricao"]["estado"] == "ok"
    assert repo.heatmap(C, "v1") is None


def test_estudar_video_recoleta_heatmap_vencido(repo, relogio, tmp_path):
    aberto = Aberto()
    _, estudos = _com_aberto(repo, relogio, tmp_path, aberto)
    estudos.estudar_video("v1")
    relogio[0] = AGORA + timedelta(days=8)
    estudos.estudar_video("v1")
    assert aberto.chamadas == ["video", "video"]


def test_estudar_video_completa_segmentos_antigos(repo, relogio, tmp_path):
    coletor, estudos = _com_aberto(repo, relogio, tmp_path, Aberto())
    estudos.estudar_video("v1")
    repo.salvar_transcricao(C, "v1", "pt", "abertura fala do pico", None)
    antes = coletor.chamadas.count("transcricao")
    estudos.estudar_video("v1")
    assert coletor.chamadas.count("transcricao") == antes + 1
    assert repo.transcricao(C, "v1")["segmentos"] == SEGMENTOS


def test_registra_chamada_aberta_na_cota_com_zero(repo, relogio, tmp_path):
    _, estudos = _com_aberto(repo, relogio, tmp_path, Aberto())
    estudos.estudar_video("v1")
    with repo.db.connection() as conn:
        linhas = conn.execute(
            "SELECT unidades FROM mente_canal_cota WHERE operacao='aberta.video'").fetchall()
    assert [linha[0] for linha in linhas] == [0]


def test_ler_comentarios_aceita_catalogo_proprio(repo, relogio, tmp_path):
    _, estudos = _com_aberto(repo, relogio, tmp_path, Aberto(),
                             no_catalogo=lambda v: v == "propriovid01")
    r = estudos.ler_comentarios("propriovid01", 5)
    assert r["estado"] == "ok" and r["total"] == 2 and not r["do_cache"]
    assert r["mais_curtidos"][0]["curtidas"] == 9
    assert len(r["mais_curtidos"][0]["texto"]) == 300
    assert [p["texto"] for p in r["perguntas"]] == ["Como funciona?"]


def test_ler_comentarios_recusa_desconhecido(repo, relogio, tmp_path):
    _, estudos = _com_aberto(repo, relogio, tmp_path, Aberto())
    with pytest.raises(RecusaRegra) as e:
        estudos.ler_comentarios("desconhecido", 5)
    assert e.value.codigo == "video_nao_estudado"


def test_ler_comentarios_cache_7_dias(repo, relogio, tmp_path):
    aberto = Aberto()
    _, estudos = _com_aberto(repo, relogio, tmp_path, aberto)
    estudos.estudar_video("v1")
    estudos.ler_comentarios("v1", 5)
    assert estudos.ler_comentarios("v1", 5)["do_cache"] is True
    relogio[0] = AGORA + timedelta(days=8)
    assert estudos.ler_comentarios("v1", 5)["do_cache"] is False
    assert aberto.chamadas.count("comentarios") == 2
    assert aberto.maximo == 200


def test_buscar_videos_bloqueado_vira_recusa(repo, relogio, tmp_path):
    aberto = Aberto(busca=ResultadoAberto("bloqueado", motivo="disjuntor_aberto"))
    _, estudos = _com_aberto(repo, relogio, tmp_path, aberto)
    with pytest.raises(RecusaRegra) as e:
        estudos.buscar_videos("tema", 5)
    assert e.value.codigo == "coleta_aberta_bloqueada" and "18:00" in str(e.value)


def test_buscar_videos_limite_e_ok(repo, relogio, tmp_path):
    aberto = Aberto(busca=ResultadoAberto("limite", motivo="limite_coleta_aberta"))
    _, estudos = _com_aberto(repo, relogio, tmp_path, aberto)
    with pytest.raises(RecusaRegra) as e:
        estudos.buscar_videos("tema", 5)
    assert e.value.codigo == "limite_coleta_aberta"
    _, ok = _com_aberto(repo, relogio, tmp_path, Aberto())
    r = ok.buscar_videos("tema", 5)
    assert r["estado"] == "ok" and r["concorrencia"]["total"] == 1
    assert r["motivo"] is None


def test_buscar_videos_incompleta_diz_o_motivo(repo, relogio, tmp_path):
    sem_views = [{"video_id": "v1", "titulo": "T", "canal_id": None, "views": None,
                  "duracao": 90, "publicado_em": None}]
    aberto = Aberto(busca=ResultadoAberto("ok", sem_views, motivo="busca_incompleta",
                                          operacao="aberta.busca"))
    _, estudos = _com_aberto(repo, relogio, tmp_path, aberto)
    r = estudos.buscar_videos("tema", 5)
    assert r["motivo"] == "busca_incompleta" and r["resultados"][0]["video_id"] == "v1"


def test_pesquisar_demanda(repo, db, relogio, tmp_path):
    _, sem = _com_aberto(repo, relogio, tmp_path, None)
    with pytest.raises(RecusaRegra) as e:
        sem.pesquisar_demanda("x")
    assert e.value.codigo == "coleta_aberta_desligada"
    aberto = Aberto()
    servico = DemandaService(DemandaRepository(db), aberto, _settings(tmp_path),
                             agora=lambda: relogio[0])
    _, estudos = _com_aberto(repo, relogio, tmp_path, aberto, demanda=servico)
    assert estudos.pesquisar_demanda("Tema")["termo"] == "tema"
    with repo.db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM mente_canal_cota").fetchone()[0] == 0


# --- Task 4: fatia do dia ----------------------------------------------------
def _lista(repo, ref=REF, titulo="Referência"):
    repo.salvar_referencia(C, ref, titulo=titulo, handle=None, estado="lista", origem="criador",
                           origem_detalhe=None, conta=None)


def _canal_estudado_ha(repo, ref, dias):
    repo.salvar_canal_estudado(C, {"ref_canal_id": ref, "titulo": "t"})
    with repo.db.transaction(immediate=True) as conn:
        conn.execute("UPDATE mente_canal_canais_estudados SET estudado_em=? WHERE ref_canal_id=?",
                     ((AGORA - timedelta(days=dias)).isoformat(), ref))


def _video_estudado(repo, video_id, outlier, dias, canal=REF, analise=False):
    repo.salvar_video(C, {
        "video_id": video_id, "ref_canal_id": canal, "titulo": f"T {video_id}", "formato": "longo",
        "outlier": outlier, "transcricao_estado": "pendente"})
    with repo.db.transaction(immediate=True) as conn:
        conn.execute("UPDATE mente_canal_videos_estudados SET estudado_em=? WHERE video_id=?",
                     ((AGORA - timedelta(days=dias)).isoformat(), video_id))
    if analise:
        repo.gravar_analise(C, video_id, None, {"x": 1})


def _fatia(repo, relogio, tmp_path, **kw):
    return _estudos(repo, Coletor(), relogio, tmp_path, **kw).fatia_do_dia()


def test_fatia_canal_nunca_estudado_vence(repo, relogio, tmp_path):
    _lista(repo)
    _video_estudado(repo, "v1", 3.1, 30)
    f = _fatia(repo, relogio, tmp_path)
    assert f == {"tipo": "canal", "canal_id": REF, "titulo": "Referência", "estudado_em": None}


def test_fatia_canal_estudado_ha_3_dias_nao_e_devido(repo, relogio, tmp_path):
    _lista(repo)
    _canal_estudado_ha(repo, REF, 3)
    assert _fatia(repo, relogio, tmp_path) == {"tipo": "nada"}
    _canal_estudado_ha(repo, REF, 7)
    assert _fatia(repo, relogio, tmp_path)["tipo"] == "canal"


def test_fatia_videos_quando_mais_atrasados_que_o_canal(repo, relogio, tmp_path):
    _lista(repo)
    _canal_estudado_ha(repo, REF, 8)
    _video_estudado(repo, "v1", 3.1, 20)
    _video_estudado(repo, "v2", 2.4, 15)
    _video_estudado(repo, "v3", 1.5, 40)  # abaixo do corte de outlier
    _video_estudado(repo, "v4", 5.0, 40, analise=True)  # já analisado
    f = _fatia(repo, relogio, tmp_path)
    assert f["tipo"] == "videos" and f["canal_id"] == REF
    assert f["videos"] == [
        {"video_id": "v1", "titulo": "T v1", "outlier": 3.1},
        {"video_id": "v2", "titulo": "T v2", "outlier": 2.4},
    ]


def test_fatia_canal_vence_o_empate_e_o_video_menos_atrasado(repo, relogio, tmp_path):
    _lista(repo)
    _canal_estudado_ha(repo, REF, 20)
    _video_estudado(repo, "v1", 3.1, 20)
    assert _fatia(repo, relogio, tmp_path)["tipo"] == "canal"
    _canal_estudado_ha(repo, REF, 8)
    assert _fatia(repo, relogio, tmp_path)["tipo"] == "videos"


def test_fatia_nada_sem_lista_nem_outlier(repo, relogio, tmp_path):
    _video_estudado(repo, "v1", 1.5, 30)
    repo.salvar_referencia(C, OUTRO, titulo="x", handle=None, estado="sugerido", origem="busca",
                           origem_detalhe=None, conta=None)
    assert _fatia(repo, relogio, tmp_path) == {"tipo": "nada"}
