import { studioRequest } from "./api";
import { formatarDataHora, urlMente } from "./mente";
import { textoDoErro } from "./mente-erros";

export type Suspensa = "pausada" | "inativa" | "sem_agendador";

export interface ItemAgenda {
  run_id: string;
  titulo: string | null;
  formato: string | null;
  publicar_em: string | null;
  /** `video_do_longo`, `sem_vaga` ou `short_sem_origem` quando não há data. */
  motivo: string | null;
  espera_ate: string | null;
  pendencia: string | null;
}

export interface PendenciaAgenda {
  run_id: string;
  titulo: string | null;
  codigo: string;
  mensagem?: string | null;
  tentada_em?: string | null;
  /** Nulo quando só o criador retoma (`retomar_envio`). */
  proxima_em?: string | null;
}

export interface VisaoAgenda {
  ligada: boolean;
  suspensa: Suspensa | null;
  /** Hora local (0–23) das publicações dos longos. */
  hora_publicacao: number;
  fuso: string;
  itens: ItemAgenda[];
  pendencias: PendenciaAgenda[];
}

export const fontesAgenda = {
  ler: (canal: string) => studioRequest<VisaoAgenda>(urlMente(canal, "/agenda")),
  ligar: (canal: string, ligada: boolean) => studioRequest<VisaoAgenda>(urlMente(canal, "/agenda"), {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ligada }),
  }),
};

export const TEXTO_SUSPENSA: Record<Suspensa, string> = {
  pausada: "Suspensa enquanto a Mente estiver pausada.",
  inativa: "A Mente não está ativa.",
  sem_agendador: "O agendador da API está desligado; nada é agendado.",
};

/** Motivo curto da suspensão, para caber num botão. */
export const MOTIVO_SUSPENSA: Record<Suspensa, string> = {
  pausada: "Mente pausada",
  inativa: "Mente inativa",
  sem_agendador: "agendador da API desligado",
};

export function rotuloLigar(n: number, suspensa: string | null | undefined): string {
  if (suspensa) return `Ligar (suspensa: ${MOTIVO_SUSPENSA[suspensa as Suspensa] ?? suspensa})`;
  return `Ligar e agendar ${n} ${n === 1 ? "vídeo" : "vídeos"}`;
}

/** Com a Agenda suspensa nada promete nova tentativa: ela não tenta enquanto estiver assim. */
export function textoPendencia(p: PendenciaAgenda, suspensa?: string | null): string {
  const m = p.mensagem ?? "";
  switch (p.codigo) {
    case "reconectar": return "Reconecte o canal ao YouTube: a Agenda não conseguiu enviar este vídeo.";
    case "cota_youtube": return suspensa ? "Cota do YouTube esgotada; a Agenda está suspensa."
      : "Cota do YouTube esgotada; a Agenda tenta de novo depois.";
    case "titulo_invalido":
    case "publicacao_recusada": return `O YouTube ou o forge recusaram o envio: ${m}. Publique pela aba Publicação.`;
    case "ordem_do_short": return `O Short ainda não pode subir: ${m}`;
    case "retomar_envio": return "O envio parou no meio; retome-o na aba Publicação.";
    default: return textoDoErro(p.codigo);
  }
}

export function textoItem(i: ItemAgenda): string {
  if (i.publicar_em) return formatarDataHora(i.publicar_em);
  if (i.motivo === "video_do_longo") return "depois que o longo subir";
  if (i.motivo === "sem_vaga") return "sem vaga no limite da semana";
  if (i.motivo === "short_sem_origem") return "Short sem vídeo de origem";
  return "sem data";
}
