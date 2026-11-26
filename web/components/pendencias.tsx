import React from "react";
import { JANELA_FALHAS_DIAS, type Pendencia } from "../lib/pendencias";
import { IconAlert, IconArrowRight, IconPause } from "./icons";

const TOM: Record<Pendencia["tipo"], string> = { decisao: "warn", pausada: "neutral", falha: "fail" };
const ROTULO: Record<Pendencia["tipo"], string> = { decisao: "Decisão", pausada: "Pausada", falha: "Falha" };

function quando(iso: string | null): string {
  if (!iso) return "";
  const data = new Date(iso);
  if (Number.isNaN(data.getTime())) return "";
  return data.toLocaleString("pt-BR", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}

/**
 * Tudo o que está parado esperando o operador, no topo da Produção: decisões
 * editoriais, pausas e falhas recentes, cada uma com o botão que leva até ela.
 */
export function PendenciasPanel({
  itens,
  focoId,
  abrir,
}: {
  itens: Pendencia[];
  focoId: string | null;
  abrir: (runId: string) => void;
}) {
  if (itens.length === 0) return null;
  return (
    <section className="panel pendencias" aria-labelledby="pendencias-titulo">
      <div className="panel-heading">
        <h2 id="pendencias-titulo">Precisa de você</h2>
        <span>
          {itens.length} {itens.length === 1 ? "item" : "itens"} · falhas dos últimos {JANELA_FALHAS_DIAS} dias
        </span>
      </div>
      <ul className="pendencias-lista">
        {itens.map((item) => {
          const aberto = item.runId === focoId;
          return (
            <li key={item.runId} className={`pendencia tone-${TOM[item.tipo]}`} data-aberta={aberto || undefined}>
              <span className="pendencia-icone" aria-hidden="true">
                {item.tipo === "pausada" ? <IconPause size={15} /> : <IconAlert size={15} />}
              </span>
              <div className="pendencia-corpo">
                <b className="pendencia-tema">{item.tema}</b>
                <span className="pendencia-acao">
                  <span className="pendencia-tipo">{ROTULO[item.tipo]}</span> {item.acao}
                  {item.desde && <time className="pendencia-quando"> · {quando(item.desde)}</time>}
                </span>
              </div>
              {aberto ? (
                <span className="pendencia-aberta">Aberta abaixo</span>
              ) : (
                <button
                  type="button"
                  className={item.tipo === "decisao" ? "btn btn-primary btn-sm" : "btn btn-sm"}
                  onClick={() => abrir(item.runId)}
                >
                  {item.botao}
                  <span className="sr-only">: {item.tema}</span>
                  <IconArrowRight size={13} />
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
