from fastapi import FastAPI

from forge.api.app import create_app
from forge.infrastructure.config import get_settings
from forge.services.agenda_mente_canal import AgendadorMente


def criar_app() -> FastAPI:
    """Fábrica do processo da API: o app primeiro, o agendador da Mente depois.

    `create_app` libera as sessões órfãs e o `init_db` cria as tabelas; um
    agendador ligado antes disso teria a sessão viva do primeiro tick marcada
    `interrompida` pela varredura (soltando o índice de uma sessão por canal)
    ou acharia as tabelas ainda inexistentes. `create_app` em si não liga o
    agendador: testes e reloads constroem o app muitas vezes.
    """
    app = create_app()
    services = app.state.services
    if services.settings.mente_canal_agendador:
        AgendadorMente(
            services.settings, db=services.commands.db,
            workflow_version=services.workflow_version, git_commit=services.git_commit,
            modelos=services.modelos,
        ).start()  # daemon
    return app


def main() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        criar_app,
        factory=True,
        host="127.0.0.1",
        port=settings.studio_api_port,
        access_log=False,  # A URL de callback OIDC contém código e state de uso único.
        log_level=settings.log_level.lower(),
    )
