"""A subida da API preenche o passado do diário e nunca falha por causa dele (Tarefa 8)."""
from __future__ import annotations

from structlog.testing import capture_logs

from forge.api import app as modulo_app
from forge.api.app import create_app


def _contar(services, sql):
    with services.commands.db.connection() as conn:
        return conn.execute(sql).fetchone()[0]


def _enfileirar(services):
    return services.commands.enqueue_video(
        tema="Tema", tese=None, priority=50, config_snapshot={}, workflow_version=1, git_commit="x",
        canal_id="UC1",
    )[1].id


def test_create_app_preenche_o_passado_uma_vez(services):
    run = _enfileirar(services)
    with services.commands.db.transaction(immediate=True) as conn:
        conn.execute("DELETE FROM atividades")  # o passado: o marco ao vivo não existia
    create_app(services)
    with services.commands.db.connection() as conn:
        linha = conn.execute("SELECT origem FROM atividades WHERE chave=?", (f"video.criado:{run}",)).fetchone()
    assert linha["origem"] == "retroativo"
    assert _contar(services, "SELECT COUNT(*) FROM atividades_retroativas") == 1
    total = _contar(services, "SELECT COUNT(*) FROM atividades")
    create_app(services)  # segunda subida: marca já gravada, nada novo
    assert _contar(services, "SELECT COUNT(*) FROM atividades") == total


def test_create_app_sobe_mesmo_com_erro_no_preenchimento(services, monkeypatch):
    def quebra(*args, **kwargs):
        raise RuntimeError("banco indisponível")

    monkeypatch.setattr(modulo_app, "preencher_uma_vez", quebra)
    with capture_logs() as logs:
        app = create_app(services)
    assert app.state.services is services
    assert any(g["event"] == "atividades_retroativas_falhou" and "banco indisponível" in g["erro"]
               for g in logs)
    assert _contar(services, "SELECT COUNT(*) FROM atividades_retroativas") == 0
