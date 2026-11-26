import { describe, expect, it } from "vitest";
import { catalogoPorRun, publicacaoDaRun } from "./publicacao-run";

const AGORA = new Date("2026-11-25T12:00:00Z");
const catalogo = { video_id: "yt1", titulo: "T", thumbnail: null, publicado_em: "2026-11-21T10:00:00Z", run_id: "r1" };

describe("publicacaoDaRun", () => {
  it("sem envio nem catálogo: não publicado", () => {
    expect(publicacaoDaRun(null, null, AGORA)).toBeNull();
  });

  it("catálogo do canal dá a data real de publicação", () => {
    expect(publicacaoDaRun(null, catalogo, AGORA)).toEqual({ situacao: "publicado", data: "2026-11-21T10:00:00Z", videoId: "yt1" });
  });

  it("agendamento futuro aparece como agendado, mesmo com catálogo", () => {
    const resumo = { video_id: "yt1", publicar_em: "2026-12-01T21:00:00Z", enviado_em: "2026-11-24T10:00:00Z" };
    expect(publicacaoDaRun(resumo, catalogo, AGORA)?.situacao).toBe("agendado");
    expect(publicacaoDaRun(resumo, null, AGORA)?.data).toBe("2026-12-01T21:00:00Z");
  });

  it("agendamento vencido sem catálogo conta como publicado na data agendada", () => {
    const resumo = { video_id: "yt1", publicar_em: "2026-11-22T21:00:00Z" };
    expect(publicacaoDaRun(resumo, null, AGORA)).toEqual({ situacao: "publicado", data: "2026-11-22T21:00:00Z", videoId: "yt1" });
  });

  it("enviado sem data fica privado, com a data do envio", () => {
    const resumo = { video_id: "yt1", publicar_em: null, enviado_em: "2026-11-24T10:00:00Z" };
    expect(publicacaoDaRun(resumo, null, AGORA)).toEqual({ situacao: "privado", data: "2026-11-24T10:00:00Z", videoId: "yt1" });
  });
});

describe("catalogoPorRun", () => {
  it("ignora vídeo sem execução do Forge", () => {
    const mapa = catalogoPorRun([catalogo, { ...catalogo, video_id: "yt2", run_id: null }]);
    expect([...mapa.keys()]).toEqual(["r1"]);
  });
});
