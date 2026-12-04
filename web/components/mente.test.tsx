import { afterEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Mente } from "./mente";
import { ApiError } from "../lib/api";
import { rotuloConfianca, type EstadoMente, type FontesMente, type SessaoResumo } from "../lib/mente";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a>,
}));

const DESLIGADA: EstadoMente = {
  ativa: false, pausada: false, dono: null, modelo: "claude-sonnet-5-5", proximo_ciclo: null,
  custo_hoje_usd: 0, limite_dia_usd: 5, sessao_em_andamento: null, ultimo_relatorio: null,
};

const ATIVA: EstadoMente = {
  ...DESLIGADA, ativa: true, dono: "pessoa", proximo_ciclo: "2026-11-27T09:00:00+00:00", custo_hoje_usd: 0.42,
  ultimo_relatorio: {
    sessao_id: "s1", criado_em: "2026-11-26T09:03:00+00:00",
    relatorio: {
      resumo: "O canal cresceu na semana, puxado pelos Shorts.",
      achados: [{
        titulo: "Shorts com pergunta no gancho retêm mais", evidencia: "Retenção média de 71% contra 58%.",
        confianca: "baixa", amostra: 2, videos: ["v1", "v2"],
      }],
      recomendacoes: ["Testar pergunta no gancho do próximo longo."],
    },
  },
};

function sessao(parcial: Partial<SessaoResumo> = {}): SessaoResumo {
  return {
    id: "s1", canal_id: "UC1", tipo: "ciclo_diario", estado: "concluida", conta_id: null, modelo: "claude-sonnet-5-5",
    tokens_entrada: 0, tokens_saida: 0, custo_usd: 0, ferramentas: 0, erro_codigo: null, erro: null,
    iniciada_em: "2026-11-26T09:00:00+00:00", terminada_em: "2026-11-26T09:03:00+00:00", ...parcial,
  };
}

function fontes(estado: EstadoMente, extra: Partial<FontesMente> = {}): FontesMente {
  return {
    estado: vi.fn(async () => estado),
    acao: vi.fn(async () => estado),
    iniciarCiclo: vi.fn(async () => ({ sessao_id: "s9" })),
    pedirVideo: vi.fn(async () => ({ sessao_id: "p1" })),
    sessoes: vi.fn(async () => ({ sessoes: [], proximo: null })),
    ultimaSessao: vi.fn(async () => null),
    sessao: vi.fn(async () => { throw new Error("não usado"); }),
    perguntar: vi.fn(async () => ({ sessao_id: "c1" })),
    eventos: vi.fn(async () => ({ eventos: [] })),
    ...extra,
  };
}

describe("página da Mente", () => {
  it("mostra estado desligado e ativa ao clicar", async () => {
    const user = userEvent.setup();
    // O servidor passa a responder ativa depois do POST; a releitura pós-ação confirma.
    let atual = DESLIGADA;
    const f = fontes(DESLIGADA, {
      estado: vi.fn(async () => atual),
      acao: vi.fn(async () => { atual = ATIVA; return ATIVA; }),
    });
    render(<Mente canal="UC1" fontes={f} />);

    expect(await screen.findByText("Desligada")).not.toBeNull();
    expect(screen.getByText(/não gasta nada até ser ativada/)).not.toBeNull();
    expect(screen.queryByRole("button", { name: "Rodar ciclo agora" })).toBeNull();

    await user.click(screen.getByRole("button", { name: "Ativar" }));
    expect(f.acao).toHaveBeenCalledWith("UC1", "ativar");
    expect(await screen.findByText("Ativa")).not.toBeNull();
    expect(screen.getByRole("button", { name: "Pausar mente" })).not.toBeNull();
    expect(screen.getByRole("button", { name: "Rodar ciclo agora" })).not.toBeNull();
  });

  it("mostra achados com confiança e amostra", async () => {
    render(<Mente canal="UC1" fontes={fontes(ATIVA)} />);

    const relatorio = await screen.findByRole("region", { name: "Último relatório" });
    expect(within(relatorio).getByText("O canal cresceu na semana, puxado pelos Shorts.")).not.toBeNull();
    expect(within(relatorio).getByText("Shorts com pergunta no gancho retêm mais")).not.toBeNull();
    expect(within(relatorio).getByText("Retenção média de 71% contra 58%.")).not.toBeNull();
    expect(within(relatorio).getByText("Confiança baixa")).not.toBeNull();
    expect(within(relatorio).getByText("amostra: 2 vídeos")).not.toBeNull();
    expect(within(relatorio).getByText("Testar pergunta no gancho do próximo longo.")).not.toBeNull();
    expect(screen.getByText(/US\$\s?0,42/)).not.toBeNull();
    expect(screen.getByText(/US\$\s?5,00/)).not.toBeNull();
  });

  it("rotula a confiança em português", () => {
    expect(rotuloConfianca("baixa")).toBe("Confiança baixa");
    expect(rotuloConfianca("media")).toBe("Confiança média");
    expect(rotuloConfianca("alta")).toBe("Confiança alta");
  });

  it("roda ciclo agora e aponta a sessão em andamento", async () => {
    const user = userEvent.setup();
    const emAndamento = { ...ATIVA, sessao_em_andamento: { id: "s9", tipo: "ciclo_manual" as const } };
    const estado = vi.fn<FontesMente["estado"]>().mockResolvedValueOnce(ATIVA).mockResolvedValue(emAndamento);
    const f = fontes(ATIVA, { estado });
    render(<Mente canal="UC1" fontes={f} />);

    await user.click(await screen.findByRole("button", { name: "Rodar ciclo agora" }));
    expect(f.iniciarCiclo).toHaveBeenCalledWith("UC1");
    expect(await screen.findByText("Ciclo em andamento")).not.toBeNull();

    await user.click(screen.getByRole("button", { name: "Ver no Log" }));
    expect(screen.getByRole("tab", { name: "Log" }).getAttribute("aria-selected")).toBe("true");
  });

  it("leitura do estado anterior à ação não sobrescreve o resultado da ação", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      const emAndamento: EstadoMente = { ...ATIVA, sessao_em_andamento: { id: "s9", tipo: "ciclo_diario" } };
      const pausada: EstadoMente = { ...ATIVA, pausada: true, proximo_ciclo: null };
      let soltarAntiga: (valor: EstadoMente) => void = () => {};
      const antiga = new Promise<EstadoMente>((resolve) => { soltarAntiga = resolve; });
      const estado = vi.fn<FontesMente["estado"]>()
        .mockResolvedValueOnce(emAndamento)
        .mockReturnValueOnce(antiga)
        .mockResolvedValue(pausada);
      const f = fontes(ATIVA, { estado, acao: vi.fn(async () => pausada) });
      render(<Mente canal="UC1" fontes={f} />);

      await screen.findByText("Ciclo em andamento");
      // O ciclo de leitura dispara uma consulta que fica pendurada até depois da ação.
      await vi.advanceTimersByTimeAsync(5000);
      await waitFor(() => expect(estado).toHaveBeenCalledTimes(2));

      await user.click(screen.getByRole("button", { name: "Pausar mente" }));
      expect(f.acao).toHaveBeenCalledWith("UC1", "pausar");
      expect(await screen.findByRole("button", { name: "Retomar" })).not.toBeNull();

      soltarAntiga(emAndamento);
      await act(async () => { await antiga; });
      expect(screen.getByText("Pausada")).not.toBeNull();
      expect(screen.queryByRole("button", { name: "Pausar mente" })).toBeNull();
      expect(screen.queryByText("Ciclo em andamento")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("409 mente_ocupada vira aviso, não quebra a página", async () => {
    const user = userEvent.setup();
    const f = fontes(ATIVA, {
      iniciarCiclo: vi.fn(async () => {
        throw new ApiError({ status: 409, code: "mente_ocupada", message: "A Mente já tem uma sessão em andamento neste canal." });
      }),
    });
    render(<Mente canal="UC1" fontes={f} />);

    await user.click(await screen.findByRole("button", { name: "Rodar ciclo agora" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/já está trabalhando/);
    expect(screen.getByRole("heading", { name: "Mente", level: 1 })).not.toBeNull();
    expect(screen.getByRole("region", { name: "Último relatório" })).not.toBeNull();
  });

  it("esconde o aviso de conexão quando o canal já foi reconectado depois da falha", async () => {
    const f = fontes({ ...ATIVA, conexao_dono: "ok" }, {
      ultimaSessao: vi.fn(async () => sessao({ estado: "falhou", erro_codigo: "reconectar", erro: "Credencial expirada." })),
    });
    render(<Mente canal="UC1" fontes={f} />);
    await screen.findByRole("region", { name: "Estado da Mente" });
    await waitFor(() => expect(f.ultimaSessao).toHaveBeenCalled());
    expect(screen.queryByRole("region", { name: "Conexão do canal" })).toBeNull();
  });

  it("pede para reconectar o canal quando a última sessão perdeu o acesso", async () => {
    const f = fontes(ATIVA, {
      ultimaSessao: vi.fn(async () => sessao({ estado: "falhou", erro_codigo: "reconectar", erro: "Credencial expirada." })),
    });
    render(<Mente canal="UC1" fontes={f} />);

    const aviso = await screen.findByRole("region", { name: "Conexão do canal" });
    expect(aviso.textContent).toMatch(/aviso no topo da página/);
    // A reconexão é só pelo aviso do cabeçalho: a Mente não tem fluxo de login próprio.
    expect(within(aviso).queryByRole("button")).toBeNull();
  });

  it("abre e fecha o painel Perguntar à Mente", async () => {
    const user = userEvent.setup();
    render(<Mente canal="UC1" fontes={fontes(ATIVA)} />);

    const botao = await screen.findByRole("button", { name: "Perguntar à Mente" });
    expect(botao.getAttribute("aria-expanded")).toBe("false");
    await user.click(botao);
    expect(botao.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByRole("complementary", { name: "Perguntar à Mente" })).not.toBeNull();
  });

  it("Esc fecha o painel e devolve o foco ao botão", async () => {
    const user = userEvent.setup();
    render(<Mente canal="UC1" fontes={fontes(ATIVA)} />);
    const botao = await screen.findByRole("button", { name: "Perguntar à Mente" });
    await user.click(botao);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("complementary")).toBeNull();
    expect(document.activeElement).toBe(botao);
  });

  it("Ver no Log da conversa abre a aba Log com a sessão", async () => {
    const user = userEvent.setup();
    const detalhe = { ...sessao({ id: "c1", tipo: "conversa" }), mensagens: [], passos: [] };
    const f = fontes(ATIVA, { sessao: vi.fn(async () => detalhe) });
    render(<Mente canal="UC1" fontes={f} />);
    await user.click(await screen.findByRole("button", { name: "Perguntar à Mente" }));
    await user.type(screen.getByRole("textbox", { name: "Sua pergunta" }), "Oi");
    await user.click(screen.getByRole("button", { name: "Enviar" }));
    await user.click(await screen.findByRole("button", { name: "Ver no Log" }));
    expect(screen.getByRole("tab", { name: "Log" }).getAttribute("aria-selected")).toBe("true");
    await waitFor(() => expect(f.sessao).toHaveBeenCalledWith("UC1", "c1"));
  });

  it("falha ao carregar mostra erro com nova tentativa", async () => {
    const user = userEvent.setup();
    const estado = vi.fn<FontesMente["estado"]>().mockRejectedValueOnce(new Error("rede")).mockResolvedValue(DESLIGADA);
    render(<Mente canal="UC1" fontes={fontes(DESLIGADA, { estado })} />);

    await user.click(await screen.findByRole("button", { name: "Tentar novamente" }));
    await waitFor(() => expect(screen.getByText("Desligada")).not.toBeNull());
  });
});

describe("aba Estudos", () => {
  it("aba Estudos aparece e navega por teclado", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ decisoes: [], pendentes: 0, agendados: [], em_producao: [], prontos: [], uso_semana: null, referencias: [], canais: [], videos: [], licoes: [], versoes: [], atualizado_em: null }))));
    const user = userEvent.setup();
    render(<Mente canal="UC1" fontes={fontes(ATIVA)} />);
    const abas = (await screen.findAllByRole("tab")).map((a) => a.textContent);
    expect(abas).toEqual(["Visão geral", "Decisões", "Calendário", "Experimentos", "Estudos", "Log"]);

    screen.getByRole("tab", { name: "Visão geral" }).focus();
    await user.keyboard("{ArrowRight}{ArrowRight}{ArrowRight}{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Estudos" }).getAttribute("aria-selected")).toBe("true");
    expect(document.activeElement).toBe(screen.getByRole("tab", { name: "Estudos" }));
    expect(await screen.findByRole("button", { name: "Canais" })).not.toBeNull();
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Log" }).getAttribute("aria-selected")).toBe("true");
    await user.keyboard("{ArrowLeft}{ArrowLeft}{ArrowLeft}{ArrowLeft}{ArrowLeft}");
    expect(screen.getByRole("tab", { name: "Visão geral" }).getAttribute("aria-selected")).toBe("true");
    vi.unstubAllGlobals();
  });
});

describe("abas do plano", () => {
  it("segue a ordem da spec e mostra pendentes e uso da semana na Visão geral", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("sem rede"); }));
    const estado: EstadoMente = {
      ...ATIVA, decisoes_pendentes: 3,
      uso_semana: { geracoes: 1, max_geracoes: 7, geracoes_hoje: 0, meta_dia: 1, shorts: 2, max_shorts: 7, publicacoes_7_dias: 2, max_publicacoes: 14 },
    };
    render(<Mente canal="UC1" fontes={fontes(estado)} />);
    await screen.findByRole("tablist", { name: "Seções da Mente" });
    expect(screen.getAllByRole("tab").map((t) => t.textContent))
      .toEqual(["Visão geral", "Decisões", "Calendário", "Experimentos", "Estudos", "Log"]);
    expect(screen.getByText(/3 decisões pendentes/)).not.toBeNull();
    expect(screen.getByText("1 de 7")).not.toBeNull();
    await userEvent.setup().click(screen.getByRole("button", { name: "Abrir Decisões" }));
    expect(screen.getByRole("tab", { name: "Decisões" }).getAttribute("aria-selected")).toBe("true");
    vi.unstubAllGlobals();
  });
});

describe("aba na URL", () => {
  afterEach(() => { window.history.replaceState(null, "", "/"); vi.unstubAllGlobals(); });
  const vazio = () => vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ decisoes: [], pendentes: 0, agendados: [], em_producao: [], prontos: [], uso_semana: null }))));

  it("?aba=decisoes abre a aba Decisões", async () => {
    vazio();
    window.history.replaceState(null, "", "/canais/UC1/mente?aba=decisoes");
    render(<Mente canal="UC1" fontes={fontes(ATIVA)} />);
    const aba = await screen.findByRole("tab", { name: "Decisões" });
    await waitFor(() => expect(aba.getAttribute("aria-selected")).toBe("true"));
  });

  it("aba desconhecida cai na Visão geral", async () => {
    vazio();
    window.history.replaceState(null, "", "/canais/UC1/mente?aba=nada");
    render(<Mente canal="UC1" fontes={fontes(ATIVA)} />);
    const aba = await screen.findByRole("tab", { name: "Visão geral" });
    expect(aba.getAttribute("aria-selected")).toBe("true");
  });

  it("?aba=log&sessao=<id> abre a sessão no Log", async () => {
    const f = fontes(ATIVA, { sessao: vi.fn(async () => { throw new Error("sem detalhe"); }) });
    window.history.replaceState(null, "", "/canais/UC1/mente?aba=log&sessao=s7");
    render(<Mente canal="UC1" fontes={f} />);
    await waitFor(() => expect(screen.getByRole("tab", { name: "Log" }).getAttribute("aria-selected")).toBe("true"));
    await waitFor(() => expect(f.sessao).toHaveBeenCalledWith("UC1", "s7"));
  });
});
