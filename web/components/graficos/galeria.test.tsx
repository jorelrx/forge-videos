import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { render } from "@testing-library/react";
import { expect, it } from "vitest";
import { FiltrosPainel, GraficoBarrasEmpilhadas, GraficoBarrasOrdenadas, GraficoColunas, GraficoFaixa, GraficoLinha, Indicador, Indicadores, Minigrafico, PainelGrafico, TabelaDados, type ColunaTabela } from "./index";
import { duracaoCurta, percentual, tempoDeVideo } from "../../lib/graficos";
import { COMPARACAO, ETAPAS, MEDIANA_CANAL_D7, RESUMO_POR_FLUXO, type ResumoFluxo, NOTAS_POR_DIMENSAO, RETENCAO, RODADAS, RODADAS_AGRUPADAS, SECOES, TABELA_ALTA, TEMPO_POR_ETAPA, VIEWS_COM_PEQUENO, VIEWS_D7, VIEWS_POR_DIA } from "./galeria-dados";

const FILTROS = [
  { id: "formato", rotulo: "Formato", tipo: "segmentado" as const, valor: "longo", opcoes: [{ valor: "longo", rotulo: "Longo" }, { valor: "short", rotulo: "Short" }] },
  { id: "periodo", rotulo: "Período", tipo: "selecao" as const, valor: "tudo", opcoes: [{ valor: "tudo", rotulo: "Desde o início" }, { valor: "30", rotulo: "Últimos 30 dias" }] },
];
const COLUNAS_RESUMO: ColunaTabela<ResumoFluxo>[] = [
  { id: "nome", titulo: "Fluxo", ordenavel: true, valor: (l) => l.nome },
  { id: "videos", titulo: "Vídeos", numerica: true, ordenavel: true, valor: (l) => l.videos },
  { id: "concluidos", titulo: "Concluídos", numerica: true, ordenavel: true, valor: (l) => l.concluidos },
  { id: "tempo", titulo: "Tempo de máquina", numerica: true, ordenavel: true, valor: (l) => l.tempo, celula: (l) => duracaoCurta(l.tempo) },
  { id: "viewsD7", titulo: "Views D+7", numerica: true, ordenavel: true, valor: (l) => l.viewsD7 },
];
const tabelaResumo = (
  <TabelaDados colunas={COLUNAS_RESUMO} linhas={RESUMO_POR_FLUXO} chave={(l) => l.id} legenda="Resumo por fluxo" ordemInicial={{ coluna: "viewsD7", sentido: "desc" }} />
);

function Galeria() {
  const serie = VIEWS_POR_DIA.map((d) => d.valores.views);
  return (
    <>
      <FiltrosPainel filtros={FILTROS} aoMudar={() => {}} />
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
        titulo="Views em 7 dias" fonte="YouTube Analytics" tabela={tabelaResumo}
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
      <PainelGrafico titulo="Views por dia, com valor minúsculo" subtitulo="o 3 e o 12 continuam visíveis ao lado de 5.000" fonte="YouTube Analytics">
        <GraficoColunas series={[{ id: "views", rotulo: "Views", cor: "var(--mark)" }]} colunas={VIEWS_COM_PEQUENO} rotulo="Views por dia, com valor minúsculo" unidade="views" />
      </PainelGrafico>
      <PainelGrafico titulo="Rodadas com marca agrupada" subtitulo="8 vídeos em 3 rodadas, 3 deles falharam" fonte="arquivos de revisão"
        legenda={[{ rotulo: "Concluído", cor: "var(--mark)", forma: "ponto" }, { rotulo: "Falhou", cor: "var(--mark-crit)", forma: "anel" }]}>
        <GraficoFaixa linhas={RODADAS_AGRUPADAS} rotulo="Rodadas com marca agrupada" unidade="rodadas" />
      </PainelGrafico>
      <PainelGrafico titulo="Notas do revisor por dimensão" fonte="arquivos de revisão">
        <GraficoBarrasOrdenadas itens={NOTAS_POR_DIMENSAO} rotulo="Notas do revisor por dimensão" unidade="notas" />
      </PainelGrafico>
      <PainelGrafico
        titulo="Retenção ao longo do vídeo" fonte="YouTube Analytics"
        legenda={[
          { rotulo: "Este vídeo", cor: "var(--mark)", forma: "traco" },
          { rotulo: "Mediana do canal", cor: "var(--mark-neutral)", forma: "traco" },
        ]}
      >
        <GraficoLinha
          rotulo="Retenção ao longo do vídeo" dominioX={[0, 1]} maxY={1} faixas={SECOES}
          series={[
            { id: "video", rotulo: "Este vídeo", cor: "var(--mark)", area: true, pontos: RETENCAO.map((r) => ({ x: r.x, y: r.video })) },
            { id: "canal", rotulo: "Mediana do canal", cor: "var(--mark-neutral)", fina: true, pontos: RETENCAO.map((r) => ({ x: r.x, y: r.canal })) },
          ]}
          marcadores={[{ x: 30 / 700, rotulo: "39% aos 30 s", detalhe: "fim do Gancho" }]}
          formatarX={(x) => tempoDeVideo(x * 700)} formatarY={(y) => percentual(y)}
        />
      </PainelGrafico>
      <PainelGrafico
        titulo="Comparação de duas curvas" fonte="YouTube Analytics"
        legenda={[{ rotulo: "Vídeo A", cor: "var(--mark)", forma: "traco" }, { rotulo: "Vídeo B", cor: "var(--mark-neutral)", forma: "traco" }]}
      >
        <GraficoLinha
          rotulo="Comparação de duas curvas" dominioX={[0, 1]} maxY={1}
          series={[
            { id: "a", rotulo: "Vídeo A", cor: "var(--mark)", pontos: COMPARACAO.a },
            { id: "b", rotulo: "Vídeo B", cor: "var(--mark-neutral)", pontos: COMPARACAO.b },
          ]}
          formatarX={(x) => tempoDeVideo(x * 700)} formatarY={(y) => percentual(y)}
        />
      </PainelGrafico>
      <PainelGrafico titulo="Resumo por fluxo" fonte="execuções e YouTube Analytics">
        {tabelaResumo}
      </PainelGrafico>
      <PainelGrafico titulo="Tabela alta com cabeçalho fixo" subtitulo="alturaMaxima de 240 px" fonte="execuções e YouTube Analytics">
        <TabelaDados colunas={COLUNAS_RESUMO} linhas={TABELA_ALTA} chave={(l) => l.id} legenda="Tabela alta" alturaMaxima={240} />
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
  expect(container.querySelectorAll(".grafico-faixa")).toHaveLength(3);
  expect(container.querySelector(".grafico-marca-grupo-falha")).toBeTruthy();
  expect(container.querySelectorAll(".grafico-linha")).toHaveLength(2);
  expect(container.querySelectorAll(".grafico-colunas")).toHaveLength(2);
  expect(container.querySelector("[data-rolagem]")).toBeTruthy();
  expect(container.querySelectorAll(".minigrafico polyline").length).toBeGreaterThan(1);
  expect(container.querySelector(".grafico-barras-empilhadas")).toBeTruthy();
  expect(container.querySelector(".grafico-barras-ordenadas")).toBeTruthy();
  expect(container.querySelector(".grafico-colunas")).toBeTruthy();
  expect(container.querySelector(".filtros-painel")).toBeTruthy();
  expect(container.querySelector(".tabela-dados")).toBeTruthy();
});

it("exporta a galeria em HTML quando GALERIA_SAIDA está definida", () => {
  const saida = process.env.GALERIA_SAIDA;
  if (!saida) return;
  const css = readFileSync(resolve(__dirname, "../../app/globals.css"), "utf-8");
  const corpo = renderToStaticMarkup(<Galeria />);
  writeFileSync(saida, `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>Galeria de gráficos</title><style>${css}</style></head><body><main style="max-width:720px;margin:0 auto;padding:24px;display:grid;gap:16px">${corpo}</main></body></html>`, "utf-8");
  expect(existsSync(saida)).toBe(true);
});
