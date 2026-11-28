import React from "react";

/**
 * Texto da Mente com o markdown mínimo que ela escreve: parágrafos, quebras de
 * linha, listas, **negrito**, *itálico* e `código`. Tudo vira elemento React,
 * nunca HTML: um `<script>` no texto aparece como texto.
 */

const INLINE = /(\*\*[^*\n]+\*\*|`[^`\n]+`|\*[^*\s][^*\n]*\*)/g;

function inline(texto: string): React.ReactNode[] {
  return texto.split(INLINE).map((parte, i) => {
    if (parte.startsWith("**") && parte.endsWith("**") && parte.length > 4) return <strong key={i}>{parte.slice(2, -2)}</strong>;
    if (parte.startsWith("`") && parte.endsWith("`") && parte.length > 2) return <code key={i}>{parte.slice(1, -1)}</code>;
    if (parte.startsWith("*") && parte.endsWith("*") && parte.length > 2) return <em key={i}>{parte.slice(1, -1)}</em>;
    return parte;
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

export function TextoMente({ texto, className }: { texto: string; className?: string }) {
  return <div className={className ?? "mente-texto"}>
    {blocos(texto).map((b, i) => {
      if (b.tipo === "p") {
        return <p key={i}>{b.linhas.map((l, j) => <React.Fragment key={j}>{j > 0 && <br/>}{inline(l)}</React.Fragment>)}</p>;
      }
      const Lista = b.tipo === "ul" ? "ul" : "ol";
      return <Lista key={i}>{b.itens.map((item, j) => <li key={j}>{inline(item)}</li>)}</Lista>;
    })}
  </div>;
}
