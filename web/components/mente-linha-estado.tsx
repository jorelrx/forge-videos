"use client";

import React from "react";
import { formatarDataHora, formatarUsd, type EstadoMente } from "../lib/mente";
import { rotuloSessao } from "../lib/mente-agentes";

function situacao(estado: EstadoMente): { rotulo: string; tom: string } {
  if (!estado.ativa) return { rotulo: "Desligada", tom: "badge-neutral" };
  if (estado.pausada) return { rotulo: "Pausada", tom: "badge-warn" };
  return { rotulo: "Ativa", tom: "badge-ok" };
}

/** Linha única de estado, sempre visível acima das abas. */
export function MenteLinhaEstado({ estado }: { estado: EstadoMente }) {
  const { rotulo, tom } = situacao(estado);
  const uso = estado.uso_semana ?? null;
  const textoCusto = `${formatarUsd(estado.custo_hoje_usd)} de ${formatarUsd(estado.limite_dia_usd)}`;
  const proximo = !estado.ativa ? "Nenhum, a Mente está desligada"
    : estado.pausada ? "Nenhum enquanto pausada"
    : null;
  return <section className="mente-linha-estado" aria-label="Linha de estado da Mente">
    <span className={"badge " + tom} title={estado.modelo ? `Modelo: ${estado.modelo}` : "Modelo: configuração incompleta"}>
      <span className="badge-dot" aria-hidden="true"/>{rotulo}</span>
    {estado.fila?.rodando && <span>Rodando: {rotuloSessao(estado.fila.rodando.tipo)}</span>}
    {!!estado.fila?.na_fila.length && <span>{estado.fila.na_fila.length} na fila</span>}
    <span>Próxima rodada{" "}
      {proximo ?? (estado.proximo_ciclo
        ? <time dateTime={estado.proximo_ciclo}>{formatarDataHora(estado.proximo_ciclo)}</time> : "a definir")}</span>
    <span className="mente-linha-custo">
      <meter min={0} max={estado.limite_dia_usd > 0 ? estado.limite_dia_usd : 1} value={Math.min(estado.custo_hoje_usd, estado.limite_dia_usd || 1)}
        aria-label="Custo de hoje" aria-valuetext={textoCusto}/>
      <span>Custo de hoje {textoCusto}</span>
    </span>
    {uso && <>
      {uso.meta_dia > 0 && <span>Vídeo do dia {uso.geracoes_hoje} de {uso.meta_dia}</span>}
      <span>Longos {uso.geracoes} de {uso.max_geracoes} na semana</span>
      <span>Shorts {uso.shorts} de {uso.max_shorts} na semana</span>
      <span>Publicações {uso.publicacoes_7_dias} de {uso.max_publicacoes} na semana</span>
    </>}
  </section>;
}
