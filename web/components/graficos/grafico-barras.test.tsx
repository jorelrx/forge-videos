import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { GraficoBarrasEmpilhadas } from "./grafico-barras-empilhadas";
import { GraficoBarrasOrdenadas } from "./grafico-barras-ordenadas";
import { larguraDeTexto } from "./eixos";

const series = [
  { id: "pesquisa", rotulo: "Pesquisa", cor: "var(--e-pesquisa)" },
  { id: "roteiro", rotulo: "Roteiro e plano", cor: "var(--e-roteiro)" },
  { id: "audio", rotulo: "Áudio", cor: "var(--e-audio)" },
];
const linhas = [
  { id: "padrao", nome: "Padrão", nota: "7 vídeos", valores: { pesquisa: 2, roteiro: 8, audio: 30 } },
  { id: "coment", nome: "Comentários", valores: { pesquisa: 1, roteiro: null, audio: 0 } },
];

describe("GraficoBarrasEmpilhadas", () => {
  it("um trecho por série com valor, na ordem das séries", () => {
    const { container } = render(<GraficoBarrasEmpilhadas series={series} linhas={linhas} rotulo="Tempo por etapa" unidade="min"/>);
    expect(screen.getByRole("group", { name: "Tempo por etapa" })).toBeTruthy();
    const padrao = [...container.querySelectorAll("[data-linha='padrao'] [data-trecho]")].map((e) => e.getAttribute("data-trecho"));
    expect(padrao).toEqual(["pesquisa", "roteiro", "audio"]);
    expect(container.querySelectorAll("[data-linha='coment'] [data-trecho]")).toHaveLength(1);
    expect(container.querySelector("[data-total]")).toBeNull();
  });
  it("dica com valor, série e parcela da linha", () => {
    const { container } = render(<GraficoBarrasEmpilhadas series={series} linhas={linhas} rotulo="r" unidade="min"/>);
    fireEvent.focus(container.querySelector("[data-linha='padrao'] [data-trecho='audio']")!);
    const dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("30 min");
    expect(dica.textContent).toContain("Áudio");
    expect(dica.textContent).toContain("75% do total da linha");
  });
  it("comTotal escreve a soma; linha toda nula não quebra", () => {
    const { container } = render(<GraficoBarrasEmpilhadas series={series} comTotal rotulo="r" unidade="min"
      linhas={[...linhas, { id: "nada", nome: "Sem dado", valores: { pesquisa: null, roteiro: null, audio: null } }]}/>);
    expect(container.querySelector("[data-linha='padrao'] [data-total]")?.textContent).toBe("40 min");
    expect(container.querySelectorAll("[data-linha='nada'] [data-trecho]")).toHaveLength(0);
    expect(container.innerHTML).not.toContain("NaN");
  });
});

describe("GraficoBarrasEmpilhadas, acessibilidade", () => {
  it("uma só marca com tabindex 0; cada trecho é img com o nome inteiro da linha", () => {
    const nome = "Um fluxo de nome muito comprido criado pela Mente do canal";
    const { container } = render(<GraficoBarrasEmpilhadas series={series} rotulo="r" unidade="min"
      linhas={[{ id: "l", nome, valores: { pesquisa: 2, roteiro: 8, audio: 30 } }]}/>);
    expect(container.querySelectorAll("[data-marca][tabindex='0']")).toHaveLength(1);
    const trecho = container.querySelector("[data-trecho='audio']")!;
    expect(trecho.getAttribute("role")).toBe("img");
    expect(trecho.getAttribute("aria-label")).toContain(nome);
    expect(container.querySelector(".grafico-grade")!.getAttribute("aria-hidden")).toBe("true");
  });
});

describe("GraficoBarrasEmpilhadas, valores minúsculos", () => {
  const num = (e: Element | null, a: string) => Number(e!.getAttribute(a));
  it("trecho minúsculo no meio tem ao menos 1 px e o fim da barra continua na escala do total", () => {
    const { container: com } = render(<GraficoBarrasEmpilhadas series={series} rotulo="r" unidade="u"
      linhas={[{ id: "l", nome: "L", valores: { pesquisa: 100, roteiro: 0.1, audio: 100 } }]}/>);
    expect(com.querySelectorAll("[data-trecho]")).toHaveLength(3);
    expect(num(com.querySelector("[data-trecho='roteiro']"), "data-comprimento")).toBeGreaterThanOrEqual(1);
    for (const t of com.querySelectorAll("[data-trecho]")) expect(num(t, "data-comprimento")).toBeGreaterThan(0);
    const { container: sem } = render(<GraficoBarrasEmpilhadas series={series} rotulo="r" unidade="u"
      linhas={[{ id: "l", nome: "L", valores: { pesquisa: 100, roteiro: 0, audio: 100.1 } }]}/>);
    expect(num(com.querySelector("[data-trecho='audio']"), "data-fim")).toBeCloseTo(num(sem.querySelector("[data-trecho='audio']"), "data-fim"), 6);
  });
  it("trecho de 3 px ou mais mantém a folga de 2 px; abaixo disso não tem folga", () => {
    const { container } = render(<GraficoBarrasEmpilhadas series={series} rotulo="r" unidade="u"
      linhas={[{ id: "l", nome: "L", valores: { pesquisa: 100, roteiro: 50, audio: 0.2 } }]}/>);
    const fimAnterior = num(container.querySelector("[data-trecho='pesquisa']"), "data-fim");
    const roteiro = container.querySelector("[data-trecho='roteiro']")!;
    expect(num(roteiro, "data-fim") - num(roteiro, "data-comprimento")).toBeCloseTo(fimAnterior + 2, 6);
    const audio = container.querySelector("[data-trecho='audio']")!;
    expect(num(audio, "data-comprimento")).toBeGreaterThanOrEqual(1);
  });
  it("barra de total abaixo de 1 px acaba em 1 px; valor 0 ou nulo não desenha marca", () => {
    const { container } = render(<GraficoBarrasEmpilhadas series={series} rotulo="r" unidade="u"
      linhas={[{ id: "a", nome: "A", valores: { pesquisa: 1000000, roteiro: 0, audio: null } }, { id: "b", nome: "B", valores: { pesquisa: 0.0001, roteiro: 0, audio: null } }]}/>);
    expect(container.querySelectorAll("[data-linha='a'] [data-trecho]")).toHaveLength(1);
    expect(num(container.querySelector("[data-linha='b'] [data-trecho='pesquisa']"), "data-comprimento")).toBe(1);
    expect(container.innerHTML).not.toContain("NaN");
  });
});

describe("GraficoBarrasEmpilhadas, texto da ponta", () => {
  it("o total com unidade não sai do SVG", () => {
    const { container } = render(<GraficoBarrasEmpilhadas series={series} comTotal rotulo="r" unidade="min"
      linhas={[{ id: "g", nome: "Grande", valores: { pesquisa: 100000, roteiro: 23500, audio: 0 } }]}/>);
    const t = container.querySelector("[data-total]")!;
    expect(t.textContent).toBe("123,5 mil min");
    const fim = Number(t.getAttribute("x")) + larguraDeTexto(t.textContent ?? "");
    expect(fim).toBeLessThanOrEqual(Number(container.querySelector("svg")!.getAttribute("width")));
  });
});

describe("GraficoBarrasOrdenadas", () => {
  const itens = [
    { id: "story", rotulo: "story", valor: 25 }, { id: "fact", rotulo: "fact_check", valor: 53 }, { id: "ret", rotulo: "retention", valor: 23 },
  ];
  it("ordena da maior para a menor e escreve o valor", () => {
    const { container } = render(<GraficoBarrasOrdenadas itens={itens} rotulo="Notas por dimensão" unidade="notas"/>);
    expect([...container.querySelectorAll("[data-item]")].map((e) => e.getAttribute("data-item"))).toEqual(["fact", "story", "ret"]);
    expect([...container.querySelectorAll("[data-valor]")].map((e) => e.textContent)).toEqual(["53", "25", "23"]);
  });
  it("dica com valor, rótulo e detalhe", () => {
    const { container } = render(<GraficoBarrasOrdenadas itens={[{ id: "fact", rotulo: "Checagem de fatos", valor: 53, detalhe: "41% das notas" }]} rotulo="r" unidade="notas"/>);
    fireEvent.focus(container.querySelector("[data-item='fact']")!);
    const dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("53 notas");
    expect(dica.textContent).toContain("Checagem de fatos");
    expect(dica.textContent).toContain("41% das notas");
  });
  it("além do limite, o resto vira Outros com a soma", () => {
    const { container } = render(<GraficoBarrasOrdenadas itens={itens} limite={2} rotulo="r" unidade="notas"/>);
    expect([...container.querySelectorAll("[data-item]")].map((e) => e.getAttribute("data-item"))).toEqual(["fact", "story", "__outros"]);
    expect(container.querySelector("[data-item='__outros'] [data-valor]")?.textContent).toBe("23");
  });
  it("um item real com id outros não colide com o Outros dobrado", () => {
    const com = [{ id: "outros", rotulo: "Outros reais", valor: 90 }, ...itens];
    const { container } = render(<GraficoBarrasOrdenadas itens={com} limite={2} rotulo="r" unidade="notas"/>);
    const ids = [...container.querySelectorAll("[data-item]")].map((e) => e.getAttribute("data-item"));
    expect(ids).toEqual(["outros", "fact", "__outros"]);
    expect(new Set(ids).size).toBe(3);
  });
  it("marca com role img, nome inteiro no aria-label e uma só com tabindex 0", () => {
    const { container } = render(<GraficoBarrasOrdenadas itens={itens} rotulo="Notas" unidade="notas"/>);
    expect(screen.getByRole("group", { name: "Notas" })).toBeTruthy();
    const item = container.querySelector("[data-item='fact']")!;
    expect(item.getAttribute("role")).toBe("img");
    expect(item.getAttribute("aria-label")).toContain("fact_check");
    expect(container.querySelectorAll("[data-marca][tabindex='0']")).toHaveLength(1);
  });
  it("em coluna estreita o corte do nome nunca passa do que a coluna comporta, e o nome inteiro fica no title e no aria-label", () => {
    class FalsoObservador { observe() {} disconnect() {} unobserve() {} }
    vi.stubGlobal("ResizeObserver", FalsoObservador);
    const desc = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientWidth");
    Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => 320 });
    try {
      const nome = "Origem de tráfego com nome de quarenta c";
      expect(nome).toHaveLength(40);
      const { container } = render(<GraficoBarrasOrdenadas itens={[{ id: "a", rotulo: nome, valor: 5 }]} rotulo="r" unidade="u"/>);
      expect(container.querySelector("svg")!.getAttribute("width")).toBe("320");
      const texto = container.querySelector(".grafico-linha-nome")!;
      const desenhado = [...texto.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join("");
      expect(desenhado.length).toBeLessThan(24);
      expect(desenhado.length).toBeLessThanOrEqual(Math.floor((Math.min(180, Math.round(320 * 0.36)) - 12) / 7));
      expect(desenhado).toContain("…");
      expect(texto.querySelector("title")?.textContent).toBe(nome);
      expect(container.querySelector("[data-item='a']")!.getAttribute("aria-label")).toContain(nome);
    } finally {
      vi.unstubAllGlobals();
      if (desc) Object.defineProperty(HTMLElement.prototype, "clientWidth", desc);
      else delete (HTMLElement.prototype as unknown as Record<string, unknown>).clientWidth;
    }
  });
  it("o valor da ponta não sai do SVG (formatador padrão e personalizado)", () => {
    const { container, rerender } = render(<GraficoBarrasOrdenadas itens={[{ id: "a", rotulo: "A", valor: 123500 }]} rotulo="r" unidade="u"/>);
    const svg = container.querySelector("svg")!;
    const fim = () => {
      const t = container.querySelector("[data-valor]")!;
      return Number(t.getAttribute("x")) + larguraDeTexto(t.textContent ?? "");
    };
    expect(container.querySelector("[data-valor]")?.textContent).toBe("123,5 mil");
    expect(fim()).toBeLessThanOrEqual(Number(svg.getAttribute("width")));
    rerender(<GraficoBarrasOrdenadas itens={[{ id: "a", rotulo: "A", valor: 5 }]} formatar={() => "12345678901234567890"} rotulo="r" unidade="u"/>);
    expect(fim()).toBeLessThanOrEqual(Number(svg.getAttribute("width")));
  });
  it("lista vazia e tudo zero não geram NaN; rótulo comprido tem title", () => {
    const nome = "Origem de tráfego com um nome bem mais comprido que a coluna";
    const { container, rerender } = render(<GraficoBarrasOrdenadas itens={[]} rotulo="r" unidade="u"/>);
    expect(container.innerHTML).not.toContain("NaN");
    rerender(<GraficoBarrasOrdenadas itens={[{ id: "a", rotulo: nome, valor: 0 }]} rotulo="r" unidade="u"/>);
    expect(container.innerHTML).not.toContain("NaN");
    expect([...container.querySelectorAll("title")].some((t) => t.textContent === nome)).toBe(true);
  });
});
