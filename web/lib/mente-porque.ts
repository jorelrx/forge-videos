import { studioRequest } from "./api";
import { urlMente } from "./mente";
import { urlRunPlano } from "./mente-plano";

/**
 * O porquê de cada vídeo da Mente e as referências (ids) citadas no texto dela.
 * Espelha `services/mente_canal_porque.py`: parte sem dado chega `null`.
 */

export interface ReferenciaTexto {
  id: string;
  tipo: "run" | "video";
  id_completo: string;
  titulo: string;
}

export interface PorqueFluxo {
  id: string | null;
  nome: string | null;
  versao: string | null;
  estado: string | null;
  metrica_alvo_efetiva: string | null;
}

export interface PorquePassagem { path: string | null; trecho: string }

export interface PorqueAcervo {
  consultas: string[];
  sustentado: boolean | null;
  recebidas: number | null;
  aprovadas: number | null;
  livros: string[];
  passagens: PorquePassagem[];
}

export interface ResumoDemanda {
  termo: string;
  total_sugestoes: number | null;
  interrogativas: string[];
  mediana_views: number | null;
  videos_concorrentes: number | null;
}

export interface PorqueDemanda {
  verificacao: ResumoDemanda | null;
  pesquisas: ResumoDemanda[];
}

export interface PorqueVariedade {
  origem: string | null;
  eixo: string | null;
  familia: string | null;
  autores_principais: string[];
  novidade: string | null;
  motivo: string | null;
  /** O rodízio no momento da escolha; ausente ou nulo em run anterior a ele. */
  travas?: PorqueTravas | null;
}

export interface PorqueTravas {
  eixos_travados: string[];
  autores_travados: string[];
  familias_recentes: string[];
}

/** "eixos x; autores y; famílias recentes z", sem as partes vazias; nada travado é "nenhuma". */
export function fraseTravas(t: PorqueTravas): string {
  const partes: string[] = [];
  if (t.eixos_travados.length > 0) partes.push(`eixos ${t.eixos_travados.join(", ")}`);
  if (t.autores_travados.length > 0) partes.push(`autores ${t.autores_travados.join(", ")}`);
  if (t.familias_recentes.length > 0) partes.push(`famílias recentes ${t.familias_recentes.join(", ")}`);
  return partes.join("; ") || "nenhuma";
}

/** A indicação de pauta que gerou o vídeo, como `indicacoes_para_tela` a devolve (sem trava). */
export interface PorqueIndicacao {
  id: string;
  estado: string;
  origem: string;
  agente: string | null;
  tema: string;
  titulo: string;
  promessa: string;
  eixo: string | null;
  familia: string | null;
  autores_principais: string[];
  livros: string[];
  verificada_em: string | null;
  novidade: { julgada: boolean | null; motivo: string | null; julgada_em: string | null; mesmo_assunto_de_titulo: string | null };
  evidencia: {
    licoes: { id: number; texto: string }[];
    videos: { video_id: string; titulo: string }[];
    dado_canal: { video_id: string | null; medida: string; periodo: string; amostra: number; valor?: string; video_titulo?: string | null } | null;
    ideia_board: string | null;
    demanda: { total_sugestoes: number | null } | null;
    pedido: string | null;
  };
  criada_em: string;
}

export const ROTULO_ORIGEM_TEMA: Record<string, string> = {
  estudo: "Estudos",
  analise: "Análise do canal",
  reserva_acervo: "Reserva do acervo",
  criador: "Pedido ou ideia do criador",
};

export interface PorqueVideo {
  run_id: string;
  titulo: string | null;
  formato: string;
  sessao: { id: string; tipo: string; iniciada_em: string; pedido: string | null } | null;
  pauta: Record<string, unknown> | null;
  justificativa: string | null;
  licoes: { id: number; texto: string }[];
  fluxo: PorqueFluxo;
  acervo: PorqueAcervo | null;
  demanda: PorqueDemanda | null;
  variedade: PorqueVariedade | null;
  indicacao?: PorqueIndicacao | null;
  sinais: string[];
  tese: { texto: string; eixo: string | null } | null;
  short: {
    gancho: string | null;
    ideia: string | null;
    trecho: string | null;
    origem_run_id: string | null;
    origem_titulo: string | null;
  } | null;
}

export interface VideoRecente {
  run_id: string;
  titulo: string | null;
  criado_em: string;
  situacao: "produzindo" | "pronto" | "agendado" | "publicado" | "agendamento_cancelado" | "falhou" | "cancelado";
  fluxo: { id: string | null; nome: string | null; estado: string | null };
}

export const ROTULO_SITUACAO: Record<VideoRecente["situacao"], string> = {
  produzindo: "Produzindo",
  pronto: "Pronto",
  agendado: "Agendado",
  publicado: "Publicado",
  agendamento_cancelado: "Agendamento cancelado",
  falhou: "Falhou",
  cancelado: "Cancelado",
};

const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const HEX = "\\b[0-9a-f]{8,12}\\b";
const VIDEO = "(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{11}(?![A-Za-z0-9_-])";

/** Um só regex em ordem de prioridade: o UUID consome seus grupos hex antes do prefixo. */
export function regexIds(): RegExp {
  return new RegExp(`${UUID}|${HEX}|${VIDEO}`, "g");
}

const ehUuid = (s: string) => new RegExp(`^${UUID}$`).test(s);
const ehHex = (s: string) => /^[0-9a-f]{8,12}$/.test(s);
const ehVideoPlausivel = (s: string) => /[0-9A-Z]/.test(s);

/** Ids que podem ser run (UUID ou prefixo hex) ou vídeo; UUIDs, depois prefixos, depois vídeos. */
export function idsCandidatos(texto: string): string[] {
  const uuids: string[] = [];
  const hexes: string[] = [];
  const videos: string[] = [];
  for (const [m] of texto.matchAll(regexIds())) {
    if (ehUuid(m)) uuids.push(m);
    else if (ehHex(m)) hexes.push(m);
    else if (ehVideoPlausivel(m)) videos.push(m);
  }
  return [...new Set([...uuids, ...hexes, ...videos])];
}

export function hrefReferencia(canal: string, r: ReferenciaTexto): string {
  return r.tipo === "run"
    ? urlRunPlano(canal, r.id_completo)
    : `/canais/${encodeURIComponent(canal)}/videos/${encodeURIComponent(r.id_completo)}`;
}

export interface FontesPorque {
  referencias(canal: string, ids: string[]): Promise<{ referencias: ReferenciaTexto[] }>;
  porque(canal: string, runId: string): Promise<PorqueVideo>;
}

export const fontesPorque: FontesPorque = {
  referencias: async (canal, ids) => {
    if (ids.length === 0) return { referencias: [] };
    const busca = ids.map((i) => `ids=${encodeURIComponent(i)}`).join("&");
    return studioRequest<{ referencias: ReferenciaTexto[] }>(urlMente(canal, `/titulos?${busca}`));
  },
  porque: (canal, runId) =>
    studioRequest<PorqueVideo>(urlMente(canal, `/execucoes/${encodeURIComponent(runId)}/porque`)),
};
