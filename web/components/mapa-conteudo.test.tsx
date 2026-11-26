import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MapaConteudo } from "./mapa-conteudo";
import type { FontesMapa } from "../hooks/use-mapa-conteudo";
import type { RunSummary, RunView } from "../lib/contracts";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a>,
}));

function run(id: string, tema: string, status: string, criado: string, snapshot: Record<string, unknown> = {}): RunSummary {
  return {
    run: { id, status, created_at: criado, config_snapshot: snapshot },
    video: { tema },
    progress: status === "completed" ? 1 : 0.5,
    current_stage: status === "completed" ? null : "audio",
  } as unknown as RunSummary;
}

const RUNS = [
  run("L1", "Por que adiamos o que importa", "completed", "2026-11-20T00:00:00Z"),
  run("S1", "Adiar protege da avaliação.", "completed", "2026-11-21T00:00:00Z", {
    formato: "short", origem_run_id: "L1", origem_tema: "Por que adiamos o que importa",
    proposta_short: { gancho: "O adiamento como proteção", ideia: "Adiar protege da avaliação.", trecho_base: { secao: "Espelho", trecho: "Você adia para não ser julgado." }, fontes: ["4363/ch2/p7"] },
  }),
  run("S2", "Tédio como alarme", "running", "2026-11-22T00:00:00Z", { formato: "short" }),
];

function fontes(): FontesMapa {
  return {
    carregarRuns: vi.fn(async () => RUNS),
    carregarPropostas: vi.fn(async (id: string) => id === "L1" ? [{
      id: "p9", indice: 1, status: "proposta" as const, short_run_id: null,
      proposta: { gancho: "Adiar também cansa", ideia: "i", trecho_base: { secao: "Fecho", trecho: "t" }, fontes: [] },
    }] : []),
    carregarRun: vi.fn(async (id: string) => ({
      ...RUNS.find((r) => r.run.id === id)!,
      stages: { audio: { stage_run: { status: "running" } } },
      artifacts: id === "L1" ? [{ id: "a-pesquisa", kind: "research_bundle", is_current: true }] : [],
    }) as unknown as RunView),
    carregarJson: vi.fn(async () => ({
      passages: [{ path: "4363/ch2/p7", title: "Meditations", authors: ["Marcus Aurelius"], text: "Do not act as if you had ten thousand years.", url: "https://gutenberg.org/x" }],
    })),
  };
}

describe("mapa de conteúdo", () => {
  it("liga o Short à origem e mostra trecho, fonte e etapa no painel", async () => {
    const user = userEvent.setup();
    render(<MapaConteudo canal="c1" fontes={fontes()} />);

    const short = await screen.findByRole("button", { name: /O adiamento como proteção/ });
    expect(await screen.findByRole("button", { name: /Adiar também cansa/ })).not.toBeNull();
    expect(screen.getByRole("button", { name: /Tédio como alarme/ }).textContent).toContain("do zero");

    await user.click(short);
    const painel = screen.getByRole("complementary", { name: "Detalhes do cartão" });
    expect(within(painel).getByText("Você adia para não ser julgado.")).not.toBeNull();
    expect(await within(painel).findByText("Meditations")).not.toBeNull();
    expect(within(painel).getByText("4363/ch2/p7")).not.toBeNull();
    expect(within(painel).getByRole("button", { name: /Nasceu de.*Por que adiamos/ })).not.toBeNull();
    // A linha da origem do Short escolhido fica ciano (classe ativa); as outras não.
    const ativas = document.querySelectorAll(".mapa-aresta.ativa");
    expect(ativas).toHaveLength(1);
    expect(screen.getByRole("button", { name: /Por que adiamos o que importa/, pressed: false }).dataset.origem).toBe("true");
    expect(within(painel).getByRole("link", { name: "Publicar" }).getAttribute("href")).toBe("/canais/c1/producao#/publicacao?run=S1");
  });

  it("busca e filtro apagam o que não casa sem desmontar o mapa", async () => {
    const user = userEvent.setup();
    render(<MapaConteudo canal="c1" fontes={fontes()} />);
    await screen.findByRole("button", { name: /Tédio como alarme/ });

    await user.type(screen.getByLabelText("Buscar no mapa"), "tedio");
    expect(screen.getByText("1 cartão")).not.toBeNull();
    expect(document.querySelector('[data-tipo="longo"]')?.hasAttribute("data-apagado")).toBe(true);

    await user.clear(screen.getByLabelText("Buscar no mapa"));
    await user.click(screen.getByRole("button", { name: /Propostas/ }));
    await waitFor(() => expect(document.querySelectorAll(".mapa-card:not([data-apagado])")).toHaveLength(1));
    expect(document.querySelector(".mapa-card:not([data-apagado])")?.textContent).toContain("Adiar também cansa");
  });

  it("catálogo vazio convida a planejar", async () => {
    render(<MapaConteudo canal="c1" fontes={{ ...fontes(), carregarRuns: async () => [] }} />);
    expect(await screen.findByText("Nenhum vídeo produzido ainda")).not.toBeNull();
    expect(screen.getByRole("link", { name: "Planejar o próximo vídeo" }).getAttribute("href")).toBe("/canais/c1/proximo-video");
  });
});

describe("mapa profissional", () => {
  function fontesRicas(): FontesMapa {
    return {
      ...fontes(),
      urlArtefato: (id) => "/arquivos/" + id,
      carregarArtefatos: vi.fn(async (runId: string) => runId === "L1" ? [
        { id: "capa-l1", kind: "thumbnail.jpg", relative_path: "thumbnail.jpg", metadata: {}, is_current: true },
        { id: "final-l1", kind: "video/final.mp4", relative_path: "video/final.mp4", metadata: { resolution: "1920x1080" }, is_current: true },
        { id: "cena-1", kind: "image.png", relative_path: "video/images/i001.png", metadata: {}, is_current: true },
        { id: "cena-2", kind: "image.png", relative_path: "video/images/i002.png", metadata: {}, is_current: true },
      ] as never : []),
      carregarCatalogo: vi.fn(async () => [{
        video_id: "abc123", titulo: "Adiar o que importa", thumbnail: null,
        publicado_em: "2026-11-21T10:00:00Z", run_id: "L1", views_total: 1520, curtidas_total: 40, comentarios_total: 3,
      }]),
    };
  }

  it("cartão mostra capa, título publicado e views; painel traz números, cenas e YouTube", async () => {
    const user = userEvent.setup();
    render(<MapaConteudo canal="c1" fontes={fontesRicas()} />);

    const longo = await screen.findByRole("button", { name: /Adiar o que importa/ });
    await waitFor(() => expect(longo.querySelector("img")?.getAttribute("src")).toBe("/arquivos/capa-l1"));
    // Intl separa número e unidade com espaço inseparável.
    expect(longo.textContent?.replace(/\s/g, " ")).toContain("1,5 mil views");

    await user.click(longo);
    const painel = screen.getByRole("complementary", { name: "Detalhes do cartão" });
    expect(within(painel).getByText("Visualizações").nextElementSibling?.textContent).toBe("1.520");
    expect(within(painel).getByText("1920x1080")).not.toBeNull();
    expect(within(painel).getByRole("link", { name: "Ver no YouTube" }).getAttribute("href")).toBe("https://www.youtube.com/watch?v=abc123");
    // Publicado não oferece Publicar de novo.
    expect(within(painel).queryByRole("link", { name: "Publicar" })).toBeNull();

    await user.click(within(painel).getByRole("button", { name: "Cena 2" }));
    expect(within(painel).getByAltText("Cena do vídeo").getAttribute("src")).toBe("/arquivos/cena-2");
    await user.click(within(painel).getByRole("button", { name: "Assistir ao vídeo final" }));
    expect(painel.querySelector("video")?.getAttribute("src")).toBe("/arquivos/final-l1");
  });

  it("setas e anterior/próximo passam de um vídeo a outro", async () => {
    const user = userEvent.setup();
    render(<MapaConteudo canal="c1" fontes={fontesRicas()} />);
    await screen.findByRole("button", { name: /Adiar também cansa/ });

    const plano = screen.getByRole("application");
    plano.focus();
    await user.keyboard("{ArrowDown}");
    const painel = screen.getByRole("complementary", { name: "Detalhes do cartão" });
    expect(within(painel).getByText(/^Vídeo longo/)).not.toBeNull();
    await user.keyboard("{ArrowRight}");
    expect(within(painel).getByText(/Short derivado|Proposta de Short/)).not.toBeNull();
    expect(within(painel).getByText(/2 de 4/)).not.toBeNull();

    await user.click(within(painel).getByRole("button", { name: /Próximo/ }));
    expect(within(painel).getByText(/3 de 4/)).not.toBeNull();
  });
});
