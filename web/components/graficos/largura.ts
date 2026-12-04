"use client";

import { useLayoutEffect, useState } from "react";
import type { RefObject } from "react";

// Largura em px do elemento, para o gráfico desenhar 1 unidade de SVG = 1 px de CSS.
// Devolve `padrao` enquanto não mediu, com largura 0 ou sem ResizeObserver (jsdom, render estático).
export function useLargura(ref: RefObject<HTMLElement | null>, padrao = 640): number {
  const [medida, setMedida] = useState(0);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const medir = () => setMedida(Math.round(el.clientWidth));
    medir();
    const observador = new ResizeObserver(medir);
    observador.observe(el);
    return () => observador.disconnect();
  }, [ref]);

  return medida > 0 ? medida : padrao;
}
