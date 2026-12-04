import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { GraficoFaixa, type LinhaFaixa } from "./grafico-faixa";

const p = (id: string, valor: number, falhou?: string) => ({ id, valor, titulo: "Vídeo " + id, falhou });
const linhas: LinhaFaixa[] = [
  { id: "padrao", nome: "Padrão", nota: "5 vídeos", pontos: [p("a", 3), p("b", 3), p("c", 5), p("d", 1), p("e", 2, "roteiro reprovado")] },
  { id: "gancho", nome: "Gancho inicial", pontos: [p("f", 3), p("g", 3)] },
  { id: "vazio", nome: "Comentários", pontos: [] },
];

describe("GraficoFaixa", () => {
  it("um ponto por vídeo, falha com marca própria", () => {
    const { container } = render(<GraficoFaixa linhas={linhas} rotulo="Rodadas por vídeo" unidade="rodadas"/>);
    expect(screen.getByRole("img", { name: "Rodadas por vídeo" })).toBeTruthy();
    expect(container.querySelectorAll("[data-ponto]")).toHaveLength(7);
    expect(container.querySelectorAll("[data-falhou]")).toHaveLength(1);
    expect(container.querySelectorAll("[data-linha]")).toHaveLength(3);
  });
  it("mediana só com 3 ou mais concluídos", () => {
    const { container } = render(<GraficoFaixa linhas={linhas} rotulo="r" unidade="rodadas"/>);
    expect(container.querySelector("[data-linha='padrao'] [data-mediana]")).toBeTruthy();
    expect(container.querySelector("[data-linha='gancho'] [data-mediana]")).toBeNull();
    expect(container.querySelector("[data-linha='vazio'] [data-mediana]")).toBeNull();
  });
  it("dica no foco com valor, título e motivo da falha", () => {
    const { container } = render(<GraficoFaixa linhas={linhas} rotulo="r" unidade="rodadas"/>);
    fireEvent.focus(container.querySelector("[data-ponto='e']")!);
    const dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("2 rodadas");
    expect(dica.textContent).toContain("Vídeo e");
    expect(dica.textContent).toContain("Falhou: roteiro reprovado");
  });
  it("linha de referência", () => {
    const { container } = render(<GraficoFaixa linhas={linhas} rotulo="r" unidade="views" referencia={{ valor: 16, rotulo: "Mediana do canal" }}/>);
    expect(container.querySelector("[data-referencia]")).toBeTruthy();
  });
  it("tudo zero e sem pontos: desenha sem NaN", () => {
    const { container } = render(<GraficoFaixa linhas={[{ id: "z", nome: "Zero", pontos: [p("a", 0)] }, { id: "v", nome: "Vazio", pontos: [] }]} rotulo="r" unidade="u"/>);
    expect(container.innerHTML).not.toContain("NaN");
    expect(container.querySelectorAll("[data-ponto]")).toHaveLength(1);
  });
  it("mais de 5 no mesmo valor vira uma marca com a contagem", () => {
    const muitos = Array.from({ length: 40 }, (_, i) => p("s" + i, 0));
    const { container } = render(<GraficoFaixa linhas={[{ id: "s", nome: "Shorts", pontos: muitos }]} rotulo="r" unidade="comentários"/>);
    const grupo = container.querySelector("[data-agrupado]")!;
    expect(grupo.getAttribute("data-agrupado")).toBe("40");
    expect(container.querySelectorAll("[data-ponto]")).toHaveLength(0);
    expect(grupo.getAttribute("tabindex")).toBe("0");
    fireEvent.focus(grupo);
    expect(screen.getByRole("tooltip").querySelector("strong")?.textContent).toBe("40 vídeos");
  });
  it("nome comprido é cortado e fica inteiro no title", () => {
    const nome = "Um fluxo de nome muito comprido criado pela Mente do canal";
    const { container } = render(<GraficoFaixa linhas={[{ id: "l", nome, pontos: [p("a", 1)] }]} rotulo="r" unidade="u"/>);
    const texto = container.querySelector(".grafico-linha-nome")!;
    expect(texto.querySelector("title")?.textContent).toBe(nome);
    expect(texto.textContent).toContain("…");
  });
  it("pilha de 5 pontos coincidentes cabe na altura da linha", () => {
    const cinco = Array.from({ length: 5 }, (_, i) => p("k" + i, 3));
    const { container } = render(<GraficoFaixa linhas={[{ id: "a", nome: "A", pontos: [p("z", 1)] }, { id: "b", nome: "B", pontos: cinco }]} rotulo="r" unidade="u"/>);
    const pontos = container.querySelectorAll("[data-linha='b'] [data-ponto]");
    expect(pontos).toHaveLength(5);
    // linha i ocupa de 18 + 60 i a 78 + 60 i (viewBox, y1 = 18)
    for (const ponto of pontos) {
      const cy = Number(ponto.querySelector(".grafico-marca")!.getAttribute("cy"));
      expect(cy - 6).toBeGreaterThanOrEqual(78);
      expect(cy + 6).toBeLessThanOrEqual(138);
    }
  });
  it("max é piso: valor acima dele fica dentro da área do gráfico", () => {
    const { container } = render(<GraficoFaixa linhas={[{ id: "a", nome: "A", pontos: [p("alto", 9)] }]} rotulo="r" unidade="u" max={2}/>);
    expect(container.innerHTML).not.toContain("NaN");
    const cx = Number(container.querySelector("[data-ponto='alto'] .grafico-marca")!.getAttribute("cx"));
    expect(cx).toBeGreaterThan(0);
    expect(cx).toBeLessThanOrEqual(640 - 16);
  });
  it("rótulo visível da referência, virado à esquerda quando estouraria", () => {
    const { container } = render(<GraficoFaixa linhas={linhas} rotulo="r" unidade="views" referencia={{ valor: 5, rotulo: "Mediana do canal" }}/>);
    const rotulo = container.querySelector(".grafico-referencia-rotulo")!;
    expect(rotulo.textContent).toBe("Mediana do canal · 5");
    expect(rotulo.getAttribute("text-anchor")).toBe("end");
  });
  it("largura do viewBox vem da medida do contêiner e cai em 640 sem ela", () => {
    const { container: sem } = render(<GraficoFaixa linhas={linhas} rotulo="r" unidade="u"/>);
    expect(sem.querySelector("svg")!.getAttribute("viewBox")!.startsWith("0 0 640 ")).toBe(true);

    class FalsoObservador { observe() {} disconnect() {} unobserve() {} }
    vi.stubGlobal("ResizeObserver", FalsoObservador);
    const desc = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientWidth");
    Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => 900 });
    try {
      const { container } = render(<GraficoFaixa linhas={linhas} rotulo="r" unidade="u"/>);
      expect(container.querySelector("svg")!.getAttribute("viewBox")!.startsWith("0 0 900 ")).toBe(true);
    } finally {
      vi.unstubAllGlobals();
      if (desc) Object.defineProperty(HTMLElement.prototype, "clientWidth", desc);
      else delete (HTMLElement.prototype as unknown as Record<string, unknown>).clientWidth;
    }
  });
});
