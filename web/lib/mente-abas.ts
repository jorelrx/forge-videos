export type AbaMente = "hoje" | "decisoes" | "experimentos" | "estudos" | "historico";

export const ABAS: { id: AbaMente; rotulo: string }[] = [
  { id: "hoje", rotulo: "Hoje" },
  { id: "decisoes", rotulo: "Decisões e agenda" },
  { id: "experimentos", rotulo: "Experimentos" },
  { id: "estudos", rotulo: "Estudos" },
  { id: "historico", rotulo: "Histórico" },
];

export interface UrlMente {
  aba: AbaMente | null;
  sessao: string | null;
  agenda: boolean;
  porque: string | null;
}

/** Nomes antigos de `?aba=` continuam valendo; `calendario` pede para rolar até a agenda. */
export function lerUrlMente(busca: string): UrlMente {
  const params = new URLSearchParams(busca);
  const pedida = params.get("aba");
  let aba: AbaMente | null;
  let agenda = false;
  if (pedida === "visao") aba = "hoje";
  else if (pedida === "log") aba = "historico";
  else if (pedida === "calendario") { aba = "decisoes"; agenda = true; }
  else aba = ABAS.find((a) => a.id === pedida)?.id ?? null;
  return { aba, sessao: params.get("sessao") || null, agenda, porque: params.get("porque") || null };
}
