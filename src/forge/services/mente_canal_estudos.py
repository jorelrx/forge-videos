"""Estudos da Mente do canal: junta o coletor público e o repositório sob as regras de cota.

É a única coisa que as ferramentas de estudo chamam. Toda unidade de cota que
o coletor gasta passa por `_gastar`: vai para `mente_canal_cota` (o teto diário
de buscas soma dali) e para o `Orcamento` da sessão, quando há um.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from forge.domain.mente_canal import limitar_confianca
from forge.domain.mente_canal_estudos import (
    CUSTO_COTA,
    Analise,
    Licao,
    duracao_segundos,
    formato_por_duracao,
    frequencia_dias,
    interpretar_referencia,
    mediana_views,
    pontuacoes_outlier,
)
from forge.infrastructure.logging import get_logger
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.services.mente_canal_coleta import Coleta, ColetorPublico
from forge.services.mente_canal_execucao import Orcamento, RecusaRegra

log = get_logger(__name__)

IDADE_MAXIMA_RETRATO = timedelta(days=30)
INTERVALO_MINIMO_RETRATO = timedelta(hours=20)
LIMITE_TRECHO_TRANSCRICAO = 6000
TOP_OUTLIERS = 10


def _data(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def _link(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def _com_data(videos: list[dict]) -> list[dict]:
    """Mediana, frequência e outlier dependem da idade: vídeo sem data fica fora."""
    return [v for v in videos if v.get("publicado_em")]


class EstudosMente:
    def __init__(
        self,
        repo: EstudosRepository,
        coletor: ColetorPublico,
        canal: str,
        *,
        sessao_id: str | None,
        orcamento: Orcamento | None,
        settings,
        agora: Callable[[], datetime],
    ) -> None:
        self.repo = repo
        self.coletor = coletor
        self.canal = canal
        self.sessao_id = sessao_id
        self.orcamento = orcamento
        self.settings = settings
        self.agora = agora
        self._unidades = 0  # total gasto por esta instância; `cota_usada` é a diferença

    # --- cota ------------------------------------------------------------
    def _gastar(self, coleta: Coleta):
        quando = self.agora()
        for operacao, unidades in coleta.operacoes:
            self.repo.registrar_cota(self.canal, self.sessao_id, operacao, unidades, quando=quando)
        if self.orcamento is not None:
            self.orcamento.registrar_cota(coleta.unidades)
        self._unidades += coleta.unidades
        return coleta.dados

    # --- referências -----------------------------------------------------
    def resolver_referencia(self, texto: str, conta: str) -> dict:
        tipo, valor = interpretar_referencia(texto)  # ValueError('referencia_invalida')
        if tipo == "id":
            coleta = self.coletor.canal(canal_id=valor)
        else:
            coleta = self.coletor.canal(handle=valor)
        dados = self._gastar(coleta)
        if dados is None:
            raise KeyError("canal_nao_encontrado")
        return self.repo.salvar_referencia(
            self.canal, dados["id"], titulo=dados.get("titulo"), handle=dados.get("handle"),
            estado="lista", origem="criador", origem_detalhe=None, conta=conta,
        )

    def _sugerir(
        self, ref: str, *, titulo: str | None, handle: str | None, origem: str, detalhe: str | None
    ) -> bool:
        """Grava sugestão só para canal ainda fora da tabela; devolve se era novo."""
        if not ref or ref == self.canal or self.repo.referencia(self.canal, ref) is not None:
            return False
        self.repo.salvar_referencia(
            self.canal, ref, titulo=titulo, handle=handle, estado="sugerido", origem=origem,
            origem_detalhe=detalhe, conta=None,
        )
        return True

    def _destaques_novos(self, destaques: list[str], ref: str) -> list[dict]:
        """Destaques ainda fora da tabela, com título e handle de uma chamada só.

        Sem o nome a sugestão chegava ao painel como `UC…` cru, irreconhecível
        antes de Aceitar. Destaque que a Data API não devolve segue sem nome.
        """
        novos = [
            d for d in dict.fromkeys(destaques)
            if d and d not in (ref, self.canal) and self.repo.referencia(self.canal, d) is None
        ]
        if not novos:
            return []
        nomes = {c["id"]: c for c in self._gastar(self.coletor.canais_publicos(novos))}
        return [
            {"id": d, "titulo": nomes.get(d, {}).get("titulo"),
             "handle": nomes.get(d, {}).get("handle")}
            for d in novos
        ]

    # --- vídeos ----------------------------------------------------------
    def _linha_video(self, bruto: dict, ref_canal_id: str | None) -> dict | None:
        """Vídeo da Data API no formato da tabela; sem duração não há formato e ele fica fora."""
        segundos = duracao_segundos(bruto.get("duracao_iso"))
        formato = formato_por_duracao(segundos)
        ref = ref_canal_id or bruto.get("ref_canal_id")
        if formato is None or not ref:
            log.info("mente_canal_video_ignorado", video_id=bruto.get("video_id"),
                     motivo="sem_duracao" if formato is None else "sem_canal")
            return None
        return {
            "video_id": bruto["video_id"],
            "ref_canal_id": ref,
            "titulo": bruto.get("titulo"),
            "link": _link(bruto["video_id"]),
            "publicado_em": bruto.get("publicado_em"),
            "duracao_s": segundos,
            "formato": formato,
            "views": bruto.get("views"),
            "likes": bruto.get("likes"),
            "comentarios": bruto.get("comentarios"),
            "descricao": bruto.get("descricao"),
            "categoria": bruto.get("categoria"),
            "tags": bruto.get("tags") or [],
            "thumbnail_url": bruto.get("thumbnail_url"),
        }

    def _salvar_video(self, linha: dict) -> None:
        novo = self.repo.video(self.canal, linha["video_id"]) is None
        # Vídeo já coletado mantém o estado da transcrição (None preserva no upsert).
        self.repo.salvar_video(
            self.canal, {**linha, "transcricao_estado": "pendente" if novo else None}
        )
        self._talvez_retrato(linha)

    def _talvez_retrato(self, linha: dict) -> None:
        """Retrato só enquanto o vídeo tem menos de 30 dias, no máximo um a cada 20 h."""
        if not linha.get("publicado_em"):
            return
        agora = self.agora()
        if agora - _data(linha["publicado_em"]) >= IDADE_MAXIMA_RETRATO:
            return
        ultimo = self.repo.ultimo_retrato(self.canal, linha["video_id"])
        if ultimo is not None and agora - _data(ultimo["coletado_em"]) <= INTERVALO_MINIMO_RETRATO:
            return
        self.repo.gravar_retrato(
            self.canal, linha["video_id"], linha.get("views"), linha.get("likes"),
            linha.get("comentarios"), agora,
        )

    def _recalcular_outliers(self, ref: str) -> list[dict]:
        videos = _com_data(self.repo.videos_do_canal(self.canal, ref))
        self.repo.atualizar_outliers(self.canal, pontuacoes_outlier(videos, self.agora()))
        return videos

    # --- ferramentas -----------------------------------------------------
    def estudar_canal(self, ref: str, max_videos: int | None) -> dict:
        inicio = self._unidades
        dados = self._gastar(self.coletor.canal(canal_id=ref))
        if dados is None:
            raise RecusaRegra("canal_desconhecido", f"canal {ref} não encontrado na Data API")
        ref = dados["id"] or ref
        maximo = max_videos or self.settings.mente_canal_videos_por_canal
        ids: list[str] = []
        if dados.get("playlist_uploads"):
            ids = self._gastar(self.coletor.videos_recentes(dados["playlist_uploads"], maximo))
        brutos = self._gastar(self.coletor.videos(ids)) if ids else []
        destaques = self._gastar(self.coletor.destaques(ref))

        coletados = 0
        for bruto in brutos:
            linha = self._linha_video(bruto, ref)
            if linha is not None:
                self._salvar_video(linha)
                coletados += 1

        videos = self._recalcular_outliers(ref)
        agora = self.agora()
        self.repo.salvar_canal_estudado(self.canal, {
            "ref_canal_id": ref,
            "titulo": dados.get("titulo"),
            "handle": dados.get("handle"),
            "link": f"https://www.youtube.com/channel/{ref}",
            "inscritos": dados.get("inscritos"),
            "total_videos": dados.get("total_videos"),
            "frequencia_dias": frequencia_dias([_data(v["publicado_em"]) for v in videos]),
            "mediana_views": mediana_views(videos, agora),
        })

        sugeridos = [
            d for d in self._destaques_novos(destaques, ref)
            if self._sugerir(d["id"], titulo=d["titulo"], handle=d["handle"], origem="destaque",
                             detalhe=ref)
        ]
        sugeridos = [d["id"] for d in sugeridos]
        if self._sugerir(ref, titulo=dados.get("titulo"), handle=dados.get("handle"),
                         origem="estudo", detalhe=None):
            sugeridos.append(ref)

        top = [
            {k: v[k] for k in ("video_id", "titulo", "views", "outlier", "formato")}
            for v in self.repo.videos(self.canal, ref=ref, limite=TOP_OUTLIERS, ordem="outlier")
            if v["outlier"] is not None
        ]
        log.info("mente_canal_canal_estudado", canal=self.canal, ref=ref, videos=coletados,
                 unidades=self._unidades - inicio)
        return {
            "canal": self.repo.canal_estudado(self.canal, ref),
            "videos_coletados": coletados,
            "top_outliers": top,
            "sugeridos_novos": sugeridos,
            "cota_usada": self._unidades - inicio,
        }

    def buscar_canais(self, consulta: str, maximo: int) -> dict:
        fuso = ZoneInfo(self.settings.mente_canal_fuso)
        hoje = self.agora().astimezone(fuso).date()
        gasto = self.repo.cota_do_dia(self.canal, hoje, fuso, operacao="search")
        if gasto >= CUSTO_COTA["search"] * self.settings.mente_canal_max_buscas_dia:
            raise RecusaRegra(
                "cota_busca_esgotada",
                f"teto de {self.settings.mente_canal_max_buscas_dia} buscas por dia atingido",
            )
        inicio = self._unidades
        resultados = self._gastar(self.coletor.buscar(consulta, maximo))
        canais = []
        for r in resultados:
            if not r.get("id") or r["id"] == self.canal:
                continue
            self._sugerir(r["id"], titulo=r.get("titulo"), handle=None, origem="busca",
                          detalhe=consulta)
            atual = self.repo.referencia(self.canal, r["id"])
            canais.append({"id": r["id"], "titulo": r.get("titulo"), "estado": atual["estado"]})
        return {"canais": canais, "cota_usada": self._unidades - inicio}

    def estudar_video(self, video_id: str) -> dict:
        inicio = self._unidades
        existente = self.repo.video(self.canal, video_id)
        brutos = self._gastar(self.coletor.videos([video_id]))
        bruto = next((b for b in brutos if b.get("video_id") == video_id), None)
        ref_conhecido = existente["ref_canal_id"] if existente else None
        linha = self._linha_video(bruto, ref_conhecido) if bruto else None
        if linha is None and existente is None:
            raise RecusaRegra("video_desconhecido", f"vídeo {video_id} não encontrado na Data API")

        if linha is not None:
            destino = self._destino_thumbnail(video_id)
            if not destino.exists() and linha.get("thumbnail_url"):
                self.coletor.baixar_thumbnail(linha["thumbnail_url"], destino)
            if destino.exists():
                linha["thumbnail_arquivo"] = str(destino)
            self._salvar_video(linha)
            if self.repo.canal_estudado(self.canal, linha["ref_canal_id"]) is not None:
                self._recalcular_outliers(linha["ref_canal_id"])

        video = self.repo.video(self.canal, video_id)
        if video["transcricao_estado"] != "ok":
            r = self.coletor.transcricao(video_id)
            if r.estado == "ok" and r.texto:
                self.repo.salvar_transcricao(self.canal, video_id, r.idioma, r.texto)
                self.repo.marcar_transcricao(self.canal, video_id, "ok", None)
            else:
                self.repo.marcar_transcricao(
                    self.canal, video_id, "sem_transcricao", r.motivo or "TranscricaoVazia")
            video = self.repo.video(self.canal, video_id)

        return {
            "video": video,
            "transcricao": self._transcricao_resumida(video),
            "analise_anterior": self.repo.ultima_analise(self.canal, video_id),
            "licoes": self.repo.licoes(self.canal, video_id=video_id),
            "cota_usada": self._unidades - inicio,
        }

    def _destino_thumbnail(self, video_id: str) -> Path:
        pasta = Path(self.settings.mente_canal_estudos_dir) / self.canal / "thumbs"
        return pasta / f"{video_id}.jpg"

    def _transcricao_resumida(self, video: dict) -> dict:
        guardada = (
            self.repo.transcricao(self.canal, video["video_id"])
            if video["transcricao_estado"] == "ok" else None
        )
        texto = guardada["texto"] if guardada else None
        return {
            "estado": video["transcricao_estado"],
            "idioma": guardada["idioma"] if guardada else None,
            "trecho": texto[:LIMITE_TRECHO_TRANSCRICAO] if texto else None,
            "caracteres_total": len(texto) if texto else 0,
            "motivo": video["transcricao_motivo"],
        }

    def registrar_analise(self, analise: Analise) -> dict:
        if self.repo.video(self.canal, analise.video_id) is None:
            raise RecusaRegra("video_nao_estudado", analise.video_id)
        self.repo.gravar_analise(self.canal, analise.video_id, self.sessao_id,
                                 analise.model_dump())
        return {"video_id": analise.video_id, "registrada": True}

    def registrar_licao(self, licao: Licao) -> dict:
        distintos = list(dict.fromkeys(licao.videos))
        faltando = [v for v in distintos if self.repo.video(self.canal, v) is None]
        if faltando:
            raise RecusaRegra("video_nao_estudado", ", ".join(faltando))
        # A amostra é contada aqui, nunca informada pelo modelo.
        amostra = len(distintos)
        confianca = limitar_confianca(licao.confianca, amostra)
        licao_id = self.repo.gravar_licao(
            self.canal, self.sessao_id, licao.regra, confianca, amostra, distintos
        )
        return {"licao_id": licao_id, "confianca": confianca, "amostra": amostra}

    # --- leitura (sem cota) ----------------------------------------------
    def listar_estudos(
        self,
        ref: str | None = None,
        formato: str | None = None,
        outlier_min: float | None = None,
        limite: int = 20,
    ) -> dict:
        if ref is None:
            canais = self.repo.canais_estudados(self.canal)
        else:
            canal = self.repo.canal_estudado(self.canal, ref)
            canais = [canal] if canal else []
        campos = ("video_id", "ref_canal_id", "titulo", "publicado_em", "formato", "views",
                  "outlier", "transcricao_estado")
        videos = self.repo.videos(
            self.canal, ref=ref, formato=formato, outlier_min=outlier_min, limite=limite
        )
        return {"canais": canais, "videos": [{k: v[k] for k in campos} for v in videos]}

    def listar_referencias(self) -> dict:
        return {"referencias": self.repo.referencias(self.canal)}
