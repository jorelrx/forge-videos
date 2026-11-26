import { describe, expect, it } from "vitest";
import { pendencias } from "./pendencias";
import type { RunSummary } from "./contracts";

const AGORA = new Date("2026-11-24T12:00:00Z");

function run(id: string, status: string, extra: Record<string, unknown> = {}, config: Record<string, unknown> = {}): RunSummary {
  return {
    run: {
      id, status, config_snapshot: config, created_at: "2026-11-23T10:00:00Z",
      started_at: null, finished_at: null, pause_requested_at: null, ...extra,
    },
    video: { tema: "Tema " + id },
    progress: 0,
    current_stage: null,
  } as unknown as RunSummary;
}

describe("pendências do operador", () => {
  it("põe decisões editoriais antes de pausas e falhas", () => {
    const lista = pendencias([
      run("f", "failed", { finished_at: "2026-11-23T11:00:00Z" }),
      run("p", "paused"),
      run("d", "paused", {}, { aguardando_editorial: "previa_abertura" }),
      run("ok", "completed"),
      run("r", "running"),
    ], AGORA);
    expect(lista.map((item) => [item.runId, item.tipo])).toEqual([["d", "decisao"], ["p", "pausada"], ["f", "falha"]]);
    expect(lista[0].acao).toBe("Aprovar abertura, título e thumbnail");
    expect(lista[0].botao).toBe("Revisar");
  });

  it("deixa de fora falhas mais antigas que a janela", () => {
    const lista = pendencias([
      run("velha", "failed", { finished_at: "2026-11-02T02:24:00Z" }),
      run("nova", "interrupted", { finished_at: "2026-11-22T02:24:00Z" }),
    ], AGORA);
    expect(lista.map((item) => item.runId)).toEqual(["nova"]);
  });

  it("nomeia um checkpoint desconhecido sem quebrar", () => {
    const [item] = pendencias([run("x", "paused", {}, { aguardando_editorial: "novo_checkpoint" })], AGORA);
    expect(item.acao).toBe("Revisão editorial pendente");
  });
});
