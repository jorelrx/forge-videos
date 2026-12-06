import { studioRequest } from "./api";
import { urlMente, type Confianca } from "./mente";
import type { FormatoVideo } from "./mente-estudos";

/** Experimentos da Mente: tipos que espelham `/api/canais/{canal}/mente/experimentos`. */

export type EstadoVersao = "experimental" | "aprovado" | "rebaixado";
export type OrigemVersao = "embutido" | "criador" | "mente";

export interface BlocoPlacar {
  amostra: number | null;
  mediana: number | null;
  mediana_canal: number | null;
  razao: number | null;
  pct_mediana: number | null;
  metricas?: Record<MetricaDoBloco, EstatisticaPlacar>;
}

export type MetricaDoBloco =
  | "percentual_assistido"
  | "comentarios_mil"
  | "curtidas_mil"
  | "inscritos_mil";

export interface EstatisticaPlacar {
  amostra: number;
  mediana: number | null;
  mediana_canal: number | null;
  razao: number | null;
}

export interface PlacarFormato {
  fluxo_id: string;
  versao: string;
  formato: FormatoVideo;
  videos: string[];
  d7: BlocoPlacar;
  d28: BlocoPlacar;
  abertura?: EstatisticaPlacar;
  confianca_maxima: Confianca;
}

export interface RunVersao {
  run_id: string;
  formato: FormatoVideo;
  status: string;
  video_id: string | null;
  titulo?: string | null;
  da_mente?: boolean;
  criado_em?: string | null;
}

export interface VersaoFluxo {
  fluxo_id: string;
  versao: string;
  nome: string;
  descricao: string;
  instrucoes: string;
  estado: EstadoVersao;
  origem: OrigemVersao;
  raciocinio: string | null;
  licoes: number[];
  base_fluxo_id: string | null;
  decidido_por: string | null;
  decidido_em: string | null;
  motivo: string | null;
  atual: boolean;
  runs: RunVersao[];
  placar: PlacarFormato[];
  atualizado_em: string | null;
}

export interface Experimentos {
  versoes: VersaoFluxo[];
  atualizado_em: string | null;
}

export interface ResultadoAtualizacao {
  lidas: number;
  gravadas: number;
  pendentes: number;
  unidades: number;
}

const json = (corpo: unknown): RequestInit => ({
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corpo),
});
const caminho = (fluxo: string, versao: string) => `/experimentos/${encodeURIComponent(fluxo)}/${encodeURIComponent(versao)}`;

export const fontesExperimentos = {
  listar: (canal: string) => studioRequest<Experimentos>(urlMente(canal, "/experimentos")),
  atualizar: (canal: string) => studioRequest<ResultadoAtualizacao>(urlMente(canal, "/experimentos/atualizar"), { method: "POST" }),
  aprovar: (canal: string, fluxo: string, versao: string, motivo?: string) =>
    studioRequest<VersaoFluxo>(urlMente(canal, caminho(fluxo, versao) + "/aprovar"), json(motivo ? { motivo } : {})),
  rebaixar: (canal: string, fluxo: string, versao: string, motivo: string) =>
    studioRequest<VersaoFluxo>(urlMente(canal, caminho(fluxo, versao) + "/rebaixar"), json({ motivo })),
};

export const ROTULO_ESTADO: Record<EstadoVersao, string> = { experimental: "Experimental", aprovado: "Aprovado", rebaixado: "Rebaixado" };
export const ROTULO_ORIGEM: Record<OrigemVersao, string> = { embutido: "Embutido", criador: "Criador", mente: "Mente" };
export const ROTULO_FORMATO: Record<FormatoVideo, string> = { longo: "Longo", short: "Short" };

const decimal = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1, minimumFractionDigits: 1 });

/** `1,6× a mediana`; sem razão (menos de 3 vídeos de base) devolve null. */
export const rotuloRazao = (razao: number | null) => (razao === null ? null : `${decimal.format(razao)}× a mediana`);
export const rotuloPct = (pct: number | null) => (pct === null ? "—" : `${decimal.format(pct)}%`);

export const urlRun = (canal: string, runId: string) =>
  `/canais/${encodeURIComponent(canal)}/producao#/producao?run=${encodeURIComponent(runId)}`;
export const urlVideo = (id: string) => "https://youtu.be/" + encodeURIComponent(id);

/** Agrupa por fluxo mantendo a ordem de chegada; a versão atual vai primeiro em cada grupo. */
export function agruparPorFluxo(versoes: VersaoFluxo[]): { fluxo_id: string; versoes: VersaoFluxo[] }[] {
  const grupos = new Map<string, VersaoFluxo[]>();
  for (const v of versoes) grupos.set(v.fluxo_id, [...(grupos.get(v.fluxo_id) ?? []), v]);
  return [...grupos].map(([fluxo_id, lista]) => ({
    fluxo_id, versoes: [...lista].sort((a, b) => Number(b.atual) - Number(a.atual)),
  }));
}
