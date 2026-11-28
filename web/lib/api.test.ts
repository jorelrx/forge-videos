import { afterEach, describe, expect, it, vi } from "vitest";
import { createStudioApi, getChamada, listRunArtifacts, listRunEvents } from "./api";

function jsonResponse(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("createStudioApi", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("lê projeções da fila e envia a chave idempotente do chamador", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse([]))
      .mockResolvedValueOnce(
        jsonResponse({
          id: "command-1",
          run_id: "run-1",
          type: "pause",
          stage: null,
          idempotency_key: "pause-run-1-click-1",
          status: "accepted",
          result: {},
          created_at: "2026-09-14T00:00:00Z",
          applied_at: null,
        }),
      );
    vi.stubGlobal("fetch", fetchMock);
    const api = createStudioApi("http://127.0.0.1:8765");

    await expect(api.getQueue()).resolves.toEqual([]);
    await api.pauseRun("run-1", "pause-run-1-click-1");

    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      "http://127.0.0.1:8765/api/queue",
      expect.objectContaining({ cache: "no-store" }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "http://127.0.0.1:8765/api/runs/run-1/pause",
      expect.objectContaining({
        method: "POST",
        headers: expect.objectContaining({
          "Idempotency-Key": "pause-run-1-click-1",
        }),
      }),
    );
  });

  it("lista os artefatos correntes de uma run pela rota existente", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse([{ id: "a-1", kind: "embalagem" }]));
    vi.stubGlobal("fetch", fetchMock);

    await expect(listRunArtifacts("run 1", "http://127.0.0.1:8765/")).resolves.toEqual([
      { id: "a-1", kind: "embalagem" },
    ]);
    expect(fetchMock).toHaveBeenCalledWith(
      "http://127.0.0.1:8765/api/runs/run%201/artifacts",
      expect.objectContaining({ cache: "no-store" }),
    );
  });

  it("pagina os eventos da run com limite e cursor", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ items: [], next_before_id: null }));
    vi.stubGlobal("fetch", fetchMock);

    await listRunEvents("r 1", 50, "http://127.0.0.1:8765");
    expect(fetchMock).toHaveBeenCalledWith(
      "http://127.0.0.1:8765/api/runs/r%201/events?limit=200&before_id=50",
      expect.anything(),
    );
  });

  it("lê uma chamada ao modelo pelo id", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ id: "003" }));
    vi.stubGlobal("fetch", fetchMock);

    await getChamada("r1", "003", "http://127.0.0.1:8765");
    expect(fetchMock).toHaveBeenCalledWith(
      "http://127.0.0.1:8765/api/runs/r1/chamadas/003",
      expect.anything(),
    );
  });
});
