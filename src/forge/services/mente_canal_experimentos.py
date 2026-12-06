"""Experimentos da Mente: versões de fluxo, janelas D+7/D+28 e placar contra a mediana do canal.

Só lê e grava a memória da própria Mente (tabelas `mente_canal_*`) e cria fluxos
experimentais; quem promove ou rebaixa uma versão é o criador (`decidir`).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

from httpx import RequestError
from pydantic import ValidationError

from forge.domain.atividade import ator_da_execucao
from forge.domain.fluxo_geracao import FLUXO_PADRAO, FLUXOS_INICIAIS, FluxoGeracao, versao_fluxo
from forge.domain.formato import formato_da_run
from forge.domain.mente_canal_estudos import duracao_segundos, formato_por_duracao
from forge.domain.mente_canal_experimentos import (
    AcaoFluxo,
    NovoFluxoMente,
    VideoJanelas,
    alvo_efetivo,
    calcular_placar,
)
from forge.infrastructure.config import Settings
from forge.infrastructure.logging import get_logger
from forge.repositories.fluxos_geracao import FluxosGeracaoRepository
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.repositories.mente_canal_experimentos import (
    COLUNAS_JANELA_EXTRAS,
    ExperimentosRepository,
)
from forge.repositories.metricas_video import MetricasVideoRepository
from forge.repositories.operacao import OperacaoRepository
from forge.services import insights_canal
from forge.services.desempenho import ler_desempenho
from forge.services.mente_canal_coleta import Coleta, coletor_real
from forge.services.mente_canal_execucao import Orcamento, RecusaRegra
from forge.services.publicacao import ler_estado
from forge.services.youtube import (
    YouTubeApiDesativada,
    YouTubeAuthError,
    YouTubeError,
    YouTubeQuotaError,
    YouTubeSessaoExpirada,
)
from forge.services.youtube_analytics import UNIDADES

log = get_logger(__name__)

LOTE_VIDEOS = 50
_IDS_EMBUTIDOS = {f.id for f in FLUXOS_INICIAIS}
_MOTIVO_MAX = 500
ATRASO_ANALYTICS_DIAS = 3  # o Analytics só fecha os totais de um dia depois disso
_FATAIS = (YouTubeAuthError, YouTubeQuotaError, YouTubeApiDesativada, YouTubeSessaoExpirada)


def versao_da_run(snapshot: dict) -> tuple[str, str]:
    """`(fluxo_id, versao)` gravados no snapshot; sem fluxo, o padrão. Malformado levanta."""
    bruto = snapshot.get("fluxo_geracao")
    if bruto is None:
        return FLUXO_PADRAO, versao_fluxo(None)
    fluxo = FluxoGeracao.model_validate(bruto)
    return fluxo.id, fluxo.versao


# métrica do Analytics -> campo da leitura de janela (e coluna de `mente_canal_janelas`)
_METRICAS_JANELA = {
    "views": "views", "engagedViews": "views_engajadas", "estimatedMinutesWatched": "minutos",
    "averageViewDuration": "duracao_media_s", "averageViewPercentage": "percentual_assistido",
    "likes": "curtidas", "comments": "comentarios", "shares": "compartilhamentos",
    "subscribersGained": "inscritos_ganhos", "subscribersLost": "inscritos_perdidos",
}
_MEDIAS = ("averageViewDuration", "averageViewPercentage")


class FonteJanelas(Protocol):
    def catalogo(self) -> list[dict]: ...
    def janela(self, video_id: str, inicio: date, fim: date) -> dict | None: ...
    def videos(self, ids: list[str]) -> Coleta[list[dict]]: ...


class _FonteReal:
    def __init__(self, ctx) -> None:
        self._ctx = ctx

    def catalogo(self) -> list[dict]:
        ctx = self._ctx
        ctx.catalogo()
        with ctx.db.connection() as conn:
            rows = conn.execute(
                "SELECT video_id, titulo, publicado_em, run_id FROM catalogo_canal WHERE canal_id=?",
                (ctx.canal,),
            ).fetchall()
        return [dict(r) for r in rows]

    def janela(self, video_id: str, inicio: date, fim: date) -> dict | None:
        """Totais da janela, as dez métricas numa consulta. Sem linha de total, tudo vale 0
        (o Analytics omite dias sem views), menos as duas médias, que ficam nulas."""
        ctx = self._ctx
        metricas = tuple(_METRICAS_JANELA)
        try:
            total = ctx.analytics.consultar(ctx.canal, inicio, fim, metricas, video=video_id)
        except YouTubeError as erro:
            if erro.status != 400:
                raise
            # As médias podem ser recusadas: repete sem elas e as guarda nulas.
            total = ctx.analytics.consultar(
                ctx.canal, inicio, fim,
                tuple(m for m in metricas if m not in _MEDIAS), video=video_id,
            )
        linha = next(iter(total), {})
        saida = {}
        for metrica, campo in _METRICAS_JANELA.items():
            valor = linha.get(UNIDADES[metrica][0])
            saida[campo] = valor if metrica in _MEDIAS else (valor or 0)
        return saida

    def videos(self, ids: list[str]) -> Coleta[list[dict]]:
        return coletor_real(self._ctx.youtube).videos(ids)


def fonte_real(ctx) -> FonteJanelas:
    return _FonteReal(ctx)


@dataclass
class _RunLida:
    run_id: str
    formato: str
    status: str
    fluxo_id: str
    versao: str
    fluxo: FluxoGeracao | None  # o fluxo do snapshot; `None` = padrão
    video_id: str | None = None
    estado: Any = None
    run_dir: Path | None = None
    autor: str = "criador"
    criado_em: datetime | None = None

    def publico(self) -> dict:
        return {
            "run_id": self.run_id, "formato": self.formato,
            "status": self.status, "video_id": self.video_id,
            "criado_em": self.criado_em.isoformat() if self.criado_em else None,
        }


@dataclass(frozen=True)
class RunPublicada:
    """Execução do canal com vídeo publicado: a amostra de público de um fluxo."""

    run_id: str
    fluxo_id: str
    versao: str | None
    formato: str
    autor: str
    criado_em: datetime
    video_id: str


@dataclass(frozen=True)
class BasePublico:
    canal: list[VideoJanelas]
    runs: list[RunPublicada]


def _duas_casas(valor: float | None) -> float | None:
    """A abertura guarda 4 casas para as telas; a forma enxuta da Mente fica com 2."""
    return round(valor, 2) if valor is not None else None


def compactar_versao(v: dict) -> dict:
    """Uma versão do `placar()` em forma enxuta (sem instruções, descrição, raciocínio, runs)."""

    def enxuta(e: dict) -> dict:
        return {k: e[k] for k in ("amostra", "mediana", "razao")}

    def trinca(e: dict) -> list:
        """[amostra, mediana, razao]: a forma mais curta, para o placar caber no limite de saída."""
        return [e["amostra"], e["mediana"], e["razao"]]

    def janela(b: dict, com_metricas: bool = False) -> dict:
        saida = {k: b[k] for k in ("amostra", "mediana", "mediana_canal", "razao", "pct_mediana")}
        for k in ("mediana", "mediana_canal", "pct_mediana"):  # sem cauda de ponto flutuante
            saida[k] = round(saida[k], 2) if saida[k] is not None else None
        if com_metricas:
            saida["metricas"] = {nome: trinca(m) for nome, m in b["metricas"].items()}
        return saida

    return {
        **{k: v[k] for k in ("fluxo_id", "versao", "nome", "estado", "origem",
                             "base_fluxo_id", "licoes", "atual")},
        "runs": len(v["runs"]),
        "runs_com_video": sum(1 for r in v["runs"] if r["video_id"]),
        "placar": [
            {"formato": e["formato"], "confianca_maxima": e["confianca_maxima"],
             "d7": janela(e["d7"], True), "d28": enxuta(janela(e["d28"])),
             "abertura": [e["abertura"]["amostra"], _duas_casas(e["abertura"]["mediana"]), e["abertura"]["razao"]]}
            for e in v["placar"]
        ],
    }


def _instante(iso: str) -> datetime:
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _data_fuso(iso: str) -> date:
    return _instante(iso).astimezone(insights_canal.FUSO).date()


class ExperimentosMente:
    def __init__(
        self,
        db,
        settings: Settings,
        canal: str,
        *,
        sessao_id: str | None = None,
        orcamento: Orcamento | None = None,
        agora: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.db = db
        self.settings = settings
        self.canal = canal
        self.sessao_id = sessao_id
        self.orcamento = orcamento
        self.agora = agora
        self._repo = ExperimentosRepository(db)
        self._raiz = Path(settings.studio_runs_dir)

    # --- leitura das runs -------------------------------------------------
    def _varrer(self) -> list[_RunLida]:
        with self.db.connection() as conn:
            repo = OperacaoRepository(conn)
            runs = repo.list_runs(limit=repo.count_runs(canal_id=self.canal), canal_id=self.canal)
        lidas: list[_RunLida] = []
        for run in runs:
            try:
                formato = formato_da_run(run.config_snapshot)
                fluxo_id, versao = versao_da_run(run.config_snapshot)
                bruto = run.config_snapshot.get("fluxo_geracao")
                fluxo = FluxoGeracao.model_validate(bruto) if bruto is not None else None
            except (ValueError, ValidationError, TypeError, AttributeError):
                log.warning("mente_canal_run_ilegivel", run_id=run.id)
                continue
            lida = _RunLida(
                run.id, formato, run.status.value, fluxo_id, versao, fluxo,
                autor=ator_da_execucao(run.config_snapshot), criado_em=run.created_at,
            )
            run_dir = self._raiz / run.id
            try:
                estado = ler_estado(run_dir)
            except (OSError, ValueError):
                log.warning("mente_canal_publicacao_ilegivel", run_id=run.id)
                estado = None
            if (
                estado is not None
                and estado.etapa == "concluida"
                and estado.video_id
                and estado.canal_id in (self.canal, None)
            ):
                lida.video_id, lida.estado, lida.run_dir = estado.video_id, estado, run_dir
            lidas.append(lida)
        return lidas

    def _montar_versoes(self, runs: list[_RunLida]) -> list[dict]:
        tabela = {(v["fluxo_id"], v["versao"]): v for v in self._repo.versoes(self.canal)}

        def montar(fluxo: FluxoGeracao, atual: bool) -> dict:
            linha = tabela.get((fluxo.id, fluxo.versao))
            padrao = "embutido" if fluxo.id in _IDS_EMBUTIDOS else "criador"
            gravado = linha["metrica_alvo"] if linha else None
            return {
                "fluxo_id": fluxo.id,
                "versao": fluxo.versao,
                "nome": fluxo.nome,
                "descricao": fluxo.descricao,
                "instrucoes": fluxo.instrucoes,
                "estado": linha["estado"] if linha else "experimental",
                "origem": linha["origem"] if linha else padrao,
                "raciocinio": linha["raciocinio"] if linha else None,
                "licoes": linha["licoes"] if linha else [],
                "base_fluxo_id": linha["base_fluxo_id"] if linha else None,
                "decidido_por": linha["decidido_por"] if linha else None,
                "decidido_em": linha["decidido_em"] if linha else None,
                "motivo": linha["motivo"] if linha else None,
                "metrica_alvo": gravado,
                "metrica_alvo_efetiva": alvo_efetivo(fluxo.id, gravado),
                "atual": atual,
            }

        saida: dict[tuple[str, str], dict] = {}
        for fluxo in FluxosGeracaoRepository(self.db).listar(canal_id=self.canal):
            saida[(fluxo.id, fluxo.versao)] = montar(fluxo, True)
        for run in runs:
            chave = (run.fluxo_id, run.versao)
            if chave not in saida and run.fluxo is not None:
                saida[chave] = montar(run.fluxo, False)
        return list(saida.values())

    def versoes(self) -> list[dict]:
        return self._montar_versoes(self._varrer())

    def runs_por_versao(self) -> dict[tuple[str, str], list[dict]]:
        return self._agrupar(self._varrer())

    @staticmethod
    def _agrupar(runs: list[_RunLida], titulos: dict[str, str] | None = None) -> dict[tuple[str, str], list[dict]]:
        saida: dict[tuple[str, str], list[dict]] = {}
        for run in runs:
            item = run.publico()
            if titulos is not None:
                # `autor` vem de `ator_da_execucao`: a marca da Mente no snapshot.
                item = {**item, "titulo": titulos.get(run.run_id), "da_mente": run.autor == "mente"}
            saida.setdefault((run.fluxo_id, run.versao), []).append(item)
        return saida

    # --- janelas ----------------------------------------------------------
    def _gastar(self, coleta: Coleta) -> None:
        estudos = EstudosRepository(self.db)
        for operacao, unidades in coleta.operacoes:
            estudos.registrar_cota(
                self.canal, self.sessao_id, operacao, unidades, quando=self.agora()
            )
        if self.orcamento is not None:
            self.orcamento.registrar_cota(coleta.unidades)

    def _completar_formatos(
        self, fonte: FonteJanelas, catalogo: list[dict],
        esgotado: Callable[[], bool] = lambda: False,
    ) -> int:
        # todo vídeo do catálogo sem linha, inclusive os de execução: a duração serve à
        # retenção na abertura; o formato do snapshot continua vencendo no placar
        conhecidos = set(self._repo.formatos(self.canal))
        faltam = [v["video_id"] for v in catalogo if v["video_id"] not in conhecidos]
        unidades = 0
        for i in range(0, len(faltam), LOTE_VIDEOS):
            if esgotado():
                break  # os vídeos sem formato ficam para a próxima chamada
            coleta = fonte.videos(faltam[i : i + LOTE_VIDEOS])
            self._gastar(coleta)
            unidades += coleta.unidades
            for dados in coleta.dados:
                segundos = duracao_segundos(dados.get("duracao_iso"))
                formato = formato_por_duracao(segundos)
                if formato is None:
                    continue
                self._repo.salvar_formato(
                    self.canal, dados["video_id"], segundos, formato, self.agora()
                )
        return unidades

    def completar_formatos(
        self, fonte: FonteJanelas, *, prazo_s: float | None = None,
        relogio: Callable[[], float] = time.monotonic,
    ) -> int:
        """Grava formato e duração dos vídeos do catálogo sem linha; devolve as unidades gastas."""
        inicio = relogio()
        return self._completar_formatos(
            fonte, fonte.catalogo(),
            lambda: prazo_s is not None and relogio() - inicio >= prazo_s,
        )

    def _gravar_manuais(self, runs: list[_RunLida]) -> None:
        existentes = self._repo.janelas(self.canal)
        for run in runs:
            if run.estado is None:
                continue
            try:
                medicoes = ler_desempenho(run.run_dir, run.estado).medicoes
            except (OSError, ValueError):
                log.warning("mente_canal_desempenho_ilegivel", run_id=run.run_id)
                continue
            for m in medicoes:
                atual = existentes.get((run.video_id, m.janela))
                if atual is not None and (
                    atual["origem"] == "analytics"
                    or (atual["views"], atual["percentual_assistido"])
                    == (m.visualizacoes, m.percentual_assistido)
                ):
                    continue
                self._repo.salvar_janela(
                    self.canal, run.video_id, m.janela, views=m.visualizacoes,
                    pct=m.percentual_assistido, origem="manual", quando=self.agora(),
                )

    def atualizar_janelas(
        self, fonte: FonteJanelas, *, prazo_s: float | None = None,
        relogio: Callable[[], float] = time.monotonic,
    ) -> dict:
        inicio = relogio()  # o prazo vale para a chamada toda, não só para a leitura

        def esgotado() -> bool:
            return prazo_s is not None and relogio() - inicio >= prazo_s

        runs = self._varrer()
        catalogo = fonte.catalogo()
        unidades = self._completar_formatos(fonte, catalogo, esgotado)
        self._gravar_manuais(runs)

        hoje = self.agora().astimezone(insights_canal.FUSO).date()
        limite = hoje - timedelta(days=ATRASO_ANALYTICS_DIAS)
        lidas_db = self._repo.janelas(self.canal)
        candidatas = []
        for video in catalogo:
            if not video.get("publicado_em"):
                continue
            primeiro = _data_fuso(video["publicado_em"])
            for n in (7, 28):
                ultimo = primeiro + timedelta(days=n - 1)
                existente = lidas_db.get((video["video_id"], n))
                if ultimo >= limite:
                    continue
                # Janela `analytics` gravada sem as colunas novas espera uma releitura (uma só).
                reler = (
                    existente is not None and existente["origem"] == "analytics"
                    and existente.get("views_engajadas") is None
                )
                if existente is None or existente["origem"] != "analytics" or reler:
                    candidatas.append(
                        (video["publicado_em"], n, video["video_id"], primeiro, ultimo, reler)
                    )
        # Vídeos de runs primeiro: são os que o placar precisa; depois o resto, do mais antigo.
        de_run = {r.video_id for r in runs if r.video_id}
        # Nunca lidas antes das releituras, para o teto não ser gasto relendo o passado.
        candidatas.sort(key=lambda c: (c[5], c[2] not in de_run, _instante(c[0]), c[2], c[1]))

        lidas = gravadas = 0
        for _, n, video_id, primeiro, ultimo, _reler in candidatas[: self.settings.mente_canal_max_janelas_atualizacao]:
            if esgotado():
                break
            lidas += 1
            try:
                leitura = fonte.janela(video_id, primeiro, ultimo)
            except _FATAIS:
                raise
            except (YouTubeError, ValueError, KeyError, TypeError, RequestError) as erro:
                # Um vídeo que falha não pode travar as janelas mais novas.
                log.warning(
                    "mente_canal_janela_falhou", video_id=video_id, janela=n,
                    erro=type(erro).__name__,
                )
                continue
            if leitura is None:
                continue
            self._repo.salvar_janela(
                self.canal, video_id, n, views=leitura["views"],
                pct=leitura.get("percentual_assistido"), origem="analytics",
                quando=self.agora(),
                extras={c: leitura.get(c) for c in COLUNAS_JANELA_EXTRAS},
            )
            gravadas += 1
        resultado = {
            "lidas": lidas, "gravadas": gravadas,
            "pendentes": len(candidatas) - gravadas, "unidades": unidades,
        }
        log.info("mente_canal_janelas_atualizadas", canal=self.canal, **resultado)
        return resultado

    def _base_publico(self, runs: list[_RunLida]) -> BasePublico:
        janelas = self._repo.janelas(self.canal)
        formatos = dict(self._repo.formatos(self.canal))
        for r in runs:  # o snapshot vence a tabela
            if r.video_id:
                formatos[r.video_id] = r.formato
        with self.db.connection() as conn:
            catalogados = {
                row["video_id"]
                for row in conn.execute(
                    "SELECT video_id FROM catalogo_canal WHERE canal_id=?", (self.canal,)
                )
            }
        ids = (catalogados | {r.video_id for r in runs if r.video_id}) & set(formatos)
        aberturas = {
            v: c.get("retencao_abertura")
            for v, c in MetricasVideoRepository(self.db).coleta(self.canal).items()
        }
        canal = []
        for vid in sorted(ids):
            d7, d28 = janelas.get((vid, 7)), janelas.get((vid, 28))
            canal.append(VideoJanelas(
                video_id=vid, formato=formatos[vid],
                d7_views=d7["views"] if d7 else None, d7_pct=d7["percentual_assistido"] if d7 else None,
                d28_views=d28["views"] if d28 else None,
                d28_pct=d28["percentual_assistido"] if d28 else None,
                d7_comentarios=d7["comentarios"] if d7 else None,
                d7_curtidas=d7["curtidas"] if d7 else None,
                d7_inscritos=d7["inscritos_ganhos"] if d7 else None,
                d28_comentarios=d28["comentarios"] if d28 else None,
                d28_curtidas=d28["curtidas"] if d28 else None,
                d28_inscritos=d28["inscritos_ganhos"] if d28 else None,
                abertura=aberturas.get(vid),
            ))
        publicadas = [
            RunPublicada(r.run_id, r.fluxo_id, r.versao, r.formato, r.autor, r.criado_em, r.video_id)
            for r in runs if r.video_id and r.criado_em is not None
        ]
        return BasePublico(canal, publicadas)

    def janelas_do_video(self, video_id: str) -> dict[int, dict]:
        """As linhas de janela (7 e 28) que `base_publico` leu para o vídeo, com todas as colunas."""
        return {n: linha for (vid, n), linha in self._repo.janelas(self.canal).items() if vid == video_id}

    def base_publico(self) -> BasePublico:
        """Vídeos do canal com janelas e as execuções que a aba Experimentos conta como amostra."""
        return self._base_publico(self._varrer())

    # --- placar -----------------------------------------------------------
    def placar(self) -> list[dict]:
        runs = self._varrer()
        versoes = self._montar_versoes(runs)
        # Import tardio: mente_canal_porque importa mente_canal_plano, que importa este módulo.
        from forge.services.mente_canal_porque import titulos_das_execucoes

        titulos = titulos_das_execucoes(self.db, self._raiz, self.canal, [r.run_id for r in runs])
        por_run = self._agrupar(runs, titulos)
        janelas = self._repo.janelas(self.canal)
        canal = self._base_publico(runs).canal
        videos = {
            chave: [r["video_id"] for r in lista if r["video_id"]]
            for chave, lista in por_run.items()
        }
        entradas = calcular_placar(canal, videos)
        saida = []
        for v in versoes:
            chave = (v["fluxo_id"], v["versao"])
            do_grupo = [e for e in entradas if (e["fluxo_id"], e["versao"]) == chave]
            lidos = [
                janelas[(vid, n)]["lido_em"]
                for vid in videos.get(chave, [])
                for n in (7, 28)
                if (vid, n) in janelas
            ]
            saida.append({
                **v,
                "runs": por_run.get(chave, []),
                "placar": do_grupo,
                "atualizado_em": max(lidos) if lidos else None,
            })
        return saida

    def placar_compacto(self) -> list[dict]:
        """O placar sem instruções, raciocínio nem listas de runs: o que cabe numa saída de ferramenta."""
        return [compactar_versao(v) for v in self.placar()]

    # --- criação e decisão ------------------------------------------------
    def criar_fluxo(self, entrada: NovoFluxoMente) -> dict:
        existentes = FluxosGeracaoRepository(self.db).listar(canal_id=self.canal)
        if entrada.licoes:
            conhecidas = {
                licao["id"] for licao in EstudosRepository(self.db).licoes(self.canal, 100_000)
            }
            if any(i not in conhecidas for i in entrada.licoes):
                raise RecusaRegra("licao_desconhecida", "lição não existe neste canal")
        if entrada.base_fluxo_id is not None and entrada.base_fluxo_id not in {f.id for f in existentes}:
            raise RecusaRegra("fluxo_desconhecido", "fluxo base não existe neste canal")
        nome = entrada.nome.strip().casefold()
        if any(f.nome.strip().casefold() == nome for f in existentes):
            raise RecusaRegra("nome_duplicado", "já existe um fluxo com esse nome neste canal")
        versao = versao_fluxo(entrada.instrucoes)
        if any(f.versao == versao for f in existentes):
            raise RecusaRegra("fluxo_duplicado", "já existe um fluxo com essas instruções")
        if self._repo.experimentais_da_mente(self.canal) >= self.settings.mente_canal_max_fluxos_experimentais:
            raise RecusaRegra("limite_experimentos", "o canal já tem o máximo de experimentos abertos")
        fluxo = FluxoGeracao(
            id=f"personalizado-{uuid4().hex}", nome=entrada.nome,
            descricao=entrada.descricao, instrucoes=entrada.instrucoes,
        )
        self._repo.criar_fluxo_mente(
            self.canal, fluxo, sessao_id=self.sessao_id, raciocinio=entrada.raciocinio,
            licoes=list(entrada.licoes), base_fluxo_id=entrada.base_fluxo_id, quando=self.agora(),
            metrica_alvo=entrada.metrica_alvo,
        )
        log.info(
            "mente_canal_fluxo_criado", canal=self.canal, fluxo_id=fluxo.id,
            versao=fluxo.versao, sessao_id=self.sessao_id,
        )
        return {"fluxo_id": fluxo.id, "versao": fluxo.versao, "estado": "experimental"}

    def decidir(
        self, fluxo_id: str, versao: str, acao: AcaoFluxo, *, conta: str, motivo: str | None
    ) -> dict:
        if not any(v["fluxo_id"] == fluxo_id and v["versao"] == versao for v in self.versoes()):
            raise KeyError((fluxo_id, versao))
        motivo = (motivo or "").strip() or None
        if acao == "rebaixar" and motivo is None:
            raise ValueError("rebaixar exige motivo")
        if motivo is not None and len(motivo) > _MOTIVO_MAX:
            raise ValueError(f"motivo acima de {_MOTIVO_MAX} caracteres")
        self._repo.decidir(
            self.canal, fluxo_id, versao, acao, conta=conta, motivo=motivo,
            origem_padrao="embutido" if fluxo_id in _IDS_EMBUTIDOS else "criador",
            quando=self.agora(),
        )
        return next(v for v in self.versoes() if v["fluxo_id"] == fluxo_id and v["versao"] == versao)

    def definir_alvo(self, fluxo_id: str, versao: str, alvo: str | None, *, conta: str) -> dict:
        if not any(v["fluxo_id"] == fluxo_id and v["versao"] == versao for v in self.versoes()):
            raise KeyError((fluxo_id, versao))
        self._repo.definir_alvo(
            self.canal, fluxo_id, versao, alvo, conta=conta,
            origem_padrao="embutido" if fluxo_id in _IDS_EMBUTIDOS else "criador",
            quando=self.agora(),
        )
        return {"fluxo_id": fluxo_id, "versao": versao, "metrica_alvo": alvo,
                "metrica_alvo_efetiva": alvo_efetivo(fluxo_id, alvo)}
