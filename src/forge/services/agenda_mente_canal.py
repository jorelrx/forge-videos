"""Agendador do ciclo diário da Mente do canal.

O tique só enfileira e acorda o executor da fila (`services/mente_canal_fila.py`):
nenhuma sessão roda na thread do agendador.
"""

from __future__ import annotations

import threading
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Literal
from zoneinfo import ZoneInfo

from forge.domain.mente_canal import EstadoMente
from forge.infrastructure.logging import get_logger
from forge.repositories.connection import Database
from forge.repositories.mente_canal import MenteRepository
from forge.services.mente_canal import (
    MenteInativa,
    MentePausada,
    preparar_ciclo,
)

if TYPE_CHECKING:
    from forge.services.mente_canal_fila import ExecutorFilaMente

log = get_logger(__name__)


def _elegivel(estado: EstadoMente) -> bool:
    return estado.ativa and not estado.pausada


def tipo_do_ciclo(
    dia: date, *, dia_semanal: int
) -> Literal["ciclo_diario", "ciclo_semanal"]:
    """No dia da semana configurado o ciclo do dia é o semanal; nos demais, o diário."""
    return "ciclo_semanal" if dia.weekday() == dia_semanal else "ciclo_diario"


def ciclos_devidos(
    mentes: list[EstadoMente], agora: datetime, *, hora: int, fuso: ZoneInfo
) -> list[str]:
    """Canais cujo ciclo do dia ainda não rodou e cuja hora local já chegou.

    Dia perdido não é recuperado: no máximo um ciclo por dia local.
    """
    local = agora.astimezone(fuso)
    if local.hour < hora:
        return []
    hoje = local.date()
    return [m.canal_id for m in mentes if _elegivel(m) and m.ultimo_ciclo_diario != hoje]


def proximo_ciclo(
    estado: EstadoMente, agora: datetime, *, hora: int, fuso: ZoneInfo
) -> datetime | None:
    """Próximo horário do ciclo diário; `None` se inativa ou pausada."""
    if not _elegivel(estado):
        return None
    local = agora.astimezone(fuso)
    dia = local.date()
    if estado.ultimo_ciclo_diario == dia:
        dia = dia + timedelta(days=1)
    return datetime(dia.year, dia.month, dia.day, hora, 0, tzinfo=fuso)


class AgendadorMente(threading.Thread):
    def __init__(
        self,
        settings,
        *,
        intervalo: float = 60.0,
        fila: ExecutorFilaMente | None = None,
        db: Database | None = None,
        modelos=None,
    ) -> None:
        super().__init__(name="agendador-mente-canal", daemon=True)
        self.settings = settings
        # `ModelosEfetivos`: o ciclo usa o modelo escolhido na tela; sem ele, as `settings` da subida.
        self.modelos = modelos
        self.intervalo = intervalo
        # Sem executor (testes) a sessão só fica na fila; a varredura do executor a acharia.
        self.fila = fila
        # Falha alta na subida da API, não dentro da thread.
        self.fuso = ZoneInfo(settings.mente_canal_fuso)
        self.db = db if db is not None else Database(settings.studio_db_path)
        self._parar = threading.Event()

    def parar(self) -> None:
        self._parar.set()

    def rodar_uma_vez(self, agora: datetime) -> list[str]:
        repo = MenteRepository(self.db)
        devidos = ciclos_devidos(
            repo.ativas(), agora, hora=self.settings.mente_canal_hora_ciclo, fuso=self.fuso
        )
        hoje = agora.astimezone(self.fuso).date()
        disparados: list[str] = []
        for canal in devidos:
            try:
                if self._disparar(repo, canal, hoje, agora):
                    disparados.append(canal)
            except Exception as e:  # noqa: BLE001 - um canal não derruba os demais
                log.exception(
                    "mente_canal_ciclo_erro", canal=canal, tipo_erro=type(e).__name__
                )
        return disparados

    def _disparar(self, repo: MenteRepository, canal: str, hoje, agora: datetime) -> bool:
        # Marca antes de preparar: falha não repete a cada minuto no mesmo dia.
        repo.marcar_ciclo_diario(canal, hoje)
        tipo = tipo_do_ciclo(hoje, dia_semanal=self.settings.mente_canal_dia_ciclo_semanal)
        settings = self.modelos.settings() if self.modelos is not None else self.settings
        try:
            # O instante do tique é o da entrada na fila: um relógio só para o dia.
            sessao_id = preparar_ciclo(repo, settings, canal, tipo, None, agora=agora)
        except (MenteInativa, MentePausada) as e:
            log.info("mente_canal_ciclo_recusado", canal=canal, motivo=type(e).__name__)
            return False
        except ValueError as e:  # modelo da Mente mal configurado
            log.error("mente_canal_ciclo_config_invalida", canal=canal, erro=str(e))
            return False
        log.info("mente_canal_ciclo_enfileirado", canal=canal, sessao_id=sessao_id, tipo=tipo)
        if self.fila is not None:
            try:
                self.fila.acordar(canal)
            except Exception as e:  # noqa: BLE001 - a sessão já está na fila; a varredura a acha
                log.exception("mente_canal_ciclo_erro", canal=canal, tipo_erro=type(e).__name__)
        return True

    def run(self) -> None:
        while not self._parar.is_set():
            try:
                self.rodar_uma_vez(datetime.now(UTC))
            except Exception as e:  # noqa: BLE001 - a thread não morre
                log.exception("mente_canal_agendador_erro", tipo_erro=type(e).__name__)
            self._parar.wait(self.intervalo)
