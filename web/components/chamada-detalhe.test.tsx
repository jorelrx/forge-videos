import { describe, expect, it, vi, beforeEach } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { ChamadaDetalhe } from "./chamada-detalhe";
import { ApiError } from "../lib/api";

const getChamada = vi.fn();
vi.mock("../lib/api", async () => {
  const real = await vi.importActual<typeof import("../lib/api")>("../lib/api");
  return { ...real, getChamada: (...a: unknown[]) => getChamada(...a) };
});

const base = {
  id: "c1", etapa: "roteiro", no: "write", subfase: "gancho", rodada: 1, tentativa_etapa: 1,
  provider: "claude", modelo: "m", inicio: "2026-11-28T00:00:00Z", duracao_ms: 1500,
  desfecho: "ok", erro: null, tokens: { entrada: 10, saida: 20 }, tentativas: [],
  mensagens: [
    { papel: "system", conteudo: "sis" },
    { papel: "user", conteudo: "usu" },
  ],
  resposta: "r", estruturado: null, raciocinio: null,
};

describe("ChamadaDetalhe", () => {
  beforeEach(() => {
    getChamada.mockReset();
    Object.assign(navigator, { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } });
  });

  it("mostra seções não vazias e copia a resposta", async () => {
    getChamada.mockResolvedValue(base);
    render(<ChamadaDetalhe runId="run" chamadaId="c1" onClose={() => {}} />);
    expect(await screen.findByText("Sistema")).not.toBeNull();
    expect(screen.getByText("Usuário")).not.toBeNull();
    expect(screen.getByText("Resposta")).not.toBeNull();
    expect(screen.queryByText("Raciocínio")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Copiar Resposta" }));
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith("r");
  });

  it("mostra o status HTTP quando a carga falha", async () => {
    getChamada.mockRejectedValue(new ApiError({ status: 409, code: "x", message: "m" }));
    render(<ChamadaDetalhe runId="run" chamadaId="c1" onClose={() => {}} />);
    expect((await screen.findByRole("alert")).textContent).toContain("409");
  });
});
