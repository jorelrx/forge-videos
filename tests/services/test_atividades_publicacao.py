from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from forge.infrastructure.config import Settings
from forge.repositories.connection import Database
from forge.repositories.mente_canal import MenteRepository
from forge.repositories.schema import init_db
from forge.services.control_plane import ControlPlaneService
from forge.services.publicacao import (
    JaPublicado, PublicacaoRecusada, publicar, registrar_falha_inesperada,
)
from forge.services.youtube import YouTubeError

from .test_mente_canal_plano import (  # noqa: F401 - fixtures e auxiliares da Mente
    AGORA as AGORA_MENTE, C, CONTA, _agendada, _eventos, _plano, db as db_mente, falsos,
    settings as settings_mente,
)
from .test_publicacao import AGORA, FakeCliente, run_aprovada

CANAL = "UC1"


@pytest.fixture
def estudio(tmp_path):
    caminho = tmp_path / "studio.db"
    banco = Database(caminho)
    init_db(banco)
    return banco, Settings(_env_file=None, studio_db_path=caminho, studio_runs_dir=tmp_path)


def _run_no_banco(banco, tmp_path, *, canal=CANAL, snapshot=None):
    """Run do banco com `video/` aprovado, na pasta que leva o id dela."""
    run_id = ControlPlaneService(banco, now=lambda: AGORA).enqueue_video(
        tema="Tema do vídeo", tese=None, priority=50, config_snapshot=snapshot or {},
        workflow_version=1, git_commit="x", canal_id=canal,
    )[1].id
    run_aprovada(tmp_path).rename(tmp_path / run_id)
    return tmp_path / run_id


def _marcos(banco, prefixo):
    with banco.connection() as conn:
        return conn.execute(
            "SELECT * FROM atividades WHERE tipo LIKE ? ORDER BY id", (prefixo + "%",)
        ).fetchall()


def _publicar(run, cliente, settings, **kwargs):
    kwargs.setdefault("titulo", None)
    kwargs.setdefault("publicar_em", None)
    return publicar(run, cliente=cliente, settings=settings, agora=lambda: AGORA, **kwargs)


def test_envio_privado_grava_publicacao_enviada(estudio, tmp_path):
    banco, settings = estudio
    run = _run_no_banco(banco, tmp_path)
    estado = _publicar(run, FakeCliente(), settings, canal_id=CANAL, ator="criador", conta_id="c1")
    (linha,) = _marcos(banco, "publicacao.")
    assert linha["tipo"] == "publicacao.enviada"
    assert linha["chave"] == f"publicacao.enviada:{run.name}:vid123"
    assert linha["ator"] == "criador" and linha["conta_id"] == "c1"
    assert linha["run_id"] == run.name and linha["canal_id"] == CANAL and linha["estado"] == "ok"
    # O instante é o `atualizado_em` gravado no arquivo, não um relógio novo.
    esperado = datetime.strptime(estado.atualizado_em, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    assert linha["ocorrido_em"] == esperado.isoformat(timespec="microseconds")


def test_envio_agendado_grava_publicacao_agendada(estudio, tmp_path):
    banco, settings = estudio
    run = _run_no_banco(banco, tmp_path)
    # 2026-11-21 21:00 UTC = 18:00 em America/Sao_Paulo (-03:00)
    _publicar(run, FakeCliente(), settings, canal_id=CANAL, ator="mente", conta_id="dono",
              publicar_em=datetime(2026, 11, 21, 21, 0, tzinfo=UTC))
    (linha,) = _marcos(banco, "publicacao.")
    assert linha["tipo"] == "publicacao.agendada"
    assert linha["titulo"] == "Vídeo longo agendado para 21/11 às 18:00"
    assert linha["ator"] == "mente" and linha["conta_id"] == "dono"


def test_tabela_ausente_nao_impede_a_publicacao(estudio, tmp_path):
    banco, settings = estudio
    run = _run_no_banco(banco, tmp_path)
    with banco.connection() as conn:
        conn.execute("DROP TABLE atividades")
    estado = _publicar(run, FakeCliente(), settings, canal_id=CANAL, ator="criador", conta_id="c1")
    assert estado.etapa == "concluida" and estado.video_id == "vid123"


def test_falha_do_youtube_grava_publicacao_falhou_e_relevanta(estudio, tmp_path):
    banco, settings = estudio
    run = _run_no_banco(banco, tmp_path)
    cliente = FakeCliente(falhar_em="enviar", erro=YouTubeError("caiu"))
    with pytest.raises(YouTubeError):
        _publicar(run, cliente, settings, canal_id=CANAL, ator="criador", conta_id="c1")
    (linha,) = _marcos(banco, "publicacao.")
    assert linha["tipo"] == "publicacao.falhou" and linha["estado"] == "falha"
    assert linha["ator"] == "criador" and linha["conta_id"] == "c1" and linha["run_id"] == run.name
    assert json.loads(linha["detalhe_json"])["codigo"] == YouTubeError("x").codigo


def test_retomada_conclui_uma_vez_so(estudio, tmp_path):
    banco, settings = estudio
    run = _run_no_banco(banco, tmp_path)
    cliente = FakeCliente(falhar_em="enviar", erro=YouTubeError("caiu"))
    with pytest.raises(YouTubeError):
        _publicar(run, cliente, settings, canal_id=CANAL)
    _publicar(run, cliente, settings, canal_id=CANAL)
    assert [m["tipo"] for m in _marcos(banco, "publicacao.")] == [
        "publicacao.falhou", "publicacao.enviada"]
    with pytest.raises(JaPublicado):  # nem uma terceira vez
        _publicar(run, cliente, settings, canal_id=CANAL)
    assert len(_marcos(banco, "publicacao.enviada")) == 1


def test_falha_inesperada_grava_publicacao_falhou(estudio, tmp_path):
    banco, settings = estudio
    run = _run_no_banco(banco, tmp_path)
    with pytest.raises(YouTubeError):
        _publicar(run, FakeCliente(falhar_em="enviar", erro=YouTubeError("caiu")), settings,
                  canal_id=CANAL)
    with banco.transaction() as conn:
        conn.execute("DELETE FROM atividades")
    registrar_falha_inesperada(run, RuntimeError("disco"), settings=settings,
                               ator="mente", conta_id="dono")
    (linha,) = _marcos(banco, "publicacao.")
    assert linha["tipo"] == "publicacao.falhou" and linha["estado"] == "falha"
    assert json.loads(linha["detalhe_json"])["codigo"] == "unexpected"
    assert linha["ator"] == "mente" and linha["conta_id"] == "dono"


def test_recusa_antes_do_estado_nao_grava(estudio, tmp_path):
    banco, settings = estudio
    run = _run_no_banco(banco, tmp_path)
    (run / "video" / "validation.json").write_text('{"approved": false}', encoding="utf-8")
    with pytest.raises(PublicacaoRecusada):
        _publicar(run, FakeCliente(), settings, canal_id=CANAL)
    assert _marcos(banco, "publicacao.") == []
    assert not (run / "video" / "publicacao.json").exists()
    (run / "video" / "validation.json").write_text('{"approved": true}', encoding="utf-8")
    _publicar(run, FakeCliente(), settings, canal_id=CANAL)
    with pytest.raises(JaPublicado):
        _publicar(run, FakeCliente(), settings, canal_id=CANAL)
    assert len(_marcos(banco, "publicacao.")) == 1


def test_sem_banco_do_studio_a_publicacao_segue(tmp_path):
    settings = Settings(_env_file=None, studio_db_path=tmp_path / "nao-existe.db")
    run = run_aprovada(tmp_path)
    estado = _publicar(run, FakeCliente(), settings, canal_id=CANAL, ator="criador")
    assert estado.etapa == "concluida"
    assert not (tmp_path / "nao-existe.db").exists()


def test_canal_do_estado_vale_e_na_falta_o_da_execucao(estudio, tmp_path):
    banco, settings = estudio
    run = _run_no_banco(banco, tmp_path, canal="UCdaexecucao")
    _publicar(run, FakeCliente(), settings, canal_id=None)
    (linha,) = _marcos(banco, "publicacao.")
    assert linha["canal_id"] == "UCdaexecucao"


def test_execucao_desconhecida_do_banco_nao_grava(estudio, tmp_path):
    banco, settings = estudio
    run = run_aprovada(tmp_path)  # pasta "run": nenhuma execução com esse id
    assert _publicar(run, FakeCliente(), settings, canal_id=CANAL).etapa == "concluida"
    assert _marcos(banco, "publicacao.") == []


def test_cancelar_agendamento_grava_marco_com_o_id_do_evento(db_mente, settings_mente, falsos):
    run_id = _agendada(db_mente, settings_mente, horas=30)
    _plano(db_mente, settings_mente, falsos).cancelar_agendamento(run_id, conta="X")
    (evento,) = _eventos(db_mente, "agendamento_cancelado")
    with db_mente.connection() as conn:
        (linha,) = conn.execute(
            "SELECT * FROM atividades WHERE tipo='publicacao.agendamento_cancelado'").fetchall()
    assert linha["chave"] == f"publicacao.agendamento_cancelado:{evento['id']}"
    assert linha["conta_id"] == "X" and linha["ator"] == "criador"
    assert linha["run_id"] == run_id and linha["canal_id"] == C and linha["estado"] == "atencao"
    assert linha["ocorrido_em"] == AGORA_MENTE.isoformat(timespec="microseconds")


def test_registrar_evento_devolve_o_id(db_mente):
    repo = MenteRepository(db_mente)
    primeiro = repo.registrar_evento(C, CONTA, "agendamento_cancelado", None)
    segundo = repo.registrar_evento(C, CONTA, "agendamento_cancelado", None)
    assert isinstance(primeiro, int) and segundo == primeiro + 1
    with db_mente.connection() as conn:
        assert conn.execute(
            "SELECT acao FROM mente_canal_eventos WHERE id=?", (segundo,)).fetchone()[0] == (
            "agendamento_cancelado")


def test_executor_da_mente_passa_ator_mente_e_a_conta_do_dono(db_mente, settings_mente):
    from forge.services.mente_canal_plano import executores_reais

    class PublicadorFalso:
        def iniciar(self, run_dir, **kwargs):
            self.kwargs = kwargs

    publicador = PublicadorFalso()
    executores_reais(db_mente, settings_mente, C, CONTA, publicador=publicador).publicar(
        Path("run"), "Título", AGORA_MENTE)
    assert publicador.kwargs["ator"] == "mente" and publicador.kwargs["conta_id"] == CONTA
