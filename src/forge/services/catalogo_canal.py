import sqlite3
from functools import partial
from pathlib import Path

from httpx import RequestError

from forge.infrastructure.logging import get_logger
from forge.repositories.catalogo_canal import confirmar
from forge.repositories.observacoes_canal import consultar_cache, leitura
from forge.services import insights_canal
from forge.services.youtube import YouTubeAuthError, YouTubeClient, YouTubeError
from forge.services.reporting_api import ReportingApi
from forge.services.youtube_analytics import YouTubeAnalytics
from forge.services.youtube_auth import credenciais_google

log = get_logger(__name__)

PREFIXO = "https://www.googleapis.com/auth/"
LEITURA = PREFIXO + "youtube.readonly"
ANALYTICS = PREFIXO + "yt-analytics.readonly"


def bloqueio_da_coleta(db, conta, canal) -> str | None:
    """Estado a devolver quando a coleta de métricas não pode ser agendada; `None` = pode.

    Lê só a linha de `acesso_canais`, sem construir clientes: serve a rotas que não
    devem montar um `ContextoCanal` quando não há o que coletar.
    """
    with db.connection() as conn:
        row = conn.execute("""SELECT credencial,escopos FROM acesso_canais
                              WHERE conta_id=? AND canal_id=?""", (conta, canal)).fetchone()
    if row is None or not (row["credencial"] and Path(row["credencial"]).is_file()):
        return "reconectar"
    return None if {LEITURA, ANALYTICS} <= set(row["escopos"].split()) else "sem_autorizacao"


class ContextoCanal:
    def __init__(self, db, settings, conta, canal, agendar, *, clientes=None):
        self.db, self.conta, self.canal, self.settings = db, conta, canal, settings
        self.agendar, self.raiz = agendar, Path(settings.studio_runs_dir)
        with db.connection() as conn:
            row = conn.execute("""SELECT credencial,escopos FROM acesso_canais
                                  WHERE conta_id=? AND canal_id=?""", (conta, canal)).fetchone()
        if row is None:
            raise KeyError("Canal")
        self.escopos = set(row["escopos"].split())
        credencial = row["credencial"]
        self.conectado = bool(credencial and Path(credencial).is_file())
        self.alcance = None  # Reporting API; clientes injetados (testes) não o ganham, ele iria à rede
        if self.conectado:
            cred = credenciais_google(Path(credencial), settings)
            try:
                self.escopos.intersection_update(cred.escopos())
            except YouTubeAuthError:
                self.conectado = False
            self.identidade = [conta, credencial, sorted(self.escopos)]
            if clientes:
                self.youtube, self.analytics = clientes(cred)
            else:
                self.youtube = YouTubeClient(cred.access_token)
                self.analytics = YouTubeAnalytics(cred.access_token)
                self.alcance = ReportingApi(cred.access_token)

    def pode_ler(self):
        return self.conectado and bool(self.escopos & {LEITURA, PREFIXO+"youtube.force-ssl", PREFIXO+"youtube"})

    def catalogo(self, forcar=False):
        if not self.pode_ler():
            return ("sem_autorizacao" if self.conectado else "reconectar"), None
        estado, data, _ = leitura(
            self.db, self.canal, "catalogo", [sorted(self.escopos)],
            lambda: list(self.youtube.catalogo_publico(self.canal)), self.agendar,
            forcar=forcar, credencial=self.identidade[:2],
            publicar=lambda conn, dados: confirmar(conn, self.raiz, self.canal, dados))
        return estado, data

    def metricas(self, forcar=False):
        """Agenda a coleta das métricas por vídeo (validade de 1 dia) e devolve estado e data."""
        if not self.conectado:
            return "reconectar", None
        if not {LEITURA, ANALYTICS} <= self.escopos:
            return "sem_autorizacao", None
        from forge.services.coleta_metricas import coletar, fonte_real  # evita o ciclo de importação
        def rodar():
            self._completar_formatos()
            return coletar(self.db, self.settings, self.canal, fonte_real(self), alcance=self.alcance)

        estado, data, _ = leitura(
            self.db, self.canal, "metricas", [sorted(self.escopos)], rodar, self.agendar,
            forcar=forcar, credencial=self.identidade[:2])
        return estado, data

    def _completar_formatos(self):
        """Formato e duração antes de coletar: a abertura da retenção precisa da duração.
        Falha que não é de acesso só loga; erro fatal (auth, cota, API) sobe ao `leitura()`."""
        from forge.services.mente_canal_experimentos import _FATAIS, ExperimentosMente, fonte_real
        try:
            ExperimentosMente(self.db, self.settings, self.canal).completar_formatos(fonte_real(self))
        except _FATAIS:
            raise
        except (YouTubeError, RequestError, sqlite3.Error, ValueError, KeyError, TypeError) as erro:
            log.warning("metricas_formatos_falhou", canal=self.canal, erro=str(erro))

    def relatorio(self, inicio, fim, video=None, forcar=False, *, somente_cache=False):
        dados = dict(views=None, minutos=None, serie=[], observacoes=[], contribuicoes=[], amostra=0,
                     comparacao=None, retencao=[], janelas={"d7": [], "d28": []})
        data = None
        if not self.conectado:
            estado = "reconectar"
        elif not {LEITURA, ANALYTICS} <= self.escopos:
            estado = "sem_autorizacao"
        else:
            if video:
                recurso = [video["video_id"], video["publicado_em"]]
                buscar = partial(insights_canal.detalhe, self.analytics, self.canal, video, inicio, fim)
            else:
                recurso = "resumo"
                buscar = partial(insights_canal.resumo, self.analytics, self.canal, inicio, fim)
            chave = [*self.identidade, str(inicio), str(fim), recurso]
            if somente_cache:
                estado, data, ultimo = consultar_cache(self.db, self.canal, "relatorio", chave)
            else:
                estado, data, ultimo = leitura(self.db, self.canal, "relatorio", chave, buscar,
                                               self.agendar, forcar=forcar, credencial=self.identidade[:2])
            if ultimo:
                dados.update(ultimo)
                if estado == "atualizado":
                    estado = ultimo["estado"]
        dados.update(estado=estado, ultima_atualizacao=data, inicio=str(inicio), fim=str(fim))
        return dados
