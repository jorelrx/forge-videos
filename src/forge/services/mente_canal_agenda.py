"""Agenda de publicação da Mente: agenda por código as runs liberadas de um canal.

Uma passada (`passo`) tenta no máximo uma run, a primeira do plano com data e fora da espera,
e nada enquanto o último envio que a Agenda iniciou no canal ainda corre no `Publicador`. Toda
recusa é a de `PlanoMente.agendar_publicacao`: nada aqui reimplementa as travas de publicação.
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from forge.domain.formato import formato_da_run
from forge.domain.mente_canal_agenda import (
    CODIGOS_DO_CRIADOR,
    CandidatoAgenda,
    ItemAgenda,
    codigo_da_falha,
    em_espera,
    liberada_para_publicar,
    planejar_agenda,
)
from forge.domain.mente_canal_plano import AgendarPublicacao
from forge.infrastructure.logging import get_logger
from forge.repositories.connection import Database
from forge.repositories.mente_canal import MenteRepository
from forge.repositories.mente_canal_agenda import AgendaRepository
from forge.repositories.mente_canal_plano import PlanoRepository
from forge.repositories.shorts import ShortsRepository
from forge.services.agenda_shorts import irmaos_publicados, sugerir_data
from forge.services.mente_canal_execucao import RecusaRegra
from forge.services.mente_canal_plano import ExecutoresMente, PlanoMente, executores_reais
from forge.services.origem_short import ler_origem, resolver_longo
from forge.services.publicacao import EstadoPublicacao, ler_estado

log = get_logger(__name__)

# Etapas de um envio que ainda não terminou (nem bem, nem mal).
_ENVIANDO = ("enviando", "thumbnail", "legenda")
_MENSAGEM_RETOMAR = "O envio parou no meio; retome-o na aba Publicação."


def _instante(texto: str | None) -> datetime | None:
    if not texto:
        return None
    try:
        quando = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return None
    return quando if quando.tzinfo is not None else quando.replace(tzinfo=UTC)


def _nada_subiu(estado: EstadoPublicacao) -> bool:
    """Envio que falhou antes de qualquer byte: sem `upload_uri` e sem `video_id`."""
    return estado.etapa == "falhou" and not estado.upload_uri and not estado.video_id


def _iso(quando: datetime | None) -> str | None:
    return quando.isoformat() if quando is not None else None


class AgendaMente:
    def __init__(
        self, db, settings, canal: str, *, dono: str, executores: ExecutoresMente | None = None,
        publicador=None, agora: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.db = db
        self.settings = settings
        self.canal = canal
        self.dono = dono
        self.agora = agora
        self.publicador = publicador
        if executores is None:
            executores = executores_reais(db, settings, canal, dono, publicador=publicador)
        self.mente = PlanoMente(db, settings, canal, dono=dono, sessao_id=None, executores=executores,
                                agora=agora)
        self.repo = AgendaRepository(db)
        self.espera = timedelta(minutes=settings.mente_canal_agenda_espera_min)
        self.fuso = ZoneInfo(settings.mente_canal_fuso)
        self.raiz = Path(settings.studio_runs_dir)

    # --- leitura ------------------------------------------------------------------
    def _ler(self, run_id: str) -> tuple[bool, EstadoPublicacao | None]:
        """(legível, `publicacao.json`); arquivo ilegível nunca vira "sem publicação"."""
        try:
            return True, ler_estado(self.raiz / run_id)
        except (OSError, ValueError):
            log.warning("mente_canal_agenda_publicacao_ilegivel", canal=self.canal, run_id=run_id)
            return False, None

    def _em_andamento(self, run_id: str) -> bool:
        return self.publicador is not None and self.publicador.em_andamento(self.raiz / run_id)

    def _candidato(self, run: dict) -> CandidatoAgenda | None:
        """A run como candidata da Agenda, ou `None` (Decisões: marca, concluída, sem envio, liberada)."""
        run_id = run["id"]
        if not run["mente"] or run["status"] != "completed":
            return None
        legivel, estado = self._ler(run_id)
        if not legivel:
            return None
        if estado is not None and not _nada_subiu(estado):
            return None
        try:
            formato = formato_da_run(run["snapshot"])
        except (ValueError, TypeError, AttributeError):  # snapshot que não é objeto também
            log.warning("mente_canal_agenda_run_ilegivel", canal=self.canal, run_id=run_id)
            return None
        try:
            estado_fluxo = self.mente.estado_fluxo(run["snapshot"])[2]
        except (ValueError, TypeError, AttributeError):
            estado_fluxo = "experimental"  # como em `agendar_publicacao`
        decisao = PlanoRepository(self.db).decisao_da_run(self.canal, run_id, "video")
        if not liberada_para_publicar(estado_fluxo, decisao["estado"] if decisao else None):
            return None
        embalagem = self.mente._embalagem(run_id)
        if embalagem is None:
            return None  # `agendar_publicacao` a recusaria
        titulo = embalagem.titulos[0].texto if embalagem.titulos else run["tema"]
        derivado, sugestao, origem_run_id = False, None, None
        if formato != "longo":
            run_dir = self.raiz / run_id
            try:
                origem = ler_origem(run_dir)
                if origem is not None:
                    derivado, origem_run_id = True, origem.origem_run_id
                    longo = resolver_longo(run_dir, self.raiz)
                    if longo is not None:
                        irmaos = irmaos_publicados(ShortsRepository(self.db), run_dir, origem.origem_run_id)
                        sugestao = _instante(sugerir_data(longo, irmaos, self.agora()))
            except (OSError, ValueError):
                log.warning("mente_canal_agenda_origem_ilegivel", canal=self.canal, run_id=run_id)
                return None
        criada_em = _instante(run.get("criada_em")) or self.agora()
        return CandidatoAgenda(run_id=run_id, formato=formato, criada_em=criada_em, titulo=titulo,
                               derivado=derivado, sugestao=sugestao, origem_run_id=origem_run_id)

    def candidatos(self) -> list[CandidatoAgenda]:
        return [c for run in self.mente._runs_do_canal() if (c := self._candidato(run)) is not None]

    def _dias_com_longo(self, runs: list[dict], exceto: set[str]) -> set[date]:
        """Dias locais com longo agendado, de hoje em diante: o critério de `calendario().agendados`
        mais as linhas de `mente_canal_publicacoes` (gravadas antes do envio).

        Compara pelo dia local, não pelo instante: um longo que saiu hoje cedo ainda ocupa hoje."""
        hoje = self.agora().astimezone(self.fuso).date()
        longos: set[str] = set()
        dias: set[date] = set()
        for run in runs:
            try:
                if formato_da_run(run["snapshot"]) != "longo":
                    continue
            except (ValueError, TypeError, AttributeError):
                continue
            longos.add(run["id"])
            legivel, estado = self._ler(run["id"])
            # Envio que falhou com `upload_uri` ocupa o dia: retomado, publica na data gravada.
            if not legivel or estado is None or not estado.publicar_em or _nada_subiu(estado):
                continue
            quando = _instante(estado.publicar_em)
            if quando is not None and quando.astimezone(self.fuso).date() >= hoje:
                dias.add(quando.astimezone(self.fuso).date())
        for run_id, quando in self.mente.publicacoes_de_pe(exceto):
            if run_id in longos:
                dias.add(quando.astimezone(self.fuso).date())
        return dias

    def _itens(self) -> list[ItemAgenda]:
        runs = self.mente._runs_do_canal()
        candidatos = [c for run in runs if (c := self._candidato(run)) is not None]
        exceto = {c.run_id for c in candidatos}
        return planejar_agenda(
            candidatos,
            dias_com_longo=self._dias_com_longo(runs, exceto),
            datas=self.mente._datas_publicadas(exceto=exceto),
            agora=self.agora(),
            hora=self.settings.mente_canal_hora_publicacao,
            fuso=self.fuso,
            antecedencia=timedelta(hours=self.settings.mente_canal_antecedencia_horas),
            limite=self.settings.mente_canal_max_publicacoes_semana,
        )

    def plano(self) -> list[dict]:
        """A prévia: o que a varredura agenda, na ordem, com espera e pendência de cada run."""
        itens = self._itens()
        tentativas = self.repo.tentativas(self.canal)
        agora = self.agora()
        saida = []
        for item in itens:
            t = tentativas.get(item.run_id)
            espera_ate = None
            if t is not None and em_espera(t["tentada_em"], agora, self.espera):
                espera_ate = t["tentada_em"] + self.espera
            saida.append({
                "run_id": item.run_id, "titulo": item.titulo, "formato": item.formato,
                "publicar_em": _iso(item.publicar_em), "motivo": item.motivo,
                "espera_ate": _iso(espera_ate),
                "pendencia": t["codigo"] if t is not None and t["codigo"] in CODIGOS_DO_CRIADOR else None,
            })
        return saida

    # --- varredura ----------------------------------------------------------------
    def reconciliar(self) -> int:
        """Dá código aos envios iniciados que falharam depois; devolve quantas linhas mudou."""
        agora = self.agora()
        mudou = 0
        for run_id, t in self.repo.tentativas(self.canal).items():
            # Envio em andamento: o arquivo ainda pode ser o da tentativa anterior (o primeiro
            # `salvar` do envio novo vem depois), então nada dele vale agora.
            if t["codigo"] is not None or self._em_andamento(run_id):
                continue
            legivel, estado = self._ler(run_id)
            if not legivel or estado is None:
                continue
            if estado.etapa == "falhou":
                codigo = codigo_da_falha(estado.erro_codigo, com_upload=bool(estado.upload_uri or estado.video_id))
                mensagem = estado.erro
            elif estado.etapa in _ENVIANDO and not em_espera(t["tentada_em"], agora, self.espera):
                # A API reiniciou no meio do envio: só o criador o retoma.
                codigo, mensagem = "retomar_envio", _MENSAGEM_RETOMAR
            else:
                continue
            self.repo.marcar_falha(run_id, codigo, mensagem)
            log.info("mente_canal_agenda_falha_do_envio", canal=self.canal, run_id=run_id, codigo=codigo,
                     erro_codigo=estado.erro_codigo)
            mudou += 1
        return mudou

    def passo(self) -> dict | None:
        """Uma passada no canal: no máximo uma run tentada. Nunca levanta."""
        try:
            self.reconciliar()
            ultima = self.repo.ultima_iniciada(self.canal)
            if ultima is not None and self._em_andamento(ultima["run_id"]):
                return None
            alvo = next((i for i in self.plano() if i["publicar_em"] and i["espera_ate"] is None), None)
            if alvo is None:
                return None
            return self._tentar(alvo)
        except Exception:  # noqa: BLE001 — a varredura do canal nunca derruba quem a chama
            log.exception("mente_canal_agenda_passo_falhou", canal=self.canal)
            return None

    def _tentar(self, item: dict) -> dict:
        run_id = item["run_id"]
        quando = datetime.fromisoformat(item["publicar_em"])
        codigo = mensagem = None
        try:
            self.mente.agendar_publicacao(AgendarPublicacao(run_id=run_id, publicar_em=quando, titulo=1))
        except RecusaRegra as erro:
            codigo, mensagem = erro.codigo, str(erro)
            log.info("mente_canal_agenda_recusada", canal=self.canal, run_id=run_id, codigo=codigo)
        except Exception as erro:  # noqa: BLE001 — falha de uma run não trava as outras
            codigo, mensagem = "erro_inesperado", str(erro) or type(erro).__name__
            log.exception("mente_canal_agenda_falhou", canal=self.canal, run_id=run_id)
        try:
            self.repo.registrar_tentativa(
                self.canal, run_id, titulo=item["titulo"], publicar_em=quando, quando=self.agora(),
                codigo=codigo, mensagem=mensagem)
        except Exception:  # noqa: BLE001
            log.exception("mente_canal_agenda_tentativa_nao_gravada", canal=self.canal, run_id=run_id,
                          codigo=codigo)
        return {"run_id": run_id, "publicar_em": quando.isoformat(), "codigo": codigo}

    # --- o que precisa do criador ----------------------------------------------------
    def pendencias(self, *, ligada: bool, suspensa: str | None = None) -> list[dict]:
        """`retomar_envio` sem publicação concluída, sempre; com a Agenda ligada, os outros códigos
        do criador cuja run ainda é candidata. Só banco e `publicacao.json`, sem YouTube.

        Suspensa (pausada, inativa, sem agendador), nenhuma tem `proxima_em`: a Agenda não tenta."""
        linhas = {
            run_id: t for run_id, t in self.repo.tentativas(self.canal).items()
            if t["codigo"] == "retomar_envio" or (ligada and t["codigo"] in CODIGOS_DO_CRIADOR)
        }
        if not linhas:
            return []
        runs = {}
        if any(t["codigo"] != "retomar_envio" for t in linhas.values()):
            runs = {r["id"]: r for r in self.mente._runs_do_canal() if r["id"] in linhas}
        saida = []
        for run_id, t in sorted(linhas.items(), key=lambda par: (par[1]["tentada_em"], par[0])):
            if t["codigo"] == "retomar_envio":
                _, estado = self._ler(run_id)
                if estado is not None and estado.etapa == "concluida":
                    continue
                proxima = None  # a Agenda não tenta de novo: quem retoma é o criador
            else:
                run = runs.get(run_id)
                if run is None or self._candidato(run) is None:
                    continue
                proxima = None if suspensa else t["tentada_em"] + self.espera
            saida.append({
                "run_id": run_id, "titulo": t["titulo"], "codigo": t["codigo"], "mensagem": t["mensagem"],
                "tentada_em": _iso(t["tentada_em"]), "proxima_em": _iso(proxima),
            })
        return saida

    def visao(self, *, ligada: bool, suspensa: str | None) -> dict:
        return {
            "ligada": ligada,
            "suspensa": suspensa,
            "hora_publicacao": self.settings.mente_canal_hora_publicacao,
            "fuso": self.settings.mente_canal_fuso,
            "itens": self.plano(),
            "pendencias": self.pendencias(ligada=ligada, suspensa=suspensa),
        }


class AgendaPublicacaoMente(threading.Thread):
    """A thread da Agenda: uma passada por canal ligado a cada `acordar`, nunca duas juntas.

    O tique do `AgendadorMente` só a acorda; o envio ao YouTube (o `Publicador`, que sobe a
    própria thread) parte daqui, nunca da thread do tique nem de uma sessão. O `publicador` é o
    compartilhado com a rota de publicação: sem ele a trava de envio duplo de `AgendaMente`
    (`em_andamento`) não vê o envio do criador nem o da passada anterior.
    """

    def __init__(
        self,
        settings,
        *,
        db: Database,
        publicador=None,
        modelos=None,
        executores_para: Callable[[str, str], ExecutoresMente] | None = None,
    ) -> None:
        super().__init__(name="agenda-publicacao-mente", daemon=True)
        self.settings = settings
        self.db = db
        self.publicador = publicador
        # `ModelosEfetivos`: cada passada lê as settings da tela; sem ele, as da subida.
        self.modelos = modelos
        # Sem ele, `AgendaMente` monta os executores reais com a credencial do dono.
        self.executores_para = executores_para
        self._acordar = threading.Event()
        self._parar = threading.Event()

    def acordar(self) -> None:
        """Só marca: acordares seguidos (ou durante uma passada) viram uma passada a mais."""
        self._acordar.set()

    def parar(self) -> None:
        self._parar.set()
        self._acordar.set()

    def varrer(self, agora: datetime) -> list[dict]:
        """Uma passada síncrona: `passo` em cada Mente ativa, não pausada e com a Agenda ligada."""
        settings = self.modelos.settings() if self.modelos is not None else self.settings
        feitos: list[dict] = []
        for estado in MenteRepository(self.db).ativas():
            if not estado.agenda_ligada or estado.pausada:
                continue
            canal = estado.canal_id
            try:
                executores = (
                    self.executores_para(canal, estado.dono) if self.executores_para is not None else None
                )
                agenda = AgendaMente(
                    self.db, settings, canal, dono=estado.dono, executores=executores,
                    publicador=self.publicador, agora=lambda: agora,
                )
                feito = agenda.passo()
            except Exception as e:  # noqa: BLE001 — um canal não trava os outros
                log.exception("mente_canal_agenda_canal_falhou", canal=canal, tipo_erro=type(e).__name__)
                continue
            if feito is not None:
                feitos.append({"canal": canal, **feito})
        return feitos

    def run(self) -> None:
        while True:
            self._acordar.wait()
            if self._parar.is_set():
                return
            # Limpa antes da passada: um `acordar` que chega durante ela pede a próxima.
            self._acordar.clear()
            try:
                self.varrer(datetime.now(UTC))
            except Exception as e:  # noqa: BLE001 — a thread não morre
                log.exception("mente_canal_agenda_varredura_falhou", tipo_erro=type(e).__name__)
