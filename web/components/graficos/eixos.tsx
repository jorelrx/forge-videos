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
