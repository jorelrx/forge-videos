import type { StageName } from "./contracts";

export function stageStatus(stage: StageName): string {
  return ({
    preparacao: "Preparação",
    pesquisa: "Pesquisa",
    roteiro: "Roteiro",
    plano_midia: "Plano de mídia",
    audio: "Áudio",
    imagens: "Imagens",
    montagem: "Montagem",
    validacao: "Validação",
  }[stage] ?? stage);
}

/** Rótulo da(s) etapa(s) em execução: "Áudio + Imagens" com duas ou mais. */
export function etapasCorrentes(run: {
  current_stage: StageName | null;
  current_stages?: StageName[];
}): string {
  const varias = run.current_stages ?? [];
  if (varias.length >= 2) return varias.map(stageStatus).join(" + ");
  return run.current_stage ? stageStatus(run.current_stage) : "—";
}

export function serviceStatusLabel(status: string): string {
  return ({
    queued: "Na fila",
    preparing: "Preparando",
    running: "Em execução",
    pausing: "Pausando",
    paused: "Pausado",
    validating: "Validando",
    completed: "Concluído",
    failed: "Falhou",
    interrupted: "Interrompido",
    cancelled: "Cancelado",
    desconhecido: "Estado indisponível",
  }[status] ?? status);
}
