"use client";

import { escalaLinear } from "../../lib/graficos";

type Ponto = { i: number; v: number };

export function Minigrafico({ valores, rotulo, largura = 96, altura = 28 }: {
  valores: (number | null)[]; rotulo: string; largura?: number; altura?: number;
}) {
  if (valores.length < 2) return null;
  const folga = 2;
  // Ausente (null, NaN) quebra a linha em trechos; nunca vira zero. Negativo vale 0.
  const trechos: Ponto[][] = [];
  let atual: Ponto[] = [];
  valores.forEach((v, i) => {
    if (typeof v === "number" && Number.isFinite(v)) atual.push({ i, v: Math.max(0, v) });
    else if (atual.length) { trechos.push(atual); atual = []; }
  });
  if (atual.length) trechos.push(atual);
  if (trechos.length === 0) return null;
  const max = Math.max(...trechos.flat().map((p) => p.v));
  const x = escalaLinear([0, valores.length - 1], [folga, largura - folga]);
  // Série constante: dominio degenerado cai no início da faixa (sem NaN); aqui fica na base.
  const y = max > 0 ? escalaLinear([0, max], [altura - folga, folga]) : () => altura - folga;
  return (
    <svg className="minigrafico" role="img" aria-label={rotulo} viewBox={`0 0 ${largura} ${altura}`} width={largura} height={altura}>
      {trechos.map((t) => t.length >= 2 ? (
        <polyline key={t[0].i} points={t.map((p) => `${x(p.i).toFixed(1)},${y(p.v).toFixed(1)}`).join(" ")}
          fill="none" stroke="var(--mark)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
      ) : (
        <circle key={t[0].i} cx={x(t[0].i)} cy={y(t[0].v)} r={2} fill="var(--mark)" />
      ))}
    </svg>
  );
}
