"""Fila da Mente do canal: o dreno de um canal e o executor com um dreno por canal.

Toda sessão (agente, conversa, pedido) entra `na_fila` por `preparar_*`; quem a
roda é `drenar`, que promove e executa a fila do canal até ela esvaziar ou o
canal ficar ocupado. `ExecutorFilaMente` mantém no máximo uma thread de dreno
por canal, de modo que a conversa de um canal não espera o agente de outro e
duas threads nunca disputam a mesma fila; as rotas e o agendador só o acordam.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from forge.domain.mente_canal import Uso
from forge.infrastructure.logging import get_logger
from forge.repositories.connection import Database
from forge.repositories.mente_canal import MenteRepository
from forge.services.mente_canal import executar_sessao

log = get_logger(__name__)
# Espera antes da única nova tentativa de fechar a sessão deixada em andamento, com o banco travado.
ESPERA_NOVA_TENTATIVA_S = 0.5


def _banco_travado(exc: Exception) -> bool:
    return isinstance(exc, sqlite3.OperationalError) and "database is locked" in str(exc)


def _fechar_deixada_em_andamento(db, canal: str, sessao_id: str) -> None:
    """Fecha `falhou`/`interrompida` a sessão que a execução deixou `em_andamento`.

    Sem isso o canal ficaria ocupado até a próxima subida da API (`liberar_sessoes_orfas`).
    Uma nova tentativa só com o banco travado; nunca levanta.
    """
    try:
        atual = MenteRepository(db).sessao_resumo(canal, sessao_id)
        if atual is None or atual["estado"] != "em_andamento":
            return
        log.error("mente_canal_fila_sessao_nao_fechada", canal=canal, sessao_id=sessao_id)
        for tentativa in (1, 2):
            try:
                MenteRepository(db).fechar_sessao(
                    sessao_id, "falhou", Uso(), "interrompida",
                    "A execução terminou sem fechar a sessão.",
                )
                return
            except sqlite3.OperationalError as e:
                if tentativa == 2 or not _banco_travado(e):
                    raise
                threading.Event().wait(ESPERA_NOVA_TENTATIVA_S)
    except Exception as e:  # noqa: BLE001 - nunca levanta; a subida da API libera a órfã
        log.exception(
            "mente_canal_fila_fecho_falhou", canal=canal, sessao_id=sessao_id, tipo_erro=type(e).__name__,
        )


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
    levanta é registrada e o laço segue; a sessão que a execução deixou
    `em_andamento` é fechada `falhou`/`interrompida` (`mente_canal_fila_sessao_nao_fechada`)
    para não ocupar o canal; a mesma sessão devolvida duas vezes seguidas (a
    execução não a promoveu nem fechou) encerra o laço, em vez de girar sobre
    ela. Devolve os ids que mandou executar.
    """
    relogio = agora or (lambda: datetime.now(UTC))
    rodadas: list[str] = []
    anterior: str | None = None
    while True:
        try:
            # O dia é relido a cada volta: um dreno que atravessa a meia-noite expira o vencido.
            fuso = ZoneInfo(settings.mente_canal_fuso)
            instante = relogio()
            sessao_id = MenteRepository(db).proxima_da_fila(
                canal, hoje=instante.astimezone(fuso).date(), fuso=fuso, agora=instante,
            )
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
        _fechar_deixada_em_andamento(db, canal, sessao_id)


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
        saiu_normalmente = False
        try:
            while True:
                # Confere a marca e sai na mesma posse da trava: um `acordar` que chega
                # enquanto a thread termina ou a encontra aqui, ou cria outra.
                with self._trava:
                    if canal not in self._pendentes:
                        self._drenos.pop(canal, None)
                        saiu_normalmente = True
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
        finally:
            if not saiu_normalmente:
                self._soltar_canal(canal)

    def _soltar_canal(self, canal: str) -> None:
        """Saída anormal da thread de dreno: solta o canal e não perde um `acordar` pendente.

        Sem isso o canal ficaria em `_drenos` para sempre e nenhum `acordar` criaria outra thread.
        """
        with self._trava:
            if self._drenos.get(canal) is threading.current_thread():
                del self._drenos[canal]
            pendente = canal in self._pendentes
        log.error("mente_canal_fila_dreno_morreu", canal=canal, pendente=pendente)
        if pendente:
            try:
                self.acordar(canal)
            except Exception as e:  # noqa: BLE001 - a varredura de segurança tenta de novo
                log.exception("mente_canal_fila_acordar_falhou", canal=canal, tipo_erro=type(e).__name__)

    def _varrer(self) -> None:
        try:
            canais = MenteRepository(self.db).canais_com_fila()
        except Exception as e:  # noqa: BLE001 - a varredura não morre
            log.exception("mente_canal_fila_varredura_falhou", tipo_erro=type(e).__name__)
            return
        for canal in canais:
            try:
                self.acordar(canal)
            except Exception as e:  # noqa: BLE001 - um canal (ou `thread.start()`) não para os outros
                log.exception("mente_canal_fila_acordar_falhou", canal=canal, tipo_erro=type(e).__name__)

    def parar(self) -> None:
        """Encerra a varredura; os drenos em curso terminam a fila que têm."""
        self._parar.set()

    def run(self) -> None:
        # Acorda os canais com fila ao começar (o que ficou da subida) e a cada `intervalo`.
        while True:
            try:
                self._varrer()
            except Exception as e:  # noqa: BLE001 - a thread da varredura nunca morre
                log.exception("mente_canal_fila_varredura_falhou", tipo_erro=type(e).__name__)
            if self._parar.wait(self.intervalo):
                return
