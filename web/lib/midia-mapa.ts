import type { Artifact } from "./contracts";
import type { NoMapa } from "./mapa-conteudo";

/** Vídeo do catálogo do YouTube ligado a uma execução do Forge. */
export interface VideoPublicado {
  video_id: string;
  titulo: string;
  thumbnail: string | null;
  publicado_em: string | null;
  views_total?: number | null;
  curtidas_total?: number | null;
  comentarios_total?: number | null;
  run_id: string | null;
}

/** O que a página mostra de cada execução, tirado dos seus arquivos. */
export interface MidiaRun {
  capa: string | null;
  cenas: string[];
  video: string | null;
  resolucao: string | null;
  citacoes: number | null;
  passagens: number | null;
  legendas: number | null;
}

const MAX_CENAS = 12;

function numero(valor: unknown): number | null {
  return typeof valor === "number" && Number.isFinite(valor) ? valor : null;
}

/**
 * Resume os artefatos atuais de uma execução. `url` transforma o id do artefato
 * no endereço servido pela API (injetável para teste).
 */
export function resumirArtefatos(artefatos: Artifact[], url: (id: string) => string): MidiaRun {
  const atuais = artefatos.filter((a) => a.is_current !== false);
  const ultimo = (kind: string) => atuais.filter((a) => a.kind === kind).at(-1);
  const cenas = atuais
    .filter((a) => a.kind === "image.png")
    .sort((a, b) => a.relative_path.localeCompare(b.relative_path))
    .slice(0, MAX_CENAS)
    .map((a) => url(a.id));
  const capa = ultimo("thumbnail.jpg") ?? ultimo("abertura.thumbnail");
  const final = ultimo("video/final.mp4");
  return {
    capa: capa ? url(capa.id) : null,
    cenas,
    video: final ? url(final.id) : null,
    resolucao: typeof final?.metadata?.resolution === "string" ? final.metadata.resolution : null,
    citacoes: numero(ultimo("citacoes")?.metadata?.citations),
    passagens: numero(ultimo("research_bundle")?.metadata?.passage_count),
    legendas: numero(ultimo("legendas.srt")?.metadata?.deixas),
  };
}

/**
 * Imagem do cartão. Longo: a thumbnail feita pelo Forge, a do YouTube, ou a
 * primeira cena. Short: a primeira cena vertical, que mostra o vídeo de fato
 * (a miniatura do YouTube de um Short vem cortada em 16:9).
 */
export function imagemDoNo(no: NoMapa, midia?: MidiaRun, publicado?: VideoPublicado): string | null {
  if (no.tipo === "proposta") return null;
  if (no.tipo === "longo") return midia?.capa ?? publicado?.thumbnail ?? midia?.cenas[0] ?? null;
  return midia?.cenas[0] ?? publicado?.thumbnail ?? midia?.capa ?? null;
}
