import { expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { SerieDiaria } from "./leitura-insights";

const serie = [{ dia: "2026-11-24", views: 31, minutos: 20 }, { dia: "2026-11-26", views: 4, minutos: 3 }];

it("desenha uma coluna por dia do período, com dia sem registro vazio", () => {
  const { container } = render(<SerieDiaria serie={serie} inicio="2026-11-24" fim="2026-11-26"/>);
  expect(container.querySelectorAll("[data-coluna]")).toHaveLength(3);
  expect(container.querySelectorAll("[data-coluna='2026-11-25'] [data-trecho]")).toHaveLength(0);
  fireEvent.focus(container.querySelector("[data-coluna='2026-11-24'] [data-acerto]")!);
  expect(screen.getByRole("tooltip").querySelector("strong")?.textContent).toBe("31 views");
  expect(screen.getByRole("tooltip").textContent).toContain("24/11");
});
it("alterna para minutos e mantém a tabela de dados", () => {
  const { container } = render(<SerieDiaria serie={serie} inicio="2026-11-24" fim="2026-11-26"/>);
  fireEvent.click(screen.getByRole("button", { name: "Minutos assistidos" }));
  fireEvent.focus(container.querySelector("[data-coluna='2026-11-24'] [data-acerto]")!);
  expect(screen.getByRole("tooltip").querySelector("strong")?.textContent).toBe("20 min");
  expect(screen.getByText(/Dados por dia · 2 dias com registro/)).toBeTruthy();
});
it("período acima de 93 dias não desenha colunas e abre a tabela", () => {
  const { container } = render(<SerieDiaria serie={serie} inicio="2026-08-01" fim="2026-11-26"/>);
  expect(container.querySelectorAll("[data-coluna]")).toHaveLength(0);
  expect(container.querySelector("details")?.open).toBe(true);
});
it("a tabela de dados fica a 12 px do gráfico, por classe", () => {
  const { container } = render(<SerieDiaria serie={serie} inicio="2026-11-24" fim="2026-11-26"/>);
  expect(container.querySelector("details")?.classList.contains("serie-diaria-dados")).toBe(true);
});
it("o gráfico diário tem uma só parada de Tab", () => {
  const { container } = render(<SerieDiaria serie={serie} inicio="2026-11-24" fim="2026-11-26"/>);
  expect(container.querySelectorAll("[data-marca][tabindex='0']")).toHaveLength(1);
});
