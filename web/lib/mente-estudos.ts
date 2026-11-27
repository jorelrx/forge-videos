import { studioRequest } from "./api";
import { urlMente, type Confianca } from "./mente";

/** Estudos da Mente: tipos que espelham `/api/canais/{canal}/mente/{referencias,estudos}`. */

export type EstadoReferencia = "lista" | "sugerido" | "descartado";
export type OrigemReferencia = "criador" | "destaque" | "busca" | "estudo";
export type FormatoVideo = "longo" | "short";

export interface Referencia {
  ref_canal_id: string;
  titulo: string | null;
  handle: string | null;
  estado: EstadoReferencia;
  origem: OrigemReferencia;
  origem_detalhe: string | null;
  atualizada_em: string;
}

export interface CanalEstudado {
  ref_canal_id: string;
  titulo: string | null;
  handle: string | null;
  link: string | null;
  inscritos: number | null;
  total_videos: number | null;
  frequencia_dias: number | null;
  mediana_views: number | null;
  estudado_em: string;
}

export interface VideoEstudado {
  video_id: string;
  ref_canal_id: string;
  titulo: string | null;
  link: string | null;
  publicado_em: string | null;
  duracao_s: number | null;
  formato: FormatoVideo;
  views: number | null;
  likes: number | null;
  comentarios: number | null;
  tags: string[];
  descricao: string | null;
  categoria: string | null;
  transcricao_estado: "ok" | "sem_transcricao" | "pendente";
  transcricao_motivo: string | null;
  outlier: number | null;
  /** Thumbnail no CDN do YouTube; o painel cai nela quando o arquivo não foi baixado. */
  thumbnail_url: string | null;
}

export interface Retrato {
  views: number | null;
  likes: number | null;
  comentarios: number | null;
  coletado_em: string;
}

export interface AplicacaoLicao {
  tipo: "fluxo";
  fluxo_id: string;
  versao: string;
  sessao_id: string;
  em: string;
}

export interface LicaoEstudo {
  id: number;
  regra: string;
  confianca: Confianca;
  amostra: number;
  videos: string[];
  criada_em: string;
  /** Versões de fluxo em que a Mente aplicou a lição; ausente em respostas antigas. */
  aplicacoes?: AplicacaoLicao[];
}

/** Análise que a Mente grava por vídeo (`registrar_analise`). */
export interface AnaliseVideo {
  abertura?: string;
  estrutura?: string;
  padrao_titulo?: string;
  elementos_thumbnail?: string | null;
  por_que_funcionou?: string;
}

export interface DetalheVideo {
  video: VideoEstudado;
  retratos: Retrato[];
  analise: { criada_em: string; analise: AnaliseVideo | string } | null;
  licoes: LicaoEstudo[];
  transcricao: { estado: string | null; idioma: string | null; texto: string | null; motivo: string | null };
}

export interface FiltroVideos {
  ref?: string;
  formato?: FormatoVideo;
  outlier_min?: number;
  com_licao?: boolean;
  desde?: string;
}

function consulta(filtro: FiltroVideos): string {
  const busca = new URLSearchParams();
  if (filtro.ref) busca.set("ref", filtro.ref);
  if (filtro.formato) busca.set("formato", filtro.formato);
  if (filtro.outlier_min !== undefined) busca.set("outlier_min", String(filtro.outlier_min));
  if (filtro.com_licao) busca.set("com_licao", "true");
  if (filtro.desde) busca.set("desde", filtro.desde);
  const texto = busca.toString();
  return texto ? "?" + texto : "";
}

const json = (corpo: unknown): RequestInit => ({
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corpo),
});
const ref = (id: string) => "/referencias/" + encodeURIComponent(id);

export const fontesEstudos = {
  async referencias(canal: string): Promise<Referencia[]> {
    return (await studioRequest<{ referencias: Referencia[] }>(urlMente(canal, "/referencias"))).referencias;
  },
  adicionar: (canal: string, entrada: string) => studioRequest<Referencia>(urlMente(canal, "/referencias"), json({ entrada })),
  aceitar: (canal: string, id: string) => studioRequest<Referencia>(urlMente(canal, ref(id) + "/aceitar"), { method: "POST" }),
  descartar: (canal: string, id: string) => studioRequest<Referencia>(urlMente(canal, ref(id) + "/descartar"), { method: "POST" }),
  remover: (canal: string, id: string) => studioRequest<void>(urlMente(canal, ref(id)), { method: "DELETE" }),
  async canais(canal: string): Promise<CanalEstudado[]> {
    return (await studioRequest<{ canais: CanalEstudado[] }>(urlMente(canal, "/estudos/canais"))).canais;
  },
  async videos(canal: string, filtro: FiltroVideos): Promise<VideoEstudado[]> {
    return (await studioRequest<{ videos: VideoEstudado[] }>(urlMente(canal, "/estudos/videos" + consulta(filtro)))).videos;
  },
  detalhe: (canal: string, id: string) => studioRequest<DetalheVideo>(urlMente(canal, "/estudos/videos/" + encodeURIComponent(id))),
  async licoes(canal: string): Promise<LicaoEstudo[]> {
    return (await studioRequest<{ licoes: LicaoEstudo[] }>(urlMente(canal, "/estudos/licoes"))).licoes;
  },
};

export const urlThumbnail = (canal: string, videoId: string) =>
  urlMente(canal, "/estudos/videos/" + encodeURIComponent(videoId) + "/thumbnail");

export const urlCanal = (id: string) => "https://www.youtube.com/channel/" + encodeURIComponent(id);

/** Campos da análise na ordem em que aparecem no detalhe. */
export const CAMPOS_ANALISE: { campo: keyof AnaliseVideo; rotulo: string }[] = [
  { campo: "abertura", rotulo: "Abertura" },
  { campo: "estrutura", rotulo: "Estrutura" },
  { campo: "padrao_titulo", rotulo: "Padrão de título" },
  { campo: "elementos_thumbnail", rotulo: "Elementos da thumbnail" },
  { campo: "por_que_funcionou", rotulo: "Por que funcionou" },
];

const inteiro = new Intl.NumberFormat("pt-BR");
export const formatarNumero = (n: number | null) => (n === null ? "—" : inteiro.format(n));
const decimal = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });

export const rotuloOutlier = (valor: number | null) => (valor === null ? "" : `${decimal.format(valor)}× a mediana`);

export function rotuloFrequencia(dias: number | null): string {
  if (dias === null) return "—";
  return `1 vídeo a cada ${decimal.format(dias)} ${dias === 1 ? "dia" : "dias"}`;
}

/** `nomeDoCanal` resolve o id do canal de origem de um destaque para o nome, quando conhecido. */
export function rotuloOrigem(
  r: Pick<Referencia, "origem" | "origem_detalhe">, nomeDoCanal: (id: string) => string = (id) => id,
): string {
  switch (r.origem) {
    case "destaque": return `destaque de ${r.origem_detalhe ? nomeDoCanal(r.origem_detalhe) : "outro canal"}`;
    case "busca": return `busca "${r.origem_detalhe ?? ""}"`;
    case "estudo": return "estudo";
    default: return "criador";
  }
}
