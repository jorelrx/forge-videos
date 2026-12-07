import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MenteAgentes } from "./mente-agentes";
import type { EstadoMente, FontesMente, ItemAgente } from "../lib/mente";

afterEach(cleanup);

const rodada = (parcial: object = {}) => ({
  sessao_id: "s1", estado: "concluida" as const, iniciada_em: "2026-12-07T09:00:00+00:00",
  terminada_em: "2026-12-07T09:04:00+00:00", resultado: "Gerou o vídeo.", erro_codigo: null, posicao: null, ...parcial,
});
const AGENTES: ItemAgente[] = [
  { agente: "produtor", ligado: true, proximo: null, rodada: rodada() },
  { agente: "shorts", ligado: false, proximo: null, rodada: null },
  { agente: "estudos", ligado: true, proximo: null, rodada: rodada({ sessao_id: "s3", estado: "na_fila", terminada_em: null, resultado: null, posicao: 2 }) },
  { agente: "experimentos", ligado: true, proximo: "2999-12-13T12:00:00+00:00", rodada: null },
  { agente: "analista", ligado: true, proximo: null, rodada: rodada({ sessao_id: "s5", estado: "falhou", erro_codigo: "tokens" }) },
];
const ESTADO: EstadoMente = {
  ativa: true, pausada: false, dono: "p", modelo: "m", proximo_ciclo: null, custo_hoje_usd: 0, limite_dia_usd: 5,
  sessao_em_andamento: null, ultimo_relatorio: null, agentes: AGENTES,
};

function montar() {
  const fontes = {
    rodarAgente: vi.fn(async () => ({ sessao_id: "n", estado: "na_fila", posicao: 1, rodando: null, existente: false })),
    ligarAgente: vi.fn(async (_c: string, agente: string, ligado: boolean) => ({ ...AGENTES[0], agente, ligado })),
  } as unknown as FontesMente;
  const props = { onAbrirSessao: vi.fn(), onMudou: vi.fn() };
  render(<MenteAgentes canal="UC1" estado={ESTADO} fontes={fontes} {...props}/>);
  return { fontes, ...props };
}
const linha = (nome: string) => screen.getByRole("listitem", { name: nome });

describe("MenteAgentes", () => {
  it("rodar agora chama a fonte do agente e relê", async () => {
    const { fontes, onMudou } = montar();
    await userEvent.setup().click(within(linha("Produtor")).getByRole("button", { name: "Rodar agora" }));
    expect(fontes.rodarAgente).toHaveBeenCalledWith("UC1", "produtor");
    await vi.waitFor(() => expect(onMudou).toHaveBeenCalled());
    expect(within(linha("Estudos")).queryByRole("button", { name: "Rodar agora" })).toBeNull();
    expect(within(linha("Estudos")).getByText("—")).not.toBeNull();
  });

  it("agente desligado ainda pode rodar agora", async () => {
    const { fontes } = montar();
    const botao = within(linha("Shorts")).getByRole("button", { name: "Rodar agora" }) as HTMLButtonElement;
    expect(botao.disabled).toBe(false);
    await userEvent.setup().click(botao);
    expect(fontes.rodarAgente).toHaveBeenCalledWith("UC1", "shorts");
  });

  it("interruptor desliga o agente", async () => {
    const { fontes, onMudou } = montar();
    const chave = screen.getByRole("switch", { name: "Agendar Produtor" });
    expect(chave.getAttribute("aria-checked")).toBe("true");
    await userEvent.setup().click(chave);
    expect(fontes.ligarAgente).toHaveBeenCalledWith("UC1", "produtor", false);
    await vi.waitFor(() => expect(onMudou).toHaveBeenCalled());
    expect(screen.getByRole("switch", { name: "Agendar Shorts" }).getAttribute("aria-checked")).toBe("false");
  });

  it("clicar na linha abre a sessão no histórico", async () => {
    const { onAbrirSessao } = montar();
    await userEvent.setup().click(within(linha("Analista")).getByRole("button", { name: /Ver rodada/ }));
    expect(onAbrirSessao).toHaveBeenCalledWith("s5");
    expect(within(linha("Shorts")).queryByRole("button", { name: /Ver rodada/ })).toBeNull();
  });
});
