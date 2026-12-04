"use client";

import { useCallback, useRef, useState } from "react";
import type { FocusEvent, PointerEvent, ReactNode, RefObject } from "react";

export interface ConteudoDica { valor: string; linhas?: string[] }

export interface PropsDeAlvo {
  tabIndex: 0;
  "aria-label": string;
  onPointerEnter: (e: PointerEvent) => void;
  onPointerLeave: () => void;
  onFocus: (e: FocusEvent) => void;
  onBlur: () => void;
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

  const alvo = useCallback((conteudo: ConteudoDica): PropsDeAlvo => ({
    tabIndex: 0,
    "aria-label": [conteudo.valor, ...(conteudo.linhas ?? [])].join(". "),
    onPointerEnter: (e) => mostrar(conteudo, e.currentTarget),
    onPointerLeave: esconder,
    onFocus: (e) => mostrar(conteudo, e.currentTarget),
    onBlur: esconder,
  }), [mostrar, esconder]);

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
