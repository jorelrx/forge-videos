"use client";

import { useState } from "react";
import type { ReactNode } from "react";

export interface ItemLegenda { rotulo: string; cor: string; forma?: "quadrado" | "ponto" | "anel" | "traco" }

export function PainelGrafico({ titulo, subtitulo, legenda, fonte, lidoEm, nota, tabela, carregando, vazio, children }: {
  titulo: string; subtitulo?: string; legenda?: ItemLegenda[];
  fonte: string; lidoEm?: string | null; nota?: string;
  tabela?: ReactNode; carregando?: boolean; vazio?: string | null;
  children: ReactNode;
}) {
  const [emTabela, setEmTabela] = useState(false);
  const mostrarTabela = emTabela && tabela !== undefined;
  const lido = lidoEm ? new Date(lidoEm) : null;
  const lidoTexto = lido && !Number.isNaN(lido.getTime()) ? lido.toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" }) : null;

  let corpo: ReactNode;
  if (vazio) corpo = <p className="empty-state">{vazio}</p>;
  else if (mostrarTabela) corpo = <div className="painel-grafico-tabela">{tabela}</div>;
  else corpo = children;

  return (
    <section className="panel painel-grafico" aria-label={titulo}>
      <header>
        <div className="painel-grafico-titulo">
          <h3>{titulo}</h3>
          {subtitulo ? <p>{subtitulo}</p> : null}
        </div>
        {legenda && legenda.length > 0 ? (
          <ul className="legenda-grafico">
            {legenda.map((item) => (
              <li key={item.rotulo}>
                <i className={item.forma ?? "quadrado"} style={{ "--cor": item.cor } as React.CSSProperties} aria-hidden="true" />
                {item.rotulo}
              </li>
            ))}
          </ul>
        ) : null}
      </header>
      <div className={carregando ? "painel-grafico-corpo recarregando" : "painel-grafico-corpo"} aria-busy={carregando ? "true" : undefined}>
        {corpo}
      </div>
      <footer>
        <span>
          {`Fonte: ${fonte}${lidoTexto ? ` · lido em ${lidoTexto}` : ""}${nota ? ` · ${nota}` : ""}`}
        </span>
        {tabela !== undefined && !vazio ? (
          <button type="button" className="btn" aria-expanded={mostrarTabela} onClick={() => setEmTabela((v) => !v)}>
            {mostrarTabela ? "Ver como gráfico" : "Ver como tabela"}
          </button>
        ) : null}
      </footer>
    </section>
  );
}
