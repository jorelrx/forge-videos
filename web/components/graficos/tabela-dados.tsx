"use client";

import { useMemo, useState } from "react";
import type { MouseEvent, ReactNode } from "react";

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

export interface OrdemTabela { coluna: string; sentido: Sentido }

export function TabelaDados<T>({ colunas, linhas, chave, legenda, ordemInicial, ordem: ordemControlada, aoOrdenar, aoClicarLinha, alturaMaxima, vazio = "Nenhum dado." }: {
  colunas: ColunaTabela<T>[];
  linhas: T[];
  chave: (linha: T) => string;
  legenda: string;
  ordemInicial?: OrdemTabela;
  // Ordem controlada: a seta segue a prop, as linhas ficam como vieram e o clique só chama `aoOrdenar`
  // (quem controla ordena, por exemplo no servidor). `null` é controlada e sem ordem.
  ordem?: OrdemTabela | null;
  aoOrdenar?: (coluna: string, sentido: Sentido) => void;
  aoClicarLinha?: (linha: T) => void;
  // px; com ela o invólucro rola na vertical e o cabeçalho fica fixo no topo.
  alturaMaxima?: number;
  vazio?: string;
}) {
  const [ordemLocal, setOrdemLocal] = useState<OrdemTabela | null>(ordemInicial ?? null);
  const controlada = ordemControlada !== undefined;
  const ordem = controlada ? ordemControlada : ordemLocal;
  const ordenaAqui = !controlada && !aoOrdenar;

  const exibidas = useMemo(() => {
    const coluna = ordem && ordenaAqui ? colunas.find((c) => c.id === ordem.coluna) : undefined;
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
  }, [linhas, colunas, ordem, ordenaAqui]);

  function ordenarPor(coluna: ColunaTabela<T>) {
    const sentido: Sentido = ordem?.coluna === coluna.id
      ? (ordem.sentido === "asc" ? "desc" : "asc")
      : (coluna.numerica ? "desc" : "asc");
    if (!controlada) setOrdemLocal({ coluna: coluna.id, sentido });
    aoOrdenar?.(coluna.id, sentido);
  }

  function aoClicar(linha: T, e: MouseEvent<HTMLTableRowElement>) {
    if (veioDeInterativo(e.target, e.currentTarget)) return;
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
              onClick={aoClicarLinha ? (e) => aoClicar(linha, e) : undefined}
            >
              {colunas.map((c, k) => (
                <td key={c.id} className={c.numerica ? "num" : undefined}>
                  {c.celula ? c.celula(linha) : aoClicarLinha && k === 0 ? (
                    // A parada de teclado da linha: sem `celula` própria, o texto vira o botão que a abre.
                    <button type="button" className="tabela-dados-linha-botao" onClick={() => aoClicarLinha(linha)}>
                      {exibir(c.valor(linha))}
                    </button>
                  ) : exibir(c.valor(linha))}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
