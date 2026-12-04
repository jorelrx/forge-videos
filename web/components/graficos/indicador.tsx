"use client";

import type { ReactNode } from "react";
import { Minigrafico } from "./minigrafico";

export function Indicadores({ children }: { children: ReactNode }) {
  return <div className="indicadores">{children}</div>;
}

export function Indicador({ rotulo, valor, detalhe, variacao, serie }: {
  rotulo: string; valor: string; detalhe?: string;
  variacao?: { texto: string; sentido: "bom" | "ruim" | "neutro" };
  serie?: (number | null)[];
}) {
  return (
    <div className="indicador">
      <span className="indicador-rotulo">{rotulo}</span>
      <strong>{valor}</strong>
      {detalhe ? <span className="indicador-detalhe">{detalhe}</span> : null}
      {variacao ? <span className="indicador-variacao" data-sentido={variacao.sentido}>{variacao.texto}</span> : null}
      {serie && serie.length >= 2 ? <Minigrafico valores={serie} rotulo={`Tendência: ${rotulo}`} /> : null}
    </div>
  );
}
