"use client";

import React from "react";
import {
  ApiError, aprovarPropostasShort, descartarPropostasShort, gerarPropostasShort, getRunStatus, getShorts,
} from "../lib/api";
import { RunStatusBadge } from "./status-badge";
import type { LoteShortView, ShortsView } from "../lib/contracts";
import { formatDateTime } from "../lib/format";

/** Recarrega o painel enquanto um lote ainda está sendo gerado. */
const POLL_MS = 5000;

/** Máximo de propostas por pedido de produção; o servidor recusa mais que isso. */
const MAX_SELECAO = 5;

/**
 * Estados em que o painel para de consultar a run do Short. `paused` espera uma
 * ação do criador e `interrupted` não avança sozinho; a tela recarrega quando a
 * seção é aberta de novo. `desconhecido` é o marcador local de consulta que falhou.
 */
const ESTADOS_FINAIS = new Set(["completed", "failed", "cancelled", "interrupted", "paused", "desconhecido"]);

/** Falhas seguidas de `getRunStatus` até o Short sair do polling. */
const MAX_FALHAS = 3;

const MENSAGENS_POR_CODIGO: Record<string, string> = {
  run_inelegivel_shorts: "Só um vídeo longo concluído oferece propostas de Short.",
  lote_em_andamento: "Já existe um lote de propostas em geração para este vídeo.",
  lote_desatualizado: "O roteiro mudou depois deste lote; gere um novo lote de propostas.",
  proposta_descartada: "Uma das propostas marcadas já foi descartada; desmarque-a e tente de novo.",
};

const ERROS_DE_LOTE: Record<string, string> = {
  geracao_indisponivel: "o modelo não respondeu; tente gerar de novo.",
  roteiro_mudou: "o roteiro mudou durante a geração; gere um novo lote.",
};

function mensagem(cause: unknown): string {
  if (cause instanceof ApiError) {
    const { status, code, message } = cause.failure;
    if (MENSAGENS_POR_CODIGO[code]) return MENSAGENS_POR_CODIGO[code];
    if (status === 422) {
      if (/at most \d+ item/i.test(message)) return `Escolha no máximo ${MAX_SELECAO} propostas por vez.`;
      if (/at least \d+ item/i.test(message)) return "Escolha ao menos uma proposta.";
      return `Seleção inválida: ${message}`;
    }
    return message;
  }
  return cause instanceof Error ? cause.message : "Falha inesperada ao falar com a API.";
}

function erroDoLote(erro: string | null): string {
  if (!erro) return "erro desconhecido";
  if (ERROS_DE_LOTE[erro]) return ERROS_DE_LOTE[erro];
  if (erro.startsWith("nenhuma proposta de Short válida")) {
    return "nenhuma proposta passou na validação; veja os motivos abaixo e gere de novo.";
  }
  return erro;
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
  const [estados, setEstados] = React.useState<Record<string, string>>({});

  // Run em foco agora (null depois do unmount). Cada operação assíncrona compara
  // o runId com que começou contra este: o que vem de outra run é descartado.
  const runAtual = React.useRef<string | null>(runId);
  const falhas = React.useRef<Record<string, number>>({});
  const falhasLista = React.useRef(0);
  // O erro na tela veio da consulta (some quando a consulta volta) ou de uma ação (fica).
  const erroDeCarga = React.useRef(false);
  const [parado, setParado] = React.useState(false);
  React.useEffect(() => {
    runAtual.current = runId;
    falhas.current = {};
    falhasLista.current = 0;
    setView(null);
    setEstados({});
    erroDeCarga.current = false;
    setError(null);
    setParado(false);
    setBusy(false);
    return () => { runAtual.current = null; };
  }, [runId]);

  const carregar = React.useCallback(async () => {
    const vivo = () => runAtual.current === runId;
    try {
      const atual = await getShorts(runId);
      if (!vivo()) return;
      falhasLista.current = 0;
      if (erroDeCarga.current) { erroDeCarga.current = false; setError(null); }
      setView(atual);
      // Uma consulta por Short produzido; o estado de cada run vem da API de runs.
      const ids = atual.lotes.flatMap((l) => l.propostas)
        .flatMap((p) => (p.status === "aprovada" && p.short_run_id ? [p.short_run_id] : []));
      const novos = await Promise.all(ids.map(async (id) => {
        try {
          const status = await getRunStatus(id);
          falhas.current[id] = 0;
          return [id, status] as const;
        } catch {
          falhas.current[id] = (falhas.current[id] ?? 0) + 1;
          return falhas.current[id] >= MAX_FALHAS ? [id, "desconhecido"] as const : null;
        }
      }));
      if (!vivo()) return;
      setEstados((antes) => {
        const proximo = { ...antes };
        for (const item of novos) if (item) proximo[item[0]] = item[1];
        return proximo;
      });
    } catch (cause) {
      if (!vivo()) return;
      falhasLista.current += 1;
      if (falhasLista.current >= MAX_FALHAS) setParado(true);
      erroDeCarga.current = true;
      setError(mensagem(cause));
    }
  }, [runId]);

  const tentarDeNovo = () => {
    erroDeCarga.current = true;
    setError(null);
    setParado(false);
    falhasLista.current = 0;
    void carregar();
  };

  React.useEffect(() => { void carregar(); }, [carregar]);

  const gerando = view?.lotes.some((lote) => lote.status === "gerando") ?? false;
  const shortsEmAndamento = view?.lotes.some((lote) => lote.propostas.some((p) => (
    p.status === "aprovada" && p.short_run_id && !ESTADOS_FINAIS.has(estados[p.short_run_id] ?? "")
  ))) ?? false;
  const recarregar = (gerando || shortsEmAndamento) && !parado;
  React.useEffect(() => {
    if (!recarregar) return;
    const timer = setInterval(() => { void carregar(); }, POLL_MS);
    return () => clearInterval(timer);
  }, [recarregar, carregar]);

  async function agir(acao: () => Promise<unknown>) {
    const vivo = () => runAtual.current === runId;
    setBusy(true);
    erroDeCarga.current = false;
    setError(null);
    try {
      await acao();
    } catch (cause) {
      if (vivo()) setError(mensagem(cause));
    } finally {
      if (vivo()) setBusy(false);
    }
    await carregar();
  }

  if (!view && error) {
    return (
      <section className="panel shorts-run" aria-label="Shorts">
        <header className="panel-heading">
          <h3>Shorts</h3>
          <button type="button" className="btn" onClick={tentarDeNovo}>Tentar de novo</button>
        </header>
        <p className="pub-warning" role="alert">{error}</p>
      </section>
    );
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
      {parado && <button type="button" className="btn" onClick={tentarDeNovo}>Tentar de novo</button>}
      {view.lotes.length === 0 && !gerando && (
        <p className="muted">Gere até 5 propostas de Short a partir deste vídeo e escolha quais produzir.</p>
      )}
      {view.lotes.map((lote) => (
        <Lote key={lote.id} lote={lote} marcadas={marcadas} busy={busy} estados={estados}
          onToggle={alternar} onDescartar={descartar} onOpenRun={onOpenRun} />
      ))}
      {marcadas.size > 0 && (
        <button type="button" className="btn btn-primary" onClick={produzir} disabled={busy}>
          Produzir selecionados
        </button>
      )}
      {marcadas.size >= MAX_SELECAO && (
        <small className="muted">Máximo de {MAX_SELECAO} propostas por vez.</small>
      )}
    </section>
  );
}

interface LoteProps {
  lote: LoteShortView;
  marcadas: Set<string>;
  busy: boolean;
  estados: Record<string, string>;
  onToggle: (id: string) => void;
  onDescartar: (id: string) => void;
  onOpenRun?: (runId: string) => void;
}

function Lote({ lote, marcadas, busy, estados, onToggle, onDescartar, onOpenRun }: LoteProps) {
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
      {lote.status === "falhou" && <p className="pub-warning">Lote falhou: {erroDoLote(lote.erro)}</p>}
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
                  checked={marcadas.has(p.id)}
                  disabled={!marcadas.has(p.id) && marcadas.size >= MAX_SELECAO} onChange={() => onToggle(p.id)} />
              )}
              <div>
                <b>{p.proposta.gancho}</b>
                <p>{p.proposta.ideia}</p>
                <small>{p.proposta.trecho_base.secao}: “{p.proposta.trecho_base.trecho}”</small>
                <small>Fontes: {p.proposta.fontes.join(", ")}</small>
                {p.status === "aprovada" && p.short_run_id && (
                  <span className="shorts-produzido">
                    <RunStatusBadge status={estados[p.short_run_id]} />
                    <a href={`#/producao?run=${encodeURIComponent(p.short_run_id)}`}
                      onClick={(event) => { event.preventDefault(); onOpenRun?.(p.short_run_id!); }}>
                      Abrir Short
                    </a>
                  </span>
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
