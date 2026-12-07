import { textoDoErro } from "../components/mente-log";
import type { Agente, ItemAgente, TipoSessao } from "./mente";

export const ROTULO_AGENTE: Record<Agente, string> = {
  produtor: "Produtor", shorts: "Shorts", estudos: "Estudos", experimentos: "Experimentos", analista: "Analista",
};

const ROTULO_LEGADO: Record<string, string> = {
  pedido_video: "Pedido de vídeo", conversa: "Conversa",
  ciclo_diario: "Ciclo diário", ciclo_semanal: "Ciclo semanal", ciclo_manual: "Ciclo manual",
};

/** Nome legível de qualquer tipo de sessão, inclusive os `ciclo_*` que só restam no Histórico. */
export function rotuloSessao(tipo: TipoSessao): string {
  return ROTULO_AGENTE[tipo as Agente] ?? ROTULO_LEGADO[tipo] ?? tipo;
}

const hora = (iso: string) => new Date(iso).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
const mesmoDia = (a: Date, b: Date) => a.toDateString() === b.toDateString();

export interface LinhaAgente {
  situacao: string;
  detalhe: string;
  podeRodar: boolean;
}

/** O que a linha do agente diz em Hoje; `agora` entra por parâmetro para o teste não depender do relógio. */
export function linhaDoAgente(item: ItemAgente, agora: Date): LinhaAgente {
  const r = item.rodada;
  if (r) {
    const quando = hora(r.terminada_em ?? r.iniciada_em);
    switch (r.estado) {
      case "na_fila": return { situacao: `na fila (${r.posicao ?? 1}º)`, detalhe: "", podeRodar: false };
      case "em_andamento": return { situacao: "rodando", detalhe: "", podeRodar: false };
      case "concluida": return { situacao: `concluído ${quando}`, detalhe: r.resultado ?? "", podeRodar: true };
      case "falhou": return {
        situacao: `falhou ${quando}`, detalhe: r.erro_codigo ? textoDoErro(r.erro_codigo) : "", podeRodar: true,
      };
      case "orcamento_esgotado": return { situacao: `parou ${quando}`, detalhe: "Limite de gasto atingido", podeRodar: true };
      case "pausada": return { situacao: `pausada ${quando}`, detalhe: "A Mente foi pausada", podeRodar: true };
      case "expirada": return {
        situacao: "expirada", detalhe: r.erro_codigo ? textoDoErro(r.erro_codigo) : "", podeRodar: true,
      };
    }
  }
  if (!item.ligado) return { situacao: "desligado", detalhe: "", podeRodar: true };
  if (!item.proximo) return { situacao: "sem rodada hoje", detalhe: "", podeRodar: true };
  const proximo = new Date(item.proximo);
  if (Number.isNaN(proximo.getTime())) return { situacao: "sem rodada hoje", detalhe: "", podeRodar: true };
  if (mesmoDia(proximo, agora)) return { situacao: `agendado ${hora(item.proximo)}`, detalhe: "", podeRodar: true };
  return {
    situacao: proximo.toLocaleDateString("pt-BR", { weekday: "long" }),
    detalhe: "", podeRodar: true,
  };
}
