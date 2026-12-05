import { describe, expect, it } from "vitest";
import { larguraDeTexto } from "./eixos";

describe("larguraDeTexto", () => {
  it("px por caractere conforme o papel", () => {
    expect(larguraDeTexto("abcd", "nome")).toBe(28);
    expect(larguraDeTexto("abcd", "nota")).toBe(26);
    expect(larguraDeTexto("abcd", "valor")).toBe(26);
    expect(larguraDeTexto("abcd", "referencia")).toBe(24);
  });
  it("papel padrao e valor", () => {
    expect(larguraDeTexto("abcd")).toBe(26);
  });
});
