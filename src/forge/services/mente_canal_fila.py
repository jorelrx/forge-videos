"""Fila da Mente do canal: o dreno de um canal e o executor com um dreno por canal.

Toda sessão (agente, conversa, pedido) entra `na_fila` por `preparar_*`; quem a
roda é `drenar`, que promove e executa a fila do canal até ela esvaziar ou o
canal ficar ocupado. `ExecutorFilaMente` mantém no máximo uma thread de dreno
por canal, de modo que a conversa de um canal não espera o agente de outro e
duas threads nunca disputam a mesma fila; as rotas e o agendador só o acordam.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from forge.infrastructure.logging import get_logger
from forge.repositories.connection import Database
from forge.repositories.mente_canal import MenteRepository
from forge.services.mente_canal import executar_sessao

log = get_logger(__name__)


def drenar(
    db,
    settings,
    canal: str,
    *,
    executar=executar_sessao,
    agora: Callable[[], datetime] | None = None,
    **kw,
) -> list[str]:
    """Roda a fila do canal, uma sessão por vez, até esvaziar; nunca levanta.

    Para quando não há próxima (fila vazia ou canal ocupado). Uma execução que
    levanta é registrada e o laço segue; a mesma sessão devolvida duas vezes
    seguidas (a execução não a promoveu nem fechou) encerra o laço, em vez de
    girar sobre ela. Devolve os ids que mandou executar.
    """
    relogio = agora or (lambda: datetime.now(UTC))
    rodadas: list[str] = []
    anterior: str | None = None
    while True:
        try:
            # O dia é relido a cada volta: um dreno que atravessa a meia-noite expira o vencido.
            fuso = ZoneInfo(settings.mente_canal_fuso)
            hoje = relogio().astimezone(fuso).date()
            sessao_id = MenteRepository(db).proxima_da_fila(canal, hoje=hoje, fuso=fuso)
        except Exception as e:  # noqa: BLE001 - nunca levanta; a varredura tenta de novo
            log.exception("mente_canal_fila_leitura_falhou", canal=canal, tipo_erro=type(e).__name__)
            return rodadas
        if sessao_id is None:
            return rodadas
        if sessao_id == anterior:
            log.error("mente_canal_fila_presa", canal=canal, sessao_id=sessao_id)
            return rodadas
        anterior = sessao_id
        rodadas.append(sessao_id)
        try:
            executar(db, settings, canal, sessao_id, agora=agora, **kw)
        except Exception as e:  # noqa: BLE001 - um bug numa sessão não para a fila
            log.exception(
                "mente_canal_fila_execucao_falhou", canal=canal, sessao_id=sessao_id,
                tipo_erro=type(e).__name__,
            )


class ExecutorFilaMente(threading.Thread):
    """Mantém uma thread de dreno por canal; a própria thread é a varredura de segurança."""

    def __init__(
        self,
        settings,
        *,
        db: Database,
        modelos=None,
        workflow_version: int = 1,
        git_commit: str = "scaffold",
        intervalo: float = 30.0,
        drenar=drenar,
    ) -> None:
        super().__init__(name="fila-mente-canal", daemon=True)
        self.settings = settings
        # `ModelosEfetivos`: cada dreno usa a escolha de modelo da tela; sem ele, as `settings` da subida.
        self.modelos = modelos
        self.db = db
        self.workflow_version = workflow_version
        self.git_commit = git_commit
        self.intervalo = intervalo
        self._drenar = drenar
        self._parar = threading.Event()
        self._trava = threading.Lock()
        # Os dois só mudam sob a trava. Um canal em `_drenos` tem thread que ainda
        # vai conferir `_pendentes` antes de sair: `acordar` não precisa de outra.
        self._pendentes: set[str] = set()
        self._drenos: dict[str, threading.Thread] = {}

    def acordar(self, canal: str) -> None:
        """Marca o canal como pendente e cria a thread de dreno dele se não houver uma."""
        with self._trava:
            self._pendentes.add(canal)
            if canal in self._drenos:
                return
            thread = threading.Thread(
                target=self._drenar_canal, args=(canal,), name=f"fila-mente-{canal}", daemon=True
            )
            self._drenos[canal] = thread
            try:
                thread.start()
            except Exception:  # thread que não subiu não pode prender o canal
                del self._drenos[canal]
                raise

    def _drenar_canal(self, canal: str) -> None:
        while True:
            # Confere a marca e sai na mesma posse da trava: um `acordar` que chega
            # enquanto a thread termina ou a encontra aqui, ou cria outra.
            with self._trava:
                if canal not in self._pendentes:
                    self._drenos.pop(canal, None)
                    return
                self._pendentes.discard(canal)
            try:
                settings = self.modelos.settings() if self.modelos is not None else self.settings
                self._drenar(
                    self.db, settings, canal,
                    workflow_version=self.workflow_version, git_commit=self.git_commit,
                )
            except Exception as e:  # noqa: BLE001 - a thread sempre volta a conferir a marca
                log.exception("mente_canal_fila_dreno_falhou", canal=canal, tipo_erro=type(e).__name__)

    def _varrer(self) -> None:
        try:
            canais = MenteRepository(self.db).canais_com_fila()
        except Exception as e:  # noqa: BLE001 - a varredura não morre
            log.exception("mente_canal_fila_varredura_falhou", tipo_erro=type(e).__name__)
            return
        for canal in canais:
            self.acordar(canal)

    def parar(self) -> None:
        """Encerra a varredura; os drenos em curso terminam a fila que têm."""
        self._parar.set()

    def run(self) -> None:
        # Acorda os canais com fila ao começar (o que ficou da subida) e a cada `intervalo`.
        while True:
            self._varrer()
            if self._parar.wait(self.intervalo):
                return
