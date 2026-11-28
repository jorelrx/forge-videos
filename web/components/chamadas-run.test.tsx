import { describe, expect, it, vi, beforeEach } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { ChamadasRun } from "./chamadas-run";

const listChamadas = vi.fn();
const getChamada = vi.fn();
vi.mock("../lib/api", async () => {
  const real = await vi.importActual<typeof import("../lib/api")>("../lib/api");
  return { ...real, listChamadas: (...a: unknown[]) => listChamadas(...a), getChamada: (...a: unknown[]) => getChamada(...a) };
});

function chamada(id: string, etapa: string, no: string) {
  return {
    id, etapa, no, subfase: "sub", rodada: 1, tentativa_etapa: 1, provider: "p", modelo: "m",
    inicio: "2026-11-28T00:00:00Z", duracao_ms: 900, desfecho: "ok", erro: null,
    tokens: { entrada: 1, saida: 5 }, tentativas: [], tamanhos: {},
  };
}

describe("ChamadasRun", () => {
  beforeEach(() => { listChamadas.mockReset(); getChamada.mockReset(); });

  it("agrupa por etapa e abre o detalhe", async () => {
    listChamadas.mockResolvedValue([chamada("a", "roteiro", "write"), chamada("b", "roteiro", "review"), chamada("c", "pesquisa", "research")]);
    getChamada.mockResolvedValue({ ...chamada("a", "roteiro", "write"), mensagens: [], resposta: "ola", estruturado: null, raciocinio: null });
    render(<ChamadasRun runId="run" />);
    expect(await screen.findByRole("region", { name: "roteiro" })).not.toBeNull();
    expect(screen.getByRole("region", { name: "pesquisa" })).not.toBeNull();
    fireEvent.click(screen.getByText("write · sub"));
    expect(await screen.findByText("Chamada ao modelo")).not.toBeNull();
    expect(getChamada).toHaveBeenCalledWith("run", "a");
  });

  it("mostra texto de vazio", async () => {
    listChamadas.mockResolvedValue([]);
    render(<ChamadasRun runId="run" />);
    expect(await screen.findByText("Nenhuma chamada ao modelo registrada nesta execução.")).not.toBeNull();
  });
});
