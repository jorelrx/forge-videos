import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { GraficoColunas } from "./grafico-colunas";

const series = [{ id: "ok", rotulo: "Concluído", cor: "var(--mark)" }, { id: "falha", rotulo: "Falhou", cor: "var(--mark-crit)" }];
const colunas = [
  { id: "2026-12-01", rotulo: "01/12", valores: { ok: 1, falha: 0 } },
  { id: "2026-12-02", rotulo: "02/12", valores: { ok: 2, falha: 1 } },
  { id: "2026-12-03", rotulo: "03/12", valores: { ok: null, falha: null } },
];

describe("GraficoColunas", () => {
  it("empilha as séries e não desenha valor ausente", () => {
    const { container } = render(<GraficoColunas series={series} colunas={colunas} rotulo="Vídeos por dia" unidade="vídeos"/>);
    expect(screen.getByRole("group", { name: "Vídeos por dia" })).toBeTruthy();
    expect(container.querySelectorAll("[data-coluna='2026-12-01'] [data-trecho]")).toHaveLength(1);
    expect(container.querySelectorAll("[data-coluna='2026-12-02'] [data-trecho]")).toHaveLength(2);
    expect(container.querySelectorAll("[data-coluna='2026-12-03'] [data-trecho]")).toHaveLength(0);
  });
  it("unidadeSingular vale só para total 1; sem ela a unidade não muda", () => {
    const rotuloDe = (c: Element, id: string) => c.querySelector(`[data-coluna='${id}'] [data-acerto]`)!.getAttribute("aria-label")!;
    const com = render(<GraficoColunas series={series} colunas={colunas} rotulo="r" unidade="vídeos" unidadeSingular="vídeo"/>);
    expect(rotuloDe(com.container, "2026-12-01")).toContain("1 vídeo.");
    expect(rotuloDe(com.container, "2026-12-01")).not.toContain("1 vídeos");
    expect(rotuloDe(com.container, "2026-12-02")).toContain("3 vídeos");
    fireEvent.focus(com.container.querySelector("[data-coluna='2026-12-01'] [data-acerto]")!);
    expect(screen.getByRole("tooltip").querySelector("strong")?.textContent).toBe("1 vídeo");
    com.unmount();
    const dois = [{ id: "d", rotulo: "d", valores: { ok: 2, falha: 0 } }];
    const dobro = render(<GraficoColunas series={series} colunas={dois} rotulo="r" unidade="vídeos" unidadeSingular="vídeo"/>);
    expect(rotuloDe(dobro.container, "d")).toContain("2 vídeos");
    dobro.unmount();
    const sem = render(<GraficoColunas series={series} colunas={colunas} rotulo="r" unidade="vídeos"/>);
    expect(rotuloDe(sem.container, "2026-12-01")).toContain("1 vídeos");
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
    const { container, rerender } = render(<GraficoColunas series={uma} colunas={[{ id: "a", rotulo: "a", valores: { v: 0 } }]} rotulo="r" unidade="views"/>);
    expect(container.innerHTML).not.toContain("NaN");
    rerender(<GraficoColunas series={uma} colunas={[]} rotulo="r" unidade="views"/>);
    expect(container.innerHTML).not.toContain("NaN");
  });
  it("93 colunas: largura nunca negativa e rótulos espaçados com primeiro e último", () => {
    const uma = [{ id: "v", rotulo: "Views", cor: "var(--mark)" }];
    const muitas = Array.from({ length: 93 }, (_, i) => ({ id: "d" + i, rotulo: "r" + i, valores: { v: i } }));
    const { container } = render(<GraficoColunas series={uma} colunas={muitas} rotulo="r" unidade="views"/>);
    expect(container.querySelectorAll("[data-trecho]")).toHaveLength(92);
    for (const r of container.querySelectorAll("[data-acerto]")) expect(Number(r.getAttribute("width"))).toBeGreaterThan(0);
    expect(container.innerHTML).not.toContain("NaN");
    const rotulos = [...container.querySelectorAll("[data-rotulo-x]")].map((e) => e.textContent);
    expect(rotulos.length).toBeLessThanOrEqual(10);
    expect(rotulos[0]).toBe("r0"); expect(rotulos.at(-1)).toBe("r92");
  });
  it("destaque escreve o texto", () => {
    const { container } = render(<GraficoColunas series={series} colunas={colunas} rotulo="r" unidade="vídeos" destaque={{ id: "2026-12-02", texto: "pico" }}/>);
    expect(container.querySelector("[data-destaque]")?.textContent).toBe("pico");
  });
  it("uma só marca com tabindex 0; cada coluna é img com rótulo e valor no aria-label; grade fora da árvore", () => {
    const { container } = render(<GraficoColunas series={series} colunas={colunas} rotulo="r" unidade="vídeos"/>);
    expect(container.querySelectorAll("[data-marca][tabindex='0']")).toHaveLength(1);
    const marca = container.querySelector("[data-coluna='2026-12-02'] [data-acerto]")!;
    expect(marca.getAttribute("role")).toBe("img");
    expect(marca.getAttribute("aria-label")).toContain("02/12");
    expect(marca.getAttribute("aria-label")).toContain("3 vídeos");
    expect(container.querySelector(".grafico-grade")!.getAttribute("aria-hidden")).toBe("true");
  });
  it("valor pequeno e não nulo ao lado de um grande ainda desenha ao menos 1 px", () => {
    const uma = [{ id: "v", rotulo: "Views", cor: "var(--mark)" }];
    const { container } = render(<GraficoColunas series={uma} rotulo="r" unidade="views"
      colunas={[{ id: "a", rotulo: "a", valores: { v: 3 } }, { id: "b", rotulo: "b", valores: { v: 5000 } }, { id: "c", rotulo: "c", valores: { v: 0 } }]}/>);
    expect(Number(container.querySelector("[data-coluna='a'] [data-trecho]")!.getAttribute("data-comprimento"))).toBeGreaterThanOrEqual(1);
    expect(Number(container.querySelector("[data-coluna='b'] [data-trecho]")!.getAttribute("data-comprimento"))).toBeGreaterThan(100);
    expect(container.querySelectorAll("[data-coluna='c'] [data-trecho]")).toHaveLength(0);
    expect(container.innerHTML).not.toContain("NaN");
  });
  it("pilha com trecho minúsculo no meio: ao menos 1 px e o topo fica na escala do total", () => {
    const tres = [{ id: "a", rotulo: "A", cor: "var(--mark)" }, { id: "b", rotulo: "B", cor: "var(--mark-crit)" }, { id: "c", rotulo: "C", cor: "var(--mark-neutral)" }];
    const { container } = render(<GraficoColunas series={tres} rotulo="r" unidade="u"
      colunas={[{ id: "x", rotulo: "x", valores: { a: 100, b: 0.1, c: 100 } }, { id: "y", rotulo: "y", valores: { a: 100, b: 0, c: 100.1 } }]}/>);
    expect(container.querySelectorAll("[data-coluna='x'] [data-trecho]")).toHaveLength(3);
    expect(Number(container.querySelector("[data-coluna='x'] [data-trecho='b']")!.getAttribute("data-comprimento"))).toBeGreaterThanOrEqual(1);
    const topo = (c: string) => Number(container.querySelector(`[data-coluna='${c}'] [data-trecho='c']`)!.getAttribute("data-fim"));
    expect(topo("x")).toBeCloseTo(topo("y"), 6);
  });
  it("foco itinerante: seta move o foco para a coluna vizinha e a dica mostra o valor dela; End vai à última", () => {
    const { container } = render(<GraficoColunas series={series} colunas={colunas} rotulo="r" unidade="vídeos"/>);
    const acertos = () => [...container.querySelectorAll<HTMLElement>("[data-acerto]")];
    acertos()[0].focus();
    expect(document.activeElement).toBe(acertos()[0]);
    fireEvent.keyDown(document.activeElement!, { key: "ArrowRight" });
    expect(document.activeElement).toBe(acertos()[1]);
    expect(screen.getByRole("tooltip").querySelector("strong")?.textContent).toBe("3 vídeos");
    fireEvent.keyDown(document.activeElement!, { key: "End" });
    expect(document.activeElement).toBe(acertos()[2]);
    expect(screen.getByRole("tooltip").querySelector("strong")?.textContent).toBe("Sem dado");
  });
});
