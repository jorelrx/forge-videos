"""Plano e execução da Mente: gera vídeo e Shorts derivados pela fila, dentro dos limites semanais."""
from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from forge.domain.mente_canal_plano import SEMANA, NovaPautaMente
from forge.infrastructure.logging import get_logger
from forge.repositories.acesso_canais import AcessoCanais
from forge.repositories.board_criativo import aprovar_pela_mente
from forge.repositories.fluxos_geracao import FluxosGeracaoRepository
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.repositories.mente_canal_experimentos import ExperimentosRepository
from forge.repositories.operacao import OperacaoRepository
from forge.repositories.shorts import LoteEmAndamento, ShortsRepository
from forge.services.board_criativo import snapshot_de_pauta
from forge.services.control_plane import ControlPlaneService
from forge.services.mente_canal_execucao import RecusaRegra
from forge.services.shorts import ErroShorts, aprovar_propostas, elegivel, gerar_lote, sha_roteiro

log = get_logger(__name__)

MARCA_MENTE = "mente_canal"


@dataclass(frozen=True)
class ExecutoresMente:
    """Efeitos externos da Mente; os testes injetam falsos."""

    gerar_lote: Callable[[str, Path, str], None]
    publicar: Callable[[Path, str, datetime], None]
    cancelar_agendamento: Callable[[str], None]


def executores_reais(db, settings, canal: str, conta: str, *, publicador=None) -> ExecutoresMente:
    def gerar(lote_id: str, run_dir: Path, sha: str) -> None:
        threading.Thread(
            target=gerar_lote, args=(ShortsRepository(db), lote_id, run_dir, settings, None, sha),
            name="forge-mente-shorts", daemon=True,
        ).start()

    def publicar(run_dir: Path, titulo, publicar_em: datetime) -> None:
        from forge.services.publicacao import Publicador

        canais = AcessoCanais(db, conta, settings)
        (publicador or Publicador(settings, canais=canais)).iniciar(
            run_dir, titulo=titulo, publicar_em=publicar_em, canal_id=canal, canais=canais)

    def cancelar(video_id: str) -> None:
        from forge.services.youtube import YouTubeClient

        credenciais = AcessoCanais(db, conta, settings).credenciais(canal)
        # O método do cliente chega na Task 3.
        YouTubeClient(credenciais.access_token).cancelar_agendamento(video_id)

    return ExecutoresMente(gerar_lote=gerar, publicar=publicar, cancelar_agendamento=cancelar)


class PlanoMente:
    def __init__(
        self, db, settings, canal: str, *, dono: str, sessao_id: str | None = None,
        executores: ExecutoresMente | None = None, workflow_version: int = 1,
        git_commit: str = "scaffold", agora: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.db = db
        self.settings = settings
        self.canal = canal
        self.dono = dono
        self.sessao_id = sessao_id
        self._executores = executores
        self.workflow_version = workflow_version
        self.git_commit = git_commit
        self.agora = agora

    @property
    def executores(self) -> ExecutoresMente:
        if self._executores is None:
            self._executores = executores_reais(self.db, self.settings, self.canal, self.dono)
        return self._executores

    def _run_dir(self, run_id: str) -> Path:
        return Path(self.settings.studio_runs_dir) / run_id

    # --- limite -------------------------------------------------------------
    def geracoes_semana(self, conn=None) -> int:
        if conn is None:
            with self.db.connection() as propria:
                return self.geracoes_semana(propria)
        corte = self.agora() - SEMANA
        linhas = conn.execute(
            "SELECT created_at FROM runs WHERE canal_id=? "
            "AND json_extract(config_snapshot_json, ?) IS NOT NULL",
            (self.canal, f"$.{MARCA_MENTE}"),
        ).fetchall()
        return sum(1 for linha in linhas if datetime.fromisoformat(linha[0]) >= corte)

    def _conferir_limite(self, conn=None) -> None:
        """Com `conn`, conta na transação que vai criar a run: duas chamadas não passam do teto."""
        limite = self.settings.mente_canal_max_geracoes_semana
        if self.geracoes_semana(conn) >= limite:
            raise RecusaRegra(
                "limite_semanal_geracoes", f"Limite de {limite} gerações pela Mente em 7 dias.")

    def _marca(self) -> dict:
        return {MARCA_MENTE: {"sessao_id": self.sessao_id}}

    # --- vídeo longo ----------------------------------------------------------
    def gerar_video(self, e: NovaPautaMente) -> dict:
        self._conferir_limite()
        fluxo = FluxosGeracaoRepository(self.db).obter(e.fluxo_id, canal_id=self.canal)
        if fluxo is None:
            raise RecusaRegra("fluxo_desconhecido", f"Fluxo '{e.fluxo_id}' não existe neste canal.")
        licoes = set(e.licoes)
        if licoes:
            marcas = ",".join("?" * len(licoes))
            with self.db.connection() as conn:
                achadas = conn.execute(
                    f"SELECT id FROM mente_canal_licoes WHERE canal_id=? AND id IN ({marcas})",
                    [self.canal, *licoes],
                ).fetchall()
            if len(achadas) != len(licoes):
                raise RecusaRegra("licao_desconhecida", "Alguma lição citada não existe neste canal.")
        pauta = e.pauta()
        estudos = EstudosRepository(self.db)
        criada: dict[str, str] = {}

        def criar_run(conn, aprovacao_id: str) -> str:
            self._conferir_limite(conn)
            _, run = ControlPlaneService.enfileirar(
                conn, tema=pauta.tema, tese=pauta.promessa, priority=50,
                config_snapshot={**snapshot_de_pauta(fluxo, pauta, aprovacao_id, 0), **self._marca()},
                workflow_version=self.workflow_version, git_commit=self.git_commit, canal_id=self.canal,
            )
            for licao_id in licoes:
                estudos.registrar_aplicacao(self.canal, licao_id, {
                    "tipo": "video", "run_id": run.id, "sessao_id": self.sessao_id,
                    "em": self.agora().isoformat(),
                }, conn=conn)
            criada["run_id"] = run.id
            return run.id

        try:
            aprovacao = aprovar_pela_mente(
                self.db, self.dono, self.canal, pauta, fluxo.id, self.sessao_id, criar_run)
        except KeyError:
            raise RecusaRegra("sem_acesso", "O dono da Mente não tem acesso a este canal.") from None
        linha = ExperimentosRepository(self.db).versao(self.canal, fluxo.id, fluxo.versao)
        estado = linha["estado"] if linha else "experimental"
        log.info("mente_canal_video_gerado", canal=self.canal, run_id=criada["run_id"], fluxo=fluxo.id,
                 versao=fluxo.versao, estado_fluxo=estado)
        return {
            "run_id": criada["run_id"], "aprovacao_id": aprovacao["id"], "fluxo_id": fluxo.id,
            "versao": fluxo.versao, "estado_fluxo": estado,
            "publicacao": "automatica" if estado == "aprovado" else "requer_aprovacao",
        }

    # --- Shorts derivados -------------------------------------------------------
    def _run_do_canal(self, run_id: str):
        with self.db.connection() as conn:
            run = OperacaoRepository(conn).get_run(run_id)
            linha = conn.execute("SELECT canal_id FROM runs WHERE id=?", (run_id,)).fetchone()
        if run is None or linha["canal_id"] != self.canal:
            raise RecusaRegra("run_desconhecida", "Run desconhecida neste canal.")
        return run

    def _sha(self, run) -> str | None:
        try:
            return sha_roteiro(self._run_dir(run.id)) if elegivel(run) else None
        except OSError:
            return None

    def gerar_shorts_derivados(self, run_id: str) -> dict:
        run = self._run_do_canal(run_id)
        sha = self._sha(run)
        if sha is None:
            raise RecusaRegra("run_inelegivel_shorts", "Só um vídeo longo concluído oferece propostas de Short.")
        try:
            lote_id = ShortsRepository(self.db).reservar_lote(run_id, sha)
        except LoteEmAndamento:
            raise RecusaRegra("lote_em_andamento", "Já existe um lote em geração para este vídeo.") from None
        self.executores.gerar_lote(lote_id, self._run_dir(run_id), sha)
        return {"lote_id": lote_id, "estado": "gerando"}

    def propostas_short(self, run_id: str) -> dict:
        run = self._run_do_canal(run_id)
        sha = self._sha(run)
        return {"lotes": [
            {**lote.model_dump(mode="json"), "desatualizado": sha is None or lote.roteiro_sha256 != sha}
            for lote in ShortsRepository(self.db).listar(run_id)
        ]}

    def aprovar_short(self, proposta_id: str) -> dict:
        with self.db.connection() as conn:
            linha = conn.execute(
                "SELECT l.run_id, r.canal_id FROM shorts_propostas p JOIN shorts_lotes l ON l.id = p.lote_id "
                "JOIN runs r ON r.id = l.run_id WHERE p.id=?", (proposta_id,),
            ).fetchone()
        if linha is None or linha["canal_id"] != self.canal:
            raise RecusaRegra("proposta_desconhecida", "Proposta desconhecida neste canal.")
        try:
            aprovadas = aprovar_propostas(
                self.db, linha["run_id"], [proposta_id], runs_dir=Path(self.settings.studio_runs_dir),
                workflow_version=self.workflow_version, git_commit=self.git_commit,
                extra_snapshot=self._marca(), antes_de_criar=self._conferir_limite,
            )
        except ErroShorts as erro:
            raise RecusaRegra(erro.codigo, erro.mensagem) from None
        return {"run_id": aprovadas[proposta_id]}
