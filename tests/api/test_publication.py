from __future__ import annotations

import json
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from forge.api.app import create_app


def run_pronta(settings, run_id="run-1", aprovado=True):
    video = settings.studio_runs_dir / run_id / "video"
    video.mkdir(parents=True)
    (video / "final.mp4").write_bytes(b"x" * 10)
    (video / "thumbnail.jpg").write_bytes(b"\xff\xd8")
    (video / "legendas.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nOi\n", encoding="utf-8")
    (video / "validation.json").write_text(json.dumps({"approved": aprovado}), encoding="utf-8")
    (video / "embalagem.json").write_text(json.dumps({
        "titulos": [{"texto": "Título A"}], "thumbnail": {"texto": "x", "prompt": "y"},
        "descricao": "d", "tags": [],
    }), encoding="utf-8")
    return settings.studio_runs_dir / run_id


class FakeCliente:
    def iniciar_upload(self, metadados, tamanho):
        return "https://sessao"

    def enviar_arquivo(self, sessao, arquivo, *, inicio, ao_avancar=None):
        return {"id": "vid9"}

    def definir_thumbnail(self, video_id, caminho):
        pass

    def enviar_legenda(self, video_id, caminho, *, idioma, nome):
        pass


class FakeCanais:
    def __init__(self, ids=("UC1", "UC2"), padrao="UC1"):
        self.ids = list(ids)
        self._padrao = padrao if ids else None
        self.pedidos = []

    def listar(self):
        return self.ids

    def padrao(self):
        return self._padrao

    def titulo(self, canal_id):
        return {"UC1": "Canal Um", "UC2": "Canal Dois"}.get(canal_id)

    def credenciais(self, canal_id):
        if canal_id not in self.ids:
            raise KeyError(canal_id)
        self.pedidos.append(canal_id)
        return f"credenciais-{canal_id}"


def cliente_api(services, settings, *, conectado=True, cliente=None, sincrono=True, canais=None, destino="UC1"):
    from forge.services.publicacao import Publicador
    canais = canais or FakeCanais(ids=("UC1", "UC2") if conectado else ())
    publicador = Publicador(
        settings, canais=canais,
        cliente_factory=lambda credenciais: cliente or FakeCliente(),
        iniciar_thread=(lambda alvo: alvo()) if sincrono else (lambda alvo: None),
    )
    from .conftest import autenticar
    from forge.repositories.operacao import OperacaoRepository
    with services.commands.db.transaction() as conn:
        OperacaoRepository(conn).create_imported_video_and_run(
            tema="Publicação", tese=None, config_snapshot={}, git_commit="teste",
            run_id="run-1", canal_id=destino,
        )
    return autenticar(TestClient(create_app(replace(services, publicador=publicador))),
                      services, canais=(destino,))


def test_get_sem_publicacao(services, settings):
    run_pronta(settings)
    resposta = cliente_api(services, settings, conectado=False).get("/api/runs/run-1/publication")
    assert resposta.status_code == 200
    assert resposta.json() == {"estado": None, "em_andamento": False, "conectado": False, "short": None}


def test_run_inexistente_ou_caminho_suspeito_e_404(services, settings):
    api = cliente_api(services, settings)
    assert api.get("/api/runs/nada/publication").status_code == 404
    assert api.get("/api/runs/..%2F..%2Fetc/publication").status_code == 404


def test_post_sem_login_google_e_409(services, settings):
    run_pronta(settings)
    resposta = cliente_api(services, settings, conectado=False).post(
        "/api/runs/run-1/publication", json={"titulo": "Título A"})
    assert resposta.status_code == 409
    assert resposta.json()["error"]["code"] == "youtube_auth_missing"
    assert "Conecte" in resposta.json()["error"]["message"]


def test_post_run_nao_aprovada_e_409(services, settings):
    run_pronta(settings, aprovado=False)
    resposta = cliente_api(services, settings).post(
        "/api/runs/run-1/publication", json={"titulo": "Título A"})
    assert resposta.status_code == 409
    assert resposta.json()["error"]["code"] == "publication_refused"


def test_post_publica_e_get_mostra_link(services, settings):
    run_pronta(settings)
    api = cliente_api(services, settings)
    resposta = api.post("/api/runs/run-1/publication",
                        json={"titulo": "Título A", "publicar_em": None})
    assert resposta.status_code == 202
    estado = api.get("/api/runs/run-1/publication").json()["estado"]
    assert estado["etapa"] == "concluida"
    assert estado["url"] == "https://studio.youtube.com/video/vid9/edit"

    de_novo = api.post("/api/runs/run-1/publication", json={"titulo": "Título A"})
    assert de_novo.status_code == 409
    assert de_novo.json()["error"]["code"] == "already_published"


def test_post_agendamento_no_passado_e_recusado(services, settings):
    run_pronta(settings)
    resposta = cliente_api(services, settings).post(
        "/api/runs/run-1/publication",
        json={"titulo": "Título A", "publicar_em": "2020-01-01T10:00:00-03:00"})
    assert resposta.status_code == 409
    assert resposta.json()["error"]["code"] == "publication_refused"


def test_segundo_post_durante_envio_e_409(services, settings):
    run_pronta(settings)
    api = cliente_api(services, settings, sincrono=False)
    assert api.post("/api/runs/run-1/publication", json={"titulo": "Título A"}).status_code == 202
    assert api.get("/api/runs/run-1/publication").json()["em_andamento"] is True
    segundo = api.post("/api/runs/run-1/publication", json={"titulo": "Título A"})
    assert segundo.status_code == 409
    assert segundo.json()["error"]["code"] == "publication_running"


def test_erro_inesperado_na_thread_fica_no_estado(services, settings):
    run_pronta(settings)

    class Quebrado(FakeCliente):
        def enviar_arquivo(self, *args, **kwargs):
            raise OSError("disco")

    api = cliente_api(services, settings, cliente=Quebrado())
    assert api.post("/api/runs/run-1/publication", json={"titulo": "Título A"}).status_code == 202
    corpo = api.get("/api/runs/run-1/publication").json()
    assert corpo["em_andamento"] is False
    assert corpo["estado"]["etapa"] == "falhou"
    assert corpo["estado"]["erro_codigo"] == "unexpected"


def test_publica_no_canal_padrao_e_grava_o_canal(services, settings):
    run_pronta(settings)
    canais = FakeCanais()
    api = cliente_api(services, settings, canais=canais)
    assert api.post("/api/runs/run-1/publication", json={"titulo": "Título A"}).status_code == 202
    estado = api.get("/api/runs/run-1/publication").json()["estado"]
    assert estado["canal_id"] == "UC1" and estado["canal_titulo"] == "Canal Um"
    assert canais.pedidos == ["UC1"]


def test_publica_no_canal_escolhido(services, settings):
    run_pronta(settings)
    canais = FakeCanais()
    api = cliente_api(services, settings, canais=canais, destino="UC2")
    api.post("/api/runs/run-1/publication", json={"titulo": "Título A", "canal_id": "UC2"})
    assert api.get("/api/runs/run-1/publication").json()["estado"]["canal_id"] == "UC2"
    assert canais.pedidos == ["UC2"]


def test_destino_diferente_do_canal_da_run_e_404(services, settings):
    run_pronta(settings)
    resposta = cliente_api(services, settings).post(
        "/api/runs/run-1/publication", json={"titulo": "Título A", "canal_id": "UC9"})
    assert resposta.status_code == 404


def test_retomada_usa_o_canal_gravado_e_nao_o_pedido(services, settings):
    from forge.services.publicacao import EstadoPublicacao, _gravar
    run = run_pronta(settings)
    _gravar(run, EstadoPublicacao(etapa="falhou", titulo="Título A", upload_uri="https://s",
                                  total_bytes=10, canal_id="UC2", canal_titulo="Canal Dois"))
    canais = FakeCanais()
    api = cliente_api(services, settings, canais=canais, destino="UC2")
    assert api.post("/api/runs/run-1/publication", json={"titulo": "Título A", "canal_id": "UC1"}).status_code == 404
    api.post("/api/runs/run-1/publication", json={"titulo": "Título A", "canal_id": "UC2"})
    assert canais.pedidos == ["UC2"]
    assert api.get("/api/runs/run-1/publication").json()["estado"]["canal_id"] == "UC2"


def test_rota_devolve_422_quando_recusa_ordem_do_short(services, settings):
    run = run_pronta(settings)
    (run / "video" / "origem.json").write_text(json.dumps(
        {"origem_run_id": "longo-1", "origem_tema": "Tema"}), encoding="utf-8")
    resposta = cliente_api(services, settings).post(
        "/api/runs/run-1/publication", json={"titulo": "Título A"})
    assert resposta.status_code == 422
    corpo = resposta.json()["error"]
    assert corpo["code"] == "publication_refused"
    assert "Publique o vídeo longo antes" in corpo["message"]


_PROPOSTA_JSON = json.dumps({
    "gancho": "G?", "ideia": "i",
    "trecho_base": {"secao": "Gancho", "trecho": "t"}, "fontes": ["4363/ch2/p7"]})


def _derivada(settings, services, *, longo_estado=None, run_id="run-1"):
    """Run `run-1` derivada de `longo-1`; `longo_estado` grava a publicação do longo."""
    from forge.services.publicacao import EstadoPublicacao, _gravar
    run = run_pronta(settings, run_id)
    (run / "video" / "origem.json").write_text(json.dumps(
        {"origem_run_id": "longo-1", "origem_tema": "Tema"}), encoding="utf-8")
    origem = settings.studio_runs_dir / "longo-1"
    (origem / "video").mkdir(parents=True, exist_ok=True)
    if longo_estado:
        _gravar(origem, EstadoPublicacao(etapa="concluida", **longo_estado))
    return run


def test_get_publication_expoe_short_e_checklist(services, settings):
    from forge.services.publicacao import EstadoPublicacao, _gravar
    run = _derivada(settings, services, longo_estado=dict(
        titulo="Longo", video_id="longoID1234", publicar_em="2026-12-01T18:00:00Z"))
    _gravar(run, EstadoPublicacao(etapa="concluida", titulo="Short", video_id="shortID5678"))
    corpo = cliente_api(services, settings).get("/api/runs/run-1/publication").json()
    short = corpo["short"]
    assert short["origem_run_id"] == "longo-1"
    assert short["origem_tema"] == "Tema"
    assert short["longo"]["video_id"] == "longoID1234"
    assert short["sugestao_publicar_em"] == "2026-12-03T18:00:00Z"
    assert short["checklist"] == [{
        "id": "video_relacionado",
        "texto": "Vincular vídeo relacionado no YouTube Studio",
        "titulo_longo": "Longo",
        "url_studio": "https://studio.youtube.com/video/shortID5678/edit",
    }]


def test_get_publication_short_sem_video_enviado_nao_tem_url_studio(services, settings):
    _derivada(settings, services)
    short = cliente_api(services, settings).get("/api/runs/run-1/publication").json()["short"]
    assert short["longo"] is None
    assert short["sugestao_publicar_em"] is None
    assert short["checklist"][0]["url_studio"] is None


def test_get_publication_short_null_em_run_longa(services, settings):
    run_pronta(settings)
    corpo = cliente_api(services, settings).get("/api/runs/run-1/publication").json()
    assert corpo["short"] is None
    assert set(corpo) == {"estado", "em_andamento", "conectado", "short"}


def test_sugestao_considera_irmaos_aprovados(services, settings):
    from forge.services.publicacao import EstadoPublicacao, _gravar
    from forge.repositories.shorts import ShortsRepository
    _derivada(settings, services, longo_estado=dict(
        titulo="Longo", video_id="longoID1234", publicar_em="2026-12-01T18:00:00Z"))
    irma = settings.studio_runs_dir / "irma-1"
    (irma / "video").mkdir(parents=True)
    _gravar(irma, EstadoPublicacao(etapa="concluida", titulo="I", video_id="irmaID12345", publicar_em="2026-12-10T18:00:00Z"))
    api = cliente_api(services, settings)
    from forge.repositories.operacao import OperacaoRepository
    with services.commands.db.transaction() as conn:
        for rid in ("longo-1", "irma-1"):
            OperacaoRepository(conn).create_imported_video_and_run(
                tema=rid, tese=None, config_snapshot={}, git_commit="teste",
                run_id=rid, canal_id="UC1")
        conn.execute("INSERT INTO shorts_lotes (id, run_id, status, roteiro_sha256, descartes_json, criado_em)"
                     " VALUES ('l1','longo-1','pronto','x','[]','2026-11-01T00:00:00Z')")
        for indice, (pid, run_id, status) in enumerate((("p1", "irma-1", "aprovada"), ("p2", "run-1", "aprovada"))):
            conn.execute("INSERT INTO shorts_propostas (id, lote_id, indice, proposta_json, status, short_run_id)"
                         " VALUES (?, 'l1', ?, ?, ?, ?)",
                         (pid, indice, _PROPOSTA_JSON, status, run_id))
    short = api.get("/api/runs/run-1/publication").json()["short"]
    assert short["sugestao_publicar_em"] == "2026-12-12T18:00:00Z"


def test_sugestao_ignora_irmao_sem_video_id(services, settings):
    from forge.services.publicacao import EstadoPublicacao, _gravar
    _derivada(settings, services, longo_estado=dict(
        titulo="Longo", video_id="longoID1234", publicar_em="2026-12-01T18:00:00Z"))
    irma = settings.studio_runs_dir / "irma-1"
    (irma / "video").mkdir(parents=True)
    _gravar(irma, EstadoPublicacao(etapa="falhou", titulo="I", publicar_em="2026-12-10T18:00:00Z"))
    api = cliente_api(services, settings)
    from forge.repositories.operacao import OperacaoRepository
    with services.commands.db.transaction() as conn:
        for rid in ("longo-1", "irma-1"):
            OperacaoRepository(conn).create_imported_video_and_run(
                tema=rid, tese=None, config_snapshot={}, git_commit="teste",
                run_id=rid, canal_id="UC1")
        conn.execute("INSERT INTO shorts_lotes (id, run_id, status, roteiro_sha256, descartes_json, criado_em)"
                     " VALUES ('l1','longo-1','pronto','x','[]','2026-11-01T00:00:00Z')")
        conn.execute("INSERT INTO shorts_propostas (id, lote_id, indice, proposta_json, status, short_run_id)"
                     " VALUES ('p1', 'l1', 0, ?, 'aprovada', 'irma-1')", (_PROPOSTA_JSON,))
    short = api.get("/api/runs/run-1/publication").json()["short"]
    assert short["sugestao_publicar_em"] != "2026-12-12T18:00:00Z"


def test_rota_publicar_nao_e_corrotina():
    import inspect
    from forge.api.routes.publication import publish
    assert not inspect.iscoroutinefunction(publish)


def test_post_derivado_youtube_fora_na_conferencia_e_409_e_run_reenviavel(services, settings):
    from forge.services.youtube import YouTubeError

    class Fora(FakeCliente):
        def situacao_video(self, video_id):
            raise YouTubeError("YouTube fora do ar")

    longo = run_pronta(settings, "longo-1")
    from forge.services.publicacao import EstadoPublicacao, _gravar
    _gravar(longo, EstadoPublicacao(etapa="concluida", titulo="L", video_id="longoID1234"))
    run = run_pronta(settings, "run-1")
    (run / "video" / "origem.json").write_text(json.dumps(
        {"origem_run_id": "longo-1", "origem_tema": "Tema"}), encoding="utf-8")
    api = cliente_api(services, settings, cliente=Fora())
    r = api.post("/api/runs/run-1/publication", json={"titulo": "Título A"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == YouTubeError.codigo
    again = api.post("/api/runs/run-1/publication", json={"titulo": "Título A"})
    assert again.status_code == 409
    assert again.json()["error"]["code"] != "publication_in_progress"


def test_put_longo_manual(services, settings):
    _derivada(settings, services)
    api = cliente_api(services, settings)
    r = api.put("/api/runs/run-1/shorts/longo", json={"link": "https://youtu.be/abcdefghijk"})
    assert r.status_code == 200, r.text
    assert r.json()["longo"]["video_id"] == "abcdefghijk"
    assert r.json()["longo"]["fonte"] == "manual"
    assert api.get("/api/runs/run-1/publication").json()["short"]["longo"]["video_id"] == "abcdefghijk"


def test_put_longo_texto_invalido_422(services, settings):
    _derivada(settings, services)
    r = cliente_api(services, settings).put("/api/runs/run-1/shorts/longo", json={"link": "nada aqui"})
    assert r.status_code == 422
    assert "ID" in r.json()["detail"]["error"]["message"]


def test_put_longo_em_run_nao_derivada_409(services, settings):
    run_pronta(settings)
    r = cliente_api(services, settings).put("/api/runs/run-1/shorts/longo", json={"link": "abcdefghijk"})
    assert r.status_code == 409


def test_put_longo_run_inexistente_404(services, settings):
    run_pronta(settings)
    r = cliente_api(services, settings).put("/api/runs/outra/shorts/longo", json={"link": "abcdefghijk"})
    assert r.status_code == 404


class ClienteComLongo(FakeCliente):
    """Cliente falso que também responde a situação do longo e guarda o que subiu."""

    def __init__(self, situacao):
        self.situacao = situacao
        self.metadados = None

    def situacao_video(self, video_id):
        return self.situacao

    def iniciar_upload(self, metadados, tamanho):
        self.metadados = metadados
        return super().iniciar_upload(metadados, tamanho)


def test_short_derivado_publica_depois_do_longo(services, settings):
    from datetime import datetime, timedelta, timezone

    from forge.services.publicacao import publicar

    dia = (datetime.now(timezone.utc) + timedelta(days=10)).replace(microsecond=0)
    # 1. O longo sobe agendado para D, pelo próprio forge.
    longo = run_pronta(settings, "longo-1")
    cliente_longo = FakeCliente()
    cliente_longo.enviar_arquivo = lambda *a, **k: {"id": "longo123456"}
    publicar(longo, cliente=cliente_longo, settings=settings, titulo="Título A", publicar_em=dia)

    # 2. O Short derivado da run longa.
    run = run_pronta(settings, "run-1")
    (run / "video" / "origem.json").write_text(json.dumps(
        {"origem_run_id": "longo-1", "origem_tema": "Tema"}), encoding="utf-8")
    cliente = ClienteComLongo({"titulo": "Título A", "privacidade": "private",
                               "publicar_em": dia.isoformat().replace("+00:00", "Z")})
    api = cliente_api(services, settings, cliente=cliente)

    # D-1: recusado, nada sobe.
    recusa = api.post("/api/runs/run-1/publication", json={
        "titulo": "Título A", "publicar_em": (dia - timedelta(days=1)).isoformat()})
    assert recusa.status_code == 422
    assert "agende o Short para essa data ou depois" in recusa.json()["error"]["message"]
    assert cliente.metadados is None

    # D+2: sobe, com o link do longo no fim da descrição.
    sobe = api.post("/api/runs/run-1/publication", json={
        "titulo": "Título A", "publicar_em": (dia + timedelta(days=2)).isoformat()})
    assert sobe.status_code == 202
    descricao = cliente.metadados["snippet"]["description"]
    assert descricao.endswith("Vídeo completo: Título A — https://youtu.be/longo123456")

    # 3. O GET traz o checklist com a URL do Studio do Short.
    corpo = api.get("/api/runs/run-1/publication").json()
    assert corpo["estado"]["etapa"] == "concluida"
    assert corpo["short"]["checklist"][0]["url_studio"] == \
        "https://studio.youtube.com/video/vid9/edit"
