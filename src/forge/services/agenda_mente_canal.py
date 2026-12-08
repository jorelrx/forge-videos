"""Agendador dos agentes da Mente do canal.

Cada agente tem o próprio horário e a própria marca diária (`mente_canal_agentes`).
O tique só enfileira e acorda o executor da fila (`services/mente_canal_fila.py`)
e a thread da Agenda de publicação (`services/mente_canal_agenda.py`): nenhuma
sessão nem envio ao YouTube roda na thread do agendador.
"""

from __future__ import annotations

import threading
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from forge.domain.mente_canal import EstadoMente
from forge.domain.mente_canal_agentes import AGENTES, Agente, agentes_do_dia
from forge.infrastructure.logging import get_logger
from forge.repositories.connection import Database
from forge.repositories.mente_canal import MenteRepository
from forge.services.mente_canal import (
    MenteInativa,
    MentePausada,
    preparar_agente,
)

if TYPE_CHECKING:
    from forge.services.mente_canal_agenda import AgendaPublicacaoMente
    from forge.services.mente_canal_fila import ExecutorFilaMente

log = get_logger(__name__)

# Do dia de hoje até o mesmo dia da semana seguinte: cobre o agente de um dia só (Experimentos).
_DIAS_A_PROCURAR = 8


def _elegivel(estado: EstadoMente) -> bool:
    return estado.ativa and not estado.pausada


def hora_do_agente(agente: Agente, settings) -> int:
    """Hora local do agente; fora de `mente_canal_horas_agentes`, a hora do ciclo."""
    return settings.mente_canal_horas_agentes.get(agente, settings.mente_canal_hora_ciclo)


def _do_dia(dia: date, settings) -> tuple[Agente, ...]:
    return agentes_do_dia(dia, dia_experimentos=settings.mente_canal_dia_ciclo_semanal)


def agentes_devidos(
    mentes: list[EstadoMente],
    marcas: dict[str, dict[Agente, dict]],
    agora: datetime,
    *,
    settings,
    fuso: ZoneInfo,
) -> list[tuple[str, Agente]]:
    """Agentes cuja rodada do dia ainda não foi marcada e cuja hora local já chegou.

    Mente ativa e não pausada, agente ligado e do dia; por canal, na ordem de `AGENTES`.
    Dia perdido não é recuperado: no máximo uma rodada por agente e dia local.
    """
    local = agora.astimezone(fuso)
    hoje = local.date()
    do_dia = _do_dia(hoje, settings)
    devidos: list[tuple[str, Agente]] = []
    for mente in mentes:
        if not _elegivel(mente):
            continue
        do_canal = marcas.get(mente.canal_id, {})
        for agente in AGENTES:
            marca = do_canal.get(agente, {"ligado": True, "ultimo_dia": None})
            if (
                agente in do_dia
                and marca["ligado"]
                and marca["ultimo_dia"] != hoje
                and local.hour >= hora_do_agente(agente, settings)
            ):
                devidos.append((mente.canal_id, agente))
    return devidos


def proximo_do_agente(
    agente: Agente,
    marca: dict,
    estado: EstadoMente,
    agora: datetime,
    *,
    settings,
    fuso: ZoneInfo,
) -> datetime | None:
    """Próxima rodada agendada do agente; `None` se a Mente está inativa ou pausada, ou ele desligado."""
    if not _elegivel(estado) or not marca["ligado"]:
        return None
    hoje = agora.astimezone(fuso).date()
    inicio = hoje + timedelta(days=1) if marca["ultimo_dia"] == hoje else hoje
    hora = hora_do_agente(agente, settings)
    for n in range(_DIAS_A_PROCURAR):
        dia = inicio + timedelta(days=n)
        if agente in _do_dia(dia, settings):
            return datetime(dia.year, dia.month, dia.day, hora, 0, tzinfo=fuso)
    return None  # pragma: no cover - todo agente roda ao menos uma vez por semana


class AgendadorMente(threading.Thread):
    def __init__(
        self,
        settings,
        *,
        intervalo: float = 60.0,
        fila: ExecutorFilaMente | None = None,
        db: Database | None = None,
        modelos=None,
        agenda: AgendaPublicacaoMente | None = None,
    ) -> None:
        super().__init__(name="agendador-mente-canal", daemon=True)
        self.settings = settings
        # `ModelosEfetivos`: o agente usa o modelo escolhido na tela; sem ele, as `settings` da subida.
        self.modelos = modelos
        self.intervalo = intervalo
        # Sem executor (testes) a sessão só fica na fila; a varredura do executor a acharia.
        self.fila = fila
        # Thread da Agenda de publicação: o tique só a acorda; sem ela (testes, CLI) nada é agendado.
        self.agenda = agenda
        # Falha alta na subida da API, não dentro da thread.
        self.fuso = ZoneInfo(settings.mente_canal_fuso)
        self.db = db if db is not None else Database(settings.studio_db_path)
        self._parar = threading.Event()

    def parar(self) -> None:
        self._parar.set()

    def rodar_uma_vez(self, agora: datetime) -> list[tuple[str, Agente]]:
        # Antes dos devidos (e do retorno sem nenhum): a Agenda tem passada a cada tique.
        if self.agenda is not None:
            try:
                self.agenda.acordar()
            except Exception as e:  # noqa: BLE001 - os agentes do dia saem do mesmo jeito
                log.exception("mente_canal_agenda_acordar_falhou", tipo_erro=type(e).__name__)
        repo = MenteRepository(self.db)
        mentes = repo.ativas()
        marcas = {m.canal_id: repo.agentes(m.canal_id) for m in mentes if _elegivel(m)}
        devidos = agentes_devidos(mentes, marcas, agora, settings=self.settings, fuso=self.fuso)
        if not devidos:
            return []
        hoje = agora.astimezone(self.fuso).date()
        disparados: list[tuple[str, Agente]] = []
        for canal, agente in devidos:
            try:
                if self._disparar(repo, canal, agente, hoje, agora):
                    disparados.append((canal, agente))
            except Exception as e:  # noqa: BLE001 - um agente não derruba os demais
                log.exception(
                    "mente_canal_agente_erro", canal=canal, agente=agente, tipo_erro=type(e).__name__
                )
        # Um acordar por canal com algo na fila, depois de enfileirar os agentes do dia em ordem.
        if self.fila is not None:
            for canal in dict.fromkeys(c for c, _ in disparados):
                try:
                    self.fila.acordar(canal)
                except Exception as e:  # noqa: BLE001 - a sessão já está na fila; a varredura a acha
                    log.exception("mente_canal_agente_acordar_falhou", canal=canal, tipo_erro=type(e).__name__)
        return disparados

    def _disparar(
        self, repo: MenteRepository, canal: str, agente: Agente, hoje: date, agora: datetime,
    ) -> bool:
        # Marca antes de preparar (e de ler o modelo): falha não repete a cada minuto no mesmo dia.
        repo.marcar_agente(canal, agente, hoje)
        settings = self.modelos.settings() if self.modelos is not None else self.settings
        try:
            # O instante do tique é o da entrada na fila: um relógio só para o dia.
            sessao_id = preparar_agente(repo, settings, canal, agente, None, agora=agora)
        except (MenteInativa, MentePausada) as e:
            log.info("mente_canal_agente_recusado", canal=canal, agente=agente, motivo=type(e).__name__)
            return False
        except ValueError as e:  # modelo da Mente mal configurado
            log.error("mente_canal_agente_config_invalida", canal=canal, agente=agente, erro=str(e))
            return False
        log.info("mente_canal_agente_enfileirado", canal=canal, agente=agente, sessao_id=sessao_id)
        return True

    def run(self) -> None:
        while not self._parar.is_set():
            try:
                self.rodar_uma_vez(datetime.now(UTC))
            except Exception as e:  # noqa: BLE001 - a thread não morre
                log.exception("mente_canal_agendador_erro", tipo_erro=type(e).__name__)
            self._parar.wait(self.intervalo)
