"use client";

import { cortarTexto } from "../../lib/graficos";

export function GradeDeValor({ marcas, escala, y1, y2, formatar, sufixo }: {
  marcas: number[]; escala: (v: number) => number; y1: number; y2: number;
  formatar: (v: number) => string; sufixo?: string;
}) {
  return (
    <g className="grafico-grade">
      {marcas.map((m, i) => {
        const x = escala(m);
        return (
          <g key={m}>
            <line className={i === 0 ? "grafico-eixo" : "grafico-grade-linha"} x1={x} x2={x} y1={y1} y2={y2} />
            <text x={x} y={y2 + 16} textAnchor="middle">
              {formatar(m) + (sufixo && i === marcas.length - 1 ? ` ${sufixo}` : "")}
            </text>
          </g>
        );
      })}
    </g>
  );
}

// Estimativa da largura de um texto de 11,5 px com numerais tabulares.
export function larguraDeTexto(texto: string, pxPorCaractere = 6.5): number {
  return Math.ceil(texto.length * pxPorCaractere);
}

// Espaço à direita da área do gráfico para o maior texto escrito na ponta das barras (8 px de folga + texto + margem).
export function reservaDeTexto(textos: string[]): number {
  const maior = Math.max(0, ...textos.map((t) => larguraDeTexto(t)));
  return Math.max(24, maior + 12);
}

// Barra horizontal de `x` a `x + comprimento`, centrada em `y`. Só a ponta do dado (direita) é arredondada;
// o raio nunca passa de 4, da metade da espessura nem do comprimento.
export function caminhoDeBarra(x: number, y: number, comprimento: number, espessura: number, arredondar: boolean): string {
  const c = Math.max(0, comprimento);
  const r = arredondar ? Math.max(0, Math.min(4, espessura / 2, c)) : 0;
  const t = y - espessura / 2;
  const b = y + espessura / 2;
  const f = x + c;
  if (r === 0) return `M${x} ${t}H${f}V${b}H${x}Z`;
  return `M${x} ${t}H${f - r}A${r} ${r} 0 0 1 ${f} ${t + r}V${b - r}A${r} ${r} 0 0 1 ${f - r} ${b}H${x}Z`;
}

// `largura` é a largura da coluna de rótulos em px; dela sai o corte do nome quando `max` não vem.
export function RotuloDeLinha({ nome, nota, y, largura, max }: {
  nome: string; nota?: string; y: number; largura: number; max?: number;
}) {
  const util = Math.max(0, largura - 12);
  const corteNome = max ?? Math.max(8, Math.floor(util / 7));
  const corteNota = Math.max(8, Math.floor(util / 6));
  return (
    <g className="grafico-linha-rotulo">
      <text className="grafico-linha-nome" x={0} y={y - 2}>
        <title>{nome}</title>
        {cortarTexto(nome, corteNome)}
      </text>
      {nota ? <text className="grafico-linha-nota" x={0} y={y + 14}>{cortarTexto(nota, corteNota)}</text> : null}
    </g>
  );
}
