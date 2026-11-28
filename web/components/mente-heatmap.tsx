"use client";

import React from "react";
import { formatarSegundos, type HeatmapVideo } from "../lib/mente-estudos";

/** Barras SVG simples: uma por ponto, picos destacados, `title` com o trecho falado. */
export function MenteHeatmap({ heatmap }: { heatmap: HeatmapVideo }) {
  const pontos = heatmap.pontos ?? [];
  if (pontos.length === 0) {
    return <p className="empty-state">Sem heatmap para este vídeo ({heatmap.estado}).</p>;
  }
  const L = 320, A = 80;
  const fim = Math.max(...pontos.map((p) => p.end_time), 1);
  const max = Math.max(...pontos.map((p) => p.value), 0.0001);
  const dentroDoPico = (inicio: number) => heatmap.picos.find((p) => inicio >= p.inicio && inicio < p.fim);
  return <figure className="mente-heatmap">
    <svg viewBox={`0 0 ${L} ${A}`} role="img" aria-label="Heatmap de replays do vídeo" preserveAspectRatio="none">
      {pontos.map((p, i) => {
        const x = (p.start_time / fim) * L;
        const w = Math.max(((p.end_time - p.start_time) / fim) * L - 0.5, 0.5);
        const h = (p.value / max) * (A - 4);
        const pico = dentroDoPico(p.start_time);
        return <rect key={i} x={x} y={A - h} width={w} height={h}
          fill={pico ? "var(--accent, #c2410c)" : "currentColor"} opacity={pico ? 1 : 0.45}>
          <title>{formatarSegundos(p.start_time)}{pico?.trecho ? ` — ${pico.trecho}` : ""}</title>
        </rect>;
      })}
    </svg>
    <figcaption><small>{heatmap.rotulo}</small></figcaption>
    {heatmap.picos.length > 0 && <ul className="mente-heatmap-picos">
      {heatmap.picos.map((p) => <li key={p.inicio}>
        <strong>{formatarSegundos(p.inicio)}–{formatarSegundos(p.fim)}</strong>
        {p.trecho ? <> {p.trecho}</> : <> <small>(sem trecho de transcrição)</small></>}
      </li>)}
    </ul>}
  </figure>;
}
