import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { GraficoColunas } from "./grafico-colunas";

const series = [{ id: "ok", rotulo: "Concluído", cor: "var(--mark)" }, { id: "falha", rotulo: "Falhou", cor: "var(--mark-crit)" }];
const colunas = [
  { chave: "2026-12-01", rotulo: "01/12", valores: { ok: 1, falha: 0 } },
  { chave: "2026-12-02", rotulo: "02/12", valores: { ok: 2, falha: 1 } },
  { chave: "2026-12-03", rotulo: "03/12", valores: { ok: null, falha: null } },
];

describe("GraficoColunas", () => {
  it("empilha as séries e não desenha valor ausente", () => {
    const { container } = render(<GraficoColunas series={series} colunas={colunas} rotulo="Vídeos por dia" unidade="vídeos"/>);
    expect(screen.getByRole("img", { name: "Vídeos por dia" })).toBeTruthy();
    expect(container.querySelectorAll("[data-coluna='2026-12-01'] [data-trecho]")).toHaveLength(1);
    expect(container.querySelectorAll("[data-coluna='2026-12-02'] [data-trecho]")).toHaveLength(2);
    expect(container.querySelectorAll("[data-coluna='2026-12-03'] [data-trecho]")).toHaveLength(0);
  });
  it("dica com a soma e cada série; coluna sem dado diz isso", () => {
    const { container } = render(<GraficoColunas series={series} colunas={colunas} rotulo="r" unidade="vídeos"/>);
    fireEvent.focus(container.querySelector("[data-coluna='2026-12-02'] [data-acerto]")!);
    const dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("3 vídeos");
    expect(dica.textContent).toContain("02/12");
    expect(dica.textContent).toContain("Concluído: 2");
    expect(dica.textContent).toContain("Falhou: 1");
    fireEvent.focus(container.querySelector("[data-coluna='2026-12-03'] [data-acerto]")!);
    expect(screen.getByRole("tooltip").querySelector("strong")?.textContent).toBe("Sem dado");
  });
  it("coluna única, tudo zero e lista vazia não geram NaN", () => {
    const uma = [{ id: "v", rotulo: "Views", cor: "var(--mark)" }];
    const { container, rerender } = render(<GraficoColunas series={uma} colunas={[{ chave: "a", rotulo: "a", valores: { v: 0 } }]} rotulo="r" unidade="views"/>);
    expect(container.innerHTML).not.toContain("NaN");
    rerender(<GraficoColunas series={uma} colunas={[]} rotulo="r" unidade="views"/>);
    expect(container.innerHTML).not.toContain("NaN");
  });
  it("93 colunas: largura nunca negativa e rótulos espaçados com primeiro e último", () => {
    const uma = [{ id: "v", rotulo: "Views", cor: "var(--mark)" }];
    const muitas = Array.from({ length: 93 }, (_, i) => ({ chave: "d" + i, rotulo: "r" + i, valores: { v: i } }));
    const { container } = render(<GraficoColunas series={uma} colunas={muitas} rotulo="r" unidade="views"/>);
    expect(container.querySelectorAll("[data-trecho]")).toHaveLength(92);
    for (const r of container.querySelectorAll("[data-acerto]")) expect(Number(r.getAttribute("width"))).toBeGreaterThan(0);
    expect(container.innerHTML).not.toContain("NaN");
    const rotulos = [...container.querySelectorAll("[data-rotulo-x]")].map((e) => e.textContent);
    expect(rotulos.length).toBeLessThanOrEqual(10);
    expect(rotulos[0]).toBe("r0"); expect(rotulos.at(-1)).toBe("r92");
  });
  it("destaque escreve o texto", () => {
    const { container } = render(<GraficoColunas series={series} colunas={colunas} rotulo="r" unidade="vídeos" destaque={{ chave: "2026-12-02", texto: "pico" }}/>);
    expect(container.querySelector("[data-destaque]")?.textContent).toBe("pico");
  });
});
