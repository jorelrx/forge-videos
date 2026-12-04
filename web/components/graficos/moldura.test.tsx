import { describe, expect, it } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useDica } from "./dica";
import { PainelGrafico } from "./painel-grafico";
import { Indicador, Indicadores } from "./indicador";
import { Minigrafico } from "./minigrafico";

function Marca() {
  const { refRaiz, alvo, dica } = useDica();
  return <div className="grafico" ref={refRaiz}>
    <svg><circle data-testid="marca" r={5} {...alvo({ valor: "3 rodadas", linhas: ["Vídeo A", "Concluído"] })}/></svg>{dica}
  </div>;
}

describe("useDica", () => {
  it("mostra no foco, com valor em destaque, e some ao sair", () => {
    render(<Marca/>);
    expect(screen.queryByRole("tooltip")).toBeNull();
    fireEvent.focus(screen.getByTestId("marca"));
    const dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("3 rodadas");
    expect(dica.textContent).toContain("Vídeo A");
    fireEvent.blur(screen.getByTestId("marca"));
    expect(screen.queryByRole("tooltip")).toBeNull();
  });
  it("mostra com o ponteiro e leva o conteúdo ao aria-label", () => {
    render(<Marca/>);
    const marca = screen.getByTestId("marca");
    expect(marca.getAttribute("aria-label")).toBe("3 rodadas. Vídeo A. Concluído");
    expect(marca.getAttribute("tabindex")).toBe("0");
    fireEvent.pointerEnter(marca);
    expect(screen.getByRole("tooltip")).toBeTruthy();
    fireEvent.pointerLeave(marca);
    expect(screen.queryByRole("tooltip")).toBeNull();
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
});
