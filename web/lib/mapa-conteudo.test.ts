import { describe, expect, it } from "vitest";
import { casaBusca, construirMapa, sequencia, situacaoDe, TAMANHO, vizinho } from "./mapa-conteudo";
import type { PropostaShortView, RunSummary } from "./contracts";

function run(id: string, status: string, criado: string, snapshot: Record<string, unknown> = {}, tema = "Tema " + id): RunSummary {
  return {
    run: { id, status, created_at: criado, config_snapshot: snapshot },
    video: { tema },
    progress: status === "completed" ? 1 : 0.4,
    current_stage: status === "completed" ? null : "audio",
  } as unknown as RunSummary;
}

const derivado = (id: string, origem: string, criado: string) => run(id, "completed", criado, {
  formato: "short", origem_run_id: origem, origem_tema: "Tema " + origem,
  proposta_short: { gancho: "g", ideia: "Ideia " + id, trecho_base: { secao: "Gancho", trecho: "Trecho do " + id }, fontes: ["4363/ch2/p7"] },
});

function proposta(id: string, status: PropostaShortView["status"] = "proposta"): PropostaShortView {
  return {
    id, indice: 0, status, short_run_id: status === "aprovada" ? "x" : null,
    proposta: { gancho: "Gancho " + id, ideia: "Ideia", trecho_base: { secao: "Espelho", trecho: "Trecho " + id }, fontes: ["1/a"] },
  };
}

describe("mapa de conteúdo", () => {
  it("liga cada Short derivado ao seu longo e separa os independentes", () => {
    const mapa = construirMapa([
      run("L1", "completed", "2026-11-20T00:00:00Z"),
      derivado("S1", "L1", "2026-11-21T00:00:00Z"),
      derivado("S2", "L1", "2026-11-22T00:00:00Z"),
      run("S3", "running", "2026-11-23T00:00:00Z", { formato: "short" }),
      derivado("S4", "SUMIU", "2026-11-23T00:00:00Z"),
    ]);
    const no = (id: string) => mapa.nos.find((n) => n.id === id)!;
    expect(mapa.arestas.map((a) => [a.de, a.para]).sort()).toEqual([["L1", "S1"], ["L1", "S2"]]);
    expect(no("S1").trecho).toEqual({ secao: "Gancho", trecho: "Trecho do S1" });
    expect(no("S1").fontes).toEqual(["4363/ch2/p7"]);
    expect(no("S3").origemId).toBeNull();
    // Origem fora do catálogo: fica com os independentes, mas diz de onde veio.
    expect(no("S4").origemId).toBeNull();
    expect(no("S4").origemAusente).toBe("Tema SUMIU");
    expect(mapa.rotulos.map((r) => r.texto)).toEqual(["Shorts independentes"]);
    // Shorts à direita do longo, sem sobreposição vertical.
    expect(no("S1").x).toBeGreaterThan(no("L1").x + TAMANHO.longo.w);
    const [a, b] = [no("S1"), no("S2")].sort((p, q) => p.y - q.y);
    expect(a.y + a.h).toBeLessThanOrEqual(b.y);
  });

  it("propostas pendentes viram ramos tracejados; aprovadas não duplicam", () => {
    const mapa = construirMapa([run("L1", "completed", "2026-11-20T00:00:00Z")], {
      L1: [proposta("p1"), proposta("p2", "aprovada"), proposta("p3", "descartada")],
    });
    const propostas = mapa.nos.filter((n) => n.tipo === "proposta");
    expect(propostas.map((p) => p.id)).toEqual(["proposta:p1"]);
    expect(propostas[0].runId).toBe("L1");
    expect(mapa.arestas).toEqual([{ id: "L1->proposta:p1", de: "L1", para: "proposta:p1", proposta: true }]);
  });

  it("o mundo cobre todos os cartões", () => {
    const runs = Array.from({ length: 12 }, (_, i) => run("L" + i, "completed", `2026-11-${String(i + 1).padStart(2, "0")}T00:00:00Z`));
    const mapa = construirMapa(runs);
    for (const n of mapa.nos) {
      expect(n.x + n.w).toBeLessThanOrEqual(mapa.largura);
      expect(n.y + n.h).toBeLessThanOrEqual(mapa.altura);
    }
  });

  it("busca ignora acento e caixa e olha o trecho", () => {
    const mapa = construirMapa([derivado("S1", "L1", "2026-11-21T00:00:00Z")]);
    const [no] = mapa.nos;
    expect(casaBusca(no, "TRECHO do s1")).toBe(true);
    expect(casaBusca({ ...no, tema: "Ética da pressa" }, "etica")).toBe(true);
    expect(casaBusca(no, "inexistente")).toBe(false);
  });

  it("agrupa status em situações", () => {
    expect(["queued", "running", "validating"].map(situacaoDe)).toEqual(["producao", "producao", "producao"]);
    expect(situacaoDe("paused")).toBe("atencao");
    expect(situacaoDe("failed")).toBe("falha");
    expect(situacaoDe("completed")).toBe("concluido");
  });
});

describe("navegação entre vídeos", () => {
  const mapa = construirMapa([
    run("L1", "completed", "2026-11-20T00:00:00Z"),
    run("L2", "completed", "2026-11-19T00:00:00Z"),
    derivado("S1", "L1", "2026-11-21T00:00:00Z"),
    derivado("S2", "L1", "2026-11-22T00:00:00Z"),
    run("I1", "completed", "2026-11-23T00:00:00Z", { formato: "short" }),
  ]);

  it("direita entra nos Shorts, esquerda volta à origem, cima e baixo passam ao vizinho", () => {
    expect(vizinho(mapa, null, "baixo")).toBe("L1");
    const [primeiro, segundo] = mapa.familias[0].filhos;
    expect(vizinho(mapa, "L1", "direita")).toBe(primeiro);
    expect(vizinho(mapa, primeiro, "baixo")).toBe(segundo);
    expect(vizinho(mapa, segundo, "esquerda")).toBe("L1");
    expect(vizinho(mapa, "L1", "baixo")).toBe("L2");
    expect(vizinho(mapa, "L2", "baixo")).toBe("I1");
    expect(vizinho(mapa, "I1", "cima")).toBe("L2");
  });

  it("a sequência do painel segue famílias e depois os independentes", () => {
    expect(sequencia(mapa)).toEqual(["L1", ...mapa.familias[0].filhos, "L2", "I1"]);
  });
});
