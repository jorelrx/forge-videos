import type { RunSummary } from "./contracts";

export type TipoPendencia = "decisao" | "pausada" | "falha";

export interface Pendencia {
  runId: string;
  tema: string;
  tipo: TipoPendencia;
  /** O que o operador precisa fazer, em uma frase curta. */
  acao: string;
  /** Rótulo do botão que leva ao ponto da decisão. */
  botao: string;
  desde: string | null;
}

/** Falhas mais antigas que isto saem da lista; continuam no Histórico, filtro "Com falha". */
export const JANELA_FALHAS_DIAS = 7;

const DECISOES: Record<string, string> = {
  propostas_editoriais: "Escolher o recorte do vídeo",
  previa_abertura: "Aprovar abertura, título e thumbnail",
  conflito_pauta: "Resolver o conflito entre pauta e pesquisa",
};

/**
 * O que está parado esperando o operador, a partir da lista de execuções.
 * Decisões editoriais primeiro (o worker não segue sem elas), depois pausas
 * e por fim falhas recentes. Uma falha antiga não fica na frente para sempre.
 */
export function pendencias(runs: RunSummary[], agora: Date = new Date()): Pendencia[] {
  const limite = agora.getTime() - JANELA_FALHAS_DIAS * 24 * 60 * 60 * 1000;
  const itens: Pendencia[] = [];
  for (const item of runs) {
    const run = item.run;
    if (!run?.id) continue;
    const tema = item.video?.tema || "Execução sem tema";
    const checkpoint = run.config_snapshot?.aguardando_editorial;
    if (run.status === "paused" && typeof checkpoint === "string" && checkpoint) {
      itens.push({
        runId: run.id, tema, tipo: "decisao",
        acao: DECISOES[checkpoint] ?? "Revisão editorial pendente",
        botao: "Revisar", desde: run.pause_requested_at ?? run.started_at ?? run.created_at ?? null,
      });
    } else if (run.status === "paused") {
      itens.push({
        runId: run.id, tema, tipo: "pausada", acao: "Pausada por você. Retome quando quiser.",
        botao: "Abrir", desde: run.pause_requested_at ?? run.created_at ?? null,
      });
    } else if (run.status === "failed" || run.status === "interrupted") {
      const quando = run.finished_at ?? run.created_at ?? null;
      const tempo = quando ? new Date(quando).getTime() : NaN;
      if (!Number.isNaN(tempo) && tempo < limite) continue;
      itens.push({
        runId: run.id, tema, tipo: "falha",
        acao: run.status === "interrupted" ? "Interrompida. Retome ou repita uma etapa." : "Parou com falha. Veja o motivo e repita a etapa.",
        botao: "Ver falha", desde: quando,
      });
    }
  }
  const ordem: Record<TipoPendencia, number> = { decisao: 0, pausada: 1, falha: 2 };
  return itens.sort((a, b) => ordem[a.tipo] - ordem[b.tipo]);
}
