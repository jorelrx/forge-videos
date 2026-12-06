import React from "react";
import { hrefReferencia, regexIds, type ReferenciaTexto } from "../lib/mente-porque";

/**
 * Texto da Mente com o markdown mínimo que ela escreve: parágrafos, quebras de
 * linha, listas, **negrito** e `código`. Tudo vira elemento React,
 * nunca HTML: um `<script>` no texto aparece como texto.
 */

const INLINE = /(\*\*[^*\n]+\*\*|`[^`\n]+`)/g;

interface Refs { canal: string; mapa: Map<string, ReferenciaTexto> }

/** Troca os ids resolvidos por link com o título; o resto segue texto. */
function comLinks(texto: string, refs: Refs | undefined): React.ReactNode {
  if (!refs || refs.mapa.size === 0) return texto;
  const saida: React.ReactNode[] = [];
  let fim = 0;
  for (const m of texto.matchAll(regexIds())) {
    const r = refs.mapa.get(m[0]);
    if (!r) continue;
    const ini = m.index ?? 0;
    if (ini > fim) saida.push(texto.slice(fim, ini));
    saida.push(<a key={ini} href={hrefReferencia(refs.canal, r)} title={r.id}>{r.titulo}</a>);
    fim = ini + m[0].length;
  }
  if (saida.length === 0) return texto;
  if (fim < texto.length) saida.push(texto.slice(fim));
  return saida;
}

function inline(texto: string, refs?: Refs): React.ReactNode[] {
  return texto.split(INLINE).map((parte, i) => {
    if (parte.startsWith("**") && parte.endsWith("**") && parte.length > 4) return <strong key={i}>{comLinks(parte.slice(2, -2), refs)}</strong>;
    if (parte.startsWith("`") && parte.endsWith("`") && parte.length > 2) return <code key={i}>{comLinks(parte.slice(1, -1), refs)}</code>;
    return <React.Fragment key={i}>{comLinks(parte, refs)}</React.Fragment>;
  });
}

type Bloco =
  | { tipo: "p"; linhas: string[] }
  | { tipo: "ul" | "ol"; itens: string[] };

const PONTO = /^[-*]\s+(.*)$/;
const NUMERO = /^\d+\.\s+(.*)$/;

function blocos(texto: string): Bloco[] {
  const saida: Bloco[] = [];
  for (const paragrafo of texto.replace(/\r\n/g, "\n").split(/\n\s*\n/)) {
    // Linha em branco encerra o bloco: o próximo parágrafo nunca se junta ao anterior.
    let atual = null as Bloco | null;
    for (const linha of paragrafo.split("\n")) {
      if (!linha.trim()) continue;
      const ponto = PONTO.exec(linha.trim());
      const numero = NUMERO.exec(linha.trim());
      const tipo = ponto ? "ul" : numero ? "ol" : "p";
      if (tipo === "p") {
        if (atual?.tipo === "p") atual.linhas.push(linha);
        else saida.push((atual = { tipo: "p", linhas: [linha] }));
      } else {
        const item = (ponto ?? numero)![1];
        if (atual?.tipo === tipo) atual.itens.push(item);
        else saida.push((atual = { tipo, itens: [item] }));
      }
    }
  }
  return saida;
}

export function TextoMente({ texto, className, referencias, canal }: {
  texto: string;
  className?: string;
  referencias?: Map<string, ReferenciaTexto>;
  canal?: string;
}) {
  const refs = referencias && canal ? { canal, mapa: referencias } : undefined;
  return <div className={className ?? "mente-texto"}>
    {blocos(texto).map((b, i) => {
      if (b.tipo === "p") {
        return <p key={i}>{b.linhas.map((l, j) => <React.Fragment key={j}>{j > 0 && <br/>}{inline(l, refs)}</React.Fragment>)}</p>;
      }
      const Lista = b.tipo === "ul" ? "ul" : "ol";
      return <Lista key={i}>{b.itens.map((item, j) => <li key={j}>{inline(item, refs)}</li>)}</Lista>;
    })}
  </div>;
}
