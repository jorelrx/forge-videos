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

  it("mantém a ordem das mensagens e rotula o assistente", async () => {
    getChamada.mockResolvedValue({
      ...base,
      mensagens: [
        { papel: "system", conteudo: "sis" },
        { papel: "user", conteudo: "u1" },
        { papel: "assistant", conteudo: "a1" },
        { papel: "user", conteudo: "u2" },
      ],
    });
    render(<ChamadaDetalhe runId="run" chamadaId="c1" onClose={() => {}} />);
    await screen.findByText("Assistente");
    const titulos = Array.from(document.querySelectorAll(".chamada-secao summary > span")).map(
      (e) => e.textContent,
    );
    expect(titulos.slice(0, 4)).toEqual(["Sistema", "Usuário", "Assistente", "Usuário"]);
  });

  it("mostra max_tokens e finish_reason de cada tentativa", async () => {
    getChamada.mockResolvedValue({
      ...base,
      tentativas: [
        { max_tokens: 4096, finish_reason: "length" },
        { max_tokens: 8192, finish_reason: "stop" },
      ],
    });
    render(<ChamadaDetalhe runId="run" chamadaId="c1" onClose={() => {}} />);
    await screen.findByText("Tentativas");
    const texto = document.body.textContent ?? "";
    expect(texto).toContain("max_tokens 4096 · length");
    expect(texto).toContain("max_tokens 8192 · stop");
  });

  it("não renderiza barra quando provider e modelo faltam", async () => {
    getChamada.mockResolvedValue({ ...base, provider: null, modelo: null });
    render(<ChamadaDetalhe runId="run" chamadaId="c1" onClose={() => {}} />);
    const dt = await screen.findByText("Modelo");
    expect(dt.nextElementSibling?.textContent).toBe("—");
  });
});
