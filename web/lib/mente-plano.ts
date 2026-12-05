import { ApiError, studioRequest } from "./api";
import { mensagemDeErro, urlMente, type Confianca, type UsoSemana } from "./mente";
import type { FormatoVideo } from "./mente-estudos";

/** Plano e execução da Mente: tipos que espelham `/api/canais/{canal}/mente/decisoes` e `/calendario`. */

export type TipoDecisao = "video" | "promocao" | "run_reprovada";
export type EstadoDecisao = "pendente" | "aprovada" | "recusada" | "dispensada";
export type AcaoDecisao = "aprovar" | "recusar" | "dispensar";

export interface PlacarCompacto {
  formato: FormatoVideo;
  confianca_maxima: Confianca;
  d7: BlocoCompacto;
  d28: BlocoCompacto;
  /** `[amostra, mediana, razão]`, só nas decisões novas. */
  abertura?: [number, number | null, number | null];
}

/** Decisão nova guarda o compacto (D+28 só com amostra, mediana e razão); a antiga, o bloco cheio. */
export interface BlocoCompacto {
  amostra: number | null;
  mediana: number | null;
  razao: number | null;
  mediana_canal?: number | null;
  pct_mediana?: number | null;
  metricas?: Record<string, [number, number | null, number | null]>;
}

export interface DetalheDecisao {
  argumento?: string;
  placar?: PlacarCompacto[];
  estado_fluxo?: string | null;
  formato?: FormatoVideo | null;
  [chave: string]: unknown;
}

export interface Decisao {
  id: string;
  canal_id: string;
  tipo: TipoDecisao;
  estado: EstadoDecisao;
  run_id: string | null;
  fluxo_id: string | null;
  versao: string | null;
  sessao_id: string | null;
  titulo: string;
  detalhe: DetalheDecisao;
  motivo: string | null;
  decidido_por: string | null;
  decidido_por_nome?: string | null;
  decidido_em: string | null;
  criada_em: string;
}

export interface ListaDecisoes {
  decisoes: Decisao[];
  pendentes: number;
}

export interface FluxoDaRun {
  id: string | null;
  versao: string | null;
  nome: string | null;
  estado: string | null;
}

export interface Agendado {
  run_id: string;
  titulo: string | null;
  formato: FormatoVideo | null;
  publicar_em: string;
  video_id: string | null;
  etapa: string;
  origem: "mente" | "criador";
  fluxo: FluxoDaRun;
  pode_cancelar: boolean;
}

export interface EmProducao {
  run_id: string;
  titulo: string;
  formato: FormatoVideo | null;
  status: string;
  fluxo: FluxoDaRun;
}

export interface Pronto {
  run_id: string;
  titulo: string;
  formato: FormatoVideo | null;
  fluxo: FluxoDaRun;
  decisao: { id: string; estado: EstadoDecisao } | null;
}

export type { UsoSemana };

export interface Calendario {
  agendados: Agendado[];
  em_producao: EmProducao[];
  prontos: Pronto[];
  uso_semana: UsoSemana;
}

const json = (corpo: unknown): RequestInit => ({
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corpo),
});

export const fontesPlano = {
  decisoes: (canal: string, estado?: EstadoDecisao) =>
    studioRequest<ListaDecisoes>(urlMente(canal, "/decisoes" + (estado ? `?estado=${estado}` : ""))),
  resolver: (canal: string, id: string, acao: AcaoDecisao, motivo?: string) =>
    studioRequest<Decisao>(urlMente(canal, `/decisoes/${encodeURIComponent(id)}/${acao}`), json({ motivo: motivo || null })),
  calendario: (canal: string) => studioRequest<Calendario>(urlMente(canal, "/calendario")),
  cancelar: (canal: string, runId: string) =>
    studioRequest<unknown>(urlMente(canal, `/calendario/${encodeURIComponent(runId)}/cancelar`), { method: "POST" }),
};

export const ROTULO_TIPO: Record<TipoDecisao, string> = {
  video: "Vídeo pronto", promocao: "Promoção de fluxo", run_reprovada: "Execução reprovada",
};
export const ROTULO_ESTADO_DECISAO: Record<EstadoDecisao, string> = {
  pendente: "Pendente", aprovada: "Aprovada", recusada: "Recusada", dispensada: "Dispensada",
};

const FRASES: Record<string, string> = {
  reconectar: "A conexão do YouTube expirou. Reconecte o canal e tente de novo.",
  cota_youtube: "A cota do YouTube acabou por hoje. Tente de novo amanhã.",
  youtube_erro: "O YouTube recusou o pedido. Tente de novo em instantes.",
  ja_publico: "O vídeo já foi publicado no YouTube; não há agendamento para cancelar.",
  sem_agendamento: "Este vídeo não tem mais um agendamento para cancelar.",
  run_desconhecida: "Execução não encontrada neste canal.",
  decisao_desconhecida: "Esta decisão não existe mais.",
  decisao_invalida: "Esta decisão já foi resolvida ou não aceita essa ação.",
  versao_inexistente: "A versão do fluxo desta decisão não existe mais.",
};

/** Erros do plano em frases para o criador; corpo que não é JSON vira mensagem com o código HTTP. */
export function mensagemPlano(erro: unknown, padrao: string): string {
  if (!(erro instanceof ApiError)) return `${padrao}. Tente de novo.`;
  const { code, message, status } = erro.failure;
  if (FRASES[code]) return FRASES[code];
  if (code === "http_error" && /^Falha HTTP \d+$/.test(message)) return `${padrao} (HTTP ${status}). Tente de novo.`;
  return mensagemDeErro(erro, padrao);
}

export const urlRunPlano = (canal: string, runId: string) =>
  `/canais/${encodeURIComponent(canal)}/producao#/producao?run=${encodeURIComponent(runId)}`;

const ESTADOS_FLUXO: Record<string, string> = { experimental: "Experimental", aprovado: "Aprovado", rebaixado: "Rebaixado" };
export const rotuloEstadoFluxo = (estado: string | null | undefined) => (estado ? ESTADOS_FLUXO[estado] ?? estado : "");
/** `Nome · Estado`; sem estado (API antiga) devolve só o nome. */
export const nomeComEstado = (nome: string, estado?: string | null) => (estado ? `${nome} · ${rotuloEstadoFluxo(estado)}` : nome);
