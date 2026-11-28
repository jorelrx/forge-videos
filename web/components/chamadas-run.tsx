"use client";

import React from "react";
import { listChamadas } from "../lib/api";
import type { ChamadaResumo } from "../lib/contracts";
import { ChamadaDetalhe } from "./chamada-detalhe";

function duracao(ms: number | null): string {
  if (ms === null) return "—";
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export function ChamadasRun({ runId }: { runId: string }) {
  const [chamadas, setChamadas] = React.useState<ChamadaResumo[] | null>(null);
  const [erro, setErro] = React.useState<string | null>(null);
  const [aberta, setAberta] = React.useState<string | null>(null);

  React.useEffect(() => {
    let ativo = true;
    setChamadas(null);
    setErro(null);
    listChamadas(runId).then(
      (dados) => { if (ativo) setChamadas(dados); },
      () => { if (ativo) setErro("Não foi possível carregar as chamadas ao modelo."); },
    );
    return () => { ativo = false; };
  }, [runId]);

  const grupos = React.useMemo(() => {
    const mapa = new Map<string, ChamadaResumo[]>();
    for (const chamada of chamadas ?? []) {
      mapa.set(chamada.etapa, [...(mapa.get(chamada.etapa) ?? []), chamada]);
    }
    return [...mapa.entries()];
  }, [chamadas]);

  if (erro) return <p role="alert" className="chamadas-vazio">{erro}</p>;
  if (!chamadas) return <p className="chamadas-vazio">Carregando…</p>;
  if (chamadas.length === 0) return <p className="chamadas-vazio">Nenhuma chamada ao modelo registrada nesta execução.</p>;

  return (
    <div className="chamadas-run">
      {grupos.map(([etapa, itens]) => (
        <section key={etapa} className="chamadas-grupo" aria-label={etapa}>
          <h3>{etapa}</h3>
          <ul>
            {itens.map((chamada) => (
              <li key={chamada.id}>
                <button type="button" className="chamadas-linha" onClick={() => setAberta(chamada.id)}>
                  <span className="chamadas-no">{[chamada.no, chamada.subfase].filter(Boolean).join(" · ") || "—"}</span>
                  <span>{chamada.rodada !== null ? `rodada ${chamada.rodada}` : ""}</span>
                  <span>{duracao(chamada.duracao_ms)}</span>
                  <span>{chamada.tokens?.saida ?? "—"} tok</span>
                  <span className="chamadas-desfecho">{chamada.desfecho}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
      {aberta && <ChamadaDetalhe runId={runId} chamadaId={aberta} onClose={() => setAberta(null)} />}
    </div>
  );
}
