import json
from datetime import datetime, timedelta, timezone

import pytest

from forge.infrastructure.config import Settings

AGORA = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)


def run_short_aprovada(tmp_path):
    run = run_aprovada(tmp_path)
    video = run / "video"
    (video / "thumbnail.jpg").unlink()
    (video / "legendas.srt").unlink()
    dados = json.loads((video / "embalagem.json").read_text(encoding="utf-8"))
    dados["formato"] = "short"
    dados.pop("thumbnail")
    (video / "embalagem.json").write_text(json.dumps(dados), encoding="utf-8")
    return run


def run_aprovada(tmp_path, aprovado=True):
    video = tmp_path / "run" / "video"
    video.mkdir(parents=True)
    (video / "final.mp4").write_bytes(b"x" * 10)
    (video / "thumbnail.jpg").write_bytes(b"\xff\xd8")
    (video / "legendas.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nOi\n", encoding="utf-8")
    (video / "validation.json").write_text(json.dumps({"approved": aprovado}), encoding="utf-8")
    (video / "embalagem.json").write_text(json.dumps({
        "titulos": [{"texto": "Primeiro título", "angulo": "pergunta"},
                    {"texto": "Segundo título", "angulo": "benefício"}],
        "thumbnail": {"texto": "x", "prompt": "y"},
        "descricao": "Descrição completa",
        "tags": ["a", "b"],
        "comentario_fixado": "Pergunta?",
    }), encoding="utf-8")
    return tmp_path / "run"


class FakeCliente:
    def __init__(self, falhar_em=None, erro=None):
        self.chamadas = []
        self.falhar_em = falhar_em
        self.erro = erro

    def _talvez_falhar(self, nome):
        if self.falhar_em == nome:
            self.falhar_em = None
            raise self.erro

    def iniciar_upload(self, metadados, tamanho):
        self.chamadas.append(("iniciar", metadados, tamanho))
        self._talvez_falhar("iniciar")
        return "https://sessao"

    def enviar_arquivo(self, sessao, arquivo, *, inicio, ao_avancar=None):
        self.chamadas.append(("enviar", sessao, inicio))
        if ao_avancar:
            ao_avancar(4)
        self._talvez_falhar("enviar")
        return {"id": "vid123"}

    def definir_thumbnail(self, video_id, caminho):
        self.chamadas.append(("thumbnail", video_id))
        self._talvez_falhar("thumbnail")

    def enviar_legenda(self, video_id, caminho, *, idioma, nome):
        self.chamadas.append(("legenda", video_id, idioma))
        self._talvez_falhar("legenda")


def settings():
    return Settings(_env_file=None)


def publicar(run, cliente, **kwargs):
    from forge.services.publicacao import publicar as alvo
    kwargs.setdefault("titulo", None)
    kwargs.setdefault("publicar_em", None)
    return alvo(run, cliente=cliente, settings=settings(), agora=lambda: AGORA, **kwargs)


def test_publica_privado_com_metadados_thumbnail_e_legenda(tmp_path):
    run = run_aprovada(tmp_path)
    cliente = FakeCliente()
    estado = publicar(run, cliente)
    assert estado.etapa == "concluida"
    assert estado.video_id == "vid123"
    assert estado.url == "https://studio.youtube.com/video/vid123/edit"
    metadados = cliente.chamadas[0][1]
    assert metadados["snippet"] == {
        "title": "Primeiro título", "description": "Descrição completa",
        "tags": ["a", "b"], "categoryId": "27",
        "defaultLanguage": "pt-BR", "defaultAudioLanguage": "pt-BR",
    }
    assert metadados["status"] == {
        "privacyStatus": "private", "selfDeclaredMadeForKids": False,
        "containsSyntheticMedia": True, "embeddable": True, "license": "youtube",
    }
    assert [c[0] for c in cliente.chamadas] == ["iniciar", "enviar", "thumbnail", "legenda"]
    gravado = json.loads((run / "video" / "publicacao.json").read_text(encoding="utf-8"))
    assert gravado["etapa"] == "concluida" and gravado["thumbnail"] == "ok"


def test_upload_privado_invalida_apenas_o_canal_publicado(tmp_path):
    from forge.repositories.connection import Database
    from forge.repositories.schema import init_db
    from forge.services.publicacao import publicar

    s = Settings(_env_file=None, studio_db_path=tmp_path / "studio.db")
    db = Database(s.studio_db_path)
    init_db(db)
    with db.transaction() as conn:
        conn.executemany("""INSERT INTO leituras_canal(chave,canal_id,tipo,proxima)
                            VALUES(?,?,'catalogo',99)""", [("a","A"), ("b","B")])
    publicar(run_aprovada(tmp_path), cliente=FakeCliente(), settings=s, titulo=None,
             publicar_em=None, canal_id="A")
    with db.connection() as conn:
        assert dict(conn.execute("SELECT canal_id,proxima FROM leituras_canal")) == {"A": 0, "B": 99}
        assert conn.execute("SELECT COUNT(*) FROM catalogo_canal").fetchone()[0] == 0


def test_titulo_escolhido_e_agendamento_em_utc(tmp_path):
    run = run_aprovada(tmp_path)
    cliente = FakeCliente()
    quando = datetime(2026, 11, 21, 18, 0, tzinfo=timezone(timedelta(hours=-3)))
    publicar(run, cliente, titulo="Segundo título", publicar_em=quando)
    metadados = cliente.chamadas[0][1]
    assert metadados["snippet"]["title"] == "Segundo título"
    assert metadados["status"]["privacyStatus"] == "private"
    assert metadados["status"]["publishAt"] == "2026-11-21T21:00:00Z"


@pytest.mark.parametrize("quando", [
    AGORA + timedelta(minutes=5), AGORA - timedelta(days=1), datetime(2026, 11, 21, 18, 0),
])
def test_agendamento_invalido_e_recusado_sem_chamar_api(tmp_path, quando):
    from forge.services.publicacao import PublicacaoRecusada
    cliente = FakeCliente()
    with pytest.raises(PublicacaoRecusada):
        publicar(run_aprovada(tmp_path), cliente, publicar_em=quando)
    assert cliente.chamadas == []


@pytest.mark.parametrize("titulo", ["", "a" * 101, "Título com <tag>"])
def test_titulo_invalido_e_recusado(tmp_path, titulo):
    from forge.services.publicacao import PublicacaoRecusada
    with pytest.raises(PublicacaoRecusada):
        publicar(run_aprovada(tmp_path), FakeCliente(), titulo=titulo)


def test_run_nao_aprovada_e_recusada(tmp_path):
    from forge.services.publicacao import PublicacaoRecusada
    cliente = FakeCliente()
    with pytest.raises(PublicacaoRecusada, match="validação"):
        publicar(run_aprovada(tmp_path, aprovado=False), cliente)
    assert cliente.chamadas == []
    assert not (tmp_path / "run" / "video" / "publicacao.json").exists()


def test_queda_no_envio_retoma_a_mesma_sessao_sem_novo_upload(tmp_path):
    from forge.services.youtube import YouTubeError
    run = run_aprovada(tmp_path)
    cliente = FakeCliente(falhar_em="enviar", erro=YouTubeError("caiu"))
    with pytest.raises(YouTubeError):
        publicar(run, cliente)
    from forge.services.publicacao import ler_estado
    falho = ler_estado(run)
    assert falho.etapa == "falhou" and falho.erro == "caiu"
    assert falho.upload_uri == "https://sessao" and falho.bytes_enviados == 4

    estado = publicar(run, cliente)
    assert estado.etapa == "concluida"
    assert [c[0] for c in cliente.chamadas].count("iniciar") == 1
    assert ("enviar", "https://sessao", 4) in cliente.chamadas


def test_sessao_expirada_recomeca_o_upload_uma_vez(tmp_path):
    from forge.services.youtube import YouTubeSessaoExpirada
    run = run_aprovada(tmp_path)
    cliente = FakeCliente(falhar_em="enviar", erro=YouTubeSessaoExpirada("expirou"))
    estado = publicar(run, cliente)
    assert estado.etapa == "concluida"
    assert [c[0] for c in cliente.chamadas].count("iniciar") == 2


def test_thumbnail_recusada_vira_aviso_e_conclui(tmp_path):
    from forge.services.youtube import YouTubeError
    run = run_aprovada(tmp_path)
    estado = publicar(run, FakeCliente(falhar_em="thumbnail", erro=YouTubeError("canal não verificado")))
    assert estado.etapa == "concluida"
    assert estado.thumbnail == "recusada"
    assert any("thumbnail_recusada" in aviso for aviso in estado.avisos)


def test_cota_na_legenda_falha_e_retomada_so_refaz_a_legenda(tmp_path):
    from forge.services.youtube import YouTubeQuotaError
    run = run_aprovada(tmp_path)
    cliente = FakeCliente(falhar_em="legenda", erro=YouTubeQuotaError("cota"))
    with pytest.raises(YouTubeQuotaError):
        publicar(run, cliente)
    cliente.chamadas.clear()
    estado = publicar(run, cliente)
    assert estado.etapa == "concluida"
    assert [c[0] for c in cliente.chamadas] == ["legenda"]


def test_publicacao_concluida_nao_sobe_de_novo(tmp_path):
    from forge.services.publicacao import JaPublicado
    run = run_aprovada(tmp_path)
    publicar(run, FakeCliente())
    cliente = FakeCliente()
    with pytest.raises(JaPublicado):
        publicar(run, cliente)
    assert cliente.chamadas == []


def test_estado_sem_publicacao_e_none(tmp_path):
    from forge.services.publicacao import ler_estado
    assert ler_estado(run_aprovada(tmp_path)) is None


def test_short_nao_envia_thumbnail_nem_srt(tmp_path):
    run = run_short_aprovada(tmp_path)
    cliente = FakeCliente()
    estado = publicar(run, cliente)
    nomes = [c[0] for c in cliente.chamadas]
    assert "thumbnail" not in nomes and "legenda" not in nomes
    assert estado.etapa == "concluida"
    assert (estado.thumbnail, estado.legenda) == ("ok", "ok")
    assert estado.avisos == []
    assert estado.thumbnail_sha256 is None


def test_retomada_de_short_nao_sobe_segundo_video(tmp_path):
    from forge.services.publicacao import YouTubeError
    run = run_short_aprovada(tmp_path)
    cliente = FakeCliente(falhar_em="enviar", erro=YouTubeError("caiu"))
    with pytest.raises(YouTubeError):
        publicar(run, cliente)
    estado = publicar(run, cliente)
    assert estado.etapa == "concluida"
    assert [c[0] for c in cliente.chamadas].count("iniciar") == 1
    assert "thumbnail" not in [c[0] for c in cliente.chamadas]


# --- Short derivado: ordem do longo ---------------------------------------

class FakeClienteComLongo(FakeCliente):
    def __init__(self, privacidade="public", publicar_em=None, erro_situacao=None, **kw):
        super().__init__(**kw)
        self.situacao = {"titulo": "Título do longo", "privacidade": privacidade,
                         "publicar_em": publicar_em}
        self.erro_situacao = erro_situacao

    def situacao_video(self, video_id):
        self.chamadas.append(("situacao", video_id))
        if self.erro_situacao:
            raise self.erro_situacao
        return self.situacao

    @property
    def uploads(self):
        return [c for c in self.chamadas if c[0] == "iniciar"]


def run_short_derivado(tmp_path, com_longo=True):
    run = run_short_aprovada(tmp_path)
    (run / "video" / "origem.json").write_text(json.dumps(
        {"origem_run_id": "longo-1", "origem_tema": "Tema"}), encoding="utf-8")
    if com_longo:
        (tmp_path / "longo-1" / "video").mkdir(parents=True)
        (tmp_path / "longo-1" / "video" / "publicacao.json").write_text(json.dumps({
            "etapa": "concluida", "titulo": "Longo", "video_id": "LONGOvid123"}), encoding="utf-8")
    return run


def publicar_derivado(run, cliente, **kwargs):
    return publicar(run, cliente, runs_root=run.parent, **kwargs)


def test_derivado_sem_longo_recusa(tmp_path):
    from forge.services.publicacao import PublicacaoRecusada, ler_estado
    run = run_short_derivado(tmp_path, com_longo=False)
    cliente = FakeClienteComLongo()
    with pytest.raises(PublicacaoRecusada, match="Publique o vídeo longo antes"):
        publicar_derivado(run, cliente)
    assert cliente.uploads == []
    assert ler_estado(run).etapa == "falhou"


def test_longo_publico_aceita_privado_e_agendado(tmp_path):
    run = run_short_derivado(tmp_path)
    assert publicar_derivado(run, FakeClienteComLongo("public")).etapa == "concluida"
    (run / "video" / "publicacao.json").unlink()
    estado = publicar_derivado(
        run, FakeClienteComLongo("public"), publicar_em=AGORA + timedelta(days=1))
    assert estado.publicar_em == "2026-11-21T12:00:00Z"


def test_longo_agendado_exige_data_igual_ou_posterior(tmp_path):
    from forge.services.publicacao import PublicacaoRecusada
    run = run_short_derivado(tmp_path)
    data_longo = "2026-11-25T18:00:00Z"
    depois = datetime(2026, 11, 25, 18, 0, tzinfo=timezone.utc)
    for quando in (None, depois - timedelta(hours=1)):
        cliente = FakeClienteComLongo("private", data_longo)
        with pytest.raises(PublicacaoRecusada, match="agendado para 2026-11-25T18:00:00Z"):
            publicar_derivado(run, cliente, publicar_em=quando)
        assert cliente.uploads == []
    estado = publicar_derivado(run, FakeClienteComLongo("private", data_longo), publicar_em=depois)
    assert estado.etapa == "concluida"


@pytest.mark.parametrize("privacidade", ["private", "unlisted", "", "estranho"])
def test_longo_privado_sem_data_so_privado(tmp_path, privacidade):
    from forge.services.publicacao import PublicacaoRecusada
    run = run_short_derivado(tmp_path)
    cliente = FakeClienteComLongo(privacidade)
    with pytest.raises(PublicacaoRecusada, match="privado e sem data"):
        publicar_derivado(run, cliente, publicar_em=AGORA + timedelta(days=1))
    assert cliente.uploads == []
    assert publicar_derivado(run, FakeClienteComLongo(privacidade)).etapa == "concluida"


def test_descricao_ganha_link_do_longo(tmp_path):
    run = run_short_derivado(tmp_path)
    cliente = FakeClienteComLongo()
    publicar_derivado(run, cliente)
    meta = cliente.uploads[0][1]
    assert meta["snippet"]["description"].endswith(
        "\n\nVídeo completo: Título do longo — https://youtu.be/LONGOvid123")


def test_retomada_nao_reconfere(tmp_path):
    from forge.services.publicacao import YouTubeError
    run = run_short_derivado(tmp_path)
    cliente = FakeClienteComLongo(falhar_em="enviar", erro=YouTubeError("caiu"))
    with pytest.raises(YouTubeError):
        publicar_derivado(run, cliente)
    cliente.erro_situacao = YouTubeError("API fora")
    estado = publicar_derivado(run, cliente)
    assert estado.etapa == "concluida"
    assert [c[0] for c in cliente.chamadas].count("situacao") == 1


def test_api_youtube_fora_na_conferencia_falha_sem_subir(tmp_path):
    from forge.services.publicacao import YouTubeError, ler_estado
    run = run_short_derivado(tmp_path)
    cliente = FakeClienteComLongo(erro_situacao=YouTubeError("API fora"))
    with pytest.raises(YouTubeError):
        publicar_derivado(run, cliente)
    assert cliente.uploads == []
    estado = ler_estado(run)
    assert estado.etapa == "falhou" and estado.erro == "API fora"
    assert publicar_derivado(run, FakeClienteComLongo()).etapa == "concluida"


def test_short_do_zero_e_longo_inalterados(tmp_path):
    for fabrica in (run_short_aprovada, run_aprovada):
        pasta = tmp_path / fabrica.__name__
        pasta.mkdir()
        cliente = FakeClienteComLongo()
        estado = publicar(fabrica(pasta), cliente)
        assert estado.etapa == "concluida"
        assert [c[0] for c in cliente.chamadas].count("situacao") == 0
        assert cliente.uploads[0][1]["snippet"]["description"] == "Descrição completa"


# --- Publicador: a conferência não segura a trava global -------------------

class _CanaisFake:
    def listar(self):
        return ["UC1"]

    def padrao(self):
        return "UC1"

    def titulo(self, canal_id):
        return "Canal"

    def credenciais(self, canal_id):
        return object()


def _publicador(cliente):
    from forge.services.publicacao import Publicador
    return Publicador(settings(), canais=_CanaisFake(), cliente_factory=lambda c: cliente,
                      iniciar_thread=lambda alvo: None)


def _run_derivado_em(raiz, nome):
    pasta = raiz / nome
    pasta.mkdir()
    run = run_short_derivado(pasta, com_longo=False)
    return run


def test_conferencia_lenta_nao_trava_outras_runs_nem_o_em_andamento(tmp_path, monkeypatch):
    import threading
    from forge.services.publicacao import PublicacaoEmAndamento
    run_a = _run_derivado_em(tmp_path, "a")
    run_b = run_aprovada(tmp_path / "b") if (tmp_path / "b").mkdir() is None else None
    entrou, liberar = threading.Event(), threading.Event()

    class Lento(FakeClienteComLongo):
        def situacao_video(self, video_id):
            entrou.set()
            assert liberar.wait(10)
            return super().situacao_video(video_id)

    pub = _publicador(Lento())
    monkeypatch.setattr("forge.services.origem_short.resolver_longo",
                        lambda run, raiz: type("L", (), {"video_id": "LONGOvid123", "titulo": "L"})())
    erros = []

    def pedir():
        try:
            pub.iniciar(run_a, titulo=None, publicar_em=None)
        except BaseException as erro:  # noqa: BLE001
            erros.append(erro)

    thread = threading.Thread(target=pedir, daemon=True)
    thread.start()
    assert entrou.wait(10)
    resultado = {}

    def outras():
        try:
            resultado["b"] = pub.em_andamento(run_b)
            pub.iniciar(run_b, titulo=None, publicar_em=None)
            resultado["a"] = pub.em_andamento(run_a)
            with pytest.raises(PublicacaoEmAndamento):
                pub.iniciar(run_a, titulo=None, publicar_em=None)
            resultado["fim"] = True
        except BaseException as erro:  # noqa: BLE001
            resultado["erro"] = repr(erro)

    leitor = threading.Thread(target=outras, daemon=True)
    leitor.start()
    leitor.join(5)
    liberar.set()
    thread.join(10)
    assert resultado.get("fim") is True, resultado
    assert resultado["b"] is False and resultado["a"] is True
    assert erros == []


def test_conferencia_que_falha_deixa_a_run_iniciavel_de_novo(tmp_path):
    from forge.services.publicacao import OrdemDoShortRecusada
    run = _run_derivado_em(tmp_path, "a")
    pub = _publicador(FakeClienteComLongo())
    with pytest.raises(OrdemDoShortRecusada):
        pub.iniciar(run, titulo=None, publicar_em=None)
    assert pub.em_andamento(run) is False
    with pytest.raises(OrdemDoShortRecusada):
        pub.iniciar(run, titulo=None, publicar_em=None)


def test_marcar_agendamento_cancelado_troca_a_data_pela_marca(tmp_path):
    from forge.services.publicacao import (
        EstadoPublicacao, _gravar, ler_estado, marcar_agendamento_cancelado,
    )

    run = run_aprovada(tmp_path)
    _gravar(run, EstadoPublicacao(etapa="concluida", titulo="T", video_id="v",
                                  publicar_em="2026-12-01T18:00:00Z"))
    estado = marcar_agendamento_cancelado(run, AGORA)
    assert estado.publicar_em is None and estado.agendamento_cancelado_em == AGORA.isoformat()
    assert ler_estado(run).agendamento_cancelado_em == AGORA.isoformat()
