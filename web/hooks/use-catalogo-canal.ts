import { useEffect, useState } from "react";
import { studioRequest } from "../lib/api";
import type { VideoPublicado } from "../lib/midia-mapa";
import { catalogoPorRun } from "../lib/publicacao-run";

const PAGINAS_CATALOGO = 10;
const VALIDADE_MS = 5 * 60 * 1000;

/** Vídeos do canal no YouTube, página a página (até 10 páginas). */
export async function carregarCatalogoCanal(canal: string): Promise<VideoPublicado[]> {
  const videos: VideoPublicado[] = [];
  let cursor: string | null = null;
  for (let pagina = 0; pagina < PAGINAS_CATALOGO; pagina++) {
    const consulta: string = cursor ? "?cursor=" + encodeURIComponent(cursor) : "";
    const resposta: { videos: VideoPublicado[]; proximo_cursor: string | null } = await studioRequest(
      "/api/canais/" + encodeURIComponent(canal) + "/videos" + consulta);
    videos.push(...resposta.videos);
    cursor = resposta.proximo_cursor;
    if (!cursor) break;
  }
  return videos;
}

// Produção, Publicação e mapa leem o mesmo catálogo: uma busca serve as três telas.
const cache = new Map<string, { em: number; pedido: Promise<Map<string, VideoPublicado>> }>();

export function catalogoDoCanal(canal: string, carregar = carregarCatalogoCanal): Promise<Map<string, VideoPublicado>> {
  const guardado = cache.get(canal);
  if (guardado && Date.now() - guardado.em < VALIDADE_MS) return guardado.pedido;
  const pedido = carregar(canal).then(catalogoPorRun);
  pedido.catch(() => cache.delete(canal));
  cache.set(canal, { em: Date.now(), pedido });
  return pedido;
}

/**
 * Catálogo do canal indexado por execução. Vazio enquanto carrega ou quando o
 * canal não tem leitura do YouTube: a tela segue com o que a execução sabe.
 */
export function useCatalogoCanal(canal: string | null | undefined): Map<string, VideoPublicado> {
  const [catalogo, setCatalogo] = useState<Map<string, VideoPublicado>>(() => new Map());
  useEffect(() => {
    if (!canal) return;
    let ativo = true;
    catalogoDoCanal(canal).then((mapa) => { if (ativo) setCatalogo(mapa); }).catch(() => undefined);
    return () => { ativo = false; };
  }, [canal]);
  return catalogo;
}
