"use client";

import React from "react";
import {
  ApiError, aprovarPropostasShort, descartarPropostasShort, gerarPropostasShort, getShorts,
} from "../lib/api";
import type { LoteShortView, ShortsView } from "../lib/contracts";
import { formatDateTime } from "../lib/format";

/** Recarrega o painel enquanto um lote ainda está sendo gerado. */
const POLL_MS = 5000;

function mensagem(cause: unknown): string {
  if (cause instanceof ApiError) return cause.failure.message;
  return cause instanceof Error ? cause.message : "Falha inesperada ao falar com a API.";
}

export interface ShortsRunProps {
  runId: string;
  /** Mesma navegação que a fila e o histórico usam para focar uma run. */
  onOpenRun?: (runId: string) => void;
}

/**
 * Seção Shorts da página de uma run longa concluída: gera lotes de propostas,
 * mostra o estado de cada uma e produz as marcadas. Fica fora da página quando
 * a API diz que a run não é elegível.
 */
export function ShortsRun({ runId, onOpenRun }: ShortsRunProps) {
  const [view, setView] = React.useState<ShortsView | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [marcadas, setMarcadas] = React.useState<Set<string>>(new Set());

  const carregar = React.useCallback(async () => {
    try {
      setView(await getShorts(runId));
    } catch (cause) {
      setError(mensagem(cause));
    }
  }, [runId]);

  React.useEffect(() => { void carregar(); }, [carregar]);

  const gerando = view?.lotes.some((lote) => lote.status === "gerando") ?? false;
  React.useEffect(() => {
    if (!gerando) return;
    const timer = setInterval(() => { void carregar(); }, POLL_MS);
    return () => clearInterval(timer);
  }, [gerando, carregar]);

  async function agir(acao: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await acao();
    } catch (cause) {
      setError(mensagem(cause));
    } finally {
      setBusy(false);
    }
    await carregar();
  }

  if (!view?.elegivel) return null;

  const alternar = (id: string) => setMarcadas((atual) => {
    const proximo = new Set(atual);
    if (!proximo.delete(id)) proximo.add(id);
    return proximo;
  });

  const gerar = () => agir(() => gerarPropostasShort(runId));
  const produzir = () => agir(async () => {
    await aprovarPropostasShort(runId, [...marcadas]);
    setMarcadas(new Set());
  });
  const descartar = (id: string) => agir(async () => {
    await descartarPropostasShort(runId, [id]);
    setMarcadas((atual) => { const proximo = new Set(atual); proximo.delete(id); return proximo; });
  });

  const rotuloGerar = gerando ? "Gerando propostas…"
    : view.lotes.length > 0 ? "Gerar outras propostas" : "Gerar propostas";

  return (
    <section className="panel shorts-run" aria-label="Shorts">
      <header className="panel-heading">
        <h3>Shorts</h3>
        <button type="button" className="btn" onClick={gerar} disabled={gerando || busy}>{rotuloGerar}</button>
      </header>
      {error && <p className="pub-warning" role="alert">{error}</p>}
      {view.lotes.length === 0 && !gerando && (
        <p className="muted">Gere até 5 propostas de Short a partir deste vídeo e escolha quais produzir.</p>
      )}
      {view.lotes.map((lote) => (
        <Lote key={lote.id} lote={lote} marcadas={marcadas} busy={busy}
          onToggle={alternar} onDescartar={descartar} onOpenRun={onOpenRun} />
      ))}
      {marcadas.size > 0 && (
        <button type="button" className="btn btn-primary" onClick={produzir} disabled={busy}>
          Produzir selecionados
        </button>
      )}
    </section>
  );
}

interface LoteProps {
  lote: LoteShortView;
  marcadas: Set<string>;
  busy: boolean;
  onToggle: (id: string) => void;
  onDescartar: (id: string) => void;
  onOpenRun?: (runId: string) => void;
}

function Lote({ lote, marcadas, busy, onToggle, onDescartar, onOpenRun }: LoteProps) {
  return (
    <article className="shorts-lote">
      <header>
        <b>Lote de {formatDateTime(lote.criado_em)}</b>
        {lote.desatualizado && <span className="badge badge-warn">Desatualizado</span>}
        {lote.status === "gerando" && <small>Gerando…</small>}
      </header>
      {lote.desatualizado && (
        <small>O roteiro mudou depois deste lote; as propostas pendentes não podem mais ser produzidas.</small>
      )}
      {lote.status === "falhou" && <p className="pub-warning">Lote falhou: {lote.erro ?? "erro desconhecido"}</p>}
      {lote.descartes.length > 0 && (
        <details className="source-details">
          <summary>{lote.descartes.length} {lote.descartes.length === 1 ? "proposta caiu" : "propostas caíram"}</summary>
          <ul>{lote.descartes.map((d, i) => <li key={`${d.indice}-${i}`}>{d.motivo}</li>)}</ul>
        </details>
      )}
      <ul className="shorts-propostas">
        {lote.propostas.map((p) => {
          const selecionavel = p.status === "proposta" && !lote.desatualizado;
          return (
            <li key={p.id} data-status={p.status}>
              {selecionavel && (
                <input type="checkbox" aria-label={`Selecionar ${p.proposta.gancho}`}
                  checked={marcadas.has(p.id)} onChange={() => onToggle(p.id)} />
              )}
              <div>
                <b>{p.proposta.gancho}</b>
                <p>{p.proposta.ideia}</p>
                <small>{p.proposta.trecho_base.secao}: “{p.proposta.trecho_base.trecho}”</small>
                <small>Fontes: {p.proposta.fontes.join(", ")}</small>
                {p.status === "aprovada" && p.short_run_id && (
                  <a href={`#/producao?run=${encodeURIComponent(p.short_run_id)}`}
                    onClick={(event) => { event.preventDefault(); onOpenRun?.(p.short_run_id!); }}>
                    Abrir Short
                  </a>
                )}
                {p.status === "descartada" && <small>Descartada</small>}
              </div>
              {p.status === "proposta" && (
                <button type="button" className="btn" disabled={busy}
                  aria-label={`Descartar ${p.proposta.gancho}`} onClick={() => onDescartar(p.id)}>
                  Descartar
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </article>
  );
}
