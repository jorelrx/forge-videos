from fastapi import FastAPI

from forge.api.app import create_app
from forge.infrastructure.config import get_settings
from forge.services.agenda_mente_canal import AgendadorMente
from forge.services.mente_canal_agenda import AgendaPublicacaoMente
from forge.services.mente_canal_fila import ExecutorFilaMente
from forge.services.publicacao import Publicador


def criar_app() -> FastAPI:
    """Fábrica do processo da API: o app primeiro, o executor da fila e o agendador da Mente depois.

    `create_app` libera as sessões órfãs e o `init_db` cria as tabelas; uma
    thread ligada antes disso teria a sessão viva da primeira passada marcada
    `interrompida` pela varredura (soltando o índice de uma sessão por canal)
    ou acharia as tabelas ainda inexistentes. `create_app` em si não liga
    nenhuma das duas: testes e reloads constroem o app muitas vezes.

    O executor da fila liga sempre, mesmo com o agendador desligado: a conversa
    e o pedido do criador também passam pela fila. A Agenda de publicação é do
    agendador: liga só com ele, que a acorda a cada tique. Ela recebe o mesmo
    `Publicador` da rota de publicação (`publication._publicador`), para o criador
    e a Agenda nunca subirem a mesma run em paralelo.
    """
    app = create_app()
    services = app.state.services
    fila = ExecutorFilaMente(
        services.settings, db=services.commands.db, modelos=services.modelos,
        workflow_version=services.workflow_version, git_commit=services.git_commit,
    )
    fila.start()  # daemon; a primeira varredura acorda o que ficou na fila
    app.state.fila_mente = fila
    if services.settings.mente_canal_agendador:
        publicador = services.publicador
        if publicador is None:
            publicador = getattr(app.state, "publicador_padrao", None)
            if publicador is None:
                publicador = Publicador(services.settings)  # como `publication._publicador` o cria
                app.state.publicador_padrao = publicador
        agenda = AgendaPublicacaoMente(
            services.settings, db=services.commands.db, publicador=publicador, modelos=services.modelos,
        )
        agenda.start()  # daemon; dorme até o primeiro tique
        app.state.agenda_publicacao = agenda
        AgendadorMente(
            services.settings, db=services.commands.db, modelos=services.modelos, fila=fila, agenda=agenda,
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
