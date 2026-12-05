import { describe, expect, it, vi } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { useReferencias } from "./use-referencias";
import type { FontesPorque } from "../lib/mente-porque";

const ref = { id: "9eca060c", tipo: "run" as const, id_completo: "9eca060c-7017-40b4-9d1a-253c4f496c3c", titulo: "Convite" };

describe("useReferencias", () => {
  it("resolve ids do texto em um pedido", async () => {
    const referencias = vi.fn().mockResolvedValue({ referencias: [ref] });
    const fontes = { referencias, porque: vi.fn() } as FontesPorque;
    const { result } = renderHook(() => useReferencias("UC1", ["run 9eca060c"], fontes));
    await waitFor(() => expect(result.current.get("9eca060c")?.titulo).toBe("Convite"));
    expect(referencias).toHaveBeenCalledTimes(1);
    expect(referencias).toHaveBeenCalledWith("UC1", ["9eca060c"]);
  });
  it("falha devolve mapa vazio", async () => {
    const referencias = vi.fn().mockRejectedValue(new Error("x"));
    const fontes = { referencias, porque: vi.fn() } as FontesPorque;
    const { result } = renderHook(() => useReferencias("UC1", ["run 9eca060c"], fontes));
    await waitFor(() => expect(referencias).toHaveBeenCalled());
    expect(result.current.size).toBe(0);
  });
  it("sem candidatos não pede", () => {
    const referencias = vi.fn();
    renderHook(() => useReferencias("UC1", ["nada aqui"], { referencias, porque: vi.fn() } as FontesPorque));
    expect(referencias).not.toHaveBeenCalled();
  });
});
