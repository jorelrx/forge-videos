import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { GraficoLinha } from "./grafico-linha";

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
    expect(screen.getByRole("img", { name: "Retenção" })).toBeTruthy();
    expect(container.querySelector("[data-serie='video']")).toBeTruthy();
    expect(container.querySelector("[data-area='video']")).toBeTruthy();
    expect(container.querySelector("[data-area='canal']")).toBeNull();
    expect(container.querySelectorAll("[data-faixa]")).toHaveLength(2);
    expect(container.querySelector("[data-marcador]")).toBeTruthy();
    expect(container.textContent).toContain("39% aos 30 s");
    expect(container.textContent).toContain("Gancho");
  });
  it("mira pelo teclado mostra todas as séries no mesmo X", () => {
    const { container } = render(<GraficoLinha series={[curva, canal]} rotulo="r" dominioX={[0, 1]} formatarX={seg} formatarY={pct}/>);
    const plano = container.querySelector("[data-plano]")!;
    fireEvent.focus(plano);
    let dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("100%");
    expect(dica.textContent).toContain("7 s");
    expect(dica.textContent).toContain("Mediana do canal: 90%");
    fireEvent.keyDown(plano, { key: "ArrowRight" });
    dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("55%");
    expect(container.querySelector("[data-mira]")).toBeTruthy();
    fireEvent.keyDown(plano, { key: "ArrowLeft" }); fireEvent.keyDown(plano, { key: "ArrowLeft" });
    expect(screen.getByRole("tooltip").querySelector("strong")?.textContent).toBe("100%");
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
});
