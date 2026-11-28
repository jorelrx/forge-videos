"use client";

import React from "react";
import { ApiError, getChamada } from "../lib/api";
import type { ChamadaModelo } from "../lib/contracts";

type Secao = { titulo: string; texto: string };

const PAPEIS: Record<string, string> = {
  system: "Sistema",
  user: "Usuário",
  assistant: "Assistente",
};

function modeloDa(chamada: ChamadaModelo): string {
  return [chamada.provider, chamada.modelo].filter(Boolean).join(" / ") || "—";
}

function tentativasDa(chamada: ChamadaModelo): string {
  const lista = chamada.tentativas ?? [];
  if (lista.length === 0) return "0";
  return lista
    .map((t, i) => `${i + 1}: max_tokens ${num(t.max_tokens)} · ${t.finish_reason ?? "—"}`)
    .join("; ");
}

function secoesDa(chamada: ChamadaModelo): Secao[] {
  const secoes: Secao[] = [];
  for (const m of chamada.mensagens) {
    secoes.push({ titulo: PAPEIS[m.papel] ?? String(m.papel), texto: m.conteudo });
  }
  if (chamada.resposta) secoes.push({ titulo: "Resposta", texto: chamada.resposta });
  if (chamada.estruturado !== null && chamada.estruturado !== undefined) {
    secoes.push({ titulo: "Estruturado", texto: JSON.stringify(chamada.estruturado, null, 2) });
  }
  if (chamada.raciocinio) secoes.push({ titulo: "Raciocínio", texto: chamada.raciocinio });
  return secoes.filter((s) => s.texto.trim() !== "");
}

function mensagemDeErro(error: unknown): string {
  if (error instanceof ApiError) {
    return `Não foi possível carregar a chamada (HTTP ${error.failure.status}).`;
  }
  return "Não foi possível carregar a chamada.";
}

export function duracao(ms: number | null): string {
  if (ms === null) return "—";
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

function num(valor: number | null | undefined): string {
  return valor === null || valor === undefined ? "—" : String(valor);
}

export function ChamadaDetalhe({
  runId,
  chamadaId,
  onClose,
}: {
  runId: string;
  chamadaId: string;
  onClose: () => void;
}) {
  const dialogRef = React.useRef<HTMLDialogElement>(null);
  const [chamada, setChamada] = React.useState<ChamadaModelo | null>(null);
  const [erro, setErro] = React.useState<string | null>(null);

  React.useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog || dialog.open) return;
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
  }, []);

  React.useEffect(() => {
    let ativo = true;
    setChamada(null);
    setErro(null);
    getChamada(runId, chamadaId).then(
      (dados) => { if (ativo) setChamada(dados); },
      (error: unknown) => { if (ativo) setErro(mensagemDeErro(error)); },
    );
    return () => { ativo = false; };
  }, [runId, chamadaId]);

  const copiar = (texto: string) => {
    void navigator.clipboard?.writeText(texto);
  };

  return (
    <dialog ref={dialogRef} className="chamada-detalhe" aria-label="Detalhe da chamada ao modelo" onClose={onClose} onCancel={onClose}>
      <header className="chamada-head">
        <h2>Chamada ao modelo</h2>
        <button type="button" onClick={onClose}>Fechar</button>
      </header>
      {erro && <p role="alert" className="chamada-erro">{erro}</p>}
      {!erro && !chamada && <p className="chamada-carregando">Carregando…</p>}
      {chamada && (
        <>
          <dl className="chamada-meta">
            <div><dt>Etapa</dt><dd>{chamada.etapa}</dd></div>
            <div><dt>Nó</dt><dd>{chamada.no ?? "—"}</dd></div>
            <div><dt>Subfase</dt><dd>{chamada.subfase ?? "—"}</dd></div>
            <div><dt>Rodada</dt><dd>{num(chamada.rodada)}</dd></div>
            <div><dt>Modelo</dt><dd>{modeloDa(chamada)}</dd></div>
            <div><dt>Duração</dt><dd>{duracao(chamada.duracao_ms)}</dd></div>
            <div><dt>Tokens</dt><dd>{num(chamada.tokens?.entrada)} entrada · {num(chamada.tokens?.saida)} saída</dd></div>
            <div><dt>Desfecho</dt><dd>{chamada.desfecho}</dd></div>
            <div><dt>Tentativas</dt><dd>{tentativasDa(chamada)}</dd></div>
            {chamada.erro && <div><dt>Erro</dt><dd>{chamada.erro}</dd></div>}
          </dl>
          {secoesDa(chamada).map((secao, indice) => (
            <details key={`${secao.titulo}-${indice}`} className="chamada-secao">
              <summary>
                <span>{secao.titulo}</span>
                <button
                  type="button"
                  aria-label={`Copiar ${secao.titulo}`}
                  onClick={(event) => { event.preventDefault(); event.stopPropagation(); copiar(secao.texto); }}
                >Copiar</button>
              </summary>
              <pre>{secao.texto}</pre>
            </details>
          ))}
        </>
      )}
    </dialog>
  );
}
