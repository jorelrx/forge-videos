import { describe, expect, it, vi } from "vitest";
import { fontesPorque, hrefReferencia, idsCandidatos, ROTULO_SITUACAO } from "./mente-porque";

describe("mente-porque", () => {
  it("idsCandidatos acha uuid, prefixo e vídeo sem repetir", () => {
    expect(idsCandidatos("run 9eca060c e 9eca060c, vídeo XS4pdO4hBlc, uuid 9eca060c-7017-40b4-9d1a-253c4f496c3c"))
      .toEqual(["9eca060c-7017-40b4-9d1a-253c4f496c3c", "9eca060c", "XS4pdO4hBlc"]);
  });
  it("idsCandidatos ignora palavra comum de 11 letras", () => {
    expect(idsCandidatos("comentarios")).toEqual([]);
  });
  it("hrefReferencia monta run e vídeo", () => {
    const run = { id: "9eca060c", tipo: "run" as const, id_completo: "9eca060c-7017", titulo: "x" };
    expect(hrefReferencia("UC1", run)).toBe("/canais/UC1/producao#/producao?run=9eca060c-7017");
    expect(hrefReferencia("UC1", { ...run, tipo: "video", id_completo: "XS4pdO4hBlc" })).toBe("/canais/UC1/videos/XS4pdO4hBlc");
  });
  it("rótulos de situação", () => {
    expect(ROTULO_SITUACAO.produzindo).toBe("Produzindo");
    expect(ROTULO_SITUACAO.cancelado).toBe("Cancelado");
  });
  it("fonte sem ids não faz pedido", async () => {
    const f = vi.spyOn(globalThis, "fetch");
    expect(await fontesPorque.referencias("UC1", [])).toEqual({ referencias: [] });
    expect(f).not.toHaveBeenCalled();
    f.mockRestore();
  });
});
