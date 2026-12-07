import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MenteEstudos } from "./mente-estudos";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const BASE = "/api/canais/UC1/mente";

const referencia = (extra: object = {}) => ({
  ref_canal_id: "UCa", titulo: "Canal A", handle: "canala", estado: "lista", origem: "criador",
  origem_detalhe: null, atualizada_em: "2026-11-26T09:00:00+00:00", ...extra,
});

const canalEstudado = {
  ref_canal_id: "UCa", titulo: "Canal A", handle: "canala", link: "https://www.youtube.com/channel/UCa", inscritos: 12500,
  total_videos: 80, frequencia_dias: 3.5, mediana_views: 1000, estudado_em: "2026-11-26T09:00:00+00:00",
};

const video = (extra: object = {}) => ({
  video_id: "v1", ref_canal_id: "UCa", titulo: "Vídeo um", link: "https://youtu.be/v1", publicado_em: "2026-11-20T10:00:00+00:00",
  duracao_s: 600, formato: "longo", views: 2400, likes: 100, comentarios: 12, tags: ["espaço"], descricao: "Descrição do vídeo",
  categoria: "27", transcricao_estado: "ok", transcricao_motivo: null, outlier: 2.4,
  thumbnail_url: "https://i.ytimg.com/vi/v1/hqdefault.jpg", ...extra,
});

type Tratador = (url: URL, init?: RequestInit) => unknown;
type Cenario = Record<string, Tratador>;

function resposta(corpo: unknown, status = 200) {
  return new Response(status === 204 ? null : JSON.stringify(corpo), { status, headers: { "Content-Type": "application/json" } });
}

function instalar(cenario: Cenario) {
  const fetcher = vi.fn<typeof fetch>(async (entrada, init) => {
    const url = new URL(String(entrada), "http://localhost");
    const chave = `${init?.method ?? "GET"} ${url.pathname.replace(BASE, "")}`;
    const tratador = cenario[chave];
    if (!tratador) throw new Error("rota não prevista: " + chave);
    const saida = tratador(url, init);
    return saida instanceof Response ? saida : resposta(saida);
  });
  vi.stubGlobal("fetch", fetcher);
  return fetcher;
}

const padrao = (extra: Cenario = {}): Cenario => ({
  "GET /referencias": () => ({ referencias: [] }),
  "GET /estudos/canais": () => ({ canais: [canalEstudado] }),
  "GET /estudos/videos": () => ({ videos: [video()] }),
  "GET /estudos/licoes": () => ({ licoes: [] }),
  ...extra,
});

const buscas = (f: ReturnType<typeof instalar>, fim: string) =>
  f.mock.calls.map(([u]) => new URL(String(u), "http://x")).filter((u) => u.pathname.endsWith(fim));

describe("aba Estudos da Mente", () => {
  it("adiciona referência e mostra na lista", async () => {
    const user = userEvent.setup();
    let lista: object[] = [];
    const f = instalar(padrao({
      "GET /referencias": () => ({ referencias: lista }),
      "POST /referencias": (_u, init) => {
        expect(JSON.parse(String(init?.body))).toEqual({ entrada: "@canala" });
        lista = [referencia()];
        return resposta(lista[0], 201);
      },
    }));
    render(<MenteEstudos canal="UC1" />);
    await user.type(await screen.findByLabelText("Canal do YouTube (link, @handle ou ID)"), "@canala");
    await user.click(screen.getByRole("button", { name: "Adicionar" }));
    const secao = await screen.findByRole("region", { name: "Sua lista" });
    expect(await within(secao).findByText("Canal A")).not.toBeNull();
    expect(f.mock.calls.some(([, i]) => i?.method === "POST")).toBe(true);
  });

  it("mostra erro 422 do servidor", async () => {
    const user = userEvent.setup();
    instalar(padrao({
      "POST /referencias": () => resposta({ error: { code: "referencia_invalida", message: "Informe um @handle, id de canal ou URL do YouTube." } }, 422),
    }));
    render(<MenteEstudos canal="UC1" />);
    await user.type(await screen.findByLabelText("Canal do YouTube (link, @handle ou ID)"), "???");
    await user.click(screen.getByRole("button", { name: "Adicionar" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Informe um @handle");
  });

  it("aceita sugestão e ela passa para a lista", async () => {
    const user = userEvent.setup();
    let estado = "sugerido";
    const f = instalar(padrao({
      "GET /referencias": () => ({ referencias: [referencia({ estado, origem: "destaque", origem_detalhe: "UCx" }),
        referencia({ ref_canal_id: "UCx", titulo: "Canal X", estado: "descartado" })] }),
      "POST /referencias/UCa/aceitar": () => { estado = "lista"; return referencia({ estado }); },
    }));
    render(<MenteEstudos canal="UC1" />);
    const sugeridos = await screen.findByRole("region", { name: "Sugeridos pela Mente" });
    expect(within(sugeridos).getByText("destaque de Canal X")).not.toBeNull();
    await user.click(within(sugeridos).getByRole("button", { name: "Aceitar" }));
    const lista = await screen.findByRole("region", { name: "Sua lista" });
    expect(await within(lista).findByText("Canal A")).not.toBeNull();
    expect(screen.queryByRole("region", { name: "Sugeridos pela Mente" })).toBeNull();
    expect(f.mock.calls.some(([u, i]) => String(u).endsWith("/aceitar") && i?.method === "POST")).toBe(true);
  });

  it("descarta e remove referências", async () => {
    const user = userEvent.setup();
    let referencias = [
      referencia({ estado: "sugerido", origem: "busca", origem_detalhe: "buracos negros" }),
      referencia({ ref_canal_id: "UCb", titulo: "Canal B" }),
    ];
    instalar(padrao({
      "GET /referencias": () => ({ referencias }),
      "POST /referencias/UCa/descartar": () => { referencias = referencias.slice(1); return referencia({ estado: "descartado" }); },
      "DELETE /referencias/UCb": () => { referencias = []; return resposta(null, 204); },
    }));
    render(<MenteEstudos canal="UC1" />);
    expect(await screen.findByText('busca "buracos negros"')).not.toBeNull();
    await user.click(screen.getByRole("button", { name: "Descartar" }));
    await user.click(await screen.findByRole("button", { name: "Remover Canal B" }));
    await waitFor(() => expect(screen.queryByText("Canal B")).toBeNull());
  });

  it("filtra vídeos por outlier e abre detalhe com transcrição", async () => {
    const user = userEvent.setup();
    const f = instalar(padrao({
      "GET /estudos/videos/v1": () => ({
        video: video(),
        retratos: [
          { views: 100, likes: 5, comentarios: 1, coletado_em: "2026-11-21T10:00:00+00:00" },
          { views: 2400, likes: 100, comentarios: 12, coletado_em: "2026-11-26T10:00:00+00:00" },
        ],
        analise: { criada_em: "2026-11-26T10:00:00+00:00", analise: {
          video_id: "v1", abertura: "Pergunta direta", estrutura: "Três atos", padrao_titulo: "Número + promessa",
          por_que_funcionou: "Curiosidade logo no início", elementos_thumbnail: "Rosto e seta",
        } },
        licoes: [{ id: 1, regra: "Pergunta no gancho", confianca: "baixa", amostra: 2, videos: ["v1", "v2"], criada_em: "2026-11-26T10:00:00+00:00" }],
        transcricao: { estado: "ok", idioma: "pt", texto: "Texto falado do vídeo", motivo: null },
      }),
    }));
    render(<MenteEstudos canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: "Vídeos" }));
    expect(await screen.findByText("2,4× a mediana")).not.toBeNull();
    expect(screen.getByRole("img", { name: "Vídeo um" }).getAttribute("src")).toBe(BASE + "/estudos/videos/v1/thumbnail");

    await user.click(screen.getByLabelText("Só outliers (≥ 2×)"));
    await waitFor(() => expect(buscas(f, "/estudos/videos").at(-1)!.searchParams.get("outlier_min")).toBe("2"));

    await user.click(await screen.findByRole("button", { name: /Vídeo um/ }));
    expect(await screen.findByRole("img", { name: "Views ao longo do tempo" })).not.toBeNull();
    expect(screen.getByText("Pergunta no gancho")).not.toBeNull();
    const analise = screen.getByRole("region", { name: "Análise da Mente" });
    for (const [rotulo, valor] of [["Abertura", "Pergunta direta"], ["Estrutura", "Três atos"],
      ["Padrão de título", "Número + promessa"], ["Elementos da thumbnail", "Rosto e seta"],
      ["Por que funcionou", "Curiosidade logo no início"]]) {
      expect(within(analise).getByText(rotulo)).not.toBeNull();
      expect(within(analise).getByText(valor)).not.toBeNull();
    }
    expect(within(analise).queryByText(/video_id|\{/)).toBeNull();
    expect(screen.getByText("Texto falado do vídeo")).not.toBeNull();
    expect(screen.getByText(/Transcrição \(pt\)/)).not.toBeNull();
    expect(screen.queryByText(/retenção/i)).toBeNull();
  });

  it("detalhe sem retratos mostra \"Sem histórico ainda\"", async () => {
    const user = userEvent.setup();
    instalar(padrao({
      "GET /estudos/videos/v1": () => ({
        video: video({ transcricao_estado: "sem_transcricao", transcricao_motivo: "legendas desativadas" }),
        retratos: [{ views: 100, likes: 5, comentarios: 1, coletado_em: "2026-11-21T10:00:00+00:00" }],
        analise: null, licoes: [],
        transcricao: { estado: "sem_transcricao", idioma: null, texto: null, motivo: "legendas desativadas" },
      }),
    }));
    render(<MenteEstudos canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: "Vídeos" }));
    await user.click(await screen.findByRole("button", { name: /Vídeo um/ }));
    expect(await screen.findByText("Sem histórico ainda")).not.toBeNull();
    expect(screen.getByText("Sem transcrição (legendas desativadas)")).not.toBeNull();
  });

  it("clicar no canal filtra os vídeos por ele", async () => {
    const user = userEvent.setup();
    const f = instalar(padrao());
    render(<MenteEstudos canal="UC1" />);
    expect(await screen.findByText("1 vídeo a cada 3,5 dias")).not.toBeNull();
    expect(screen.getByText("12.500")).not.toBeNull();
    await user.click(screen.getByRole("button", { name: "Ver vídeos de Canal A" }));
    await waitFor(() => expect(buscas(f, "/estudos/videos").at(-1)!.searchParams.get("ref")).toBe("UCa"));
    expect(screen.getByRole("button", { name: "Vídeos" }).getAttribute("aria-pressed")).toBe("true");
  });

  it("lição mostra onde foi aplicada", async () => {
    const user = userEvent.setup();
    instalar(padrao({
      "GET /estudos/licoes": () => ({ licoes: [{ id: 1, regra: "Pergunta no gancho", confianca: "baixa", amostra: 2, videos: ["v1"],
        criada_em: "2026-11-26T10:00:00+00:00",
        aplicacoes: [{ tipo: "fluxo", fluxo_id: "padrao", versao: "aaaaaaaaaaaa", sessao_id: "s1", em: "2026-11-27T10:00:00+00:00" }] }] }),
    }));
    render(<MenteEstudos canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: "Lições" }));
    expect(await screen.findByText("Aplicada em: padrao (versão aaaaaaaaaaaa)")).not.toBeNull();
  });

  it("lições listam regra, confiança com amostra e vídeos de origem", async () => {
    const user = userEvent.setup();
    instalar(padrao({
      "GET /estudos/licoes": () => ({ licoes: [{ id: 1, regra: "Pergunta no gancho", confianca: "baixa", amostra: 2, videos: ["v1"], criada_em: "2026-11-26T10:00:00+00:00" }] }),
    }));
    render(<MenteEstudos canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: "Lições" }));
    expect(await screen.findByText("Pergunta no gancho")).not.toBeNull();
    expect(screen.getByText("Confiança baixa")).not.toBeNull();
    expect(screen.getByText("amostra: 2 vídeos")).not.toBeNull();
    expect(await screen.findByRole("button", { name: "Vídeo um" })).not.toBeNull();
  });

  it("estado vazio orienta a adicionar referências", async () => {
    instalar(padrao({
      "GET /estudos/canais": () => ({ canais: [] }),
      "GET /estudos/videos": () => ({ videos: [] }),
    }));
    render(<MenteEstudos canal="UC1" />);
    expect(await screen.findByText("A Mente ainda não estudou nenhum canal. Adicione referências acima; o ciclo semanal estuda a lista.")).not.toBeNull();
  });

  it("sem canal estudado, vídeos e lições continuam visíveis", async () => {
    const user = userEvent.setup();
    instalar(padrao({
      "GET /estudos/canais": () => ({ canais: [] }),
      "GET /estudos/licoes": () => ({ licoes: [{ id: 1, regra: "Pergunta no gancho", confianca: "baixa", amostra: 1, videos: ["v1"], criada_em: "2026-11-26T10:00:00+00:00" }] }),
    }));
    render(<MenteEstudos canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: "Vídeos" }));
    expect(await screen.findByRole("button", { name: /Vídeo um/ })).not.toBeNull();
    await user.click(screen.getByRole("button", { name: "Lições" }));
    expect(await screen.findByText("Pergunta no gancho")).not.toBeNull();
    expect(screen.queryByText(/A Mente ainda não estudou nenhum canal/)).toBeNull();
  });

  it("todo canal linka para o YouTube e o handle sai com um só @", async () => {
    instalar(padrao({
      "GET /referencias": () => ({ referencias: [
        referencia(),
        referencia({ ref_canal_id: "UCs", titulo: null, handle: "sugerido", estado: "sugerido", origem: "destaque", origem_detalhe: "UCa" }),
        referencia({ ref_canal_id: "UCt", titulo: null, handle: null, estado: "sugerido", origem: "destaque", origem_detalhe: "UCdesconhecido" }),
      ] }),
    }));
    render(<MenteEstudos canal="UC1" />);
    const lista = await screen.findByRole("region", { name: "Sua lista" });
    expect(within(lista).getByRole("link", { name: "Canal A" }).getAttribute("href")).toBe("https://www.youtube.com/channel/UCa");
    expect(within(lista).getByText("@canala")).not.toBeNull();
    const sugeridos = screen.getByRole("region", { name: "Sugeridos pela Mente" });
    expect(within(sugeridos).getByRole("link", { name: "@sugerido" }).getAttribute("href")).toBe("https://www.youtube.com/channel/UCs");
    expect(within(sugeridos).getByRole("link", { name: "UCt" }).getAttribute("href")).toBe("https://www.youtube.com/channel/UCt");
    expect(within(sugeridos).getByText("destaque de Canal A")).not.toBeNull();
    expect(within(sugeridos).getByText("destaque de UCdesconhecido")).not.toBeNull();
    expect(screen.queryByText(/@@/)).toBeNull();
  });

  it("thumbnail sem arquivo cai para a do YouTube, também no detalhe", async () => {
    const user = userEvent.setup();
    instalar(padrao({
      "GET /estudos/videos/v1": () => ({
        video: video(), retratos: [], analise: null, licoes: [],
        transcricao: { estado: "pendente", idioma: null, texto: null, motivo: null },
      }),
    }));
    render(<MenteEstudos canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: "Vídeos" }));
    const cartao = await screen.findByRole("img", { name: "Vídeo um" });
    expect(cartao.getAttribute("src")).toBe(BASE + "/estudos/videos/v1/thumbnail");
    fireEvent.error(cartao);
    expect(cartao.getAttribute("src")).toBe("https://i.ytimg.com/vi/v1/hqdefault.jpg");

    await user.click(screen.getByRole("button", { name: /Vídeo um/ }));
    const detalhe = await screen.findByRole("region", { name: "Detalhe do vídeo" });
    const foto = within(detalhe).getByRole("img", { name: "Thumbnail de Vídeo um" });
    expect(foto.getAttribute("src")).toBe(BASE + "/estudos/videos/v1/thumbnail");
    fireEvent.error(foto);
    expect(foto.getAttribute("src")).toBe("https://i.ytimg.com/vi/v1/hqdefault.jpg");
  });

  it("botão Vídeos fecha o detalhe e retrato sem views fica fora da curva", async () => {
    const user = userEvent.setup();
    instalar(padrao({
      "GET /estudos/videos/v1": () => ({
        video: video(),
        retratos: [
          { views: 100, likes: 5, comentarios: 1, coletado_em: "2026-11-21T10:00:00+00:00" },
          { views: null, likes: null, comentarios: null, coletado_em: "2026-11-23T10:00:00+00:00" },
          { views: 2400, likes: 100, comentarios: 12, coletado_em: "2026-11-26T10:00:00+00:00" },
        ],
        analise: null, licoes: [],
        transcricao: { estado: "pendente", idioma: null, texto: null, motivo: null },
      }),
    }));
    render(<MenteEstudos canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: "Vídeos" }));
    await user.click(await screen.findByRole("button", { name: /Vídeo um/ }));
    const curva = await screen.findByRole("img", { name: "Views ao longo do tempo" });
    expect(curva.querySelectorAll("circle")).toHaveLength(2);
    expect(screen.getByText(/100 → 2\.400 views/)).not.toBeNull();

    await user.click(screen.getByRole("button", { name: "Vídeos" }));
    expect(screen.queryByRole("region", { name: "Detalhe do vídeo" })).toBeNull();
    expect(await screen.findByRole("region", { name: "Vídeos estudados" })).not.toBeNull();
  });

  it("detalhe com só um retrato com views mostra \"Sem histórico ainda\"", async () => {
    const user = userEvent.setup();
    instalar(padrao({
      "GET /estudos/videos/v1": () => ({
        video: video(),
        retratos: [
          { views: 100, likes: 5, comentarios: 1, coletado_em: "2026-11-21T10:00:00+00:00" },
          { views: null, likes: null, comentarios: null, coletado_em: "2026-11-23T10:00:00+00:00" },
        ],
        analise: null, licoes: [],
        transcricao: { estado: "pendente", idioma: null, texto: null, motivo: null },
      }),
    }));
    render(<MenteEstudos canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: "Vídeos" }));
    await user.click(await screen.findByRole("button", { name: /Vídeo um/ }));
    expect(await screen.findByText("Sem histórico ainda")).not.toBeNull();
  });

  it("campo da referência usa a classe input com rótulo visível", async () => {
    instalar(padrao({ "GET /referencias": () => ({ referencias: [] }) }));
    render(<MenteEstudos canal="UC1" />);
    const campo = await screen.findByLabelText("Canal do YouTube (link, @handle ou ID)");
    expect(campo.classList.contains("input")).toBe(true);
  });

  it("vista Pautas indicadas aparece mesmo sem nada estudado", async () => {
    const user = userEvent.setup();
    instalar(padrao({
      "GET /estudos/canais": () => ({ canais: [] }), "GET /estudos/videos": () => ({ videos: [] }),
      "GET /indicacoes": () => ({ indicacoes: [], abertas: 0 }),
    }));
    render(<MenteEstudos canal="UC1"/>);
    await user.click(await screen.findByRole("button", { name: "Pautas indicadas" }));
    expect(await screen.findByLabelText("Estado")).toBeTruthy();
    expect(screen.queryByText(/ainda não estudou nenhum canal/)).toBeNull();
  });
});
