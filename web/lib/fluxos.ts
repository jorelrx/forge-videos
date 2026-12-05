import type { ItemOrdenado, LinhaEmpilhada, LinhaFaixa, PontoFaixa, SerieLinha } from "@/components/graficos";
import { studioRequest } from "./api";
import { diaLocal } from "./atividades";
import type { Confianca } from "./mente";
import { stageStatus } from "./stage-map";
import type { StageName } from "./contracts";
import type { BlocoPlacar, EstatisticaPlacar, MetricaDoBloco } from "./mente-experimentos";

/**
 * Análise por fluxo: tipos que espelham `GET /api/canais/{canal}/fluxos/analise`, a fonte da
 * página (injetável nos testes) e as funções puras que montam os dados dos gráficos.
 */

export type FormatoFluxo = "longo" | "short";

export interface MedianaN { mediana: number | null; n: number }

export interface ProducaoFluxo {
  fluxo_id: string;
  versao: string | null;
  formato: FormatoFluxo;
  gerados: number;
  concluidos: number;
  falhas: Record<string, number>;
  rodadas: MedianaN;
  minutos_maquina: MedianaN;
  minutos_parede: MedianaN;
  tokens: MedianaN;
  etapas: Record<string, MedianaN>;
  etapas_tabela: Record<string, MedianaN>;
  notas: Record<string, { total: number; por_video: number }>;
}

export interface PontoProducao {
  run_id: string;
  status: string | null;
  tema: string | null;
  criado_em: string;
  rodadas: number | null;
  minutos_maquina: number | null;
  tokens: number | null;
  falha_codigo: string | null;
  falha_etapa: string | null;
}

/** Ordem fixa das métricas de público, a mesma em todo seletor. */
export const METRICAS_PUBLICO = [
  "views_d7", "percentual_assistido", "retencao_abertura", "comentarios_mil", "curtidas_mil", "inscritos_mil",
] as const;
export type MetricaPublico = (typeof METRICAS_PUBLICO)[number];
/** As métricas que um fluxo pode ter como alvo (sem curtidas por mil). */
export type MetricaAlvo = Exclude<MetricaPublico, "curtidas_mil">;
export const METRICAS_ALVO: MetricaAlvo[] = METRICAS_PUBLICO.filter((m): m is MetricaAlvo => m !== "curtidas_mil");

export type MetricaBloco = EstatisticaPlacar;

export interface PontoPublico {
  run_id: string;
  video_id: string;
  views_d7: number | null;
  publicado_em: string | null;
  valores?: Partial<Record<MetricaPublico, number | null>>;
}

export interface PublicoFluxo {
  d7: Omit<BlocoPlacar, "metricas"> & { metricas?: Partial<Record<MetricaDoBloco, EstatisticaPlacar>> };
  d28: BlocoPlacar;
  confianca_maxima: Confianca;
  abertura?: MetricaBloco;
  pontos: PontoPublico[];
}

export interface FluxoAnalise {
  fluxo_id: string;
  versao: string | null;
  nome: string;
  descricao: string | null;
  instrucoes: string | null;
  estado: "experimental" | "aprovado" | "rebaixado";
  origem: "embutido" | "criador" | "mente";
  atual: boolean;
  versoes_do_fluxo: number;
  producao: ProducaoFluxo;
  pontos: PontoProducao[];
  publico: PublicoFluxo;
  metrica_alvo?: MetricaAlvo | null;
  metrica_alvo_efetiva?: MetricaAlvo | null;
}

export interface CurvaRetencao { n: number; mediana: (number | null)[] | null }
export interface RetencaoFluxos {
  canal: CurvaRetencao;
  fluxos: Record<string, CurvaRetencao & { videos?: { video_id: string; pontos: (number | null)[] }[] }>;
}

export interface AnaliseFluxos {
  formato: FormatoFluxo;
  fuso: string;
  lido_em: string;
  resumo: {
    gerados: number;
    concluidos: number;
    falhas: number;
    fluxos_em_uso: number;
    rodadas: MedianaN;
    minutos_maquina: MedianaN;
  };
  canal: { mediana_d7: number | null; n_d7: number; metricas?: Partial<Record<MetricaPublico, MedianaN>> };
  fluxos: FluxoAnalise[];
  retencao?: RetencaoFluxos | null;
}

export interface AlvoDefinido {
  fluxo_id: string; versao: string; metrica_alvo: MetricaAlvo | null; metrica_alvo_efetiva: MetricaAlvo | null;
}

export interface FiltroFluxos {
  formato: FormatoFluxo;
  periodo: "tudo" | "7" | "30" | "90";
  autor: "todos" | "criador" | "mente";
}

export interface FontesFluxos {
  analise(canal: string, filtro: FiltroFluxos, agora: Date, fuso: string): Promise<AnaliseFluxos>;
  definirAlvo(canal: string, fluxo_id: string, versao: string, alvo: MetricaAlvo | null): Promise<AlvoDefinido>;
}

function diaMenos(dia: string, dias: number): string {
  const [a, m, d] = dia.split("-").map(Number);
  return new Date(Date.UTC(a, m - 1, d - dias)).toISOString().slice(0, 10);
}

export const fontesFluxos: FontesFluxos = {
  analise(canal, filtro, agora, fuso) {
    const busca = new URLSearchParams({ formato: filtro.formato });
    if (filtro.periodo !== "tudo") {
      const hoje = diaLocal(agora.toISOString(), fuso);
      busca.set("de", diaMenos(hoje, Number(filtro.periodo) - 1));
      busca.set("ate", hoje);
    }
    if (filtro.autor !== "todos") busca.set("autor", filtro.autor);
    return studioRequest(`/api/canais/${encodeURIComponent(canal)}/fluxos/analise?${busca.toString()}`);
  },
  definirAlvo(canal, fluxo_id, versao, alvo) {
    return studioRequest(
      `/api/canais/${encodeURIComponent(canal)}/mente/experimentos/${encodeURIComponent(fluxo_id)}/${encodeURIComponent(versao)}/alvo`,
      { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ metrica_alvo: alvo }) },
    );
  },
};

export const ROTULO_DIMENSAO: Record<string, string> = {
  fact_check: "Checagem de fatos", story: "História", retention: "Retenção", canal: "Voz do canal",
  pauta: "Pauta", fluxo: "Fluxo de geração", outras: "Outras",
};
export const ROTULO_GRUPO_ETAPA: Record<string, string> = {
  pesquisa: "Pesquisa", roteiro: "Roteiro e plano", audio: "Áudio", imagens: "Imagens", montagem: "Montagem",
};
export const COR_GRUPO_ETAPA: Record<string, string> = {
  pesquisa: "var(--e-pesquisa)", roteiro: "var(--e-roteiro)", audio: "var(--e-audio)",
  imagens: "var(--e-imagens)", montagem: "var(--e-montagem)",
};

const ROTULO_FALHA: Record<string, string> = {
  audio_incomplete: "áudio incompleto",
  research_gate_failed: "pesquisa sem fontes suficientes",
  script_gate_failed: "roteiro reprovado no gate",
};

export function rotuloFalha(codigo: string | null): string {
  return codigo === null ? "falhou" : ROTULO_FALHA[codigo] ?? codigo;
}

const numero = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });
const plural = (n: number, um: string, varios: string) => `${n} ${n === 1 ? um : varios}`;
const FUSO_PADRAO = "America/Sao_Paulo";

function diaMes(iso: string, fuso: string): string {
  const [, m, d] = diaLocal(iso, fuso).split("-");
  return `${d}/${m}`;
}

export function nomeDoFluxo(f: FluxoAnalise): string {
  return f.versoes_do_fluxo > 1 && f.versao ? `${f.nome} · ${f.versao.slice(0, 8)}` : f.nome;
}

export function linhasRodadas(fluxos: FluxoAnalise[], fuso: string = FUSO_PADRAO): LinhaFaixa[] {
  return fluxos.map((f) => {
    const pontos: PontoFaixa[] = [];
    for (const p of f.pontos) {
      if (p.rodadas === null) continue;
      const data = diaMes(p.criado_em, fuso);
      const falhou = p.status === "failed";
      const ponto: PontoFaixa = {
        id: p.run_id, valor: p.rodadas, titulo: p.tema ?? "Sem tema",
        detalhe: falhou && p.falha_etapa ? `${data} · ${stageStatus(p.falha_etapa as StageName)}` : data,
      };
      if (falhou) ponto.falhou = rotuloFalha(p.falha_codigo);
      pontos.push(ponto);
    }
    const { mediana, n } = f.producao.rodadas;
    const comMediana = mediana !== null && n >= 3;
    const base = plural(pontos.length, "vídeo", "vídeos");
    return {
      id: nomeId(f), nome: nomeDoFluxo(f), pontos,
      nota: comMediana ? `${base} · mediana ${numero.format(mediana)}` : base,
      mediana: comMediana ? mediana : null,
    };
  });
}

function nomeId(f: FluxoAnalise): string {
  return `${f.fluxo_id}:${f.versao ?? ""}`;
}

/** Menos que isto e a mediana do grupo não se desenha: um ou dois vídeos não formam mediana. */
const AMOSTRA_MINIMA_ETAPA = 3;

export type LinhaEtapas = LinhaEmpilhada & { tabela: Record<string, MedianaN> };

export function linhasEtapas(fluxos: FluxoAnalise[]): LinhaEtapas[] {
  return fluxos.map((f) => {
    const valores: Record<string, number | null> = {};
    const tabela: Record<string, MedianaN> = {};
    let menor: number | null = null;
    for (const grupo of Object.keys(ROTULO_GRUPO_ETAPA)) {
      const m = f.producao.etapas[grupo] ?? { mediana: null, n: 0 };
      tabela[grupo] = m;
      valores[grupo] = m.mediana !== null && m.n >= AMOSTRA_MINIMA_ETAPA ? m.mediana : null;
      if (m.mediana !== null && m.n > 0) menor = menor === null ? m.n : Math.min(menor, m.n);
    }
    const n = menor ?? 0;
    const base = plural(n, "vídeo", "vídeos");
    return { id: nomeId(f), nome: nomeDoFluxo(f), nota: n < AMOSTRA_MINIMA_ETAPA && menor !== null ? `${base} · amostra pequena` : base, valores, tabela };
  });
}

export function itensNotas(f: FluxoAnalise): ItemOrdenado[] {
  return Object.entries(f.producao.notas)
    .filter(([, n]) => n.total > 0)
    .map(([dimensao, n]) => ({
      id: dimensao, rotulo: ROTULO_DIMENSAO[dimensao] ?? dimensao, valor: n.total,
      detalhe: `${numero.format(n.por_video)} por vídeo`,
    }));
}

const umaCasa = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const porMil = (v: number) => `${umaCasa.format(v)} por mil`;
const percentual = (v: number) => `${numero.format(v)}%`;

export const ROTULOS_METRICA: Record<MetricaPublico, { nome: string; unidade: string; formatar: (v: number) => string }> = {
  views_d7: { nome: "views nos 7 primeiros dias", unidade: "views em 7 dias", formatar: (v) => numero.format(v) },
  percentual_assistido: { nome: "% assistido nos 7 primeiros dias", unidade: "% assistido", formatar: percentual },
  retencao_abertura: { nome: "retenção na abertura", unidade: "% na abertura", formatar: percentual },
  comentarios_mil: { nome: "comentários por mil views nos 7 primeiros dias", unidade: "comentários por mil views", formatar: porMil },
  curtidas_mil: { nome: "curtidas por mil views nos 7 primeiros dias", unidade: "curtidas por mil views", formatar: porMil },
  inscritos_mil: { nome: "inscritos por mil views nos 7 primeiros dias", unidade: "inscritos por mil views", formatar: porMil },
};

/** Rótulos curtos para os seletores. */
export const ROTULO_CURTO_METRICA: Record<MetricaPublico, string> = {
  views_d7: "Views D+7", percentual_assistido: "% assistido D+7", retencao_abertura: "Retenção na abertura",
  comentarios_mil: "Comentários por mil", curtidas_mil: "Curtidas por mil", inscritos_mil: "Inscritos por mil",
};

/** A abertura vem como proporção (pode passar de 1 no Short); a tela a mostra em percentual. */
export function paraExibicao(metrica: MetricaPublico, valor: number): number {
  return metrica === "retencao_abertura" ? Math.round(valor * 1000) / 10 : valor;
}

export function valorDoPonto(p: PontoPublico, metrica: MetricaPublico): number | null {
  const v = p.valores?.[metrica];
  if (v !== undefined) return v;
  return metrica === "views_d7" ? p.views_d7 : null;
}

const SEM_BLOCO = { mediana: null, amostra: 0 };

/** Mediana do fluxo na métrica; abaixo de 3 vídeos nunca existe. */
export function medianaPublico(f: FluxoAnalise, metrica: MetricaPublico): { mediana: number | null; amostra: number } {
  const b: { amostra?: number | null; mediana?: number | null } | undefined = metrica === "views_d7" ? f.publico.d7
    : metrica === "retencao_abertura" ? f.publico.abertura : f.publico.d7.metricas?.[metrica];
  if (!b) return SEM_BLOCO;
  const amostra = b.amostra ?? 0;
  return { mediana: b.mediana !== null && b.mediana !== undefined && amostra >= 3 ? b.mediana : null, amostra };
}

/** Mediana do canal na métrica, só com valor; para views cai no campo antigo. */
export function canalDaMetrica(canal: AnaliseFluxos["canal"], metrica: MetricaPublico): MedianaN | null {
  const m = canal.metricas?.[metrica] ?? (metrica === "views_d7" ? { mediana: canal.mediana_d7, n: canal.n_d7 } : null);
  return m && m.mediana !== null ? m : null;
}

export function linhasPublico(fluxos: FluxoAnalise[], fuso: string = FUSO_PADRAO, metrica: MetricaPublico = "views_d7"): LinhaFaixa[] {
  const { formatar } = ROTULOS_METRICA[metrica];
  return fluxos.map((f) => {
    const temas = new Map(f.pontos.map((p) => [p.run_id, p.tema]));
    const pontos: PontoFaixa[] = [];
    for (const p of f.publico.pontos) {
      const v = valorDoPonto(p, metrica);
      if (v === null) continue;
      const ponto: PontoFaixa = { id: p.video_id, valor: paraExibicao(metrica, v), titulo: temas.get(p.run_id) ?? p.video_id };
      if (p.publicado_em) ponto.detalhe = `publicado ${diaMes(p.publicado_em, fuso)}`;
      pontos.push(ponto);
    }
    const { mediana } = medianaPublico(f, metrica);
    const comMediana = mediana !== null;
    let nota = metrica === "views_d7" && f.publico.pontos.length === 0 ? "nenhum vídeo" : "sem dados";
    if (pontos.length > 0) {
      nota = plural(pontos.length, "vídeo", "vídeos");
      if (comMediana) nota += ` · mediana ${formatar(paraExibicao(metrica, mediana))}`;
    }
    return { id: nomeId(f), nome: nomeDoFluxo(f), pontos, nota, mediana: comMediana ? paraExibicao(metrica, mediana) : null };
  });
}

export function chaveDoFluxo(f: FluxoAnalise): string {
  return nomeId(f);
}

const MIN_RETENCAO = 3;
export const PASSOS_RETENCAO = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100];

const pontosDe = (v: (number | null)[]) => v.map((y, i) => ({ x: i + 1, y }));

/** Séries da retenção: a do canal em neutro, a do fluxo em destaque; com menos de 3 vídeos, só as curvas finas. */
export function seriesRetencao(retencao: RetencaoFluxos, f: FluxoAnalise): {
  series: SerieLinha[]; nFluxo: number; nCanal: number; comMediana: boolean;
} {
  const series: SerieLinha[] = [];
  const canal = retencao.canal;
  if (canal.mediana && canal.n >= MIN_RETENCAO) {
    series.push({ id: "canal", rotulo: "Mediana do canal", cor: "var(--mark-neutral)", pontos: pontosDe(canal.mediana) });
  }
  const e = retencao.fluxos[nomeId(f)];
  const nFluxo = e?.n ?? 0;
  const comMediana = !!e && !!e.mediana && e.n >= MIN_RETENCAO;
  if (e && comMediana && e.mediana) {
    series.push({ id: "fluxo", rotulo: `Mediana de ${nomeDoFluxo(f)}`, cor: "var(--mark)", pontos: pontosDe(e.mediana) });
  } else if (e?.videos) {
    for (const v of e.videos) {
      series.push({ id: `video:${v.video_id}`, rotulo: `Vídeo ${v.video_id}`, cor: "var(--mark)", fina: true, pontos: pontosDe(v.pontos) });
    }
  }
  return { series, nFluxo, nCanal: canal.n, comMediana };
}

export function amostraPequena(fluxos: FluxoAnalise[]): boolean {
  return !fluxos.some((f) => f.publico.confianca_maxima !== "baixa");
}
