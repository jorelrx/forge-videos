import { afterEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MenteConversa } from "./mente-conversa";
import { ApiError } from "../lib/api";
import { mensagemDeErro, type FontesMente, type SessaoDetalhe } from "../lib/mente";

function detalhe(parcial: Partial<SessaoDetalhe> = {}): SessaoDetalhe {
  return {
    id: "c1", canal_id: "UC1", tipo: "conversa", estado: "concluida", conta_id: null, modelo: "claude-sonnet-5-5",
    tokens_entrada: 0, tokens_saida: 0, custo_usd: 0, ferramentas: 0, erro_codigo: null, erro: null,
    iniciada_em: "2026-11-26T09:00:00+00:00", terminada_em: "2026-11-26T09:01:00+00:00",
    mensagens: [
      { ordem: 1, papel: "criador", texto: "Qual vídeo foi melhor?", criada_em: "2026-11-26T09:00:00+00:00" },
      { ordem: 2, papel: "mente", texto: "O vídeo sobre Marte reteve mais.", criada_em: "2026-11-26T09:01:00+00:00" },
    ],
    passos: [
      { ordem: 1, ferramenta: "x", entrada: {}, saida: {}, estado: "ok", duracao_ms: 5, criado_em: "2026-11-26T09:00:30+00:00" },
      { ordem: 2, ferramenta: "y", entrada: {}, saida: {}, estado: "ok", duracao_ms: 5, criado_em: "2026-11-26T09:00:40+00:00" },
    ],
    ...parcial,
  };
}

function fontes(extra: Partial<FontesMente> = {}): FontesMente {
  return {
    estado: vi.fn(), acao: vi.fn(), rodarAgente: vi.fn(), ligarAgente: vi.fn(), pedirVideo: vi.fn(), sessoes: vi.fn(), ultimaSessao: vi.fn(),
    sessao: vi.fn(async () => detalhe()),
    perguntar: vi.fn(async () => ({ sessao_id: "c1" })),
    eventos: vi.fn(),
    ...extra,
  } as FontesMente;
}

function montar(f: FontesMente) {
  const onFechar = vi.fn();
  const onVerNoLog = vi.fn();
  render(<MenteConversa canal="UC1" fontes={f} aberto onFechar={onFechar} onVerNoLog={onVerNoLog} />);
  return { onFechar, onVerNoLog };
}

afterEach(() => { vi.useRealTimers(); });

describe("Perguntar à Mente", () => {
  it("foca o campo ao abrir e não renderiza fechado", () => {
    const f = fontes();
    const { unmount } = render(<MenteConversa canal="UC1" fontes={f} aberto={false} onFechar={() => {}} onVerNoLog={() => {}} />);
    expect(screen.queryByRole("complementary")).toBeNull();
    unmount();
    montar(f);
    expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "Sua pergunta" }));
  });

  it("envia pergunta e mostra resposta ao concluir", async () => {
    const user = userEvent.setup();
    const f = fontes();
    const { onVerNoLog } = montar(f);

    await user.type(screen.getByRole("textbox", { name: "Sua pergunta" }), "Qual vídeo foi melhor?");
    await user.click(screen.getByRole("button", { name: "Enviar" }));

    expect(f.perguntar).toHaveBeenCalledWith("UC1", "Qual vídeo foi melhor?", undefined);
    expect(await screen.findByText("O vídeo sobre Marte reteve mais.")).not.toBeNull();
    expect(screen.getByText("2 passos")).not.toBeNull();
    await user.click(screen.getByRole("button", { name: "Ver no Histórico" }));
    expect(onVerNoLog).toHaveBeenCalledWith("c1");
  });

  it("segunda pergunta continua a mesma sessão", async () => {
    const user = userEvent.setup();
    const f = fontes();
    montar(f);
    const campo = screen.getByRole("textbox", { name: "Sua pergunta" });

    await user.type(campo, "Primeira");
    await user.click(screen.getByRole("button", { name: "Enviar" }));
    await screen.findByText("O vídeo sobre Marte reteve mais.");
    await user.type(campo, "Segunda");
    await user.click(screen.getByRole("button", { name: "Enviar" }));

    expect(f.perguntar).toHaveBeenLastCalledWith("UC1", "Segunda", "c1");
  });

  it("nova conversa não passa sessão", async () => {
    const user = userEvent.setup();
    const f = fontes();
    montar(f);
    const campo = screen.getByRole("textbox", { name: "Sua pergunta" });

    await user.type(campo, "Primeira");
    await user.click(screen.getByRole("button", { name: "Enviar" }));
    await screen.findByText("O vídeo sobre Marte reteve mais.");
    await user.click(screen.getByRole("button", { name: "Nova conversa" }));
    expect(screen.queryByText("O vídeo sobre Marte reteve mais.")).toBeNull();
    await user.type(campo, "Outra");
    await user.click(screen.getByRole("button", { name: "Enviar" }));

    expect(f.perguntar).toHaveBeenLastCalledWith("UC1", "Outra", undefined);
  });

  it("mente inativa mostra aviso e mantém o texto", async () => {
    const user = userEvent.setup();
    const f = fontes({
      perguntar: vi.fn(async () => { throw new ApiError({ status: 409, code: "mente_inativa", message: "inativa" }); }),
    });
    montar(f);
    await user.type(screen.getByRole("textbox", { name: "Sua pergunta" }), "Oi");
    await user.click(screen.getByRole("button", { name: "Enviar" }));

    expect((await screen.findByRole("alert")).textContent).toBe(mensagemDeErro(
      new ApiError({ status: 409, code: "mente_inativa", message: "" }), ""));
    expect((await screen.findByRole("alert")).textContent).toMatch(/desligada/);
    expect((screen.getByRole("textbox", { name: "Sua pergunta" }) as HTMLTextAreaElement).value).toBe("Oi");
  });

  it("mente ocupada vira texto no painel", async () => {
    const user = userEvent.setup();
    const f = fontes({
      perguntar: vi.fn(async () => { throw new ApiError({ status: 409, code: "mente_ocupada", message: "x" }); }),
    });
    montar(f);
    await user.type(screen.getByRole("textbox", { name: "Sua pergunta" }), "Oi");
    await user.click(screen.getByRole("button", { name: "Enviar" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/ainda está respondendo; espere terminar/);
  });

  it("Esc fecha o painel", async () => {
    const user = userEvent.setup();
    const { onFechar } = montar(fontes());
    await user.keyboard("{Escape}");
    expect(onFechar).toHaveBeenCalledTimes(1);
  });

  it("envio desabilitado com campo vazio ou acima de 4000 caracteres", async () => {
    const user = userEvent.setup();
    montar(fontes());
    const enviar = screen.getByRole("button", { name: "Enviar" }) as HTMLButtonElement;
    expect(enviar.disabled).toBe(true);
    const campo = screen.getByRole("textbox", { name: "Sua pergunta" });
    await user.type(campo, "ok");
    expect(enviar.disabled).toBe(false);
    await user.clear(campo);
    await user.click(campo);
    await user.paste("a".repeat(4001));
    expect(enviar.disabled).toBe(true);
  });

  it("espera a sessão em andamento (polling de 2 s) e só então libera o envio", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const sessao = vi.fn<FontesMente["sessao"]>()
      .mockResolvedValueOnce(detalhe({ estado: "em_andamento", mensagens: [detalhe().mensagens[0]], passos: [] }))
      .mockResolvedValue(detalhe());
    montar(fontes({ sessao }));

    await user.type(screen.getByRole("textbox", { name: "Sua pergunta" }), "Oi");
    await user.click(screen.getByRole("button", { name: "Enviar" }));
    await waitFor(() => expect(sessao).toHaveBeenCalledTimes(1));
    await user.type(screen.getByRole("textbox", { name: "Sua pergunta" }), "Mais");
    expect((screen.getByRole("button", { name: "Enviar" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/pensando/i)).not.toBeNull();

    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(await screen.findByText("O vídeo sobre Marte reteve mais.")).not.toBeNull();
    expect((screen.getByRole("button", { name: "Enviar" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("falha de releitura mantém o conteúdo e avisa", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const sessao = vi.fn<FontesMente["sessao"]>()
      .mockResolvedValueOnce(detalhe({ estado: "em_andamento", passos: [] }))
      .mockRejectedValueOnce(new Error("rede"))
      .mockResolvedValue(detalhe());
    montar(fontes({ sessao }));
    await user.type(screen.getByRole("textbox", { name: "Sua pergunta" }), "Oi");
    await user.click(screen.getByRole("button", { name: "Enviar" }));
    await screen.findByText("Qual vídeo foi melhor?");

    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(await screen.findByText(/tentando de novo/)).not.toBeNull();
    expect(screen.getByText("Qual vídeo foi melhor?")).not.toBeNull();

    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(await screen.findByText("O vídeo sobre Marte reteve mais.")).not.toBeNull();
    expect(screen.queryByText(/tentando de novo/)).toBeNull();
  });

  it("sessão falhada mostra o motivo", async () => {
    const user = userEvent.setup();
    montar(fontes({ sessao: vi.fn(async () => detalhe({ estado: "falhou", erro_codigo: "custo_dia", mensagens: [] })) }));
    await user.type(screen.getByRole("textbox", { name: "Sua pergunta" }), "Oi");
    await user.click(screen.getByRole("button", { name: "Enviar" }));
    expect(await screen.findByText(/limite de custo do dia/)).not.toBeNull();
  });
});

describe("conversa na fila", () => {
  it("pergunta na fila diz atrás de quem", async () => {
    const user = userEvent.setup();
    montar(fontes({
      sessao: vi.fn(async () => detalhe({ estado: "na_fila", terminada_em: null, fila: { posicao: 1, rodando: { id: "x", tipo: "produtor" } } })),
    }));
    await user.type(screen.getByRole("textbox", { name: "Sua pergunta" }), "Oi");
    await user.click(screen.getByRole("button", { name: "Enviar" }));
    expect(await screen.findByText("Na fila, atrás de Produtor")).not.toBeNull();
    expect(screen.queryByText(/pensando/i)).toBeNull();
    expect((screen.getByRole("button", { name: "Enviar" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("sem rodando diz começando", async () => {
    const user = userEvent.setup();
    montar(fontes({
      sessao: vi.fn(async () => detalhe({ estado: "na_fila", terminada_em: null, fila: { posicao: 1, rodando: null } })),
    }));
    await user.type(screen.getByRole("textbox", { name: "Sua pergunta" }), "Oi");
    await user.click(screen.getByRole("button", { name: "Enviar" }));
    expect(await screen.findByText("Na fila, começando…")).not.toBeNull();
  });

  it("passa a pensando quando começa", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const sessao = vi.fn<FontesMente["sessao"]>()
      .mockResolvedValueOnce(detalhe({ estado: "na_fila", terminada_em: null, fila: { posicao: 1, rodando: { id: "x", tipo: "estudos" } } }))
      .mockResolvedValue(detalhe({ estado: "em_andamento", terminada_em: null }));
    montar(fontes({ sessao }));
    await user.type(screen.getByRole("textbox", { name: "Sua pergunta" }), "Oi");
    await user.click(screen.getByRole("button", { name: "Enviar" }));
    expect(await screen.findByText("Na fila, atrás de Estudos")).not.toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(await screen.findByText(/pensando/i)).not.toBeNull();
    expect(screen.queryByText(/Na fila/)).toBeNull();
  });

  it("expirada mostra o motivo", async () => {
    const user = userEvent.setup();
    montar(fontes({ sessao: vi.fn(async () => detalhe({ estado: "expirada", erro_codigo: "mente_pausada" })) }));
    await user.type(screen.getByRole("textbox", { name: "Sua pergunta" }), "Oi");
    await user.click(screen.getByRole("button", { name: "Enviar" }));
    expect(await screen.findByText(/pausada antes da rodada/)).not.toBeNull();
  });
});

describe("markdown da Mente na conversa", () => {
  it("renderiza negrito e lista nas mensagens da Mente", async () => {
    const user = userEvent.setup();
    const f = fontes({ sessao: vi.fn(async () => detalhe({ mensagens: [
      { ordem: 1, papel: "criador", texto: "Resumo?", criada_em: "x" },
      { ordem: 2, papel: "mente", texto: "Foi **bom**:\n- Marte\n- Lua", criada_em: "x" },
    ] })) });
    montar(f);
    await user.type(screen.getByRole("textbox", { name: "Sua pergunta" }), "Resumo?");
    await user.click(screen.getByRole("button", { name: "Enviar" }));
    expect((await screen.findByText("bom")).tagName).toBe("STRONG");
    expect(screen.getAllByRole("listitem").map((li) => li.textContent).filter((t) => t === "Marte" || t === "Lua")).toHaveLength(2);
  });
});

describe("rascunho", () => {
  it("cada n novo escreve o texto na caixa e põe o foco, sem enviar", async () => {
    const f = fontes();
    const props = { canal: "UC1", fontes: f, aberto: true, onFechar: vi.fn(), onVerNoLog: vi.fn() };
    const { rerender } = render(<MenteConversa {...props} rascunho={{ texto: "Primeira", n: 1 }} />);
    const campo = screen.getByRole("textbox", { name: "Sua pergunta" }) as HTMLTextAreaElement;
    await waitFor(() => expect(campo.value).toBe("Primeira"));
    expect(document.activeElement).toBe(campo);
    rerender(<MenteConversa {...props} rascunho={{ texto: "Segunda", n: 2 }} />);
    await waitFor(() => expect(campo.value).toBe("Segunda"));
    expect(f.perguntar).not.toHaveBeenCalled();
  });
});
