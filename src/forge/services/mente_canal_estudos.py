"""Estudos da Mente do canal: junta o coletor público e o repositório sob as regras de cota.

É a única coisa que as ferramentas de estudo chamam. Toda unidade de cota que
o coletor gasta passa por `_gastar`: vai para `mente_canal_cota` (o teto diário
de buscas soma dali) e para o `Orcamento` da sessão, quando há um.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from forge.domain.mente_canal import limitar_confianca
from forge.domain.mente_canal_estudos import (
    CUSTO_COTA,
    DIAS_REESTUDO,
    Analise,
    Licao,
    duracao_segundos,
    formato_por_duracao,
    frequencia_dias,
    interpretar_referencia,
    mediana_views,
    pontuacoes_outlier,
)
from forge.domain.mente_canal_demanda import (
    HEATMAP_VALIDADE_DIAS,
    ROTULO_HEATMAP,
    concorrencia,
    perguntas,
    picos_heatmap,
    queda_abertura,
    trecho_do_pico,
)
from forge.infrastructure.logging import get_logger
from forge.repositories.mente_canal_estudos import EstudosRepository
from forge.services.demanda import DemandaService
from forge.services.mente_canal_coleta import Coleta, ColetorPublico
from forge.services.mente_canal_coleta_aberta import ColetorAberto, ResultadoAberto
from forge.services.mente_canal_execucao import Orcamento, RecusaRegra

log = get_logger(__name__)

IDADE_MAXIMA_RETRATO = timedelta(days=30)
INTERVALO_MINIMO_RETRATO = timedelta(hours=20)
LIMITE_TRECHO_TRANSCRICAO = 6000
TOP_OUTLIERS = 10
COMENTARIOS_VALIDADE = timedelta(days=7)
TEXTO_COMENTARIO_MODELO = 300
MAX_PERGUNTAS = 30
MAX_MAIS_CURTIDOS = 20
# Capítulos que voltam ao modelo: o bloco aberto vem antes da transcrição e tem de caber
# inteiro no `LIMITE_SAIDA`, senão os picos são cortados.
MAX_CAPITULOS_MODELO = 20
TITULO_CAPITULO_MODELO = 80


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
        aberto: ColetorAberto | None = None,
        demanda: DemandaService | None = None,
        no_catalogo: Callable[[str], bool] = lambda _: False,
    ) -> None:
        self.aberto = aberto
        self.demanda = demanda
        self.no_catalogo = no_catalogo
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

    def _registrar_aberta(self, resultado: ResultadoAberto) -> None:
        """Chamada aberta não gasta cota da Data API: entra com 0 unidades, só para contar."""
        if resultado.operacao:
            self.repo.registrar_cota(
                self.canal, self.sessao_id, resultado.operacao, 0, quando=self.agora())

    def _recusar_se_barrado(self, estado: str) -> None:
        if estado == "bloqueado":
            coletor = self.aberto or getattr(self.demanda, "coletor", None)
            ate = coletor.estado().get("bloqueado_ate") if coletor is not None else None
            raise RecusaRegra(
                "coleta_aberta_bloqueada",
                f"coleta aberta bloqueada até {ate}" if ate else "coleta aberta bloqueada",
            )
        if estado == "limite":
            raise RecusaRegra("limite_coleta_aberta", "limite de chamadas abertas atingido")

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
                self.repo.salvar_transcricao(
                    self.canal, video_id, r.idioma, r.texto, r.segmentos)
                self.repo.marcar_transcricao(self.canal, video_id, "ok", None)
            else:
                self.repo.marcar_transcricao(
                    self.canal, video_id, "sem_transcricao", r.motivo or "TranscricaoVazia")
            video = self.repo.video(self.canal, video_id)
        elif self.aberto is not None:  # os segmentos só servem ao trecho dos picos
            self._completar_segmentos(video_id)

        # `aberto` antes da transcrição: a saída ao modelo é cortada em `LIMITE_SAIDA`, e o
        # trecho de até 6000 caracteres empurrava os picos para fora do corte.
        return {
            "video": video,
            "aberto": self._aberto_do_video(video_id) if self.aberto is not None else None,
            "transcricao": self._transcricao_resumida(video),
            "analise_anterior": self.repo.ultima_analise(self.canal, video_id),
            "licoes": self.repo.licoes(self.canal, video_id=video_id),
            "cota_usada": self._unidades - inicio,
        }

    def _completar_segmentos(self, video_id: str) -> None:
        """Transcrição antiga sem segmentos: uma nova busca completa só `segmentos_json`."""
        guardada = self.repo.transcricao(self.canal, video_id)
        if guardada is None or guardada["segmentos"] is not None:
            return
        r = self.coletor.transcricao(video_id)
        if r.estado == "ok" and r.segmentos:
            self.repo.salvar_transcricao(
                self.canal, video_id, guardada["idioma"], guardada["texto"], r.segmentos)

    def _vencido(self, coletado_em: str | None, validade: timedelta) -> bool:
        if not coletado_em:
            return True
        try:
            coletado = _data(coletado_em)
        except ValueError:
            return True
        if coletado.tzinfo is None:
            coletado = coletado.replace(tzinfo=UTC)
        return self.agora() - coletado >= validade

    def _aberto_do_video(self, video_id: str) -> dict:
        """O bloco aberto nunca derruba o estudo: exceção vira `estado: erro`."""
        try:
            return self._heatmap_do_video(video_id)
        except Exception as e:  # noqa: BLE001 - heatmap é sinal extra; o estudo segue sem ele
            log.warning("mente_canal_heatmap_falhou", canal=self.canal, video_id=video_id,
                        tipo_erro=type(e).__name__)
            return {"estado": "erro", "motivo": type(e).__name__, "heatmap": None, "capitulos": []}

    def _heatmap_do_video(self, video_id: str) -> dict:
        """Heatmap e capítulos do yt-dlp; falha degrada para `estado` sem derrubar o estudo."""
        gravado = self.repo.heatmap(self.canal, video_id)
        estado, motivo = "ok", None
        if gravado is None or self._vencido(
            gravado["coletado_em"], timedelta(days=HEATMAP_VALIDADE_DIAS)
        ):
            resultado = self.aberto.video(video_id)
            self._registrar_aberta(resultado)
            if resultado.estado in ("ok", "sem_dado"):
                dados = resultado.dados or {}
                pontos = dados.get("heatmap") or None
                self.repo.salvar_heatmap(
                    self.canal, video_id, estado="ok" if pontos else "sem_heatmap",
                    pontos=pontos, capitulos=dados.get("capitulos") or [], quando=self.agora())
                gravado = self.repo.heatmap(self.canal, video_id)
            else:
                estado, motivo = resultado.estado, resultado.motivo
        if estado == "ok" and (gravado is None or gravado["estado"] != "ok"):
            estado = "sem_dado"
        pontos = gravado["pontos"] if gravado and gravado["estado"] == "ok" else None
        heatmap = None
        if pontos:
            guardada = self.repo.transcricao(self.canal, video_id)
            segmentos = (guardada or {}).get("segmentos") or []
            heatmap = {
                "rotulo": ROTULO_HEATMAP,
                "picos": [
                    {**pico, "trecho": trecho_do_pico(pico, segmentos)}
                    for pico in picos_heatmap(pontos)
                ],
                "queda_abertura": queda_abertura(pontos),
            }
        capitulos = (gravado["capitulos"] if gravado else None) or []
        return {
            "estado": estado, "motivo": motivo, "heatmap": heatmap,
            "capitulos": [
                {**c, "title": c["title"][:TITULO_CAPITULO_MODELO]}
                if isinstance(c, dict) and isinstance(c.get("title"), str) else c
                for c in capitulos[:MAX_CAPITULOS_MODELO]
            ],
        }

    # --- coleta aberta ---------------------------------------------------
    def ler_comentarios(self, video_id: str, limite: int) -> dict:
        if self.repo.video(self.canal, video_id) is None and not self.no_catalogo(video_id):
            raise RecusaRegra("video_nao_estudado", video_id)
        estado, do_cache = "ok", True
        if self._vencido(self.repo.comentarios_coletados_em(self.canal, video_id),
                         COMENTARIOS_VALIDADE):
            if self.aberto is None:
                raise RecusaRegra("coleta_aberta_desligada", "coleta aberta desligada")
            do_cache = False
            resultado = self.aberto.comentarios(
                video_id, self.settings.mente_canal_max_comentarios)
            self._registrar_aberta(resultado)
            self._recusar_se_barrado(resultado.estado)
            estado = resultado.estado
            if estado == "ok":
                self.repo.substituir_comentarios(
                    self.canal, video_id, resultado.dados or [], quando=self.agora())
        comentarios = self.repo.comentarios(self.canal, video_id)
        curtidos = sorted(comentarios, key=lambda c: c["curtidas"], reverse=True)
        return {
            "video_id": video_id,
            "estado": estado,
            "do_cache": do_cache,
            "perguntas": perguntas(comentarios, limite=MAX_PERGUNTAS,
                                   corte=TEXTO_COMENTARIO_MODELO),
            "mais_curtidos": [
                {"texto": c["texto"][:TEXTO_COMENTARIO_MODELO], "curtidas": c["curtidas"],
                 "resposta": c["resposta"]}
                for c in curtidos[: min(limite, MAX_MAIS_CURTIDOS)]
            ],
            "total": len(comentarios),
        }

    def buscar_videos(self, consulta: str, maximo: int) -> dict:
        if self.aberto is None:
            raise RecusaRegra("coleta_aberta_desligada", "coleta aberta desligada")
        resultado = self.aberto.buscar_videos(consulta, maximo)
        self._registrar_aberta(resultado)
        self._recusar_se_barrado(resultado.estado)
        resultados = list(resultado.dados or []) if resultado.estado == "ok" else []
        return {
            "consulta": consulta,
            "estado": resultado.estado,
            # `busca_incompleta`: o YouTube devolveu a busca sem views; os vídeos valem,
            # a concorrência não.
            "motivo": resultado.motivo if resultado.estado == "ok" else None,
            "resultados": resultados,
            "concorrencia": concorrencia(resultados, self.agora()),
        }

    def pesquisar_demanda(self, termo: str) -> dict:
        # A cota das chamadas abertas é registrada por `DemandaService.ao_chamar`.
        if self.demanda is None:
            raise RecusaRegra("coleta_aberta_desligada", "coleta aberta desligada")
        resposta = self.demanda.pesquisar(termo)
        self._recusar_se_barrado(resposta["estado"])
        return resposta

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

    # --- fatia do dia ----------------------------------------------------
    def fatia_do_dia(self) -> dict:
        """O estudo do dia: um canal da lista devido, ou os vídeos de outlier ainda sem análise.

        Canal devido é referência em `lista` nunca estudada ou estudada há `DIAS_REESTUDO` dias
        ou mais. O atraso é agora menos o último estudo (infinito se nunca); vence o mais
        atrasado e o empate fica com o canal.
        """
        agora = self.agora()
        devido = timedelta(days=DIAS_REESTUDO)
        melhor_canal: tuple[timedelta, dict] | None = None  # (atraso, referência); nunca estudado = máximo
        for ref in self.repo.referencias(self.canal, "lista"):
            estudado = self.repo.canal_estudado(self.canal, ref["ref_canal_id"])
            atraso = timedelta.max if estudado is None else agora - _data(estudado["estudado_em"])
            if atraso < devido:
                continue
            if melhor_canal is None or atraso > melhor_canal[0]:
                melhor_canal = (atraso, {**ref, "estudado_em": estudado["estudado_em"] if estudado else None})

        videos: list[dict] = []
        for v in self.repo.videos(
            self.canal, outlier_min=self.settings.mente_canal_fatia_outlier, limite=200
        ):
            if self.repo.ultima_analise(self.canal, v["video_id"]) is not None:
                continue
            if videos and v["ref_canal_id"] != videos[0]["ref_canal_id"]:
                continue
            videos.append(v)
            if len(videos) >= self.settings.mente_canal_fatia_videos:
                break

        atraso_videos = max((agora - _data(v["estudado_em"]) for v in videos), default=timedelta(0))
        if melhor_canal is not None and (not videos or melhor_canal[0] >= atraso_videos):
            ref = melhor_canal[1]
            return {"tipo": "canal", "canal_id": ref["ref_canal_id"], "titulo": ref.get("titulo"),
                    "estudado_em": ref["estudado_em"]}
        if videos:
            return {"tipo": "videos", "canal_id": videos[0]["ref_canal_id"],
                    "videos": [{"video_id": v["video_id"], "titulo": v["titulo"], "outlier": v["outlier"]}
                               for v in videos]}
        return {"tipo": "nada"}
