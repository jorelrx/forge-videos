import { describe, expect, it } from "vitest";
import { ABAS, lerUrlMente } from "./mente-abas";

describe("lerUrlMente", () => {
  it.each([
    ["?aba=visao", { aba: "hoje", sessao: null, agenda: false, porque: null }],
    ["?aba=log&sessao=s9", { aba: "historico", sessao: "s9", agenda: false, porque: null }],
    ["?aba=calendario", { aba: "decisoes", sessao: null, agenda: true, porque: null }],
    ["?aba=experimentos&porque=r1", { aba: "experimentos", sessao: null, agenda: false, porque: "r1" }],
    ["?aba=xyz", { aba: null, sessao: null, agenda: false, porque: null }],
    ["", { aba: null, sessao: null, agenda: false, porque: null }],
    ["?aba=historico&sessao=s2", { aba: "historico", sessao: "s2", agenda: false, porque: null }],
  ])("%s", (busca, esperado) => expect(lerUrlMente(busca)).toEqual(esperado));

  it("ordem das abas", () => {
    expect(ABAS.map((a) => a.rotulo)).toEqual(["Hoje", "Decisões e agenda", "Experimentos", "Estudos", "Histórico"]);
  });
});
