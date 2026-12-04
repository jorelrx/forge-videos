"use client";

import { useMemo, useState } from "react";
import type { KeyboardEvent, MouseEvent, ReactNode } from "react";

export type Sentido = "asc" | "desc";

export interface ColunaTabela<T> {
  id: string;
  titulo: string;
  numerica?: boolean;
  ordenavel?: boolean;
  valor: (linha: T) => string | number | null;
  celula?: (linha: T) => ReactNode;
}

function comparar(a: string | number, b: string | number): number {
  if (typeof a === "number" && typeof b === "number") return a - b;
  return String(a).localeCompare(String(b), "pt-BR");
}

function exibir(valor: string | number | null): string {
  if (valor === null) return "—";
  return typeof valor === "number" ? valor.toLocaleString("pt-BR") : valor;
}

// Elementos interativos dentro da célula tratam o próprio clique.
function veioDeInterativo(alvo: EventTarget, linha: Element): boolean {
  const el = (alvo as Element).closest?.("a, button, input, select, textarea");
  return el !== null && el !== undefined && linha.contains(el);
}

export function TabelaDados<T>({ colunas, linhas, chave, legenda, ordemInicial, aoOrdenar, aoClicarLinha, alturaMaxima, vazio = "Nenhum dado." }: {
  colunas: ColunaTabela<T>[];
  linhas: T[];
  chave: (linha: T) => string;
  legenda: string;
  ordemInicial?: { coluna: string; sentido: Sentido };
  aoOrdenar?: (coluna: string, sentido: Sentido) => void;
  aoClicarLinha?: (linha: T) => void;
  // px; com ela o invólucro rola na vertical e o cabeçalho fica fixo no topo.
  alturaMaxima?: number;
  vazio?: string;
}) {
  const [ordem, setOrdem] = useState<{ coluna: string; sentido: Sentido } | null>(ordemInicial ?? null);

  const exibidas = useMemo(() => {
    const coluna = ordem && !aoOrdenar ? colunas.find((c) => c.id === ordem.coluna) : undefined;
    if (!ordem || !coluna) return linhas;
    const fator = ordem.sentido === "asc" ? 1 : -1;
    return [...linhas].sort((x, y) => {
      const a = coluna.valor(x);
      const b = coluna.valor(y);
      if (a === null && b === null) return 0;
      if (a === null) return 1;
      if (b === null) return -1;
      return fator * comparar(a, b);
    });
  }, [linhas, colunas, ordem, aoOrdenar]);

  function ordenarPor(coluna: ColunaTabela<T>) {
    const sentido: Sentido = ordem?.coluna === coluna.id
      ? (ordem.sentido === "asc" ? "desc" : "asc")
      : (coluna.numerica ? "desc" : "asc");
    setOrdem({ coluna: coluna.id, sentido });
    aoOrdenar?.(coluna.id, sentido);
  }

  function aoClicar(linha: T, e: MouseEvent<HTMLTableRowElement>) {
    if (veioDeInterativo(e.target, e.currentTarget)) return;
    aoClicarLinha?.(linha);
  }

  function aoTeclar(linha: T, e: KeyboardEvent<HTMLTableRowElement>) {
    if (e.key !== "Enter" || e.target !== e.currentTarget) return;
    aoClicarLinha?.(linha);
  }

  return (
    <div
      className="table-wrap"
      style={alturaMaxima !== undefined ? { maxHeight: alturaMaxima, overflowY: "auto" } : undefined}
      data-rolagem={alturaMaxima !== undefined ? "" : undefined}
    >
      <table className="tabela-dados">
        <caption className="sr-only">{legenda}</caption>
        <thead>
          <tr>
            {colunas.map((c) => {
              const ativa = ordem?.coluna === c.id;
              const ariaSort = !c.ordenavel ? undefined : ativa ? (ordem.sentido === "asc" ? "ascending" : "descending") : "none";
              return (
                <th key={c.id} scope="col" className={c.numerica ? "num" : undefined} aria-sort={ariaSort}>
                  {c.ordenavel ? (
                    <button type="button" className="tabela-dados-ordem" onClick={() => ordenarPor(c)}>
                      {c.titulo}
                      {ativa ? <span className="tabela-dados-seta" aria-hidden="true">{ordem.sentido === "asc" ? "▲" : "▼"}</span> : null}
                    </button>
                  ) : c.titulo}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {exibidas.length === 0 ? (
            <tr><td colSpan={colunas.length} className="tabela-dados-vazio">{vazio}</td></tr>
          ) : exibidas.map((linha) => (
            <tr
              key={chave(linha)}
              className={aoClicarLinha ? "clicavel" : undefined}
              tabIndex={aoClicarLinha ? 0 : undefined}
              onClick={aoClicarLinha ? (e) => aoClicar(linha, e) : undefined}
              onKeyDown={aoClicarLinha ? (e) => aoTeclar(linha, e) : undefined}
            >
              {colunas.map((c) => (
                <td key={c.id} className={c.numerica ? "num" : undefined}>
                  {c.celula ? c.celula(linha) : exibir(c.valor(linha))}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
