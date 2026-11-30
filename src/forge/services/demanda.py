"""Demanda por termo: autocomplete e busca abertos, com cache por termo normalizado.

Sinais relativos, sem volume de busca: o cache guarda só o dado cru e as
palavras-chave; `demanda` e `concorrencia` são recalculadas a cada resposta.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from forge.domain.mente_canal_demanda import (
    ROTULO_DEMANDA,
    busca_incompleta,
    concorrencia,
    demanda,
    normalizar_termo,
    palavras_chave,
)
from forge.infrastructure.logging import get_logger
from forge.repositories.demanda import DemandaRepository
from forge.services.mente_canal_coleta_aberta import ColetorAberto, coletor_aberto_real

log = get_logger(__name__)

MAX_RESULTADOS_BUSCA = 20
# Do mais grave para o menos grave: é a ordem em que o estado das duas falhas é escolhido.
_PIOR_PRIMEIRO = ("bloqueado", "limite", "indisponivel", "erro", "sem_dado")
_DEFINITIVOS = ("ok", "sem_dado")


def _pior_estado(estados: list[str]) -> str:
    for estado in _PIOR_PRIMEIRO:
        if estado in estados:
            return estado
    return estados[0]


class DemandaService:
    def __init__(
        self, repo: DemandaRepository, coletor: ColetorAberto, settings, *,
        agora: Callable[[], datetime], ao_chamar: Callable[[str], None] | None = None,
    ) -> None:
        self.repo = repo
        self.coletor = coletor
        self.settings = settings
        self.agora = agora
        self.ao_chamar = ao_chamar

    def _resposta(self, termo: str, estado: str, do_cache: bool, coletado_em: str | None,
                  sugestoes: list[str], busca: list[dict], chaves: list[str]) -> dict:
        return {
            "termo": termo,
            "estado": estado,
            "do_cache": do_cache,
            "coletado_em": coletado_em,
            "demanda": demanda(termo, sugestoes),
            "concorrencia": concorrencia(busca, self.agora()),
            "palavras_chave": chaves,
            "sugestoes": sugestoes,
            "rotulo": ROTULO_DEMANDA,
        }

    def _do_cache(self, termo: str, idioma: str, regiao: str) -> dict | None:
        gravado = self.repo.ler(termo, idioma, regiao)
        if gravado is None:
            return None
        try:
            coletado = datetime.fromisoformat(gravado["coletado_em"])
        except (TypeError, ValueError):
            return None
        if coletado.tzinfo is None:
            coletado = coletado.replace(tzinfo=UTC)
        validade = timedelta(days=self.settings.mente_canal_demanda_validade_dias)
        if self.agora() - coletado >= validade:
            return None
        return self._resposta(
            termo, "ok", True, gravado["coletado_em"],
            gravado["sugestoes"] or [], gravado["busca"] or [], gravado["palavras_chave"] or [],
        )

    def pesquisar(self, termo: str) -> dict:
        termo = normalizar_termo(termo)
        idioma = self.settings.mente_canal_demanda_idioma
        regiao = self.settings.mente_canal_demanda_regiao
        em_cache = self._do_cache(termo, idioma, regiao)
        if em_cache is not None:
            log.info("demanda_do_cache", termo=termo)
            return em_cache

        sug = self.coletor.sugestoes(termo)
        self._avisar(sug)
        bus = self.coletor.buscar_videos(termo, MAX_RESULTADOS_BUSCA)
        self._avisar(bus)

        if sug.estado != "ok" and bus.estado != "ok":
            estado = _pior_estado([sug.estado, bus.estado])
            log.info("demanda_sem_coleta", termo=termo, estado=estado)
            return self._resposta(termo, estado, False, None, [], [], [])

        sugestoes = list(sug.dados or []) if sug.estado == "ok" else []
        busca = list(bus.dados or []) if bus.estado == "ok" else []
        textos = [r.get("titulo") or "" for r in busca] + sugestoes
        chaves = palavras_chave(textos, idioma=idioma)
        quando = self.agora()
        # Só vai ao cache o que é resposta definitiva das duas metades (`ok` ou
        # `sem_dado`) e uma busca com views: o cache vale 7 dias, e uma metade
        # que falhou ou veio incompleta deixaria a concorrência vazia esse tempo todo.
        definitiva = (
            sug.estado in _DEFINITIVOS and bus.estado in _DEFINITIVOS
            and not busca_incompleta(busca)
        )
        if definitiva:
            self.repo.salvar(termo, idioma, regiao, sugestoes=sugestoes, busca=busca,
                             palavras_chave=chaves, quando=quando)
        log.info("demanda_coletada", termo=termo, sugestoes=len(sugestoes), busca=len(busca),
                 gravada=definitiva)
        return self._resposta(
            termo, "ok", False, quando.astimezone(UTC).isoformat(timespec="microseconds"),
            sugestoes, busca, chaves,
        )

    def _avisar(self, resultado) -> None:
        if self.ao_chamar is not None and resultado.operacao:
            self.ao_chamar(resultado.operacao)


def demanda_service_padrao(db, settings) -> DemandaService | None:
    if not settings.mente_canal_coleta_aberta:
        return None
    return DemandaService(
        DemandaRepository(db), coletor_aberto_real(settings), settings,
        agora=lambda: datetime.now(UTC),
    )
