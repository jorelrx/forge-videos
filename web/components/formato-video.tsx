import React from "react";
import type { RunSummary } from "../lib/contracts";
import type { VideoPublicado } from "../lib/midia-mapa";
import { publicacaoDaRun, type PublicacaoDaRun } from "../lib/publicacao-run";
import { IconFormatoLongo, IconFormatoShort } from "./icons";

type RunComSnapshot = { config_snapshot?: Record<string, unknown> | null } | null | undefined;

/** Run do formato Short? Run antiga ou longa não grava `formato` no snapshot. */
export function ehShort(run?: RunComSnapshot): boolean {
  return run?.config_snapshot?.formato === "short";
}

export type Formato = "longo" | "short";

export function formatoDaRun(run?: RunComSnapshot): Formato {
  return ehShort(run) ? "short" : "longo";
}

/**
 * Etiqueta de formato. Forma e ícone diferem dos selos de status (que são
 * pílulas com ponto): o formato é atributo do vídeo, o status é do momento.
 */
export function TagFormato({ formato, proposta = false }: { formato: Formato; proposta?: boolean }) {
  const short = formato === "short";
  return (
    <span className="tag-formato" data-formato={formato} data-proposta={proposta || undefined}>
      {short ? <IconFormatoShort size={13} /> : <IconFormatoLongo size={13} />}
      {short ? "Short" : "Longo"}
    </span>
  );
}

/** "20 nov", "20 nov 2025" fora do ano corrente, "01 dez, 18:00" com hora. */
function dataCurta(valor: string | null | undefined, comHora = false, agora = new Date()): string | null {
  if (!valor) return null;
  const data = new Date(valor);
  if (Number.isNaN(data.getTime())) return null;
  const partes = Object.fromEntries(new Intl.DateTimeFormat("pt-BR", {
    day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit",
  }).formatToParts(data).map((p) => [p.type, p.value]));
  const mes = (partes.month ?? "").replace(".", "");
  let texto = `${partes.day} ${mes}`;
  if (data.getFullYear() !== agora.getFullYear()) texto += ` ${partes.year}`;
  if (comHora) texto += `, ${partes.hour}:${partes.minute}`;
  return texto;
}

const ROTULO: Record<PublicacaoDaRun["situacao"], string> = {
  publicado: "Publicado",
  agendado: "Agendado para",
  privado: "Enviado privado",
};

/** Publicação da execução, juntando o que ela gravou e o catálogo do canal. */
export function publicacaoDe(run: Pick<RunSummary, "run" | "publicacao">, catalogo?: Map<string, VideoPublicado>) {
  return publicacaoDaRun(run.publicacao, catalogo?.get(run.run.id));
}

/** "Publicado 21 nov" / "Agendado para 01 dez, 18:00" / "Enviado privado 24 nov". */
export function DataPublicacao({ publicacao, semPublicacao = "Não publicado" }: {
  publicacao: PublicacaoDaRun | null;
  semPublicacao?: string | null;
}) {
  if (!publicacao) return semPublicacao ? <span className="data-publicacao" data-situacao="nao">{semPublicacao}</span> : null;
  const data = dataCurta(publicacao.data, publicacao.situacao === "agendado");
  return (
    <span className="data-publicacao" data-situacao={publicacao.situacao}>
      {ROTULO[publicacao.situacao]}{data && <> <time dateTime={publicacao.data ?? undefined}>{data}</time></>}
    </span>
  );
}

export function DataCriado({ criadoEm }: { criadoEm: string | null | undefined }) {
  const criado = dataCurta(criadoEm);
  return criado ? <span className="data-criado">Criado <time dateTime={criadoEm ?? undefined}>{criado}</time></span> : null;
}

/** "Criado 20 nov · Publicado 21 nov"; sem envio, "Não publicado". */
export function DatasVideo({ criadoEm, publicacao, semPublicacao }: {
  criadoEm: string | null | undefined;
  publicacao: PublicacaoDaRun | null;
  semPublicacao?: string | null;
}) {
  return (
    <span className="datas-video">
      <DataCriado criadoEm={criadoEm} />
      <DataPublicacao publicacao={publicacao} semPublicacao={semPublicacao} />
    </span>
  );
}
