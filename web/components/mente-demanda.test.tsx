import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { MenteDemanda } from "./mente-demanda";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const termo = (concorrencia: object) => ({
  termo: "buraco negro", idioma: "pt", regiao: "BR", sugestoes: ["buraco negro explicado"], busca: [],
  palavras_chave: ["buraco"], coletado_em: "2026-11-27T10:00:00+00:00",
  demanda: { total_sugestoes: 1, contem_termo: 1, interrogativas: [], modificadores: [] },
  concorrencia: { total: 4, recentes_90d: 0, sem_data: 4, mediana_views: 1000, mediana_taxa: null,
    canais_distintos_top10: 3, ...concorrencia },
});

function instalar(concorrencia: object) {
  vi.stubGlobal("fetch", vi.fn<typeof fetch>(async () => new Response(JSON.stringify({
    termos: [termo(concorrencia)], rotulo: "sinais relativos, sem volume de busca",
  }), { status: 200, headers: { "Content-Type": "application/json" } })));
}

describe("demanda por termo", () => {
  it("busca sem nenhuma data diz \"sem data\", não \"0 dos últimos 90 dias\"", async () => {
    instalar({});
    render(<MenteDemanda canal="UC1"/>);
    expect(await screen.findByText(/4 vídeos, sem data, 3 canais no top 10/)).toBeTruthy();
    expect(screen.queryByText(/dos últimos 90 dias/)).toBeNull();
  });

  it("com datas mostra a contagem dos últimos 90 dias", async () => {
    instalar({ recentes_90d: 2, sem_data: 1 });
    render(<MenteDemanda canal="UC1"/>);
    expect(await screen.findByText(/4 vídeos, 2 dos últimos 90 dias/)).toBeTruthy();
  });
});
