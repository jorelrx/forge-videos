import type { VideoPublicado } from "./midia-mapa";

/**
 * Onde a execução está no YouTube. A data do catálogo do canal é a publicação
 * real (o YouTube diz quando o vídeo ficou público); o `publicacao.json` da run
 * sabe do agendamento e do envio privado, que o catálogo não mostra.
 */
export type SituacaoPublicacao = "publicado" | "agendado" | "privado";

export interface PublicacaoResumo {
  video_id: string;
  publicar_em?: string | null;
  enviado_em?: string | null;
}

export interface PublicacaoDaRun {
  situacao: SituacaoPublicacao;
  data: string | null;
  videoId: string | null;
}

function instante(valor: string | null | undefined): number | null {
  if (!valor) return null;
  const ms = new Date(valor).getTime();
  return Number.isNaN(ms) ? null : ms;
}

export function publicacaoDaRun(
  resumo: PublicacaoResumo | null | undefined,
  catalogo: VideoPublicado | null | undefined,
  agora: Date = new Date(),
): PublicacaoDaRun | null {
  const agendada = instante(resumo?.publicar_em);
  // Agendamento futuro vence o catálogo: o vídeo ainda não está no ar.
  if (resumo && agendada != null && agendada > agora.getTime()) {
    return { situacao: "agendado", data: resumo.publicar_em ?? null, videoId: resumo.video_id };
  }
  if (catalogo?.publicado_em) {
    return { situacao: "publicado", data: catalogo.publicado_em, videoId: catalogo.video_id };
  }
  if (!resumo) return null;
  if (agendada != null) return { situacao: "publicado", data: resumo.publicar_em ?? null, videoId: resumo.video_id };
  return { situacao: "privado", data: resumo.enviado_em ?? null, videoId: resumo.video_id };
}

/** Catálogo do canal indexado pela execução do Forge que gerou cada vídeo. */
export function catalogoPorRun(videos: VideoPublicado[]): Map<string, VideoPublicado> {
  const mapa = new Map<string, VideoPublicado>();
  for (const video of videos) if (video.run_id && !mapa.has(video.run_id)) mapa.set(video.run_id, video);
  return mapa;
}
