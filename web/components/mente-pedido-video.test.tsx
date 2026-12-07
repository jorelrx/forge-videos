import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Mente } from "./mente";
import { ApiError } from "../lib/api";
import type { EstadoMente, FontesMente, SessaoDetalhe } from "../lib/mente";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a>,
}));

const ATIVA: EstadoMente = {
  ativa: true, pausada: false, dono: "pessoa", modelo: "claude-sonnet-5-5", proximo_ciclo: null,
  custo_hoje_usd: 0, limite_dia_usd: 5, sessao_em_andamento: null, ultimo_relatorio: null,
};

function detalhe(parcial: Partial<SessaoDetalhe> = {}): SessaoDetalhe {
  return {
    id: "p1", canal_id: "UC1", tipo: "pedido_video", estado: "concluida", conta_id: "pessoa", modelo: "m",
    tokens_entrada: 0, tokens_saida: 0, custo_usd: 0, ferramentas: 0, erro_codigo: null, erro: null,
    iniciada_em: "2026-11-28T09:00:00+00:00", terminada_em: "2026-11-28T09:01:00+00:00",
    mensagens: [], passos: [], ...parcial,
  };
}

function fontes(estado: EstadoMente, extra: Partial<FontesMente> = {}): FontesMente {
  return {
    estado: vi.fn(async () => estado),
    acao: vi.fn(async () => estado),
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

async function abrirFormulario(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "Pedir vídeo" }));
  return screen.getByRole("textbox", { name: /Tema ou ideia/ });
}

describe("pedido de vídeo à Mente", () => {
  it("o botão abre o formulário e Cancelar o fecha", async () => {
    const user = userEvent.setup();
    render(<Mente canal="UC1" fontes={fontes(ATIVA)} />);
    expect(screen.queryByRole("textbox", { name: /Tema ou ideia/ })).toBeNull();
    const campo = await abrirFormulario(user);
    expect(campo.getAttribute("maxlength")).toBe("500");
    expect(screen.getByRole("button", { name: "Enviar pedido" })).not.toBeNull();
    await user.click(screen.getByRole("button", { name: "Cancelar" }));
    expect(screen.queryByRole("textbox", { name: /Tema ou ideia/ })).toBeNull();
  });

  it("só aparece com a Mente ativa e fica desabilitado pausada, mas não com sessão em andamento", async () => {
    const { unmount } = render(<Mente canal="UC1" fontes={fontes({ ...ATIVA, ativa: false })} />);
    await screen.findAllByText("Desligada");
    expect(screen.queryByRole("button", { name: "Pedir vídeo" })).toBeNull();
    unmount();

    const pausada = render(<Mente canal="UC1" fontes={fontes({ ...ATIVA, pausada: true })} />);
    expect((await screen.findByRole("button", { name: "Pedir vídeo" }) as HTMLButtonElement).disabled).toBe(true);
    pausada.unmount();

    render(<Mente canal="UC1" fontes={fontes({ ...ATIVA, sessao_em_andamento: { id: "x", tipo: "produtor" } })} />);
    expect((await screen.findByRole("button", { name: "Pedir vídeo" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("envia o tema aparado e mostra o vídeo gerado com link para a run", async () => {
    const user = userEvent.setup();
    const sessao = detalhe({
      passos: [
        { ordem: 1, ferramenta: "verificar_tema", entrada: {}, saida: { sustentado: true }, estado: "ok", duracao_ms: 1, criado_em: "x" },
        { ordem: 2, ferramenta: "gerar_video", entrada: { tema: "Buracos negros" }, saida: { run_id: "run-77" },
          estado: "ok", duracao_ms: 1, criado_em: "x" },
      ],
      mensagens: [{ ordem: 2, papel: "mente", texto: "Gerei o vídeo.", criada_em: "x" }],
    });
    const f = fontes(ATIVA, { sessao: vi.fn(async () => sessao) });
    render(<Mente canal="UC1" fontes={f} />);
    await user.type(await abrirFormulario(user), "  Buracos negros ");
    await user.click(screen.getByRole("button", { name: "Enviar pedido" }));
    expect(f.pedirVideo).toHaveBeenCalledWith("UC1", "Buracos negros");

    const resultado = await screen.findByRole("region", { name: "Pedido de vídeo" });
    expect(await within(resultado).findByText("Vídeo gerado")).not.toBeNull();
    expect(within(resultado).getByText("Buracos negros")).not.toBeNull();
    const link = within(resultado).getByRole("link", { name: /run/i });
    expect(link.getAttribute("href")).toBe("/canais/UC1/producao#/producao?run=run-77");
    expect(within(resultado).getByRole("button", { name: "Ver no Histórico" })).not.toBeNull();
  });

  it("sem tema envia null", async () => {
    const user = userEvent.setup();
    const f = fontes(ATIVA);
    render(<Mente canal="UC1" fontes={f} />);
    await abrirFormulario(user);
    await user.click(screen.getByRole("button", { name: "Enviar pedido" }));
    expect(f.pedirVideo).toHaveBeenCalledWith("UC1", null);
  });

  it("mostra o andamento e depois a mensagem da Mente quando não gerou", async () => {
    const user = userEvent.setup();
    const andando = detalhe({ estado: "em_andamento", terminada_em: null });
    const fim = detalhe({ mensagens: [{ ordem: 2, papel: "mente", texto: "O acervo não sustenta esse tema.", criada_em: "x" }] });
    const sessao = vi.fn<FontesMente["sessao"]>().mockResolvedValueOnce(andando).mockResolvedValue(fim);
    render(<Mente canal="UC1" fontes={fontes(ATIVA, { sessao })} />);
    await user.type(await abrirFormulario(user), "Tema raro");
    await user.click(screen.getByRole("button", { name: "Enviar pedido" }));
    expect(await screen.findByText("Pedido em andamento…")).not.toBeNull();
    expect(await screen.findByText("O acervo não sustenta esse tema.", {}, { timeout: 5000 })).not.toBeNull();
    expect(screen.queryByText("Vídeo gerado")).toBeNull();
    expect(screen.getByRole("button", { name: "Ver no Histórico" })).not.toBeNull();
  });

  it("erro 409 aparece em português e mantém o texto digitado", async () => {
    const user = userEvent.setup();
    const pedirVideo = vi.fn(async () => {
      throw new ApiError({ status: 409, code: "mente_pausada", message: "x" });
    });
    render(<Mente canal="UC1" fontes={fontes(ATIVA, { pedirVideo })} />);
    const campo = await abrirFormulario(user);
    await user.type(campo, "Meu tema");
    await user.click(screen.getByRole("button", { name: "Enviar pedido" }));
    expect(await screen.findByText(/A Mente está pausada/)).not.toBeNull();
    await waitFor(() => expect((screen.getByRole("textbox", { name: /Tema ou ideia/ }) as HTMLTextAreaElement).value).toBe("Meu tema"));
  });
});

describe("estado da Mente com pedido em andamento", () => {
  it("a Visão geral diz Pedido em andamento, não Ciclo", async () => {
    render(<Mente canal="UC1" fontes={fontes({ ...ATIVA, sessao_em_andamento: { id: "p1", tipo: "pedido_video" } })} />);
    expect(await screen.findByText("Pedido em andamento")).not.toBeNull();
    expect(screen.queryByText("Ciclo em andamento")).toBeNull();
  });
});

describe("texto da Mente no resultado", () => {
  it("renderiza markdown em vez de mostrar ** e - crus", async () => {
    const user = userEvent.setup();
    const fim = detalhe({ mensagens: [{
      ordem: 2, papel: "mente", criada_em: "x",
      texto: "O acervo **não** sustenta.\n\nAlternativas:\n- Laozi e a morte\n- Montaigne",
    }] });
    render(<Mente canal="UC1" fontes={fontes(ATIVA, { sessao: vi.fn(async () => fim) })} />);
    await abrirFormulario(user);
    await user.click(screen.getByRole("button", { name: "Enviar pedido" }));
    const resultado = await screen.findByRole("region", { name: "Pedido de vídeo" });
    expect((await within(resultado).findByText("não")).tagName).toBe("STRONG");
    expect(within(resultado).getAllByRole("listitem")).toHaveLength(2);
    expect(resultado.textContent).not.toContain("**");
  });

  it("pedido na fila diz atrás de Produtor", async () => {
    const user = userEvent.setup();
    const f = fontes(ATIVA, {
      sessao: vi.fn(async () => detalhe({ estado: "na_fila", terminada_em: null, fila: { posicao: 1, rodando: { id: "x", tipo: "produtor" } } })),
    });
    render(<Mente canal="UC1" fontes={f} />);
    await abrirFormulario(user);
    await user.click(screen.getByRole("button", { name: "Enviar pedido" }));
    expect(await screen.findByText("Na fila, atrás de Produtor")).not.toBeNull();
    expect(screen.queryByText("Nenhum vídeo gerado")).toBeNull();
  });

});
