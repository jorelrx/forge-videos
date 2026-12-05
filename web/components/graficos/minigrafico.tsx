"use client";

import { escalaLinear } from "../../lib/graficos";

type Ponto = { i: number; v: number };

export function Minigrafico({ valores, rotulo, largura = 96, altura = 28 }: {
  valores: (number | null)[]; rotulo: string; largura?: number; altura?: number;
}) {
  if (valores.length < 2) return null;
  const folga = 2;
  // Ausente (null, NaN) quebra a linha em trechos; nunca vira zero. Negativo é valor: o domínio inclui o zero.
  const trechos: Ponto[][] = [];
  let atual: Ponto[] = [];
  valores.forEach((v, i) => {
    if (typeof v === "number" && Number.isFinite(v)) atual.push({ i, v });
    else if (atual.length) { trechos.push(atual); atual = []; }
  });
  if (atual.length) trechos.push(atual);
  if (trechos.length === 0) return null;
  const todos = trechos.flat().map((p) => p.v);
  const piso = Math.min(0, ...todos);
  const teto = Math.max(0, ...todos);
  const x = escalaLinear([0, valores.length - 1], [folga, largura - folga]);
  // Série toda zero: dominio degenerado cai no início da faixa (sem NaN); aqui fica na base.
  const y = teto > piso ? escalaLinear([piso, teto], [altura - folga, folga]) : () => altura - folga;
  const yZero = y(0);
  return (
    <svg className="minigrafico" role="img" aria-label={rotulo} viewBox={`0 0 ${largura} ${altura}`} width={largura} height={altura}>
      {piso < 0 ? (
        <line data-linha-zero="" x1={folga} x2={largura - folga} y1={yZero} y2={yZero} stroke="var(--axis)" strokeWidth={1} />
      ) : null}
      {trechos.map((t) => t.length >= 2 ? (
        <polyline key={t[0].i} points={t.map((p) => `${x(p.i).toFixed(1)},${y(p.v).toFixed(1)}`).join(" ")}
          fill="none" stroke="var(--mark)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
      ) : (
        <circle key={t[0].i} cx={x(t[0].i)} cy={y(t[0].v)} r={2} fill="var(--mark)" />
      ))}
    </svg>
  );
}
