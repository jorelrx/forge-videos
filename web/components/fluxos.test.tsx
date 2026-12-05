import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Fluxos } from "./fluxos";
import { Sidebar } from "./sidebar";
import type { AnaliseFluxos, FluxoAnalise, FontesFluxos, PontoProducao } from "../lib/fluxos";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a>,
}));

const AGORA = () => new Date("2026-12-04T15:00:00Z");
const BLOCO_VAZIO = { amostra: 0, mediana: null, mediana_canal: null, razao: null, pct_mediana: null };
const NM = (mediana: number | null, n: number) => ({ mediana, n });

function ponto(run: string, extra: Partial<PontoProducao> = {}): PontoProducao {
  return {
    run_id: run, status: "completed", tema: "Tema " + run, criado_em: "2026-11-20T12:00:00Z", rodadas: 2,
    minutos_maquina: 100, tokens: 1000, falha_codigo: null, falha_etapa: null, ...extra,
  };
}

function fluxo(id: string, nome: string, extra: Omit<Partial<FluxoAnalise>, "producao"> & { producao?: Partial<FluxoAnalise["producao"]> } = {}): FluxoAnalise {
  const { producao, ...resto } = extra;
  return {
    fluxo_id: id, versao: "e3b0c44298fc", nome, descricao: null, instrucoes: null, estado: "experimental", origem: "embutido",
    atual: true, versoes_do_fluxo: 1,
    producao: {
      fluxo_id: id, versao: "e3b0c44298fc", formato: "longo", gerados: 1, concluidos: 1, falhas: {},
      rodadas: NM(null, 0), minutos_maquina: NM(null, 0), minutos_parede: NM(null, 0), tokens: NM(null, 0),
      etapas: {}, etapas_tabela: {}, notas: {}, ...producao,
    },
    pontos: [],
    publico: { d7: BLOCO_VAZIO, d28: BLOCO_VAZIO, confianca_maxima: "baixa", pontos: [] },
    ...resto,
  };
}

const PADRAO = fluxo("padrao", "Padrão", {
  pontos: [ponto("p1", { rodadas: 1 }), ponto("p2", { rodadas: 3 }), ponto("p3", { rodadas: 4 }), ponto("p4", { rodadas: 2 })],
  producao: {
    gerados: 5, concluidos: 4, falhas: { script_gate_failed: 1 }, rodadas: NM(2.5, 4), minutos_maquina: NM(118, 4),
    tokens: NM(178_000, 2),
    etapas: { pesquisa: NM(10, 4), roteiro: NM(30, 4), audio: NM(40, 4), imagens: NM(20, 4), montagem: NM(5, 4) },
    notas: { story: { total: 8, por_video: 2 }, retention: { total: 4, por_video: 1 } },
  },
  publico: {
    d7: { amostra: 4, mediana: 18, mediana_canal: 16, razao: 1.1, pct_mediana: null }, d28: BLOCO_VAZIO, confianca_maxima: "baixa",
    pontos: [
      { run_id: "p1", video_id: "v1", views_d7: 10, publicado_em: "2026-11-20T12:00:00Z" },
      { run_id: "p2", video_id: "v2", views_d7: 18, publicado_em: "2026-11-21T12:00:00Z" },
      { run_id: "p3", video_id: "v3", views_d7: 20, publicado_em: "2026-11-22T12:00:00Z" },
    ],
  },
});
const GANCHO = fluxo("gancho", "Gancho inicial", {
  pontos: [ponto("g1", { rodadas: 3 }), ponto("g2", { rodadas: 3 })],
  producao: {
    gerados: 2, concluidos: 2, rodadas: NM(3, 2), minutos_maquina: NM(96, 2),
    etapas: { pesquisa: NM(8, 2), roteiro: NM(20, 2) },
    notas: { pauta: { total: 5, por_video: 2.5 } },
  },
});
const COMENTARIOS = fluxo("comentarios", "Comentários", {
  estado: "aprovado", versao: "d5d05887aaaa", versoes_do_fluxo: 2,
  pontos: [ponto("c1", { rodadas: 1 }), ponto("c2", { status: "failed", rodadas: 0, falha_codigo: "audio_incomplete", falha_etapa: "audio" })],
  producao: { gerados: 2, concluidos: 1, falhas: { audio_incomplete: 1 }, rodadas: NM(1, 1), minutos_maquina: NM(83, 1), tokens: NM(151_000, 1) },
});

function analise(extra: Partial<AnaliseFluxos> = {}): AnaliseFluxos {
  return {
    formato: "longo", fuso: "America/Sao_Paulo", lido_em: "2026-12-04T14:12:00Z",
    resumo: { gerados: 9, concluidos: 7, falhas: 2, fluxos_em_uso: 3, rodadas: NM(2, 7), minutos_maquina: NM(110, 7) },
    canal: { mediana_d7: 16, n_d7: 12 },
    fluxos: [PADRAO, GANCHO, COMENTARIOS], ...extra,
  };
}

const VAZIA = analise({
  resumo: { gerados: 0, concluidos: 0, falhas: 0, fluxos_em_uso: 0, rodadas: NM(null, 0), minutos_maquina: NM(null, 0) },
  fluxos: [],
});

function fontesCom(...respostas: Array<AnaliseFluxos | Promise<AnaliseFluxos> | Error>): FontesFluxos & { analise: ReturnType<typeof vi.fn> } {
  const analiseFn = vi.fn();
  respostas.forEach((r) => (r instanceof Error ? analiseFn.mockRejectedValueOnce(r) : analiseFn.mockResolvedValueOnce(r)));
  analiseFn.mockResolvedValue(respostas.length ? respostas[respostas.length - 1] : analise());
  return { analise: analiseFn } as FontesFluxos & { analise: ReturnType<typeof vi.fn> };
}

afterEach(cleanup);

describe("Fluxos", () => {
  it("mostra indicadores, os quatro painéis e a tabela com os três fluxos", async () => {
    render(<Fluxos canal="c1" fontes={fontesCom(analise())} agora={AGORA} />);
    expect(await screen.findByRole("heading", { level: 1, name: "Fluxos de geração" })).not.toBeNull();
    expect(screen.getByText(/Cada ponto é um vídeo, nunca uma média escondida/)).not.toBeNull();
    expect(screen.getByText("Vídeos longos gerados")).not.toBeNull();
    expect(screen.getByText("3 fluxos em uso")).not.toBeNull();
    expect(screen.getByText("7 de 9")).not.toBeNull();
    expect(screen.getByText("2 falharam antes do vídeo")).not.toBeNull();
    expect(screen.getByText("mediana de 7 roteiros aprovados")).not.toBeNull();
    expect(screen.getByText("mediana de 7 vídeos concluídos")).not.toBeNull();
    expect(screen.getByText("1 h 50")).not.toBeNull();
    expect(screen.getByText(/Lido às \d{2}:\d{2}/)).not.toBeNull();
    for (const titulo of [
      "Rodadas de revisão até o roteiro passar", "Tempo de máquina por etapa",
      "Notas do revisor por dimensão", "Público: views nos 7 primeiros dias", "Resumo por fluxo",
    ]) expect(screen.getByRole("region", { name: titulo })).not.toBeNull();
    const tabela = screen.getByRole("table", { name: "Resumo por fluxo" });
    const linhas = within(tabela).getAllByRole("row");
    expect(linhas).toHaveLength(4);
    expect(within(linhas[1]).getByText("2,5")).not.toBeNull();
    expect(within(linhas[1]).getAllByText("n=4").length).toBeGreaterThanOrEqual(1);
    expect(within(screen.getByRole("region", { name: "Resumo por fluxo" })).getByText(/Tokens só existem para vídeos gerados desde 28\/11/)).not.toBeNull();
    expect(within(tabela).getAllByText("Experimental").length).toBe(2);
    expect(within(tabela).getByText("Aprovado")).not.toBeNull();
  });

  it("fluxo com dois vídeos não desenha mediana", async () => {
    render(<Fluxos canal="c1" fontes={fontesCom(analise())} agora={AGORA} />);
    const painel = await screen.findByRole("region", { name: "Rodadas de revisão até o roteiro passar" });
    expect(within(painel).getByText("4 vídeos · mediana 2,5")).not.toBeNull();
    expect(within(painel).getAllByText("2 vídeos")).toHaveLength(2);
    expect(painel.querySelectorAll(".grafico-mediana").length).toBe(1);
  });

  it("falha aparece com a forma própria e o motivo na dica", async () => {
    render(<Fluxos canal="c1" fontes={fontesCom(analise())} agora={AGORA} />);
    const painel = await screen.findByRole("region", { name: "Rodadas de revisão até o roteiro passar" });
    expect(painel.querySelectorAll(".grafico-marca-falha").length).toBe(1);
    const marca = painel.querySelector("[data-falhou]")!;
    expect(marca.getAttribute("aria-label")).toContain("áudio incompleto");
  });

  it("tempo por etapa não imprime total na ponta", async () => {
    render(<Fluxos canal="c1" fontes={fontesCom(analise())} agora={AGORA} />);
    const painel = await screen.findByRole("region", { name: "Tempo de máquina por etapa" });
    expect(within(painel).getByText("mediana de cada etapa, em minutos; os trechos não somam o total")).not.toBeNull();
    expect(painel.querySelector(".grafico-total")).toBeNull();
    for (const rotulo of ["Pesquisa", "Roteiro e plano", "Áudio", "Imagens", "Montagem"]) {
      expect(within(painel).getByText(rotulo)).not.toBeNull();
    }
  });

  it("tempo por etapa não desenha grupo com menos de 3 vídeos; a tabela gêmea guarda o n", async () => {
    const user = userEvent.setup();
    render(<Fluxos canal="c1" fontes={fontesCom(analise())} agora={AGORA} />);
    const painel = await screen.findByRole("region", { name: "Tempo de máquina por etapa" });
    expect(within(painel).getByText("4 vídeos")).not.toBeNull();
    const marcas = (nome: string) => Array.from(painel.querySelectorAll("[aria-label]")).filter((e) => (e.getAttribute("aria-label") ?? "").includes(nome) && e.getAttribute("role") === "img");
    expect(marcas("Gancho inicial").length).toBe(0);
    expect(marcas("Padrão").length).toBeGreaterThan(0);
    await user.click(within(painel).getByRole("button", { name: "Ver como tabela" }));
    const tabela = within(painel).getByRole("table");
    const linhaGancho = within(tabela).getAllByRole("row").find((r) => r.textContent?.includes("Gancho inicial"))!;
    expect(linhaGancho.textContent).toContain("n=2");
  });

  it("o público mostra a nota curta e põe os 7 dias fechados no subtítulo", async () => {
    render(<Fluxos canal="c1" fontes={fontesCom(analise())} agora={AGORA} />);
    const painel = await screen.findByRole("region", { name: "Público: views nos 7 primeiros dias" });
    expect(within(painel).getByText("com 7 dias fechados")).not.toBeNull();
    expect(within(painel).getByText("3 vídeos · mediana 18")).not.toBeNull();
    expect(within(painel).getAllByText("nenhum vídeo").length).toBeGreaterThan(0);
    expect(painel.textContent).not.toContain("vídeos com 7 dias fechados");
  });

  it("produção vazia com fluxos só de público ainda mostra a tabela de resumo", async () => {
    const soPublico = analise({
      resumo: { gerados: 0, concluidos: 0, falhas: 0, fluxos_em_uso: 0, rodadas: NM(null, 0), minutos_maquina: NM(null, 0) },
      fluxos: [fluxo("importado", "Importado", { producao: { gerados: 0, concluidos: 0 } })],
    });
    render(<Fluxos canal="c1" fontes={fontesCom(soPublico)} agora={AGORA} />);
    const tabela = await screen.findByRole("table", { name: "Resumo por fluxo" });
    expect(within(tabela).getByText("Importado")).not.toBeNull();
    expect(within(screen.getByRole("region", { name: "Resumo por fluxo" })).queryByText("Nenhum vídeo no filtro.")).toBeNull();
  });

  it("trocar o filtro com o detalhe aberto fecha o detalhe e mantém o foco no filtro", async () => {
    const user = userEvent.setup();
    render(<Fluxos canal="c1" fontes={fontesCom(analise())} agora={AGORA} />);
    const tabela = await screen.findByRole("table", { name: "Resumo por fluxo" });
    await user.click(within(tabela).getByRole("button", { name: "Gancho inicial" }));
    expect(screen.getByTestId("fluxos-selecionado")).not.toBeNull();
    const short = within(screen.getByRole("group", { name: "Formato" })).getByRole("button", { name: "Short" });
    await user.click(short);
    await screen.findByText("7 de 9");
    expect(screen.queryByTestId("fluxos-selecionado")).toBeNull();
    expect(document.activeElement?.closest("[role='group']")).toBe(screen.getByRole("group", { name: "Formato" }));
  });

  it("Tentar de novo não abre nem refoca o detalhe", async () => {
    const user = userEvent.setup();
    render(<Fluxos canal="c1" fontes={fontesCom(analise(), new Error("x"), analise())} agora={AGORA} />);
    const tabela = await screen.findByRole("table", { name: "Resumo por fluxo" });
    await user.click(within(tabela).getByRole("button", { name: "Gancho inicial" }));
    await user.click(within(screen.getByRole("group", { name: "Formato" })).getByRole("button", { name: "Short" }));
    const alerta = await screen.findByRole("alert");
    await user.click(within(alerta).getByRole("button", { name: "Tentar de novo" }));
    await screen.findByText("7 de 9");
    expect(screen.queryByTestId("fluxos-selecionado")).toBeNull();
  });

  it("trocar formato, período ou autor refaz a leitura com os parâmetros certos", async () => {
    const user = userEvent.setup();
    const fontes = fontesCom(analise());
    render(<Fluxos canal="c1" fontes={fontes} agora={AGORA} />);
    await screen.findByText("7 de 9");
    expect(fontes.analise).toHaveBeenLastCalledWith("c1", { formato: "longo", periodo: "tudo", autor: "todos" }, expect.any(Date), "America/Sao_Paulo");
    await user.click(within(screen.getByRole("group", { name: "Formato" })).getByRole("button", { name: "Short" }));
    await waitFor(() => expect(fontes.analise).toHaveBeenLastCalledWith("c1", { formato: "short", periodo: "tudo", autor: "todos" }, expect.any(Date), "America/Sao_Paulo"));
    await user.selectOptions(screen.getByLabelText("Período"), "30");
    await waitFor(() => expect(fontes.analise).toHaveBeenLastCalledWith("c1", { formato: "short", periodo: "30", autor: "todos" }, expect.any(Date), "America/Sao_Paulo"));
    await user.click(within(screen.getByRole("group", { name: "Autor" })).getByRole("button", { name: "Mente" }));
    await waitFor(() => expect(fontes.analise).toHaveBeenLastCalledWith("c1", { formato: "short", periodo: "30", autor: "mente" }, expect.any(Date), "America/Sao_Paulo"));
    expect(fontes.analise).toHaveBeenCalledTimes(4);
  });

  it("resposta atrasada de um filtro antigo é ignorada", async () => {
    const user = userEvent.setup();
    let soltar!: (a: AnaliseFluxos) => void;
    const lenta = new Promise<AnaliseFluxos>((r) => { soltar = r; });
    const fontes = fontesCom();
    fontes.analise.mockReset();
    fontes.analise.mockReturnValueOnce(lenta);
    fontes.analise.mockResolvedValue(analise({ formato: "short", resumo: { ...analise().resumo, gerados: 4, concluidos: 4, falhas: 0 } }));
    render(<Fluxos canal="c1" fontes={fontes} agora={AGORA} />);
    await user.click(within(screen.getByRole("group", { name: "Formato" })).getByRole("button", { name: "Short" }));
    await screen.findByText("Shorts gerados");
    await act(async () => { soltar(analise()); await lenta; });
    expect(screen.queryByText("Vídeos longos gerados")).toBeNull();
    expect(screen.getByText("Shorts gerados")).not.toBeNull();
    expect(screen.getByText("4 de 4")).not.toBeNull();
  });

  it("filtro sem execução mostra os estados vazios", async () => {
    render(<Fluxos canal="c1" fontes={fontesCom(VAZIA)} agora={AGORA} />);
    await screen.findByText("Vídeos longos gerados");
    expect(screen.getAllByText("Nenhum vídeo no filtro.").length).toBeGreaterThanOrEqual(5);
    expect(screen.getByText("0", { selector: "strong" })).not.toBeNull();
  });

  it("falha da leitura mostra o erro e tenta de novo", async () => {
    const user = userEvent.setup();
    const fontes = fontesCom(new Error("rede caiu"), analise());
    render(<Fluxos canal="c1" fontes={fontes} agora={AGORA} />);
    const alerta = await screen.findByRole("alert");
    expect(alerta.textContent).toContain("Não foi possível ler a análise dos fluxos.");
    await user.click(within(alerta).getByRole("button", { name: "Tentar de novo" }));
    expect(await screen.findByText("7 de 9")).not.toBeNull();
  });

  it("aviso de amostra pequena aparece só quando nenhum fluxo passa de baixa", async () => {
    const { unmount } = render(<Fluxos canal="c1" fontes={fontesCom(analise())} agora={AGORA} />);
    const painel = await screen.findByRole("region", { name: "Público: views nos 7 primeiros dias" });
    expect(painel.textContent).toContain("Amostra pequena: nenhum fluxo passa de confiança baixa ainda");
    expect(painel.textContent).toContain("Mediana dos longos do canal");
    unmount();
    const media = { ...PADRAO, publico: { ...PADRAO.publico, confianca_maxima: "media" as const } };
    render(<Fluxos canal="c1" fontes={fontesCom(analise({ fluxos: [media, GANCHO, COMENTARIOS] }))} agora={AGORA} />);
    const painel2 = await screen.findByRole("region", { name: "Público: views nos 7 primeiros dias" });
    expect(painel2.textContent).not.toContain("Amostra pequena");
  });

  it("seletor de fluxo troca o gráfico de notas", async () => {
    const user = userEvent.setup();
    render(<Fluxos canal="c1" fontes={fontesCom(analise())} agora={AGORA} />);
    const painel = await screen.findByRole("region", { name: "Notas do revisor por dimensão" });
    const seletor = within(painel).getByLabelText("Fluxo das notas do revisor") as HTMLSelectElement;
    expect(seletor.selectedOptions[0].textContent).toBe("Padrão");
    expect(painel.textContent).toContain("História");
    expect(painel.textContent).toContain("5 vídeos no fluxo");
    await user.selectOptions(seletor, "gancho:e3b0c44298fc");
    expect(painel.textContent).toContain("Pauta");
    expect(painel.textContent).not.toContain("História");
    expect(painel.textContent).toContain("2 vídeos no fluxo");
  });

  it("clicar na linha da tabela seleciona o fluxo", async () => {
    const user = userEvent.setup();
    render(<Fluxos canal="c1" fontes={fontesCom(analise())} agora={AGORA} />);
    const tabela = await screen.findByRole("table", { name: "Resumo por fluxo" });
    await user.click(within(tabela).getAllByRole("row")[2]);
    expect(screen.getByTestId("fluxos-selecionado").getAttribute("data-chave")).toBe("gancho:e3b0c44298fc");
  });

  it("o detalhe lista as execuções, as falhas, as notas e os links certos", async () => {
    const user = userEvent.setup();
    render(<Fluxos canal="c1" fontes={fontesCom(analise())} agora={AGORA} />);
    const tabela = await screen.findByRole("table", { name: "Resumo por fluxo" });
    await user.click(within(tabela).getAllByRole("row")[3]);
    const detalhe = screen.getByTestId("fluxos-selecionado");
    expect(within(detalhe).getByRole("heading", { name: /Comentários/ })).not.toBeNull();
    expect(within(detalhe).getByRole("link", { name: "Decidir na aba Experimentos" }).getAttribute("href")).toBe("/canais/c1/mente?aba=experimentos");
    const exec = within(detalhe).getByRole("table", { name: /Execuções/ });
    const linhas = within(exec).getAllByRole("row");
    expect(linhas).toHaveLength(3);
    expect(within(linhas[1]).getByText("20/11")).not.toBeNull();
    expect(within(linhas[1]).getByRole("link", { name: "Abrir" }).getAttribute("href")).toBe("/canais/c1/producao#/producao?run=c1");
    expect(within(linhas[2]).getByText("Falhou")).not.toBeNull();
    expect(within(linhas[2]).getByText("áudio incompleto (Áudio)")).not.toBeNull();
    expect(within(linhas[2]).queryByText(/\(audio\)/)).toBeNull();
    expect(within(detalhe).getByText("Sem instruções próprias")).not.toBeNull();
    expect(within(detalhe).getByText("Nenhuma nota registrada neste fluxo.")).not.toBeNull();
  });

  it("o detalhe mostra instruções recolhidas, notas por dimensão e as versões do fluxo", async () => {
    const user = userEvent.setup();
    const comInstr = { ...PADRAO, instrucoes: "Escreva com calma." };
    render(<Fluxos canal="c1" fontes={fontesCom(analise({ fluxos: [comInstr, GANCHO] }))} agora={AGORA} />);
    const tabela = await screen.findByRole("table", { name: "Resumo por fluxo" });
    await user.click(within(tabela).getAllByRole("row")[1]);
    const detalhe = screen.getByTestId("fluxos-selecionado");
    const det = detalhe.querySelector("details")!;
    expect(det.open).toBe(false);
    expect(det.textContent).toContain("Escreva com calma.");
    const notas = within(detalhe).getByRole("table", { name: /Notas do revisor/ });
    expect(within(notas).getByText("História")).not.toBeNull();
    expect(within(notas).getByText("2,0")).not.toBeNull();
    expect(within(detalhe).getByText("1 falha: roteiro reprovado no gate")).not.toBeNull();
    expect(within(detalhe).getByText("Embutido")).not.toBeNull();
  });

  it("Esc fecha o detalhe e devolve o foco a quem o abriu (o botão do nome, a parada de teclado da linha)", async () => {
    const user = userEvent.setup();
    render(<Fluxos canal="c1" fontes={fontesCom(analise())} agora={AGORA} />);
    const tabela = await screen.findByRole("table", { name: "Resumo por fluxo" });
    const linha = within(within(tabela).getAllByRole("row")[2]).getByRole("button", { name: "Gancho inicial" });
    await user.click(linha);
    const detalhe = screen.getByTestId("fluxos-selecionado");
    expect(document.activeElement).toBe(within(detalhe).getByRole("heading", { name: /Gancho inicial/ }));
    await user.keyboard("{Escape}");
    expect(screen.queryByTestId("fluxos-selecionado")).toBeNull();
    expect(document.activeElement).toBe(linha);
  });

  it("Fechar fecha o detalhe e devolve o foco ao botão do nome", async () => {
    const user = userEvent.setup();
    render(<Fluxos canal="c1" fontes={fontesCom(analise())} agora={AGORA} />);
    const tabela = await screen.findByRole("table", { name: "Resumo por fluxo" });
    const nome = within(tabela).getByRole("button", { name: "Gancho inicial" });
    await user.click(nome);
    await user.click(within(screen.getByTestId("fluxos-selecionado")).getByRole("button", { name: "Fechar" }));
    expect(screen.queryByTestId("fluxos-selecionado")).toBeNull();
    expect(document.activeElement).toBe(nome);
  });

  it("a barra lateral marca Fluxos e não Vídeos e insights", () => {
    render(<Sidebar channelBase="/canais/c1" fluxosAtivo />);
    const fluxos = document.querySelector('[data-screen="fluxos"]')!;
    expect(fluxos.getAttribute("aria-current")).toBe("page");
    expect(fluxos.getAttribute("href")).toBe("/canais/c1/fluxos");
    expect(document.querySelector('[data-screen="insights"]')!.getAttribute("aria-current")).toBeNull();
  });

  it("Fluxos e Fila usam ícones diferentes na barra lateral", () => {
    render(<Sidebar channelBase="/canais/c1" screen="fila" />);
    const icone = (tela: string) => document.querySelector(`[data-screen="${tela}"] svg`)!.innerHTML;
    expect(icone("fluxos")).not.toBe("");
    expect(icone("fluxos")).not.toBe(icone("fila"));
  });
});


// ---------------------------------------------------------------- Projeto 5: público por métrica, retenção e alvo

const VALS = (v: Partial<Record<string, number | null>>) => ({
  views_d7: null, percentual_assistido: null, retencao_abertura: null, comentarios_mil: null, curtidas_mil: null, inscritos_mil: null, ...v,
});
const MET = (amostra: number, mediana: number | null) => ({ amostra, mediana, mediana_canal: 2, razao: null });
const curva = (de: number, ate: number) => Array.from({ length: 100 }, (_, i) => de + ((ate - de) * i) / 99);

const ALVO = fluxo("comentarios", "Comentários", {
  versoes_do_fluxo: 1, metrica_alvo: null, metrica_alvo_efetiva: "comentarios_mil",
  producao: { gerados: 9, concluidos: 9 },
  pontos: [ponto("a1"), ponto("a2"), ponto("a3")],
  publico: {
    d7: {
      amostra: 3, mediana: 50, mediana_canal: 40, razao: 1.25, pct_mediana: null,
      metricas: {
        percentual_assistido: MET(3, 41), comentarios_mil: MET(3, 3.0), curtidas_mil: MET(3, 9), inscritos_mil: MET(3, 1),
      },
    },
    d28: BLOCO_VAZIO, confianca_maxima: "media",
    abertura: MET(3, 0.8),
    pontos: [
      { run_id: "a1", video_id: "w1", views_d7: 40, publicado_em: "2026-11-20T12:00:00Z", valores: VALS({ views_d7: 40, percentual_assistido: 40, comentarios_mil: 2.5, retencao_abertura: 0.7 }) },
      { run_id: "a2", video_id: "w2", views_d7: 50, publicado_em: "2026-11-21T12:00:00Z", valores: VALS({ views_d7: 50, percentual_assistido: 41, comentarios_mil: 3, retencao_abertura: 0.8 }) },
      { run_id: "a3", video_id: "w3", views_d7: 60, publicado_em: "2026-11-22T12:00:00Z", valores: VALS({ views_d7: 60, percentual_assistido: 42, comentarios_mil: 3.5, retencao_abertura: 0.9 }) },
    ],
  },
});
const SEM_VALOR = fluxo("sem", "Sem valor", {
  producao: { gerados: 2, concluidos: 2 },
  publico: {
    d7: { ...BLOCO_VAZIO, metricas: {} }, d28: BLOCO_VAZIO, confianca_maxima: "baixa", abertura: MET(0, null),
    pontos: [{ run_id: "s1", video_id: "z1", views_d7: 10, publicado_em: null, valores: VALS({ views_d7: 10 }) }],
  },
});
const CANAL_M = {
  mediana_d7: 40, n_d7: 9,
  metricas: {
    views_d7: NM(40, 9), percentual_assistido: NM(38, 9), retencao_abertura: NM(0.75, 9),
    comentarios_mil: NM(2, 9), curtidas_mil: NM(8, 9), inscritos_mil: NM(null, 2),
  },
};
const COM_RETENCAO = (fluxos: FluxoAnalise[], extra: Partial<AnaliseFluxos> = {}) => analise({
  fluxos, canal: CANAL_M,
  retencao: {
    canal: { n: 9, mediana: curva(1, 0.4) },
    fluxos: {
      "comentarios:e3b0c44298fc": { n: 3, mediana: curva(1, 0.5) },
      "sem:e3b0c44298fc": { n: 2, mediana: null, videos: [{ video_id: "z1", pontos: curva(1, 0.3) }, { video_id: "z2", pontos: curva(1, 0.6) }] },
    },
  },
  ...extra,
});

describe("Fluxos: público por métrica", () => {
  it("o seletor começa na métrica-alvo efetiva do fluxo escolhido e troca título, pontos, referência e tabela", async () => {
    const user = userEvent.setup();
    render(<Fluxos canal="c1" fontes={fontesCom(COM_RETENCAO([ALVO, SEM_VALOR]))} agora={AGORA} />);
    const painel = await screen.findByRole("region", { name: "Público: comentários por mil views nos 7 primeiros dias" });
    const seletor = within(painel).getByLabelText("Métrica") as HTMLSelectElement;
    expect(seletor.value).toBe("comentarios_mil");
    expect(Array.from(seletor.options).map((o) => o.value)).toEqual(
      ["views_d7", "percentual_assistido", "retencao_abertura", "comentarios_mil", "curtidas_mil", "inscritos_mil"]);
    expect(painel.textContent).toContain("Mediana: 3,0 por mil");
    await user.selectOptions(seletor, "percentual_assistido");
    const outro = screen.getByRole("region", { name: "Público: % assistido nos 7 primeiros dias" });
    expect(outro.textContent).toContain("mediana 41%");
    expect(outro.textContent).toContain("mediana dos longos do canal");
    await user.click(within(outro).getByRole("button", { name: "Ver como tabela" }));
    const tabela = within(outro).getByRole("table");
    expect(within(tabela).getByText("42%")).not.toBeNull();
    expect(within(tabela).queryByText("60")).toBeNull();
  });

  it("sem mediana do canal na métrica não desenha linha nem rótulo de referência", async () => {
    const user = userEvent.setup();
    render(<Fluxos canal="c1" fontes={fontesCom(COM_RETENCAO([ALVO]))} agora={AGORA} />);
    const painel = await screen.findByRole("region", { name: /^Público:/ });
    expect(painel.querySelector("[data-referencia]")).not.toBeNull();
    await user.selectOptions(within(painel).getByLabelText("Métrica"), "inscritos_mil");
    const novo = screen.getByRole("region", { name: "Público: inscritos por mil views nos 7 primeiros dias" });
    expect(novo.querySelector("[data-referencia]")).toBeNull();
    expect(novo.querySelector(".grafico-referencia-rotulo")).toBeNull();
  });

  it("abertura aparece em percentual", async () => {
    const user = userEvent.setup();
    render(<Fluxos canal="c1" fontes={fontesCom(COM_RETENCAO([ALVO]))} agora={AGORA} />);
    const painel = await screen.findByRole("region", { name: /^Público:/ });
    await user.selectOptions(within(painel).getByLabelText("Métrica"), "retencao_abertura");
    const novo = screen.getByRole("region", { name: "Público: retenção na abertura" });
    expect(novo.textContent).toContain("mediana 80%");
  });

  it("fluxo sem valor na métrica aparece com sem dados e sem ponto", async () => {
    const user = userEvent.setup();
    render(<Fluxos canal="c1" fontes={fontesCom(COM_RETENCAO([ALVO, SEM_VALOR]))} agora={AGORA} />);
    const painel = await screen.findByRole("region", { name: /^Público:/ });
    await user.selectOptions(within(painel).getByLabelText("Métrica"), "percentual_assistido");
    const novo = screen.getByRole("region", { name: "Público: % assistido nos 7 primeiros dias" });
    expect(within(novo).getByText("sem dados")).not.toBeNull();
  });
});

describe("Fluxos: retenção por fluxo", () => {
  it("fluxo com mediana: série em destaque e a do canal em neutro; tabela com passos de 10", async () => {
    const user = userEvent.setup();
    render(<Fluxos canal="c1" fontes={fontesCom(COM_RETENCAO([ALVO, SEM_VALOR]))} agora={AGORA} />);
    const painel = await screen.findByRole("region", { name: "Retenção por fluxo" });
    const curvas = Array.from(painel.querySelectorAll("path[data-serie]"));
    expect(curvas.map((c) => [c.getAttribute("data-serie"), c.getAttribute("stroke")])).toEqual([
      ["canal", "var(--mark-neutral)"], ["fluxo", "var(--mark)"],
    ]);
    expect(curvas.every((c) => c.getAttribute("stroke-width") === "2")).toBe(true);
    expect(painel.textContent).toContain("% do vídeo");
    await user.click(within(painel).getByRole("button", { name: "Ver como tabela" }));
    const linhas = within(within(painel).getByRole("table")).getAllByRole("row");
    expect(linhas).toHaveLength(11);
    expect(linhas[1].textContent).toContain("10%");
    expect(linhas[10].textContent).toContain("100%");
  });

  it("fluxo com 2 vídeos: duas curvas finas e nenhuma mediana", async () => {
    const user = userEvent.setup();
    render(<Fluxos canal="c1" fontes={fontesCom(COM_RETENCAO([ALVO, SEM_VALOR]))} agora={AGORA} />);
    const painel = await screen.findByRole("region", { name: "Retenção por fluxo" });
    await user.selectOptions(within(painel).getByLabelText("Fluxo da retenção"), "sem:e3b0c44298fc");
    const finas = Array.from(painel.querySelectorAll("path[data-serie]"));
    expect(finas.map((c) => c.getAttribute("data-serie"))).toEqual(["canal", "video:z1", "video:z2"]);
    expect(finas.filter((c) => c.getAttribute("stroke-width") === "1")).toHaveLength(2);
    expect(painel.textContent).toContain("2 vídeos");
    expect(painel.textContent).toContain("sem mediana");
    await user.click(within(painel).getByRole("button", { name: "Ver como tabela" }));
    const cab = within(within(painel).getByRole("table")).getAllByRole("columnheader").map((c) => c.textContent);
    expect(cab.some((c) => c?.includes("z1"))).toBe(true);
    expect(cab.some((c) => c?.includes("z2"))).toBe(true);
    expect(cab.some((c) => /Mediana do fluxo/.test(c ?? ""))).toBe(false);
  });

  it("não existe no Short", async () => {
    render(<Fluxos canal="c1" fontes={fontesCom(analise({ formato: "short", retencao: null }))} agora={AGORA} />);
    await screen.findByText("Shorts gerados");
    expect(screen.queryByRole("region", { name: "Retenção por fluxo" })).toBeNull();
  });
});

describe("Fluxos: métrica-alvo no detalhe", () => {
  async function abrir(fontes: ReturnType<typeof fontesCom>) {
    const user = userEvent.setup();
    render(<Fluxos canal="c1" fontes={fontes} agora={AGORA} />);
    const tabela = await screen.findByRole("table", { name: "Resumo por fluxo" });
    await user.click(within(tabela).getByRole("button", { name: "Comentários" }));
    return { user, detalhe: screen.getByTestId("fluxos-selecionado") };
  }

  it("salvar chama definirAlvo, atualiza a tela e o público do detalhe abre na métrica-alvo", async () => {
    const fontes = fontesCom(COM_RETENCAO([ALVO, SEM_VALOR]));
    const definirAlvo = vi.fn().mockResolvedValue({ fluxo_id: "comentarios", versao: "e3b0c44298fc", metrica_alvo: "views_d7", metrica_alvo_efetiva: "views_d7" });
    (fontes as unknown as { definirAlvo: unknown }).definirAlvo = definirAlvo;
    const { user, detalhe } = await abrir(fontes);
    const alvo = within(detalhe).getByLabelText("Métrica-alvo") as HTMLSelectElement;
    expect(alvo.value).toBe("");
    expect(Array.from(alvo.options).map((o) => o.textContent)).toContain("Do código");
    expect(Array.from(alvo.options)).toHaveLength(6);
    expect(within(detalhe).getByText(/comentários por mil views nos 7 primeiros dias/)).not.toBeNull();
    await user.selectOptions(alvo, "views_d7");
    await user.click(within(detalhe).getByRole("button", { name: "Salvar métrica-alvo" }));
    expect(definirAlvo).toHaveBeenCalledWith("c1", "comentarios", "e3b0c44298fc", "views_d7");
    await waitFor(() => expect(within(screen.getByTestId("fluxos-selecionado")).getByLabelText("Métrica-alvo")).toHaveProperty("value", "views_d7"));
    expect(within(screen.getByTestId("fluxos-selecionado")).getByRole("status").textContent).toBe("Métrica-alvo salva.");
    await waitFor(() => expect(document.activeElement).toBe(within(screen.getByTestId("fluxos-selecionado")).getByLabelText("Métrica-alvo")));
    expect(within(screen.getByRole("region", { name: /^Público:/ })).getByLabelText("Métrica")).toHaveProperty("value", "views_d7");
  });

  it("falha mostra a mensagem e mantém o valor anterior", async () => {
    const fontes = fontesCom(COM_RETENCAO([ALVO, SEM_VALOR]));
    (fontes as unknown as { definirAlvo: unknown }).definirAlvo = vi.fn().mockRejectedValue(new Error("rede caiu"));
    const { user, detalhe } = await abrir(fontes);
    await user.selectOptions(within(detalhe).getByLabelText("Métrica-alvo"), "views_d7");
    await user.click(within(detalhe).getByRole("button", { name: "Salvar métrica-alvo" }));
    expect((await within(detalhe).findByRole("alert")).textContent).toContain("Não foi possível salvar a métrica-alvo");
    expect((within(detalhe).getByLabelText("Métrica-alvo") as HTMLSelectElement).value).toBe("");
  });
});
