export interface VideoCatalogo {
  video_id: string; titulo: string; thumbnail: string | null;
  publicado_em: string | null; views: number | null; run_id: string | null;
  views_total?: number | null; comentarios_total?: number | null; curtidas_total?: number | null;
  formato?: "longo" | "short" | null; fluxo_id?: string | null; fluxo_nome?: string | null;
  views_d7?: number | null; percentual_assistido?: number | null; retencao_abertura?: number | null;
}
export interface Observacao {
  medida: string; valor: number | null; unidade: string; origem: string;
  inicio: string; fim: string; inicio_efetivo: string | null; fim_efetivo: string | null;
  cobertura: number | null; preferida?: boolean; lido_em: string; video_id: string | null; evidencia: string;
  denominador?: string | number | null;
}
export interface Dia {
  dia: string; views: number | null; minutos: number | null;
  views_engajadas?: number | null; curtidas?: number | null; comentarios?: number | null;
  inscritos_ganhos?: number | null; inscritos_perdidos?: number | null;
}
interface Leitura {
  inicio: string; fim: string; estado: string; ultima_atualizacao: string | null;
  serie: Dia[]; observacoes: Observacao[];
}
export interface Resumo extends Leitura {
  ultima_atualizacao_catalogo?: string | null;
  estado_catalogo: string; views: number | null; minutos: number | null;
  views_engajadas?: number | null; curtidas?: number | null; comentarios?: number | null;
  inscritos_ganhos?: number | null; inscritos_perdidos?: number | null; inscritos_liquidos?: number | null;
  comparacao: {views: number | null; minutos: number | null; inscritos_liquidos?: number | null; comentarios?: number | null} | null;
  observacoes_metricas?: Observacao[];
  contribuicoes: {video_id:string;titulo?:string;views:number | null}[];
  amostra: number | string | null;
  estado_ranking?: "atualizado" | "falha_temporaria";
}
export interface Detalhe extends Leitura {
  video: VideoCatalogo;
  retencao: {posicao:number | null;proporcao:number | null}[];
  janelas: {d7: Observacao[]; d28: Observacao[]};
  episodio_board?: {
    aprovacao_id: string; revisao: number; titulo: string; promessa: string; recorte: string;
    abertura: string; decisao: string | null; abertura_sha256: string | null;
  } | null;
}
export interface ListaVideos { videos: VideoCatalogo[]; proximo_cursor: string | null; fluxos?: {id: string; nome: string}[] }

export type Ordem = "data" | "titulo" | "resultado" | "views_d7" | "percentual_assistido" | "retencao_abertura" | "comentarios";
// Cada ordem tem uma só direção, decidida pelo servidor.
export const SENTIDO_DA_ORDEM: Record<Ordem, "asc" | "desc"> = {
  data: "desc", titulo: "asc", resultado: "desc", views_d7: "desc",
  percentual_assistido: "desc", retencao_abertura: "desc", comentarios: "desc",
};
export const ordemValida = (v: string | null): Ordem => v && v in SENTIDO_DA_ORDEM ? v as Ordem : "data";

export type PeriodoVideo = "d7" | "d28" | "tudo";
export interface DiaVideo {
  dia: string; views: number | null; minutos: number | null;
  views_engajadas?: number | null; curtidas?: number | null; comentarios?: number | null;
}
export interface HistoricoVideo {
  video_id: string; fluxo_id: string | null; fluxo_nome: string | null;
  formato: "longo" | "short" | null; duracao_s: number | null; publicado_em: string | null;
  periodo: PeriodoVideo; inicio: string; fim: string | null; fechado: boolean;
  totais: {
    views: number | null; views_engajadas: number | null; minutos: number | null; duracao_media_s: number | null;
    percentual_assistido: number | null; comentarios: number | null; curtidas: number | null;
    compartilhamentos: number | null; inscritos_ganhos: number | null; inscritos_perdidos: number | null;
    origem: "janela" | "dias" | "misto"; janela_origem: "analytics" | "manual" | null;
  };
  mediana_formato: {valor: number | null; n: number};
  razao: number | null;
  dias: DiaVideo[]; dias_gravados: number;
  retencao: null | {
    pontos: {ponto: number; proporcao: number | null; relativa: number | null}[];
    abertura: number | null; abertura_segundos: number; lida_em: string | null;
  };
  trafego: {origem: string; rotulo: string; views: number; minutos: number | null}[];
  trafego_periodo: {inicio: string; fim: string} | null;
  secoes: {secao: string; titulo: string; inicio_s: number; fim_s: number}[];
  coleta: {coletado_em: string | null; dias_lidos_ate: string | null};
}

export const PERIODOS_VIDEO: {valor: PeriodoVideo; rotulo: string}[] = [
  {valor: "d7", rotulo: "7 primeiros dias"}, {valor: "d28", rotulo: "28 primeiros dias"}, {valor: "tudo", rotulo: "Desde a publicação"},
];
export function periodoDaConsulta(consulta: string): PeriodoVideo {
  const p = new URLSearchParams(consulta).get("periodo");
  return p === "d28" || p === "tudo" ? p : "d7";
}
export function comPeriodo(consulta: string, periodo: PeriodoVideo) {
  const p = new URLSearchParams(consulta);
  p.set("periodo", periodo);
  return p.toString();
}
/** "24/11 a 30/11"; com anos diferentes inclui o ano; sem fim, "desde 24/11". */
export function intervaloCurto(inicio: string, fim: string | null) {
  const [ai, mi, di] = inicio.slice(0, 10).split("-");
  if (!fim) return `desde ${di}/${mi}`;
  const [af, mf, df] = fim.slice(0, 10).split("-");
  return ai === af ? `${di}/${mi} a ${df}/${mf}` : `${di}/${mi}/${ai} a ${df}/${mf}/${af}`;
}

export const numero = (v: number | null | undefined) => v == null ? "Indisponível" : v.toLocaleString("pt-BR",{maximumFractionDigits:2});
export const dataCivil = (v: string | null) => v ? v.slice(0,10).split("-").reverse().join("/") : "Data indisponível";
export function dataPublicacao(data: string | null) {
  return data && data.includes("T") ? new Date(data).toLocaleDateString("pt-BR",{timeZone:"America/Los_Angeles"}) : dataCivil(data);
}
export function consultaPagina(params: Record<string, string | string[] | undefined>) {
  const resultado = new URLSearchParams();
  for (const [k,v] of Object.entries(params)) if (typeof v === "string" && v) resultado.set(k,v);
  return resultado.toString();
}
export function somentePeriodo(consulta: string) {
  const todos = new URLSearchParams(consulta);
  const periodo = new URLSearchParams();
  for (const chave of ["inicio","fim"]) if(todos.get(chave)) periodo.set(chave,todos.get(chave)!);
  return periodo.toString();
}
export function comConsulta(path:string,consulta:string) { return consulta ? path+"?"+consulta : path; }

/** Consulta da lista: parâmetro vazio sai (`fluxo=` vazio devolveria página vazia). */
export function consultaDaLista(consulta: string) {
  const p = new URLSearchParams(consulta);
  for (const chave of [...p.keys()]) if (!p.get(chave)) p.delete(chave);
  return p.toString();
}
export function comOrdem(consulta: string, ordem: string) {
  const p = new URLSearchParams(consultaDaLista(consulta));
  p.set("ordem", ordem);
  p.delete("cursor");
  return p.toString();
}
export function fluxosUnicos(fluxos: {id: string; nome: string}[] | undefined) {
  const vistos = new Map<string, string>();
  for (const f of fluxos ?? []) if (!vistos.has(f.id)) vistos.set(f.id, f.nome);
  return [...vistos].map(([id, nome]) => ({id, nome}));
}

const inteiro = (v: number) => Math.abs(v).toLocaleString("pt-BR", {maximumFractionDigits: 2});
/** Percentual só com os dois lados positivos; se qualquer um for 0 ou negativo, a diferença absoluta com sinal. */
export function variacaoEntre(atual: number | null | undefined, anterior: number | null | undefined):
  {texto: string; sentido: "bom" | "ruim" | "neutro"} | undefined {
  if (atual == null || anterior == null) return undefined;
  const sentido = atual > anterior ? "bom" : atual < anterior ? "ruim" : "neutro";
  if (atual === anterior) return {texto: "Sem variação contra o período anterior", sentido};
  if (anterior > 0 && atual > 0) {
    const pct = new Intl.NumberFormat("pt-BR", {style: "percent", signDisplay: "exceptZero", maximumFractionDigits: 1}).format((atual - anterior) / anterior);
    return {texto: pct + " contra o período anterior", sentido};
  }
  const d = atual - anterior;
  return {texto: (d > 0 ? "+" : "-") + inteiro(d) + " contra o período anterior", sentido};
}
/** Inscritos líquidos do dia: ganhos − perdidos, só com os dois presentes. */
export function inscritosLiquidosDoDia(d: Dia): number | null {
  return d.inscritos_ganhos == null || d.inscritos_perdidos == null ? null : d.inscritos_ganhos - d.inscritos_perdidos;
}
