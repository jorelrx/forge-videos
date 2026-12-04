"use client";

import { escalaLinear } from "../../lib/graficos";

export function Minigrafico({ valores, rotulo, largura = 96, altura = 28 }: {
  valores: number[]; rotulo: string; largura?: number; altura?: number;
}) {
  if (valores.length < 2) return null;
  const folga = 2;
  const limpos = valores.map((v) => (Number.isFinite(v) && v > 0 ? v : 0));
  const max = Math.max(...limpos);
  const x = escalaLinear([0, limpos.length - 1], [folga, largura - folga]);
  // Série constante: dominio degenerado cai no início da faixa (sem NaN); aqui fica na base.
  const y = max > 0 ? escalaLinear([0, max], [altura - folga, folga]) : () => altura - folga;
  const pontos = limpos.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  return (
    <svg className="minigrafico" role="img" aria-label={rotulo} viewBox={`0 0 ${largura} ${altura}`} width={largura} height={altura}>
      <polyline points={pontos} fill="none" stroke="var(--mark)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}
