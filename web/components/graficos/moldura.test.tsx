import { describe, expect, it } from "vitest";
import { act, render, screen, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useDica } from "./dica";
import { PainelGrafico } from "./painel-grafico";
import { Indicador, Indicadores } from "./indicador";
import { Minigrafico } from "./minigrafico";

function Marcas({ n = 3 }: { n?: number }) {
  const { refRaiz, alvo, dica } = useDica();
  return <div className="grafico" ref={refRaiz}>
    <svg>{Array.from({ length: n }, (_, i) => (
      <circle key={i} data-testid={"marca" + i} r={5} {...alvo({ valor: `${i + 1} rodadas`, linhas: ["Vídeo " + "ABCDE"[i], "Concluído"] })}/>
    ))}</svg>{dica}
  </div>;
}
const marca = (i: number) => screen.getByTestId("marca" + i);
const tabindex0 = (c: HTMLElement) => c.querySelectorAll("[data-marca][tabindex='0']");
const forte = () => screen.getByRole("tooltip").querySelector("strong")?.textContent;

describe("useDica", () => {
  it("mostra no foco, com valor em destaque, e some ao sair", () => {
    render(<Marcas/>);
    expect(screen.queryByRole("tooltip")).toBeNull();
    fireEvent.focus(marca(0));
    const dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("1 rodadas");
    expect(dica.textContent).toContain("Vídeo A");
    fireEvent.blur(marca(0));
    expect(screen.queryByRole("tooltip")).toBeNull();
  });
  it("mostra com o ponteiro e leva o conteúdo ao aria-label, com role img", () => {
    render(<Marcas/>);
    expect(marca(0).getAttribute("aria-label")).toBe("1 rodadas. Vídeo A. Concluído");
    expect(marca(0).getAttribute("role")).toBe("img");
    expect(marca(0).hasAttribute("data-marca")).toBe(true);
    fireEvent.pointerEnter(marca(0));
    expect(screen.getByRole("tooltip")).toBeTruthy();
    fireEvent.pointerLeave(marca(0));
    expect(screen.queryByRole("tooltip")).toBeNull();
  });
  it("foco itinerante: só uma marca tem tabindex 0, a primeira", () => {
    const { container } = render(<Marcas/>);
    expect(tabindex0(container)).toHaveLength(1);
    expect(marca(0).getAttribute("tabindex")).toBe("0");
    expect(marca(1).getAttribute("tabindex")).toBe("-1");
    expect(marca(2).getAttribute("tabindex")).toBe("-1");
  });
  it("ArrowRight e ArrowDown avançam o foco real e a dica segue", () => {
    const { container } = render(<Marcas/>);
    act(() => marca(0).focus());
    fireEvent.keyDown(marca(0), { key: "ArrowRight" });
    expect(document.activeElement).toBe(marca(1));
    expect(forte()).toBe("2 rodadas");
    expect(marca(1).getAttribute("tabindex")).toBe("0");
    expect(tabindex0(container)).toHaveLength(1);
    fireEvent.keyDown(marca(1), { key: "ArrowDown" });
    expect(document.activeElement).toBe(marca(2));
    expect(forte()).toBe("3 rodadas");
  });
  it("ArrowLeft e ArrowUp voltam; Home e End vão às pontas", () => {
    render(<Marcas/>);
    act(() => marca(1).focus());
    fireEvent.keyDown(marca(1), { key: "ArrowLeft" });
    expect(document.activeElement).toBe(marca(0));
    act(() => marca(2).focus());
    fireEvent.keyDown(marca(2), { key: "ArrowUp" });
    expect(document.activeElement).toBe(marca(1));
    fireEvent.keyDown(marca(1), { key: "End" });
    expect(document.activeElement).toBe(marca(2));
    expect(forte()).toBe("3 rodadas");
    fireEvent.keyDown(marca(2), { key: "Home" });
    expect(document.activeElement).toBe(marca(0));
    expect(forte()).toBe("1 rodadas");
  });
  it("sem volta ao redor nas pontas e com preventDefault nas teclas tratadas", () => {
    render(<Marcas/>);
    act(() => marca(0).focus());
    fireEvent.keyDown(marca(0), { key: "ArrowLeft" });
    expect(document.activeElement).toBe(marca(0));
    act(() => marca(2).focus());
    fireEvent.keyDown(marca(2), { key: "ArrowRight" });
    expect(document.activeElement).toBe(marca(2));
    expect(fireEvent.keyDown(marca(2), { key: "ArrowLeft" })).toBe(false);
    expect(fireEvent.keyDown(marca(2), { key: "a" })).toBe(true);
  });
  it("com menos marcas depois de renderizar de novo, continua exatamente uma com tabindex 0", () => {
    const { container, rerender } = render(<Marcas n={5}/>);
    act(() => marca(4).focus());
    expect(marca(4).getAttribute("tabindex")).toBe("0");
    rerender(<Marcas n={2}/>);
    expect(tabindex0(container)).toHaveLength(1);
    expect(marca(1).getAttribute("tabindex")).toBe("0");
    rerender(<Marcas n={0}/>);
    expect(tabindex0(container)).toHaveLength(0);
  });
  it("Escape esconde a dica sem tirar o foco", () => {
    render(<Marcas/>);
    act(() => marca(1).focus());
    expect(screen.getByRole("tooltip")).toBeTruthy();
    fireEvent.keyDown(marca(1), { key: "Escape" });
    expect(screen.queryByRole("tooltip")).toBeNull();
    expect(document.activeElement).toBe(marca(1));
  });
  it("sair com o mouse esconde a dica, exceto na marca focada", () => {
    render(<Marcas/>);
    fireEvent.pointerEnter(marca(0));
    fireEvent.pointerLeave(marca(0));
    expect(screen.queryByRole("tooltip")).toBeNull();
    act(() => marca(1).focus());
    fireEvent.pointerEnter(marca(1));
    fireEvent.pointerLeave(marca(1));
    expect(screen.getByRole("tooltip")).toBeTruthy();
  });
});

describe("PainelGrafico", () => {
  it("título, legenda, fonte e data de leitura", () => {
    render(<PainelGrafico titulo="Rodadas" subtitulo="por vídeo" fonte="arquivos de revisão" lidoEm="2026-12-04T15:00:00Z"
      legenda={[{ rotulo: "Concluído", cor: "var(--mark)", forma: "ponto" }, { rotulo: "Falhou", cor: "var(--mark-crit)", forma: "anel" }]}>
      <p>corpo</p></PainelGrafico>);
    expect(screen.getByRole("region", { name: "Rodadas" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Rodadas" })).toBeTruthy();
    expect(screen.getByText("Concluído")).toBeTruthy();
    expect(screen.getByText(/Fonte: arquivos de revisão/)).toBeTruthy();
    expect(screen.getByText(/lido em 04\/12\/2026/)).toBeTruthy();
    expect(screen.getByText(/Fonte:/).textContent).not.toMatch(/\d{2}:\d{2}:\d{2}/);
    const titulo = screen.getByRole("heading", { name: "Rodadas" });
    const subtitulo = screen.getByText("por vídeo");
    expect(subtitulo.parentElement).toBe(titulo.parentElement);
    expect(subtitulo.parentElement?.querySelector(".legenda-grafico")).toBeNull();
    expect(screen.queryByRole("button", { name: "Ver como tabela" })).toBeNull();
  });
  it("alterna entre gráfico e tabela", async () => {
    render(<PainelGrafico titulo="T" fonte="f" tabela={<table><tbody><tr><td>linha</td></tr></tbody></table>}><p>desenho</p></PainelGrafico>);
    const botao = screen.getByRole("button", { name: "Ver como tabela" });
    expect(botao.getAttribute("aria-expanded")).toBe("false");
    await userEvent.click(botao);
    expect(screen.getByText("linha")).toBeTruthy();
    expect(screen.queryByText("desenho")).toBeNull();
    expect(screen.getByRole("button", { name: "Ver como gráfico" }).getAttribute("aria-expanded")).toBe("true");
  });
  it("estado vazio substitui o corpo e recarregando mantém o desenho", () => {
    const { rerender } = render(<PainelGrafico titulo="T" fonte="f" vazio="Nenhum vídeo com 7 dias fechados."><p>desenho</p></PainelGrafico>);
    expect(screen.getByText("Nenhum vídeo com 7 dias fechados.")).toBeTruthy();
    expect(screen.queryByText("desenho")).toBeNull();
    rerender(<PainelGrafico titulo="T" fonte="f" carregando><p>desenho</p></PainelGrafico>);
    expect(screen.getByText("desenho").closest("[aria-busy='true']")).toBeTruthy();
  });
});

describe("Indicador e Minigrafico", () => {
  it("valor, detalhe e variação com sentido", () => {
    render(<Indicadores><Indicador rotulo="Views" valor="43" detalhe="2,7× a mediana" variacao={{ texto: "+20%", sentido: "bom" }}/></Indicadores>);
    expect(screen.getByText("43").tagName).toBe("STRONG");
    expect(screen.getByText("2,7× a mediana")).toBeTruthy();
    expect(screen.getByText("+20%").getAttribute("data-sentido")).toBe("bom");
  });
  it("minigráfico só com 2 ou mais valores e sem NaN com série constante", () => {
    const { container, rerender } = render(<Minigrafico valores={[4]} rotulo="views"/>);
    expect(container.querySelector("svg")).toBeNull();
    rerender(<Minigrafico valores={[0, 0, 0]} rotulo="views"/>);
    expect(screen.getByRole("img", { name: "views" })).toBeTruthy();
    expect(container.querySelector("polyline")?.getAttribute("points")).not.toContain("NaN");
  });
  it("valor ausente quebra a linha em trechos; ponto isolado vira um ponto", () => {
    const { container } = render(<Minigrafico valores={[1, 2, null, 3, 4, null, 5]} rotulo="views"/>);
    expect(container.querySelectorAll("polyline")).toHaveLength(2);
    expect(container.querySelectorAll("circle")).toHaveLength(1);
    expect(container.innerHTML).not.toContain("NaN");
    // o buraco não vira zero: nenhum vértice cai no índice 2 nem no 5
    const largura = 96, folga = 2;
    const xDe = (i: number) => folga + (i * (largura - 2 * folga)) / 6;
    const xs = [...container.querySelectorAll("polyline")].flatMap((l) => l.getAttribute("points")!.split(" ").map((p) => Number(p.split(",")[0])));
    for (const i of [2, 5]) expect(xs.some((x) => Math.abs(x - xDe(i)) < 0.06)).toBe(false);
  });
  it("só valores isolados desenham pontos; tudo ausente não desenha nada", () => {
    const { container, rerender } = render(<Minigrafico valores={[1, null, 3]} rotulo="views"/>);
    expect(container.querySelectorAll("polyline")).toHaveLength(0);
    expect(container.querySelectorAll("circle")).toHaveLength(2);
    rerender(<Minigrafico valores={[null, null]} rotulo="views"/>);
    expect(container.querySelector("svg")).toBeNull();
  });
  it("minigráfico com negativos não sai da caixa e desenha a linha do zero", () => {
    const { container } = render(<Minigrafico valores={[-5, 3, null, -1, 8, 0]} rotulo="inscritos" largura={96} altura={28}/>);
    expect(container.innerHTML).not.toContain("NaN");
    const ys = [...container.querySelectorAll("polyline")].flatMap((l) => l.getAttribute("points")!.split(" ").map((p) => Number(p.split(",")[1])));
    ys.push(...[...container.querySelectorAll("circle")].map((c) => Number(c.getAttribute("cy"))));
    expect(ys.length).toBeGreaterThan(0);
    for (const y of ys) { expect(y).toBeGreaterThanOrEqual(0); expect(y).toBeLessThanOrEqual(28); }
    const zero = container.querySelector("[data-linha-zero]")!;
    expect(zero.getAttribute("stroke")).toBe("var(--axis)");
    expect(Number(zero.getAttribute("stroke-width"))).toBe(1);
    const yz = Number(zero.getAttribute("y1"));
    expect(yz).toBeGreaterThan(2); expect(yz).toBeLessThan(26);
    // -5 (mínimo) fica abaixo do zero, 8 (máximo) acima
    expect(Math.max(...ys)).toBeGreaterThan(yz);
    expect(Math.min(...ys)).toBeLessThan(yz);
  });
  it("minigráfico só com negativos ou constante negativa não gera NaN e não desenha zero sem cruzar", () => {
    const { container, rerender } = render(<Minigrafico valores={[-4, -4, -4]} rotulo="v"/>);
    expect(container.innerHTML).not.toContain("NaN");
    for (const l of container.querySelectorAll("polyline")) {
      for (const p of l.getAttribute("points")!.split(" ")) expect(Number(p.split(",")[1])).toBeLessThanOrEqual(28);
    }
    rerender(<Minigrafico valores={[1, 2, 3]} rotulo="v"/>);
    expect(container.querySelector("[data-linha-zero]")).toBeNull();
  });
  it("minigráfico mantém role img", () => {
    render(<Minigrafico valores={[1, 2]} rotulo="views"/>);
    expect(screen.getByRole("img", { name: "views" })).toBeTruthy();
  });
});
