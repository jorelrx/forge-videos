"use client";

import { useCallback, useLayoutEffect, useRef, useState } from "react";
import type { FocusEvent, KeyboardEvent, PointerEvent, ReactNode, RefObject } from "react";

export interface ConteudoDica { valor: string; linhas?: string[] }

export interface PropsDeAlvo {
  role: "img";
  "data-marca": "";
  tabIndex: 0 | -1;
  "aria-label": string;
  onPointerEnter: (e: PointerEvent) => void;
  onPointerLeave: (e: PointerEvent) => void;
  onFocus: (e: FocusEvent) => void;
  onBlur: () => void;
  onKeyDown: (e: KeyboardEvent) => void;
}

interface EstadoDica { conteudo: ConteudoDica; x: number; y: number; abaixo: boolean }

const LARGURA_MAXIMA = 260;
const ALTURA_ESTIMADA = 64;
const FOLGA = 8;

export function useDica(): {
  refRaiz: RefObject<HTMLDivElement | null>;
  alvo: (conteudo: ConteudoDica) => PropsDeAlvo;
  mostrar: (conteudo: ConteudoDica, ancora: Element | { x: number; y: number }) => void;
  esconder: () => void;
  dica: ReactNode;
} {
  const refRaiz = useRef<HTMLDivElement | null>(null);
  const [estado, setEstado] = useState<EstadoDica | null>(null);

  const mostrar = useCallback((conteudo: ConteudoDica, ancora: Element | { x: number; y: number }) => {
    const raiz = refRaiz.current?.getBoundingClientRect();
    let centro: number;
    let topo: number;
    let base: number;
    if ("getBoundingClientRect" in ancora) {
      const r = ancora.getBoundingClientRect();
      centro = r.left + r.width / 2 - (raiz?.left ?? 0);
      topo = r.top - (raiz?.top ?? 0);
      base = r.bottom - (raiz?.top ?? 0);
    } else {
      centro = ancora.x;
      topo = ancora.y;
      base = ancora.y;
    }
    const largura = raiz?.width ?? 0;
    const metade = LARGURA_MAXIMA / 2;
    // Nunca passa das bordas laterais da raiz (só se a raiz comporta a dica).
    const x = largura > LARGURA_MAXIMA ? Math.min(Math.max(centro, metade), largura - metade) : centro;
    const abaixo = topo - FOLGA - ALTURA_ESTIMADA < 0 && raiz !== undefined && raiz.height > 0;
    setEstado({ conteudo, x, y: abaixo ? base + FOLGA : topo - FOLGA, abaixo });
  }, []);

  const esconder = useCallback(() => setEstado(null), []);

  // Foco itinerante: um único Tab por gráfico. A ordem das marcas é a do DOM; a ativa fica num ref e o
  // atributo é reafirmado depois de todo render (o React só toca em `tabindex` quando a prop muda).
  const ativa = useRef(0);
  const marcas = useCallback((): HTMLElement[] =>
    Array.from(refRaiz.current?.querySelectorAll<HTMLElement>("[data-marca]") ?? []), []);
  const aplicar = useCallback(() => {
    const lista = marcas();
    if (lista.length === 0) return;
    ativa.current = Math.min(Math.max(0, ativa.current), lista.length - 1);
    lista.forEach((el, i) => el.setAttribute("tabindex", i === ativa.current ? "0" : "-1"));
  }, [marcas]);
  useLayoutEffect(aplicar);

  const alvo = useCallback((conteudo: ConteudoDica): PropsDeAlvo => ({
    role: "img",
    "data-marca": "",
    tabIndex: -1,
    "aria-label": [conteudo.valor, ...(conteudo.linhas ?? [])].join(". "),
    onPointerEnter: (e) => mostrar(conteudo, e.currentTarget),
    // Marca focada mantém a dica quando o mouse sai.
    onPointerLeave: (e) => { if (e.currentTarget !== document.activeElement) esconder(); },
    onFocus: (e) => {
      const i = marcas().indexOf(e.currentTarget as HTMLElement);
      if (i >= 0) { ativa.current = i; aplicar(); }
      mostrar(conteudo, e.currentTarget);
    },
    onBlur: esconder,
    onKeyDown: (e) => {
      if (e.key === "Escape") { esconder(); return; }
      if (e.altKey || e.ctrlKey || e.metaKey) return;
      const lista = marcas();
      const atual = lista.indexOf(e.currentTarget as HTMLElement);
      if (atual < 0) return;
      let destino: number;
      if (e.key === "ArrowRight" || e.key === "ArrowDown") destino = Math.min(lista.length - 1, atual + 1);
      else if (e.key === "ArrowLeft" || e.key === "ArrowUp") destino = Math.max(0, atual - 1);
      else if (e.key === "Home") destino = 0;
      else if (e.key === "End") destino = lista.length - 1;
      else return;
      e.preventDefault();
      if (destino !== atual) lista[destino].focus();
    },
  }), [mostrar, esconder, marcas, aplicar]);

  const dica = estado ? (
    <div
      role="tooltip"
      className="grafico-dica"
      data-abaixo={estado.abaixo ? "" : undefined}
      style={{ left: estado.x, top: estado.y }}
    >
      <strong>{estado.conteudo.valor}</strong>
      {estado.conteudo.linhas?.map((linha, i) => <span key={i}>{linha}</span>)}
    </div>
  ) : null;

  return { refRaiz, alvo, mostrar, esconder, dica };
}
