"use client";

import { escalaLinear, marcasDeEixo, numeroCompacto } from "../../lib/graficos";
import { useDica } from "./dica";
import { useLargura } from "./largura";
import { GradeDeValor, RotuloDeLinha, caminhoDeBarra, reservaDeTexto } from "./eixos";

export interface SerieGrafico { id: string; rotulo: string; cor: string }
export interface LinhaEmpilhada { id: string; nome: string; nota?: string; valores: Record<string, number | null> }

const COLUNA_MAXIMA = 180;
const DIREITA = 16;
const ALTURA_LINHA = 44;
const ESPESSURA = 16;
const TOPO = 12;
const FOLGA_TRECHO = 2;

const limpo = (v: number | null | undefined) => (typeof v === "number" && Number.isFinite(v) ? Math.max(0, v) : 0);

export function GraficoBarrasEmpilhadas({ series, linhas, rotulo, unidade, formatar = numeroCompacto, comTotal = false }: {
  series: SerieGrafico[]; linhas: LinhaEmpilhada[]; rotulo: string; unidade: string;
  formatar?: (v: number) => string; comTotal?: boolean;
}) {
  const { refRaiz, alvo, dica } = useDica();
  const largura = useLargura(refRaiz);
  const coluna = Math.min(COLUNA_MAXIMA, Math.round(largura * 0.36));
  const somas = linhas.map((l) => series.reduce((s, sr) => s + limpo(l.valores[sr.id]), 0));
  const marcas = marcasDeEixo(Math.max(0, ...somas));
  const teto = marcas[marcas.length - 1];
  const x0 = coluna;
  const x1 = Math.max(x0 + 1, largura - (comTotal ? reservaDeTexto(somas.map((t) => `${formatar(t)} ${unidade}`)) : DIREITA));
  const escala = escalaLinear([0, teto], [x0, x1]);
  const y1 = TOPO;
  const y2 = TOPO + ALTURA_LINHA * linhas.length;
  const altura = y2 + 28;

  return (
    <div className="grafico grafico-barras-empilhadas" ref={refRaiz}>
      <svg viewBox={`0 0 ${largura} ${altura}`} width={largura} height={altura} role="img" aria-label={rotulo}>
        <GradeDeValor marcas={marcas} escala={escala} y1={y1} y2={y2} formatar={formatar} sufixo={unidade} />
        {linhas.map((linha, i) => {
          const cy = TOPO + ALTURA_LINHA * i + ALTURA_LINHA / 2;
          const total = somas[i];
          const desenhados = series.filter((s) => limpo(linha.valores[s.id]) > 0);
          let acumulado = 0;
          return (
            <g key={linha.id} data-linha={linha.id}>
              <RotuloDeLinha nome={linha.nome} nota={linha.nota} y={cy} largura={coluna} />
              {desenhados.map((serie, k) => {
                const v = limpo(linha.valores[serie.id]);
                const de = escala(acumulado);
                acumulado += v;
                const ate = escala(acumulado);
                const inicio = k === 0 ? de : de + FOLGA_TRECHO;
                const pct = total > 0 ? Math.round((v / total) * 100) : 0;
                return (
                  <path
                    key={serie.id}
                    data-trecho={serie.id}
                    className="grafico-trecho"
                    fill={serie.cor}
                    d={caminhoDeBarra(inicio, cy, ate - inicio, ESPESSURA, k === desenhados.length - 1)}
                    {...alvo({ valor: `${formatar(v)} ${unidade}`, linhas: [serie.rotulo, `${linha.nome} · ${pct}% do total da linha`] })}
                  />
                );
              })}
              {comTotal && total > 0 ? (
                <text className="grafico-total" data-total="" x={escala(total) + 8} y={cy + 4}>{`${formatar(total)} ${unidade}`}</text>
              ) : null}
            </g>
          );
        })}
      </svg>
      {dica}
    </div>
  );
}
