import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { LinhaDoTempo } from "./linha-do-tempo";
import type { FontesAtividades, Marco, PaginaMarcos, ResumoAtividades } from "../lib/atividades";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a>,
}));

const AGORA = () => new Date("2026-12-04T15:00:00Z");

function marco(id: number, extra: Partial<Marco> & { tipo: string; ocorrido_em: string; titulo: string }): Marco {
  return {
    chave: "k" + id, categoria: "producao", ator: "criador", conta_id: null, run_id: null, sessao_id: null,
    fluxo_id: null, versao: null, detalhe: {}, estado: null, origem: "ao_vivo", id, ...extra,
  };
}

const CONCLUIDO = marco(10, {
  tipo: "video.concluido", titulo: "Vídeo longo concluído", ator: "mente", estado: "ok", run_id: "r1",
  detalhe: { texto: "Tema A", notas: ["fluxo Padrão", "1 rodada"] }, ocorrido_em: "2026-12-04T14:39:00+00:00",
});
const DISPENSADO = marco(9, {
  tipo: "decisao.dispensada", categoria: "decisao", titulo: "Aviso dispensado", ocorrido_em: "2026-12-04T14:29:00+00:00",
});
const ENVIADO = marco(8, {
  tipo: "publicacao.enviada", categoria: "publicacao", titulo: "Vídeo enviado ao YouTube", run_id: "r1",
  ocorrido_em: "2026-12-04T13:28:00+00:00",
});
const CRIADO = marco(7, {
  tipo: "video.criado", titulo: "Vídeo entrou na fila", ator: "mente", run_id: "r2", ocorrido_em: "2026-12-04T12:40:00+00:00",
});
const PAUTA = marco(6, {
  tipo: "pauta.aprovada", categoria: "decisao", titulo: "Pauta aprovada gêmea", run_id: "r2", ocorrido_em: "2026-12-04T12:40:00+00:00",
});
const REFS = [5, 4, 3].map((id, i) => marco(id, {
  tipo: "referencia.adicionada", categoria: "estudo", titulo: "Canal " + id,
  detalhe: { texto: "Canal de teste " + id }, ocorrido_em: `2026-12-03T19:${54 - i - (i === 2 ? 1 : 0)}:00+00:00`,
}));
const ANTIGO = marco(2, {
  tipo: "video.concluido", titulo: "Vídeo antigo concluído", ator: null, estado: "ok", origem: "retroativo",
  ocorrido_em: "2026-12-03T10:00:00+00:00",
});

const PAGINA: PaginaMarcos = { itens: [CONCLUIDO, DISPENSADO, ENVIADO, CRIADO, PAUTA, ...REFS, ANTIGO], proximo: null };

function resumoCom(dias = 14): ResumoAtividades {
  const lista = [];
  for (let i = dias - 1; i >= 0; i--) {
    const dia = new Date(Date.UTC(2026, 11, 4 - i)).toISOString().slice(0, 10);
    lista.push({ dia, tipos: {} as Record<string, number>, videos: { concluidos: 0, falhas: 0 } });
  }
  lista[lista.length - 1] = { dia: "2026-12-04", tipos: { "video.criado": 2, "video.concluido": 2, "video.falhou": 1, "publicacao.enviada": 1 }, videos: { concluidos: 2, falhas: 1 } };
  lista[lista.length - 2] = { dia: "2026-12-03", tipos: { "referencia.adicionada": 3 }, videos: { concluidos: 1, falhas: 0 } };
  return { fuso: "America/Sao_Paulo", dias: lista };
}

function fontes(pagina: PaginaMarcos = PAGINA, resumo: ResumoAtividades = resumoCom()): FontesAtividades {
  return {
    lista: vi.fn(async () => pagina),
    resumo: vi.fn(async () => resumo),
  };
}

const ultimo = <T,>(fn: unknown, n = 0): T => {
  const chamadas = (fn as { mock: { calls: unknown[][] } }).mock.calls;
  return chamadas[chamadas.length - 1][n] as T;
};

afterEach(() => { cleanup(); vi.useRealTimers(); });

describe("LinhaDoTempo", () => {
  it("mostra os marcos agrupados por dia com o resumo do dia", async () => {
    const { container } = render(<LinhaDoTempo canal="c1" fontes={fontes()} agora={AGORA} />);
    expect(await screen.findByRole("heading", { name: "Hoje · sexta, 4 de dezembro" })).not.toBeNull();
    expect(screen.getByRole("heading", { name: "Ontem · quinta, 3 de dezembro" })).not.toBeNull();
    expect(screen.getByText("2 vídeos criados · 2 concluídos · 1 falha · 1 envio ao YouTube")).not.toBeNull();
    expect(container.querySelectorAll("ol.linha-tempo-lista")).toHaveLength(2);
    expect(screen.getByText("11:39")).not.toBeNull();
    expect(screen.getByText("Tema A")).not.toBeNull();
    expect(screen.getByText(/fluxo Padrão · 1 rodada/)).not.toBeNull();
    const linha = screen.getByText("Vídeo longo concluído").closest("li")!;
    expect(within(linha).getByText("Concluído", { selector: ".linha-tempo-estado" })).not.toBeNull();
  });

  it("lê a lista e o resumo no fuso e no período padrão", async () => {
    const f = fontes();
    render(<LinhaDoTempo canal="c1" fontes={f} agora={AGORA} />);
    await screen.findByRole("heading", { name: /Hoje/ });
    expect(f.lista).toHaveBeenCalledWith("c1", { limite: 50, de: "2026-11-21", ate: "2026-12-04" });
    expect(f.resumo).toHaveBeenCalledWith("c1", "2026-11-21", "2026-12-04");
  });

  it("junta vizinhos e mostra o intervalo do grupo", async () => {
    render(<LinhaDoTempo canal="c1" fontes={fontes()} agora={AGORA} />);
    expect(await screen.findByText("3 canais de referência adicionados")).not.toBeNull();
    expect(screen.getByText(/entre 16:51 e 16:54/)).not.toBeNull();
    expect(screen.queryByText("Canal 5")).toBeNull();
  });

  it("esconde a pauta gêmea do vídeo criado", async () => {
    render(<LinhaDoTempo canal="c1" fontes={fontes()} agora={AGORA} />);
    expect(await screen.findByText("Vídeo entrou na fila")).not.toBeNull();
    expect(screen.queryByText("Pauta aprovada gêmea")).toBeNull();
  });

  it("filtro de tipo pede as categorias certas (Estudos e fluxos pede duas)", async () => {
    const user = userEvent.setup();
    const f = fontes();
    render(<LinhaDoTempo canal="c1" fontes={f} agora={AGORA} />);
    await screen.findByRole("heading", { name: /Hoje/ });
    const tipo = within(screen.getByRole("group", { name: "Tipo" }));

    await user.click(tipo.getByRole("button", { name: "Estudos e fluxos" }));
    await waitFor(() => expect(ultimo<{ categorias?: string[] }>(f.lista, 1).categorias).toEqual(["fluxo", "estudo"]));
    await user.click(tipo.getByRole("button", { name: "Produção" }));
    await waitFor(() => expect(ultimo<{ categorias?: string[] }>(f.lista, 1).categorias).toEqual(["producao"]));
    await user.click(tipo.getByRole("button", { name: "Tudo" }));
    await waitFor(() => expect(ultimo<{ categorias?: string[] }>(f.lista, 1).categorias).toBeUndefined());
    expect(tipo.getByRole("button", { name: "Tudo" }).getAttribute("aria-pressed")).toBe("true");
  });

  it("filtro de autor e de período refazem a leitura com os parâmetros certos", async () => {
    const user = userEvent.setup();
    const f = fontes();
    render(<LinhaDoTempo canal="c1" fontes={f} agora={AGORA} />);
    await screen.findByRole("heading", { name: /Hoje/ });

    await user.click(within(screen.getByRole("group", { name: "Autor" })).getByRole("button", { name: "Mente" }));
    await waitFor(() => expect(ultimo<{ ator?: string }>(f.lista, 1).ator).toBe("mente"));

    await user.selectOptions(screen.getByLabelText("Período"), "7");
    await waitFor(() => expect(ultimo<{ de?: string }>(f.lista, 1)).toMatchObject({ de: "2026-11-28", ate: "2026-12-04", ator: "mente" }));
    expect(f.resumo).toHaveBeenLastCalledWith("c1", "2026-11-28", "2026-12-04");
  });

  it("o gráfico tem uma coluna por dia e a tabela gêmea", async () => {
    const user = userEvent.setup();
    const { container } = render(<LinhaDoTempo canal="c1" fontes={fontes()} agora={AGORA} />);
    await screen.findByRole("heading", { name: /Hoje/ });
    expect(container.querySelectorAll("[data-coluna]")).toHaveLength(14);
    expect(screen.getByText(/4 vídeos em 14 dias · 1 falha$/)).not.toBeNull();
    expect(screen.getByText(/Fonte: execuções do canal \(data de criação, estado final\)/)).not.toBeNull();

    await user.click(screen.getByRole("button", { name: "Ver como tabela" }));
    const tabela = screen.getByRole("table", { name: "Vídeos gerados por dia" });
    expect(within(tabela).getAllByRole("row")).toHaveLength(15);
    const linha = within(tabela).getByRole("row", { name: /04\/12/ });
    expect(within(linha).getAllByRole("cell").map((c) => c.textContent)).toEqual(["04/12", "2", "1"]);
  });

  it("dia com um vídeo tem a marca rotulada no singular", async () => {
    const { container } = render(<LinhaDoTempo canal="c1" fontes={fontes()} agora={AGORA} />);
    await screen.findByRole("heading", { name: /Hoje/ });
    const marca = container.querySelector("[data-coluna='2026-12-03'] [data-acerto]")!;
    expect(marca.getAttribute("aria-label")).toContain("1 vídeo.");
    expect(marca.getAttribute("aria-label")).not.toContain("1 vídeos");
    expect(container.querySelector("[data-coluna='2026-12-04'] [data-acerto]")!.getAttribute("aria-label")).toContain("3 vídeos");
  });

  it("período sem vídeo mostra o vazio do gráfico", async () => {
    render(<LinhaDoTempo canal="c1" fontes={fontes(PAGINA, { fuso: "America/Sao_Paulo", dias: [] })} agora={AGORA} />);
    expect(await screen.findByText("Nenhum vídeo gerado no período")).not.toBeNull();
  });

  it("Carregar mais pede antes=proximo e acrescenta sem repetir", async () => {
    const user = userEvent.setup();
    const antigo = marco(1, { tipo: "video.falhou", titulo: "Falha antiga", estado: "falha", ocorrido_em: "2026-12-02T10:00:00+00:00" });
    const f = fontes({ itens: [CONCLUIDO, DISPENSADO], proximo: 9 });
    (f.lista as ReturnType<typeof vi.fn>).mockImplementation(async (_c: string, filtro: { antes?: number }) =>
      filtro.antes === undefined ? { itens: [CONCLUIDO, DISPENSADO], proximo: 9 } : { itens: [DISPENSADO, antigo], proximo: null });
    render(<LinhaDoTempo canal="c1" fontes={f} agora={AGORA} />);
    await user.click(await screen.findByRole("button", { name: "Carregar mais" }));
    expect(await screen.findByText("Falha antiga")).not.toBeNull();
    expect(f.lista).toHaveBeenLastCalledWith("c1", expect.objectContaining({ antes: 9, limite: 50 }));
    expect(screen.getAllByText("Aviso dispensado")).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Carregar mais" })).toBeNull();
  });

  it("a cada 15 s pede depois=<maior id> e põe o marco novo no topo", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const f = fontes();
    const novo = marco(11, { tipo: "decisao.aprovada", categoria: "decisao", titulo: "Decisão nova", ocorrido_em: "2026-12-04T14:50:00+00:00" });
    (f.lista as ReturnType<typeof vi.fn>).mockImplementation(async (_c: string, filtro: { depois?: number }) =>
      filtro.depois === undefined ? PAGINA : { itens: [novo], proximo: null });
    const { container } = render(<LinhaDoTempo canal="c1" fontes={f} agora={AGORA} />);
    await screen.findByRole("heading", { name: /Hoje/ });

    await act(async () => { await vi.advanceTimersByTimeAsync(15_000); });
    expect(f.lista).toHaveBeenLastCalledWith("c1", expect.objectContaining({ depois: 10 }));
    const primeira = container.querySelector("ol.linha-tempo-lista li");
    expect(primeira?.textContent).toContain("Decisão nova");
    expect(screen.getByText("Ao vivo")).not.toBeNull();
  });

  it("com mais páginas a caminho, a sondagem descarta o que é mais antigo que a lista carregada", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const f = fontes({ itens: [CONCLUIDO, DISPENSADO], proximo: 9 });
    const novo = marco(11, { tipo: "decisao.aprovada", categoria: "decisao", titulo: "Decisão nova", ocorrido_em: "2026-12-04T14:50:00+00:00" });
    const velho = marco(12, { tipo: "decisao.aprovada", categoria: "decisao", titulo: "Retroativo velho", origem: "retroativo", ocorrido_em: "2026-12-01T10:00:00+00:00" });
    (f.lista as ReturnType<typeof vi.fn>).mockImplementation(async (_c: string, filtro: { depois?: number }) =>
      filtro.depois === undefined ? { itens: [CONCLUIDO, DISPENSADO], proximo: 9 } : { itens: [novo, velho], proximo: null });
    render(<LinhaDoTempo canal="c1" fontes={f} agora={AGORA} />);
    await screen.findByRole("heading", { name: /Hoje/ });
    await act(async () => { await vi.advanceTimersByTimeAsync(15_000); });
    expect(screen.getByText("Decisão nova")).not.toBeNull();
    expect(screen.queryByText("Retroativo velho")).toBeNull();
    expect(screen.getByRole("button", { name: "Carregar mais" })).not.toBeNull();
  });

  it("a sondagem avança o cursor mesmo com as linhas descartadas e acrescenta a nova depois", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const velho = (id: number) => marco(id, { tipo: "decisao.aprovada", categoria: "decisao", titulo: "Velho " + id, origem: "retroativo", ocorrido_em: "2026-12-01T10:00:00+00:00" });
    const novo = marco(40, { tipo: "decisao.aprovada", categoria: "decisao", titulo: "Decisão nova", ocorrido_em: "2026-12-04T14:50:00+00:00" });
    const f = fontes();
    let chamadas = 0;
    (f.lista as ReturnType<typeof vi.fn>).mockImplementation(async (_c: string, filtro: { depois?: number }) => {
      if (filtro.depois === undefined) return { itens: [CONCLUIDO, DISPENSADO], proximo: 9 };
      chamadas += 1;
      return chamadas === 1 ? { itens: [velho(30), velho(31)], proximo: null } : { itens: [novo], proximo: null };
    });
    render(<LinhaDoTempo canal="c1" fontes={f} agora={AGORA} />);
    await screen.findByRole("heading", { name: /Hoje/ });
    await act(async () => { await vi.advanceTimersByTimeAsync(15_000); });
    expect(f.lista).toHaveBeenLastCalledWith("c1", expect.objectContaining({ depois: 10 }));
    expect(screen.queryByText("Velho 31")).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(15_000); });
    expect(f.lista).toHaveBeenLastCalledWith("c1", expect.objectContaining({ depois: 31 }));
    expect(screen.getByText("Decisão nova")).not.toBeNull();
  });

  it("com tudo carregado, a sondagem acrescenta também o que é mais antigo", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const f = fontes({ itens: [CONCLUIDO, DISPENSADO], proximo: null });
    const novo = marco(11, { tipo: "decisao.aprovada", categoria: "decisao", titulo: "Decisão nova", ocorrido_em: "2026-12-04T14:50:00+00:00" });
    const velho = marco(12, { tipo: "decisao.aprovada", categoria: "decisao", titulo: "Retroativo velho", origem: "retroativo", ocorrido_em: "2026-12-01T10:00:00+00:00" });
    (f.lista as ReturnType<typeof vi.fn>).mockImplementation(async (_c: string, filtro: { depois?: number }) =>
      filtro.depois === undefined ? { itens: [CONCLUIDO, DISPENSADO], proximo: null } : { itens: [novo, velho], proximo: null });
    render(<LinhaDoTempo canal="c1" fontes={f} agora={AGORA} />);
    await screen.findByRole("heading", { name: /Hoje/ });
    await act(async () => { await vi.advanceTimersByTimeAsync(15_000); });
    expect(screen.getByText("Decisão nova")).not.toBeNull();
    expect(screen.getByText("Retroativo velho")).not.toBeNull();
  });

  it("resposta atrasada da sondagem de um filtro antigo é ignorada", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const atrasado = marco(50, { tipo: "decisao.aprovada", categoria: "decisao", titulo: "Sondagem do filtro antigo", ocorrido_em: "2026-12-04T14:55:00+00:00" });
    const atual = marco(51, { tipo: "decisao.aprovada", categoria: "decisao", titulo: "Do filtro atual", ator: "mente", ocorrido_em: "2026-12-04T14:00:00+00:00" });
    let soltar: (p: PaginaMarcos) => void = () => {};
    const f = fontes();
    (f.lista as ReturnType<typeof vi.fn>).mockImplementation((_c: string, filtro: { ator?: string; depois?: number }) => {
      if (filtro.ator) return Promise.resolve({ itens: [atual], proximo: null });
      if (filtro.depois !== undefined) return new Promise<PaginaMarcos>((resolve) => { soltar = resolve; });
      return Promise.resolve(PAGINA);
    });
    render(<LinhaDoTempo canal="c1" fontes={f} agora={AGORA} />);
    await screen.findByRole("heading", { name: /Hoje/ });
    await act(async () => { await vi.advanceTimersByTimeAsync(15_000); });  // sondagem do filtro antigo fica pendente

    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(within(screen.getByRole("group", { name: "Autor" })).getByRole("button", { name: "Mente" }));
    expect(await screen.findByText("Do filtro atual")).not.toBeNull();
    await act(async () => { soltar({ itens: [atrasado], proximo: null }); });
    expect(screen.queryByText("Sondagem do filtro antigo")).toBeNull();
    expect(screen.getByText("Do filtro atual")).not.toBeNull();
  });

  it("a cada 4 consultas relê também o resumo", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const f = fontes();
    render(<LinhaDoTempo canal="c1" fontes={f} agora={AGORA} />);
    await screen.findByRole("heading", { name: /Hoje/ });
    expect(f.resumo).toHaveBeenCalledTimes(1);
    for (let i = 0; i < 3; i++) await act(async () => { await vi.advanceTimersByTimeAsync(15_000); });
    expect(f.resumo).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(15_000); });
    expect(f.resumo).toHaveBeenCalledTimes(2);
  });

  it("falha na consulta periódica mantém a lista e avisa", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const f = fontes();
    let falhar = true;
    (f.lista as ReturnType<typeof vi.fn>).mockImplementation(async (_c: string, filtro: { depois?: number }) => {
      if (filtro.depois === undefined) return PAGINA;
      if (falhar) throw new Error("sem rede");
      return { itens: [], proximo: null };
    });
    render(<LinhaDoTempo canal="c1" fontes={f} agora={AGORA} />);
    await screen.findByRole("heading", { name: /Hoje/ });

    await act(async () => { await vi.advanceTimersByTimeAsync(15_000); });
    expect(screen.getByText("Sem atualização")).not.toBeNull();
    expect(screen.getByText("Vídeo longo concluído")).not.toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();

    falhar = false;
    await act(async () => { await vi.advanceTimersByTimeAsync(15_000); });
    expect(screen.getByText("Ao vivo")).not.toBeNull();
  });

  it("resposta atrasada de um filtro antigo é ignorada", async () => {
    const user = userEvent.setup();
    const atrasado = marco(50, { tipo: "decisao.aprovada", categoria: "decisao", titulo: "Do filtro antigo", ocorrido_em: "2026-12-04T10:00:00+00:00" });
    const atual = marco(51, { tipo: "decisao.aprovada", categoria: "decisao", titulo: "Do filtro atual", ator: "mente", ocorrido_em: "2026-12-04T10:00:00+00:00" });
    let soltar: (p: PaginaMarcos) => void = () => {};
    const f = fontes();
    (f.lista as ReturnType<typeof vi.fn>).mockImplementation((_c: string, filtro: { ator?: string }) =>
      filtro.ator ? Promise.resolve({ itens: [atual], proximo: null })
        : new Promise<PaginaMarcos>((resolve) => { soltar = resolve; }));
    render(<LinhaDoTempo canal="c1" fontes={f} agora={AGORA} />);

    await user.click(within(screen.getByRole("group", { name: "Autor" })).getByRole("button", { name: "Mente" }));
    expect(await screen.findByText("Do filtro atual")).not.toBeNull();
    await act(async () => { soltar({ itens: [atrasado], proximo: null }); });
    expect(screen.queryByText("Do filtro antigo")).toBeNull();
    expect(screen.getByText("Do filtro atual")).not.toBeNull();
  });

  it("linha com execução é link; linha sem destino não é", async () => {
    render(<LinhaDoTempo canal="c1" fontes={fontes()} agora={AGORA} />);
    const link = await screen.findByRole("link", { name: /Vídeo longo concluído/ });
    expect(link.getAttribute("href")).toBe("/canais/c1/producao#/producao?run=r1");
    expect(link.querySelector("a, button")).toBeNull();
    expect(screen.getByRole("link", { name: /Aviso dispensado/ }).getAttribute("href")).toBe("/canais/c1/mente?aba=decisoes");
    expect(screen.getByText("Vídeo antigo concluído")).not.toBeNull();
    expect(screen.queryByRole("link", { name: /Vídeo antigo concluído/ })).toBeNull();
  });

  it("estado vazio, vazio com filtro e estado de erro com Tentar de novo", async () => {
    const user = userEvent.setup();
    const vazia = fontes({ itens: [], proximo: null });
    const { unmount } = render(<LinhaDoTempo canal="c1" fontes={vazia} agora={AGORA} />);
    expect(await screen.findByText("Nada aconteceu neste período.")).not.toBeNull();
    await user.click(within(screen.getByRole("group", { name: "Autor" })).getByRole("button", { name: "Você" }));
    expect(await screen.findByText("Nenhum marco com estes filtros.")).not.toBeNull();
    unmount();

    const f = fontes();
    let falhar = true;
    (f.lista as ReturnType<typeof vi.fn>).mockImplementation(async () => {
      if (falhar) throw new Error("fora do ar");
      return PAGINA;
    });
    render(<LinhaDoTempo canal="c1" fontes={f} agora={AGORA} />);
    const alerta = await screen.findByRole("alert");
    expect(alerta.textContent).toMatch(/Não foi possível ler a linha do tempo/);
    falhar = false;
    await user.click(screen.getByRole("button", { name: "Tentar de novo" }));
    expect(await screen.findByText("Vídeo longo concluído")).not.toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("marco sem ator não mostra autor; com ator mostra o rótulo", async () => {
    render(<LinhaDoTempo canal="c1" fontes={fontes()} agora={AGORA} />);
    const antigo = (await screen.findByText("Vídeo antigo concluído")).closest("li")!;
    expect(antigo.querySelector(".linha-tempo-autor")).toBeNull();
    const concluido = screen.getByText("Vídeo longo concluído").closest("li")!;
    expect(within(concluido).getByText("Mente", { selector: ".linha-tempo-autor" })).not.toBeNull();
    const dispensado = screen.getByText("Aviso dispensado").closest("li")!;
    expect(within(dispensado).getByText("Você", { selector: ".linha-tempo-autor" })).not.toBeNull();
  });
});
