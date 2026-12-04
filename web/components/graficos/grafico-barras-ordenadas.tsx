"use client";

import { escalaLinear, numeroCompacto } from "../../lib/graficos";
import { useDica } from "./dica";
import { useLargura } from "./largura";
import { RotuloDeLinha, caminhoDeBarra, reservaDeTexto } from "./eixos";

export interface ItemOrdenado { id: string; rotulo: string; valor: number; detalhe?: string }

const COLUNA_MAXIMA = 180;
const ALTURA_LINHA = 30;
const ESPESSURA = 14;
const TOPO = 4;

const limpo = (v: number) => (Number.isFinite(v) ? Math.max(0, v) : 0);

export function GraficoBarrasOrdenadas({ itens, rotulo, unidade, formatar = numeroCompacto, cor = "var(--mark)", limite = 8 }: {
  itens: ItemOrdenado[]; rotulo: string; unidade: string;
  formatar?: (v: number) => string; cor?: string; limite?: number;
}) {
  const { refRaiz, alvo, dica } = useDica();
  const largura = useLargura(refRaiz);
  const coluna = Math.min(COLUNA_MAXIMA, Math.round(largura * 0.36));
  const ordenados = itens.map((i) => ({ ...i, valor: limpo(i.valor) })).sort((a, b) => b.valor - a.valor);
  const corte = Math.max(1, limite);
  const visiveis: ItemOrdenado[] = ordenados.length > corte
    ? [...ordenados.slice(0, corte), { id: "outros", rotulo: "Outros", valor: ordenados.slice(corte).reduce((s, i) => s + i.valor, 0) }]
    : ordenados;
  const maior = Math.max(0, ...visiveis.map((i) => i.valor));
  const x0 = coluna;
  const x1 = Math.max(x0 + 1, largura - reservaDeTexto(visiveis.map((i) => formatar(i.valor))));
  const escala = escalaLinear([0, maior > 0 ? maior : 1], [x0, x1]);
  const altura = TOPO * 2 + ALTURA_LINHA * visiveis.length;

  return (
    <div className="grafico grafico-barras-ordenadas" ref={refRaiz}>
      <svg viewBox={`0 0 ${largura} ${altura}`} width={largura} height={altura} role="img" aria-label={rotulo}>
        <line className="grafico-eixo" x1={x0} x2={x0} y1={0} y2={altura} />
        {visiveis.map((item, i) => {
          const cy = TOPO + ALTURA_LINHA * i + ALTURA_LINHA / 2;
          const comprimento = escala(item.valor) - x0;
          return (
            <g
              key={item.id}
              data-item={item.id}
              {...alvo({ valor: `${formatar(item.valor)} ${unidade}`, linhas: [item.rotulo, item.detalhe ?? ""].filter(Boolean) })}
            >
              <RotuloDeLinha nome={item.rotulo} y={cy + 4} largura={coluna} max={24} />
              {item.valor > 0 ? (
                <path className="grafico-trecho" fill={cor} d={caminhoDeBarra(x0, cy, comprimento, ESPESSURA, true)} />
              ) : null}
              <text className="grafico-valor" data-valor="" x={x0 + Math.max(0, comprimento) + 8} y={cy + 4}>{formatar(item.valor)}</text>
            </g>
          );
        })}
      </svg>
      {dica}
    </div>
  );
}
