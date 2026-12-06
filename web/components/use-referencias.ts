"use client";

import { useEffect, useMemo, useState } from "react";
import { fontesPorque, idsCandidatos, type FontesPorque, type ReferenciaTexto } from "../lib/mente-porque";

const MAXIMO = 50;
const VAZIO = new Map<string, ReferenciaTexto>();

/** Resolve os ids citados nos textos em título e link; falha deixa o texto como está. */
export function useReferencias(canal: string, textos: string[], fontes: FontesPorque = fontesPorque): Map<string, ReferenciaTexto> {
  const ids = useMemo(() => {
    const todos = new Set<string>();
    for (const t of textos) for (const i of idsCandidatos(t)) todos.add(i);
    return [...todos].slice(0, MAXIMO);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [textos.join("\u0000")]);
  const chave = ids.join(",");
  const [achadas, setAchadas] = useState<{ chave: string; mapa: Map<string, ReferenciaTexto> } | null>(null);

  useEffect(() => {
    if (ids.length === 0) return;
    let vivo = true;
    fontes.referencias(canal, ids).then(
      (r) => { if (vivo) setAchadas({ chave, mapa: new Map(r.referencias.map((x) => [x.id, x])) }); },
      () => { if (vivo) setAchadas({ chave, mapa: new Map() }); },
    );
    return () => { vivo = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canal, chave, fontes]);

  return achadas && achadas.chave === chave ? achadas.mapa : VAZIO;
}
