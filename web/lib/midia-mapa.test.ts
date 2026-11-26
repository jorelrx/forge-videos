import { describe, expect, it } from "vitest";
import { imagemDoNo, resumirArtefatos } from "./midia-mapa";
import type { Artifact } from "./contracts";
import type { NoMapa } from "./mapa-conteudo";

const art = (id: string, kind: string, relative_path = kind, metadata: Record<string, unknown> = {}) =>
  ({ id, kind, relative_path, metadata, is_current: true }) as unknown as Artifact;

describe("mídia do mapa", () => {
  const midia = resumirArtefatos([
    art("c2", "image.png", "video/images/i002.png"),
    art("c1", "image.png", "video/images/i001.png"),
    art("t", "thumbnail.jpg"),
    art("v", "video/final.mp4", "video/final.mp4", { resolution: "1920x1080" }),
    art("ci", "citacoes", "video/citacoes.json", { citations: 4 }),
    art("rb", "research_bundle", "video/research.json", { passage_count: 59 }),
  ], (id) => "/a/" + id);

  it("resume capa, cenas em ordem, vídeo e números", () => {
    expect(midia).toEqual({
      capa: "/a/t", cenas: ["/a/c1", "/a/c2"], video: "/a/v", resolucao: "1920x1080",
      citacoes: 4, passagens: 59, legendas: null,
    });
  });

  it("longo usa a capa; Short usa a primeira cena vertical; proposta não tem imagem", () => {
    const no = (tipo: NoMapa["tipo"]) => ({ tipo }) as NoMapa;
    const publicado = { video_id: "x", titulo: "t", thumbnail: "https://i.ytimg.com/x.jpg", publicado_em: null, run_id: "r" };
    expect(imagemDoNo(no("longo"), midia, publicado)).toBe("/a/t");
    expect(imagemDoNo(no("longo"), { ...midia, capa: null }, publicado)).toBe("https://i.ytimg.com/x.jpg");
    expect(imagemDoNo(no("short"), midia, publicado)).toBe("/a/c1");
    expect(imagemDoNo(no("proposta"), midia, publicado)).toBeNull();
  });
});
