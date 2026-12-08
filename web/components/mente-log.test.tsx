import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MenteLog } from "./mente-log";
import type { FontesMente, SessaoDetalhe, SessaoResumo } from "../lib/mente";

afterEach(() => { cleanup(); vi.useRealTimers(); });

function resumo(parcial: Partial<SessaoResumo> = {}): SessaoResumo {
  return {
    id: "s1", canal_id: "UC1", tipo: "ciclo_diario", estado: "concluida", conta_id: null, modelo: "claude-sonnet-5-5",
    tokens_entrada: 1000, tokens_saida: 234, custo_usd: 0.42, ferramentas: 3, erro_codigo: null, erro: null,
    iniciada_em: "2026-11-26T09:00:00+00:00", terminada_em: "2026-11-26T09:03:00+00:00", ...parcial,
  };
}

function detalhe(parcial: Partial<SessaoDetalhe> = {}): SessaoDetalhe {
  return { ...resumo(), mensagens: [], passos: [], ...parcial };
}

function fontes(extra: Partial<FontesMente> = {}): FontesMente {
  return {
    estado: vi.fn(async () => { throw new Error("não usado"); }),
    acao: vi.fn(async () => { throw new Error("não usado"); }),
    rodarAgente: vi.fn(async () => ({ sessao_id: "n", estado: "na_fila" as const, posicao: 1, rodando: null, existente: false })),
    ligarAgente: vi.fn(),
    pedirVideo: vi.fn(async () => ({ sessao_id: "p1" })),
    sessoes: vi.fn(async () => ({ sessoes: [], proximo: null })),
    ultimaSessao: vi.fn(async () => null),
    sessao: vi.fn(async () => detalhe()),
    perguntar: vi.fn(async () => ({ sessao_id: "c1" })),
    eventos: vi.fn(async () => ({ eventos: [] })),
    ...extra,
  };
}

describe("aba Log da Mente", () => {
  it("lista sessões e filtra por tipo", async () => {
    const user = userEvent.setup();
    const f = fontes({
      sessoes: vi.fn(async (_c, tipo) => ({
        sessoes: tipo === "conversa" ? [resumo({ id: "c1", tipo: "conversa" })] : [resumo(), resumo({ id: "s2", tipo: "ciclo_manual" })],
        proximo: null,
      })),
    });
    render(<MenteLog canal="UC1" fontes={f} />);
    expect(await screen.findByText("Ciclo diário")).not.toBeNull();
    expect(screen.getByText("Ciclo manual")).not.toBeNull();
    expect(screen.getAllByText("3 passos")).toHaveLength(2);

    await user.selectOptions(screen.getByLabelText("Tipo"), "conversa");
    expect(f.sessoes).toHaveBeenLastCalledWith("UC1", "conversa", undefined);
    expect(await screen.findByText("Conversa")).not.toBeNull();
    expect(screen.queryByText("Ciclo diário")).toBeNull();
  });

  it("carrega mais usando proximo", async () => {
    const user = userEvent.setup();
    const sessoes = vi.fn(async (_c: string, _t?: unknown, antes?: string) => antes
      ? { sessoes: [resumo({ id: "s2", tipo: "ciclo_manual" })], proximo: null }
      : { sessoes: [resumo()], proximo: "2026-11-26T09:00:00+00:00" });
    render(<MenteLog canal="UC1" fontes={fontes({ sessoes })} />);
    await user.click(await screen.findByRole("button", { name: "Carregar mais" }));
    expect(sessoes).toHaveBeenLastCalledWith("UC1", undefined, "2026-11-26T09:00:00+00:00");
    expect(await screen.findByText("Ciclo manual")).not.toBeNull();
    expect(screen.getByText("Ciclo diário")).not.toBeNull();
    expect(screen.queryByRole("button", { name: "Carregar mais" })).toBeNull();
  });

  it("abre detalhe com passos e mensagens", async () => {
    const user = userEvent.setup();
    const f = fontes({
      sessoes: vi.fn(async () => ({ sessoes: [resumo()], proximo: null })),
      sessao: vi.fn(async () => detalhe({
        erro_codigo: "custo_dia",
        mensagens: [
          { ordem: 1, papel: "criador", texto: "Como foi a semana?", criada_em: "2026-11-26T09:00:00+00:00" },
          { ordem: 2, papel: "mente", texto: "Foi boa.", criada_em: "2026-11-26T09:01:00+00:00" },
        ],
        passos: [
          { ordem: 1, ferramenta: "resumo_canal", entrada: { dias: 28 }, saida: { videos: 12 }, estado: "ok", duracao_ms: 420, criado_em: "2026-11-26T09:00:10+00:00" },
          { ordem: 2, ferramenta: "gravar_nota", entrada: { texto: "x" }, saida: "não permitido", estado: "recusado", duracao_ms: 5, criado_em: "2026-11-26T09:00:20+00:00" },
        ],
      })),
    });
    render(<MenteLog canal="UC1" fontes={f} />);
    await user.click(await screen.findByRole("button", { name: /Ciclo diário/ }));
    expect(f.sessao).toHaveBeenCalledWith("UC1", "s1");
    expect(await screen.findByText("resumo_canal")).not.toBeNull();
    expect(screen.getByText("recusado")).not.toBeNull();
    expect(screen.getByText("ok")).not.toBeNull();
    expect(screen.queryByText(/"dias": 28/)).toBeNull();
    await user.click(screen.getAllByText("Entrada")[0]);
    expect(await screen.findByText(/"dias": 28/)).not.toBeNull();
    expect(screen.getByText("Como foi a semana?")).not.toBeNull();
    expect(screen.getByText("Criador")).not.toBeNull();
    expect(screen.getByText("Mente")).not.toBeNull();
    expect(screen.getByText(/limite de custo do dia/i)).not.toBeNull();
  });

  it("abre a sessão inicial e mostra código de erro desconhecido", async () => {
    const f = fontes({ sessao: vi.fn(async () => detalhe({ id: "s7", estado: "falhou", erro_codigo: "novo_codigo", erro: "boom" })) });
    render(<MenteLog canal="UC1" fontes={f} sessaoInicial="s7" />);
    expect(await screen.findByText(/novo_codigo/)).not.toBeNull();
    expect(f.sessao).toHaveBeenCalledWith("UC1", "s7");
  });

  it("recarrega sessão em andamento até concluir", async () => {
    vi.useFakeTimers();
    const leituras = [detalhe({ estado: "em_andamento", terminada_em: null }), detalhe({ estado: "concluida" })];
    const sessao = vi.fn(async () => leituras[Math.min(sessao.mock.calls.length - 1, 1)]);
    render(<MenteLog canal="UC1" fontes={fontes({ sessao })} sessaoInicial="s1" />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(sessao).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(sessao).toHaveBeenCalledTimes(2);
    await act(async () => { await vi.advanceTimersByTimeAsync(6000); });
    expect(sessao).toHaveBeenCalledTimes(2);
  });

  it("saída de passo só entra no DOM com o bloco aberto", async () => {
    const user = userEvent.setup();
    const passo = { ordem: 1, ferramenta: "resumo_canal", entrada: { dias: 28 }, saida: { segredo: "GRANDE" }, estado: "ok" as const, duracao_ms: 1, criado_em: "2026-11-26T09:00:10+00:00" };
    render(<MenteLog canal="UC1" fontes={fontes({ sessao: vi.fn(async () => detalhe({ passos: [passo] })) })} sessaoInicial="s1" />);
    await screen.findByText("resumo_canal");
    expect(screen.queryByText(/GRANDE/)).toBeNull();
    await user.click(screen.getByText("Saída"));
    expect(await screen.findByText(/GRANDE/)).not.toBeNull();
  });

  it("falha na releitura mantém o detalhe, avisa e segue tentando; a linha da lista é atualizada", async () => {
    vi.useFakeTimers();
    const lidas = [
      detalhe({ estado: "em_andamento", terminada_em: null }),
      "falha",
      detalhe({ estado: "em_andamento", terminada_em: null }),
      detalhe({ estado: "concluida", tokens_entrada: 5000, tokens_saida: 1, custo_usd: 1.5 }),
    ] as const;
    const sessao = vi.fn(async () => {
      const r = lidas[Math.min(sessao.mock.calls.length - 1, 3)];
      if (r === "falha") throw new Error("rede");
      return r;
    });
    const f = fontes({
      sessao,
      sessoes: vi.fn(async () => ({ sessoes: [resumo({ estado: "em_andamento", terminada_em: null, custo_usd: 0 })], proximo: null })),
    });
    render(<MenteLog canal="UC1" fontes={f} sessaoInicial="s1" />);
    const passa = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
    await passa(0);
    expect(screen.getAllByText("Em andamento").length).toBeGreaterThan(0);
    await passa(2000);
    expect(sessao).toHaveBeenCalledTimes(2);
    expect(screen.getByText(/tentando de novo/)).not.toBeNull();
    expect(screen.getByText("Modelo")).not.toBeNull();
    await passa(2000);
    expect(sessao).toHaveBeenCalledTimes(3);
    expect(screen.queryByText(/tentando de novo/)).toBeNull();
    await passa(2000);
    expect(sessao).toHaveBeenCalledTimes(4);
    expect(screen.queryByText("Em andamento")).toBeNull();
    expect(screen.getAllByText("US$ 1,50").length).toBeGreaterThan(0);
    await passa(6000);
    expect(sessao).toHaveBeenCalledTimes(4);
  });

  it("falha ao abrir outra sessão mostra erro em vez de carregar para sempre", async () => {
    vi.useFakeTimers();
    const sessao = vi.fn(async (_c: string, id: string) => {
      if (id === "s2") throw new Error("rede");
      return detalhe({ id: "s1", estado: "em_andamento", terminada_em: null });
    });
    const f = fontes({
      sessao,
      sessoes: vi.fn(async () => ({ sessoes: [resumo(), resumo({ id: "s2", tipo: "ciclo_manual" })], proximo: null })),
    });
    render(<MenteLog canal="UC1" fontes={f} sessaoInicial="s1" />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByText("Modelo")).not.toBeNull();
    await act(async () => { screen.getByRole("button", { name: /Ciclo manual/ }).click(); });
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByText("Não foi possível carregar esta sessão.")).not.toBeNull();
    expect(screen.queryByText("Carregando sessão…")).toBeNull();
    const chamadas = sessao.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(6000); });
    expect(sessao).toHaveBeenCalledTimes(chamadas);
  });

  it("custo nulo aparece como —", async () => {
    const f = fontes({ sessoes: vi.fn(async () => ({ sessoes: [resumo({ custo_usd: null })], proximo: null })) });
    render(<MenteLog canal="UC1" fontes={f} />);
    const linha = (await screen.findByText("Ciclo diário")).closest("button")!;
    expect(within(linha).getByText("—")).not.toBeNull();
  });

  it("suas ações mostram ligar e desligar agente", async () => {
    const user = userEvent.setup();
    const f = fontes({
      eventos: vi.fn(async () => ({ eventos: [
        { conta_id: "pessoa", acao: "agente_desligado" as const, detalhe: "estudos", criado_em: "2026-11-26T10:00:00+00:00" },
        { conta_id: "pessoa", acao: "agente_ligado" as const, detalhe: "shorts", criado_em: "2026-11-26T09:00:00+00:00" },
      ] })),
    });
    render(<MenteLog canal="UC1" fontes={f} />);
    await user.selectOptions(await screen.findByLabelText("Tipo"), "acoes");
    expect(await screen.findByText(/desligou o agente/)).not.toBeNull();
    expect(screen.getByText("estudos")).not.toBeNull();
    expect(screen.getByText(/^ligou o agente$/)).not.toBeNull();
  });

  it("suas ações mostram ligar e desligar a Agenda", async () => {
    const user = userEvent.setup();
    const f = fontes({
      eventos: vi.fn(async () => ({ eventos: [
        { conta_id: "pessoa", acao: "agenda_desligada" as const, detalhe: null, criado_em: "2026-11-26T10:00:00+00:00" },
        { conta_id: "pessoa", acao: "agenda_ligada" as const, detalhe: null, criado_em: "2026-11-26T09:00:00+00:00" },
      ] })),
    });
    render(<MenteLog canal="UC1" fontes={f} />);
    await user.selectOptions(await screen.findByLabelText("Tipo"), "acoes");
    expect(await screen.findByText(/desligou a Agenda de publicação/)).not.toBeNull();
    expect(screen.getByText(/^ligou a Agenda de publicação$/)).not.toBeNull();
  });

  it("suas ações mostram o descarte de pauta", async () => {
    const user = userEvent.setup();
    const f = fontes({
      eventos: vi.fn(async () => ({ eventos: [
        { conta_id: "pessoa", acao: "indicacao_descartada" as const, detalhe: "ab12", criado_em: "2026-11-26T10:00:00+00:00" },
      ] })),
    });
    render(<MenteLog canal="UC1" fontes={f} />);
    await user.selectOptions(await screen.findByLabelText("Tipo"), "acoes");
    expect(await screen.findByText(/descartou a pauta indicada/)).not.toBeNull();
  });

  it("filtro Suas ações mostra quem pausou", async () => {
    const user = userEvent.setup();
    const f = fontes({
      eventos: vi.fn(async () => ({ eventos: [{ conta_id: "pessoa", acao: "pausar" as const, criado_em: "2026-11-26T10:00:00+00:00" }] })),
    });
    render(<MenteLog canal="UC1" fontes={f} />);
    await user.selectOptions(await screen.findByLabelText("Tipo"), "acoes");
    expect(f.eventos).toHaveBeenCalledWith("UC1");
    expect(await screen.findByText(/pessoa/)).not.toBeNull();
    expect(screen.getByText(/pausou/)).not.toBeNull();
  });
});

describe("pedidos de vídeo no Log", () => {
  it("rotula e filtra o tipo Pedido de vídeo", async () => {
    const user = userEvent.setup();
    const f = fontes({
      sessoes: vi.fn(async (_c, tipo) => ({
        sessoes: tipo === "pedido_video" ? [resumo({ id: "p1", tipo: "pedido_video" })] : [resumo()],
        proximo: null,
      })),
    });
    render(<MenteLog canal="UC1" fontes={f} />);
    await screen.findByText("Ciclo diário");
    await user.selectOptions(screen.getByLabelText("Tipo"), "pedido_video");
    expect(f.sessoes).toHaveBeenLastCalledWith("UC1", "pedido_video", undefined);
    expect(await screen.findByText("Pedido de vídeo")).not.toBeNull();
    expect(screen.getByRole("option", { name: "Só pedidos de vídeo" })).not.toBeNull();
  });

  it("mostra o título do vídeo da sessão e +N", async () => {
    const f = fontes({ sessoes: vi.fn(async () => ({ sessoes: [
      resumo({ videos: [{ run_id: "r1", titulo: "Eclipse em casa" }, { run_id: "r2", titulo: "Outro" }] }),
      resumo({ id: "s2" }),
    ], proximo: null })) });
    render(<MenteLog canal="UC1" fontes={f} />);
    expect(await screen.findByText("Eclipse em casa")).not.toBeNull();
    expect(screen.getByText("+1")).not.toBeNull();
    expect(screen.getAllByText("Ciclo diário", { selector: ".badge" })).toHaveLength(2);
  });

  it("filtra por agente", async () => {
    const user = userEvent.setup();
    const f = fontes();
    render(<MenteLog canal="UC1" fontes={f} />);
    await screen.findByLabelText("Tipo");
    await user.selectOptions(screen.getByLabelText("Tipo"), "estudos");
    expect(f.sessoes).toHaveBeenLastCalledWith("UC1", "estudos", undefined);
    expect(screen.getByRole("option", { name: "Só Estudos" })).not.toBeNull();
    expect(screen.getByRole("option", { name: "Só Produtor" })).not.toBeNull();
    expect(screen.getByRole("option", { name: "Ciclos antigos: diários" })).not.toBeNull();
  });

  it("lista ciclo diário antigo com o rótulo antigo", async () => {
    const f = fontes({ sessoes: vi.fn(async () => ({ sessoes: [resumo({ tipo: "ciclo_diario" })], proximo: null })) });
    render(<MenteLog canal="UC1" fontes={f} />);
    expect(await screen.findByText("Ciclo diário")).not.toBeNull();
  });

  it("sessão na fila mostra Na fila", async () => {
    const f = fontes({
      sessoes: vi.fn(async () => ({ sessoes: [resumo({ tipo: "estudos", estado: "na_fila", terminada_em: null })], proximo: null })),
    });
    render(<MenteLog canal="UC1" fontes={f} />);
    expect(await screen.findByText("Na fila")).not.toBeNull();
    expect(screen.getByText("Estudos")).not.toBeNull();
  });

  it("sessão na fila aberta é relida como a em andamento", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const sessao = vi.fn<FontesMente["sessao"]>()
      .mockResolvedValueOnce(detalhe({ tipo: "estudos", estado: "na_fila", terminada_em: null }))
      .mockResolvedValue(detalhe({ tipo: "estudos", estado: "concluida" }));
    const f = fontes({ sessao, sessoes: vi.fn(async () => ({ sessoes: [resumo({ tipo: "estudos", estado: "na_fila" })], proximo: null })) });
    render(<MenteLog canal="UC1" fontes={f} sessaoInicial="s1" />);
    await waitFor(() => expect(sessao).toHaveBeenCalledTimes(1));
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    await waitFor(() => expect(sessao).toHaveBeenCalledTimes(2));
  });

});
