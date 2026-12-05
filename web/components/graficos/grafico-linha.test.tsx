import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { GraficoLinha } from "./grafico-linha";
import { larguraDeTexto } from "./eixos";

const pct = (v: number) => Math.round(v * 100) + "%";
const seg = (x: number) => Math.round(x * 700) + " s";
const curva = { id: "video", rotulo: "Este vídeo", cor: "var(--mark)", area: true,
  pontos: [{ x: 0.01, y: 1 }, { x: 0.02, y: 0.55 }, { x: 0.03, y: 0.48 }, { x: 0.04, y: 0.42 }] };
const canal = { id: "canal", rotulo: "Mediana do canal", cor: "var(--mark-neutral)",
  pontos: [{ x: 0.01, y: 0.9 }, { x: 0.02, y: 0.6 }, { x: 0.03, y: 0.5 }, { x: 0.04, y: 0.45 }] };

describe("GraficoLinha", () => {
  it("linha, área, marcador e faixas", () => {
    const { container } = render(<GraficoLinha series={[curva, canal]} rotulo="Retenção" dominioX={[0, 1]} formatarX={seg} formatarY={pct}
      marcadores={[{ x: 30 / 700, rotulo: "39% aos 30 s", detalhe: "fim do Gancho" }]}
      faixas={[{ de: 0, ate: 0.05, rotulo: "Gancho" }, { de: 0.05, ate: 0.14, rotulo: "Estake" }]}/>);
    expect(screen.getByRole("group", { name: "Retenção" })).toBeTruthy();
    expect(container.querySelector("[data-serie='video']")).toBeTruthy();
    expect(container.querySelector("[data-area='video']")).toBeTruthy();
    expect(container.querySelector("[data-area='canal']")).toBeNull();
    expect(container.querySelectorAll("[data-faixa]")).toHaveLength(2);
    expect(container.querySelector("[data-marcador]")).toBeTruthy();
    expect(container.textContent).toContain("39% aos 30 s");
    expect(container.textContent).toContain("Gancho");
  });
  it("uma série: valor é o Y e a linha é o X, como antes", () => {
    const { container } = render(<GraficoLinha series={[curva]} rotulo="r" dominioX={[0, 1]} formatarX={seg} formatarY={pct}/>);
    const plano = container.querySelector("[data-plano]")!;
    fireEvent.focus(plano);
    let dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("100%");
    expect([...dica.querySelectorAll("span")].map((e) => e.textContent)).toEqual(["7 s"]);
    fireEvent.keyDown(plano, { key: "ArrowRight" });
    dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("55%");
    expect(container.querySelector("[data-mira]")).toBeTruthy();
    fireEvent.keyDown(plano, { key: "ArrowLeft" }); fireEvent.keyDown(plano, { key: "ArrowLeft" });
    expect(screen.getByRole("tooltip").querySelector("strong")?.textContent).toBe("100%");
  });
  it("duas séries: o valor da dica é o X e há uma linha por série, na ordem das séries", () => {
    const { container } = render(<GraficoLinha series={[curva, canal]} rotulo="r" dominioX={[0, 1]} formatarX={seg} formatarY={pct}/>);
    const plano = container.querySelector("[data-plano]")!;
    fireEvent.focus(plano);
    let dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("7 s");
    expect([...dica.querySelectorAll("span")].map((e) => e.textContent)).toEqual(["Este vídeo: 100%", "Mediana do canal: 90%"]);
    fireEvent.keyDown(plano, { key: "ArrowRight" });
    dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("14 s");
    expect([...dica.querySelectorAll("span")].map((e) => e.textContent)).toEqual(["Este vídeo: 55%", "Mediana do canal: 60%"]);
    expect(container.querySelectorAll(".grafico-mira-ponto")).toHaveLength(2);
  });
  it("a mira percorre a união dos X; série sem valor no X fica fora da dica", () => {
    const a = { id: "a", rotulo: "A", cor: "var(--mark)", pontos: [{ x: 0.1, y: 1 }, { x: 0.3, y: 3 }] };
    const b = { id: "b", rotulo: "B", cor: "var(--mark-neutral)", pontos: [{ x: 0.2, y: 2 }, { x: 0.3, y: 4 }, { x: 0.4, y: null }, { x: 0.5, y: 5 }] };
    const { container } = render(<GraficoLinha series={[a, b]} rotulo="r" dominioX={[0, 1]} formatarX={(x) => "x" + x} formatarY={(y) => "y" + y}/>);
    const plano = container.querySelector("[data-plano]")!;
    fireEvent.focus(plano);
    const lido = () => {
      const d = screen.getByRole("tooltip");
      return [d.querySelector("strong")?.textContent, ...[...d.querySelectorAll("span")].map((e) => e.textContent)];
    };
    expect(lido()).toEqual(["x0.1", "A: y1"]);
    fireEvent.keyDown(plano, { key: "ArrowRight" });
    expect(lido()).toEqual(["x0.2", "B: y2"]);
    fireEvent.keyDown(plano, { key: "ArrowRight" });
    expect(lido()).toEqual(["x0.3", "A: y3", "B: y4"]);
    fireEvent.keyDown(plano, { key: "ArrowRight" });
    expect(lido()).toEqual(["x0.5", "B: y5"]);
    fireEvent.keyDown(plano, { key: "ArrowRight" });
    expect(lido()).toEqual(["x0.5", "B: y5"]);
    fireEvent.keyDown(plano, { key: "Home" });
    expect(lido()[0]).toBe("x0.1");
    fireEvent.keyDown(plano, { key: "End" });
    expect(lido()[0]).toBe("x0.5");
  });
  it("região viva com o texto da mira, vazia sem mira; Escape esconde dica e mira", () => {
    const { container } = render(<GraficoLinha series={[curva, canal]} rotulo="r" dominioX={[0, 1]} formatarX={seg} formatarY={pct}/>);
    const viva = container.querySelector("[aria-live='polite']")!;
    expect(viva.classList.contains("sr-only")).toBe(true);
    expect(viva.textContent).toBe("");
    const plano = container.querySelector("[data-plano]")!;
    fireEvent.focus(plano);
    expect(viva.textContent).toBe("7 s. Este vídeo: 100%. Mediana do canal: 90%");
    fireEvent.keyDown(plano, { key: "Escape" });
    expect(screen.queryByRole("tooltip")).toBeNull();
    expect(container.querySelector("[data-mira]")).toBeNull();
    expect(viva.textContent).toBe("");
  });
  it("sem posição (depois de Escape), ArrowRight e Home vão ao primeiro ponto; ArrowLeft e End ao último", () => {
    const { container } = render(<GraficoLinha series={[curva]} rotulo="r" dominioX={[0, 1]} formatarX={seg} formatarY={pct}/>);
    const plano = container.querySelector("[data-plano]")!;
    const valor = () => screen.getByRole("tooltip").querySelector("strong")?.textContent;
    fireEvent.focus(plano);
    fireEvent.keyDown(plano, { key: "ArrowRight" });
    fireEvent.keyDown(plano, { key: "Escape" });
    fireEvent.keyDown(plano, { key: "ArrowRight" });
    expect(valor()).toBe("100%");
    fireEvent.keyDown(plano, { key: "Escape" });
    fireEvent.keyDown(plano, { key: "Home" });
    expect(valor()).toBe("100%");
    fireEvent.keyDown(plano, { key: "Escape" });
    fireEvent.keyDown(plano, { key: "ArrowLeft" });
    expect(valor()).toBe("42%");
    fireEvent.keyDown(plano, { key: "Escape" });
    fireEvent.keyDown(plano, { key: "End" });
    expect(valor()).toBe("42%");
  });
  it("o plano é a única parada de Tab, com role img; a grade fica fora da árvore", () => {
    const { container } = render(<GraficoLinha series={[curva]} rotulo="r" dominioX={[0, 1]} formatarX={seg} formatarY={pct}/>);
    const plano = container.querySelector("[data-plano]")!;
    expect(plano.getAttribute("role")).toBe("img");
    expect(plano.getAttribute("tabindex")).toBe("0");
    expect(container.querySelectorAll("[tabindex='0']")).toHaveLength(1);
    expect(container.querySelector(".grafico-grade")!.getAttribute("aria-hidden")).toBe("true");
  });
  it("marcador fora do domínio de X não é desenhado; faixa é recortada ao domínio", () => {
    const { container } = render(<GraficoLinha series={[curva]} rotulo="r" dominioX={[0.2, 0.6]} formatarX={seg} formatarY={pct}
      marcadores={[{ x: 0.1, rotulo: "antes" }, { x: 0.3, rotulo: "dentro" }, { x: 0.9, rotulo: "depois" }]}
      faixas={[{ de: 0, ate: 0.1, rotulo: "fora" }, { de: 0.1, ate: 0.4, rotulo: "metade" }, { de: 0.5, ate: 0.9, rotulo: "resto" }, { de: 0.7, ate: 0.9, rotulo: "fora2" }]}/>);
    expect(container.querySelectorAll("[data-marcador]")).toHaveLength(1);
    expect(container.textContent).toContain("dentro");
    expect(container.textContent).not.toContain("antes");
    expect(container.textContent).not.toContain("depois");
    const faixas = [...container.querySelectorAll("[data-faixa]")];
    expect(faixas).toHaveLength(2);
    const plano = container.querySelector("[data-plano]")!;
    const x0 = Number(plano.getAttribute("x"));
    const x1 = x0 + Number(plano.getAttribute("width"));
    expect(Number(faixas[0].getAttribute("x"))).toBeCloseTo(x0, 6);
    for (const f of faixas) expect(Number(f.getAttribute("x")) + Number(f.getAttribute("width"))).toBeLessThanOrEqual(x1 + 1e-6);
    expect(container.textContent).not.toContain("fora");
  });
  it("valor ausente quebra a linha em dois trechos", () => {
    const comLacuna = { ...curva, area: false, pontos: [{ x: 0.1, y: 0.5 }, { x: 0.2, y: 0.4 }, { x: 0.3, y: null }, { x: 0.4, y: 0.3 }, { x: 0.5, y: 0.2 }] };
    const { container } = render(<GraficoLinha series={[comLacuna]} rotulo="r" dominioX={[0, 1]} formatarX={seg} formatarY={pct}/>);
    const d = container.querySelector("[data-serie='video']")!.getAttribute("d")!;
    expect(d.match(/M/g)).toHaveLength(2);
    expect(d).not.toContain("NaN");
  });
  it("um ponto só, tudo zero e série vazia não geram NaN", () => {
    const um = { ...curva, area: false, pontos: [{ x: 0.5, y: 0.3 }] };
    const { container, rerender } = render(<GraficoLinha series={[um]} rotulo="r" dominioX={[0, 1]} formatarX={seg} formatarY={pct}/>);
    expect(container.querySelector("[data-ponto-unico='video']")).toBeTruthy();
    rerender(<GraficoLinha series={[{ ...curva, pontos: [{ x: 0, y: 0 }, { x: 1, y: 0 }] }]} rotulo="r" dominioX={[0, 1]} formatarX={seg} formatarY={pct}/>);
    expect(container.innerHTML).not.toContain("NaN");
    rerender(<GraficoLinha series={[{ ...curva, pontos: [] }]} rotulo="r" dominioX={[0, 0]} formatarX={seg} formatarY={pct}/>);
    expect(container.innerHTML).not.toContain("NaN");
  });
  it("rótulos do eixo X não se sobrepõem em 240 px e o último está presente", () => {
    class FalsoObservador { observe() {} disconnect() {} unobserve() {} }
    vi.stubGlobal("ResizeObserver", FalsoObservador);
    const desc = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientWidth");
    Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => 240 });
    try {
      const longo = (x: number) => `${Math.round(x * 100)}/12/2026`;
      const pontos = Array.from({ length: 11 }, (_, i) => ({ x: i / 10, y: 0.5 }));
      const serie = { id: "s", rotulo: "S", cor: "var(--mark)", pontos };
      for (const marcasX of [undefined, [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1]]) {
        const { container, unmount } = render(<GraficoLinha series={[serie]} rotulo="r" dominioX={[0, 1]} formatarX={longo} formatarY={pct} marcasX={marcasX}/>);
        expect(container.querySelector("svg")!.getAttribute("width")).toBe("240");
        const rot = [...container.querySelectorAll("[data-rotulo-x]")];
        expect(rot[0].textContent).toBe("0/12/2026");
        expect(rot.at(-1)!.textContent).toBe("100/12/2026");
        const caixas = rot.map((t) => {
          const x = Number(t.getAttribute("x"));
          const w = larguraDeTexto(t.textContent ?? "", "referencia");
          const a = t.getAttribute("text-anchor");
          return a === "end" ? [x - w, x] : a === "start" ? [x, x + w] : [x - w / 2, x + w / 2];
        });
        for (let i = 1; i < caixas.length; i++) expect(caixas[i][0] - caixas[i - 1][1]).toBeGreaterThanOrEqual(4);
        expect(rot.length).toBeGreaterThanOrEqual(2);
        unmount();
      }
    } finally {
      vi.unstubAllGlobals();
      if (desc) Object.defineProperty(HTMLElement.prototype, "clientWidth", desc);
      else delete (HTMLElement.prototype as unknown as Record<string, unknown>).clientWidth;
    }
  });
});
