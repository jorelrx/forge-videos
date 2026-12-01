"use client";
import { hrefVinculo, semVinculo } from "../lib/vinculo";

/** Abre o consentimento do YouTube na mesma aba; o Google volta para esta página. */
export function LinkVinculo({ canalId, children, primario = false }: {
  canalId?: string; children: React.ReactNode; primario?: boolean;
}) {
  const retorno = typeof window === "undefined" ? "/"
    : semVinculo(location.pathname, location.search, location.hash);
  return <a className={primario ? "btn btn-primary" : "btn"} href={hrefVinculo(retorno, canalId)}>{children}</a>;
}
