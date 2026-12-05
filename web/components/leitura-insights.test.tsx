import { expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { SerieDiaria } from "./leitura-insights";

const serie = [{ dia: "2026-11-24", views: 31, minutos: 20 }, { dia: "2026-11-26", views: 4, minutos: 3 }];
const completa = [
  { dia: "2026-11-24", views: 31, minutos: 20, views_engajadas: 25, curtidas: -1, comentarios: 2, inscritos_ganhos: 5, inscritos_perdidos: 7 },
  { dia: "2026-11-25", views: 4, minutos: 3, views_engajadas: 3, curtidas: 1, comentarios: 0, inscritos_ganhos: 1, inscritos_perdidos: 0 },
];
const nomesDosBotoes = (c: HTMLElement) => [...c.querySelectorAll("button[aria-pressed]")].map((b) => b.textContent);

it("desenha uma coluna por dia do período, com dia sem registro vazio", () => {
  const { container } = render(<SerieDiaria serie={serie} inicio="2026-11-24" fim="2026-11-26"/>);
  expect(container.querySelectorAll("[data-coluna]")).toHaveLength(3);
  expect(container.querySelectorAll("[data-coluna='2026-11-25'] [data-trecho]")).toHaveLength(0);
  fireEvent.focus(container.querySelector("[data-coluna='2026-11-24'] [data-acerto]")!);
  expect(screen.getByRole("tooltip").querySelector("strong")?.textContent).toBe("31 views");
  expect(screen.getByRole("tooltip").textContent).toContain("24/11");
});
it("alterna para minutos e a tabela gêmea tem as colunas da métrica escolhida", () => {
  const { container } = render(<SerieDiaria serie={serie} inicio="2026-11-24" fim="2026-11-26"/>);
  fireEvent.click(screen.getByRole("button", { name: "Minutos assistidos" }));
  fireEvent.focus(container.querySelector("[data-coluna='2026-11-24'] [data-acerto]")!);
  expect(screen.getByRole("tooltip").querySelector("strong")?.textContent).toBe("20 min");
  fireEvent.click(screen.getByRole("button", { name: "Ver como tabela" }));
  expect(screen.getAllByRole("columnheader").map((c) => c.textContent)).toEqual(["Dia", "Minutos assistidos"]);
  expect(screen.getAllByRole("row")).toHaveLength(3);
});
it("período acima de 93 dias não desenha colunas e mostra a tabela", () => {
  const { container } = render(<SerieDiaria serie={serie} inicio="2026-08-01" fim="2026-11-26"/>);
  expect(container.querySelectorAll("[data-coluna]")).toHaveLength(0);
  expect(screen.getByRole("columnheader", { name: "Visualizações" })).toBeTruthy();
});
it("o gráfico diário tem uma só parada de Tab", () => {
  const { container } = render(<SerieDiaria serie={serie} inicio="2026-11-24" fim="2026-11-26"/>);
  expect(container.querySelectorAll("[data-marca][tabindex='0']")).toHaveLength(1);
});
it("o seletor lista só as métricas presentes no relatório", () => {
  const { container, unmount } = render(<SerieDiaria serie={serie} inicio="2026-11-24" fim="2026-11-26"/>);
  expect(nomesDosBotoes(container)).toEqual(["Visualizações", "Minutos assistidos"]);
  unmount();
  const novo = render(<SerieDiaria serie={completa} inicio="2026-11-24" fim="2026-11-26"/>);
  expect(nomesDosBotoes(novo.container)).toEqual(
    ["Visualizações", "Visualizações engajadas", "Minutos assistidos", "Inscritos líquidos", "Comentários", "Curtidas"]);
});
it("inscritos líquidos = ganhos - perdidos por dia, e o negativo desce da linha do zero", () => {
  const { container } = render(<SerieDiaria serie={completa} inicio="2026-11-24" fim="2026-11-25"/>);
  fireEvent.click(screen.getByRole("button", { name: "Inscritos líquidos" }));
  expect(container.querySelector("[data-coluna='2026-11-24'] [data-sinal='negativo']")).not.toBeNull();
  expect(container.querySelector("[data-coluna='2026-11-25'] [data-sinal='positivo']")).not.toBeNull();
  fireEvent.focus(container.querySelector("[data-coluna='2026-11-24'] [data-acerto]")!);
  expect(screen.getByRole("tooltip").querySelector("strong")?.textContent).toContain("-2");
});
it("período que contém 16/11/2026 marca a coluna; fora dele, não", () => {
  const dentro = render(<SerieDiaria serie={[{ dia: "2026-11-16", views: 10, minutos: 1 }]} inicio="2026-11-14" fim="2026-11-18"/>);
  expect(dentro.container.querySelector("[data-coluna='2026-11-16'] [data-destaque]")?.textContent).toBe("Contagem de views mudou");
  dentro.unmount();
  const fora = render(<SerieDiaria serie={serie} inicio="2026-11-24" fim="2026-11-26"/>);
  expect(fora.container.querySelector("[data-destaque]")).toBeNull();
});
it("a marca de 16/11/2026 só vai às métricas afetadas pela contagem (views e minutos)", () => {
  const dia = [{ dia: "2026-11-16", views: 10, minutos: 1, views_engajadas: 5, comentarios: 2, curtidas: 1, inscritos_ganhos: 1, inscritos_perdidos: 0 }];
  const { container } = render(<SerieDiaria serie={dia} inicio="2026-11-14" fim="2026-11-18"/>);
  fireEvent.click(screen.getByRole("button", { name: "Minutos assistidos" }));
  expect(container.querySelector("[data-destaque]")).not.toBeNull();
  for (const nome of ["Comentários", "Curtidas", "Inscritos líquidos", "Visualizações engajadas"]) {
    fireEvent.click(screen.getByRole("button", { name: nome }));
    expect(container.querySelector("[data-destaque]")).toBeNull();
  }
});
