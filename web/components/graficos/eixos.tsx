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

export function RotuloDeLinha({ nome, nota, y, largura, max = 22 }: {
  nome: string; nota?: string; y: number; largura: number; max?: number;
}) {
  return (
    <g className="grafico-linha-rotulo" data-largura={largura}>
      <text className="grafico-linha-nome" x={0} y={y - 2}>
        <title>{nome}</title>
        {cortarTexto(nome, max)}
      </text>
      {nota ? <text className="grafico-linha-nota" x={0} y={y + 14}>{cortarTexto(nota, Math.max(max, 28))}</text> : null}
    </g>
  );
}
