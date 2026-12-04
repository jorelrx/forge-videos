import { describe, expect, it } from "vitest";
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
    expect(screen.getByRole("img", { name: "Tempo por etapa" })).toBeTruthy();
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
    expect([...container.querySelectorAll("[data-item]")].map((e) => e.getAttribute("data-item"))).toEqual(["fact", "story", "outros"]);
    expect(container.querySelector("[data-item='outros'] [data-valor]")?.textContent).toBe("23");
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
