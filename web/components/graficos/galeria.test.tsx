import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { render } from "@testing-library/react";
import { expect, it } from "vitest";
import { Indicador, Indicadores } from "./indicador";
import { Minigrafico } from "./minigrafico";
import { PainelGrafico } from "./painel-grafico";
import { VIEWS_POR_DIA } from "./galeria-dados";

function Galeria() {
  const serie = VIEWS_POR_DIA.map((d) => d.valores.views ?? 0);
  return (
    <>
      <Indicadores>
        <Indicador rotulo="Views em 7 dias" valor="43" detalhe="2,7× a mediana" variacao={{ texto: "+20%", sentido: "bom" }} serie={serie} />
        <Indicador rotulo="Tempo médio" valor="1h 58min" variacao={{ texto: "+12%", sentido: "ruim" }} />
        <Indicador rotulo="Concluídos" valor="10 de 14" variacao={{ texto: "estável", sentido: "neutro" }} />
      </Indicadores>
      <PainelGrafico
        titulo="Views por dia" subtitulo="últimos 14 dias" fonte="YouTube Analytics" lidoEm="2026-12-04T15:00:00Z"
        legenda={[
          { rotulo: "Views", cor: "var(--mark)", forma: "ponto" },
          { rotulo: "Falhou", cor: "var(--mark-crit)", forma: "anel" },
        ]}
      >
        <Minigrafico valores={serie} rotulo="Views por dia" largura={320} altura={80} />
      </PainelGrafico>
    </>
  );
}

it("a galeria desenha sem NaN nem undefined", () => {
  const { container } = render(<Galeria />);
  expect(container.innerHTML).not.toContain("NaN");
  expect(container.innerHTML).not.toContain("undefined");
  expect(container.querySelector(".indicadores .indicador")).toBeTruthy();
  expect(container.querySelector(".painel-grafico")).toBeTruthy();
});

it("exporta a galeria em HTML quando GALERIA_SAIDA está definida", () => {
  const saida = process.env.GALERIA_SAIDA;
  if (!saida) return;
  const css = readFileSync(resolve(__dirname, "../../app/globals.css"), "utf-8");
  const corpo = renderToStaticMarkup(<Galeria />);
  writeFileSync(saida, `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>Galeria de gráficos</title><style>${css}</style></head><body><main style="max-width:1100px;margin:0 auto;padding:24px;display:grid;gap:16px">${corpo}</main></body></html>`, "utf-8");
  expect(existsSync(saida)).toBe(true);
});
