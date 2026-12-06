"use client";

import { createContext, useContext } from "react";

/** O que as abas da Mente podem pedir à página: abrir o porquê de um vídeo ou perguntar algo à Mente. */
export interface AcoesMente {
  onPorque: (runId: string, origem: HTMLElement | null) => void;
  onPerguntar: (texto: string, origem: HTMLElement | null) => void;
}

export const AcoesMenteContext = createContext<AcoesMente>({ onPorque: () => {}, onPerguntar: () => {} });

export const useAcoesMente = () => useContext(AcoesMenteContext);
