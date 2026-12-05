import type { ItemOrdenado, LinhaEmpilhada, LinhaFaixa, PontoFaixa } from "@/components/graficos";
import { studioRequest } from "./api";
import { diaLocal } from "./atividades";
import type { Confianca } from "./mente";
import { stageStatus } from "./stage-map";
import type { StageName } from "./contracts";
import type { BlocoPlacar } from "./mente-experimentos";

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

export interface PontoPublico {
  run_id: string;
  video_id: string;
  views_d7: number | null;
  publicado_em: string | null;
}

export interface PublicoFluxo {
  d7: BlocoPlacar;
  d28: BlocoPlacar;
  confianca_maxima: Confianca;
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
  canal: { mediana_d7: number | null; n_d7: number };
  fluxos: FluxoAnalise[];
}

export interface FiltroFluxos {
  formato: FormatoFluxo;
  periodo: "tudo" | "7" | "30" | "90";
  autor: "todos" | "criador" | "mente";
}

export interface FontesFluxos {
  analise(canal: string, filtro: FiltroFluxos, agora: Date, fuso: string): Promise<AnaliseFluxos>;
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

export function linhasPublico(fluxos: FluxoAnalise[], fuso: string = FUSO_PADRAO): LinhaFaixa[] {
  return fluxos.map((f) => {
    const temas = new Map(f.pontos.map((p) => [p.run_id, p.tema]));
    const pontos: PontoFaixa[] = [];
    for (const p of f.publico.pontos) {
      if (p.views_d7 === null) continue;
      const ponto: PontoFaixa = { id: p.video_id, valor: p.views_d7, titulo: temas.get(p.run_id) ?? p.video_id };
      if (p.publicado_em) ponto.detalhe = `publicado ${diaMes(p.publicado_em, fuso)}`;
      pontos.push(ponto);
    }
    const { mediana, amostra } = f.publico.d7;
    const comMediana = mediana !== null && (amostra ?? 0) >= 3;
    let nota = "nenhum vídeo";
    if (pontos.length > 0) {
      nota = plural(pontos.length, "vídeo", "vídeos");
      if (comMediana) nota += ` · mediana ${numero.format(mediana)}`;
    }
    return { id: nomeId(f), nome: nomeDoFluxo(f), pontos, nota, mediana: comMediana ? mediana : null };
  });
}

export function amostraPequena(fluxos: FluxoAnalise[]): boolean {
  return !fluxos.some((f) => f.publico.confianca_maxima !== "baixa");
}
