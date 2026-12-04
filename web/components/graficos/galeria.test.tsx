import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { render } from "@testing-library/react";
import { expect, it } from "vitest";
import { Indicador, Indicadores } from "./indicador";
import { Minigrafico } from "./minigrafico";
import { PainelGrafico } from "./painel-grafico";
import { GraficoFaixa } from "./grafico-faixa";
import { GraficoBarrasEmpilhadas } from "./grafico-barras-empilhadas";
import { GraficoBarrasOrdenadas } from "./grafico-barras-ordenadas";
import { GraficoColunas } from "./grafico-colunas";
import { ETAPAS, MEDIANA_CANAL_D7, NOTAS_POR_DIMENSAO, RODADAS, TEMPO_POR_ETAPA, VIEWS_D7, VIEWS_POR_DIA } from "./galeria-dados";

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
      <PainelGrafico
        titulo="Rodadas de revisão por vídeo" subtitulo="uma linha por fluxo" fonte="arquivos de revisão"
        legenda={[
          { rotulo: "Concluído", cor: "var(--mark)", forma: "ponto" },
          { rotulo: "Falhou", cor: "var(--mark-crit)", forma: "anel" },
        ]}
      >
        <GraficoFaixa linhas={RODADAS} rotulo="Rodadas de revisão por vídeo" unidade="rodadas" />
      </PainelGrafico>
      <PainelGrafico
        titulo="Views em 7 dias" fonte="YouTube Analytics"
        legenda={[
          { rotulo: "Vídeo do fluxo", cor: "var(--mark)", forma: "ponto" },
          { rotulo: "Mediana do canal", cor: "var(--warn)", forma: "traco" },
        ]}
      >
        <GraficoFaixa linhas={VIEWS_D7} rotulo="Views em 7 dias por vídeo" unidade="views" referencia={{ valor: MEDIANA_CANAL_D7, rotulo: "Mediana do canal" }} />
      </PainelGrafico>
      <PainelGrafico
        titulo="Tempo de máquina por etapa" subtitulo="minutos por fluxo" fonte="execuções das etapas"
        legenda={ETAPAS.map((e) => ({ rotulo: e.rotulo, cor: e.cor, forma: "quadrado" as const }))}
      >
        <GraficoBarrasEmpilhadas series={ETAPAS} linhas={TEMPO_POR_ETAPA} rotulo="Tempo de máquina por etapa" unidade="min" />
      </PainelGrafico>
      <PainelGrafico titulo="Views por dia" subtitulo="últimos 14 dias" fonte="YouTube Analytics">
        <GraficoColunas series={[{ id: "views", rotulo: "Views", cor: "var(--mark)" }]} colunas={VIEWS_POR_DIA} rotulo="Views por dia" unidade="views" />
      </PainelGrafico>
      <PainelGrafico titulo="Notas do revisor por dimensão" fonte="arquivos de revisão">
        <GraficoBarrasOrdenadas itens={NOTAS_POR_DIMENSAO} rotulo="Notas do revisor por dimensão" unidade="notas" />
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
  expect(container.querySelectorAll(".grafico-faixa")).toHaveLength(2);
  expect(container.querySelector(".grafico-barras-empilhadas")).toBeTruthy();
  expect(container.querySelector(".grafico-barras-ordenadas")).toBeTruthy();
  expect(container.querySelector(".grafico-colunas")).toBeTruthy();
});

it("exporta a galeria em HTML quando GALERIA_SAIDA está definida", () => {
  const saida = process.env.GALERIA_SAIDA;
  if (!saida) return;
  const css = readFileSync(resolve(__dirname, "../../app/globals.css"), "utf-8");
  const corpo = renderToStaticMarkup(<Galeria />);
  writeFileSync(saida, `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>Galeria de gráficos</title><style>${css}</style></head><body><main style="max-width:720px;margin:0 auto;padding:24px;display:grid;gap:16px">${corpo}</main></body></html>`, "utf-8");
  expect(existsSync(saida)).toBe(true);
});
