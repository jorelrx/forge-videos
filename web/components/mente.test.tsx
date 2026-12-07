import { afterEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Mente } from "./mente";
import { useAcoesMente } from "./mente-acoes";
import { MenteLinhaEstado } from "./mente-linha-estado";
import { ApiError } from "../lib/api";
import { mensagemDeErro, rotuloConfianca, type EstadoMente, type FontesMente, type SessaoResumo } from "../lib/mente";

vi.mock("./mente-estudos", () => ({
  MenteEstudos: () => {
    const acoes = useAcoesMente();
    return <div>
      <button type="button" onClick={(e) => acoes.onPorque("r1", e.currentTarget)}>sonda porque</button>
      <button type="button" onClick={(e) => acoes.onPerguntar("Por que o vídeo X foi bem?", e.currentTarget)}>sonda perguntar</button>
    </div>;
  },
}));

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
    rodarAgente: vi.fn(async () => ({ sessao_id: "n", estado: "na_fila" as const, posicao: 1, rodando: null, existente: false })),
    ligarAgente: vi.fn(),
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

    expect((await screen.findAllByText("Desligada")).length).toBeGreaterThan(0);
    expect(screen.getByText(/não gasta nada até ser ativada/)).not.toBeNull();
    await user.click(screen.getByRole("button", { name: "Ativar" }));
    expect(f.acao).toHaveBeenCalledWith("UC1", "ativar");
    expect((await screen.findAllByText("Ativa")).length).toBeGreaterThan(0);
    expect(screen.getAllByRole("button", { name: "Pausar mente" })[0]).not.toBeNull();
    expect(screen.getAllByRole("button", { name: "Pausar mente" })[0]).not.toBeNull();
  });

  it("não há mais botão Rodar ciclo agora", async () => {
    render(<Mente canal="UC1" fontes={fontes(ATIVA)} />);
    await screen.findByRole("region", { name: "Linha de estado da Mente" });
    expect(screen.queryAllByRole("button", { name: "Rodar ciclo agora" })).toHaveLength(0);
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
    expect(screen.getAllByText(/US\$\s?0,42/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/US\$\s?5,00/).length).toBeGreaterThan(0);
  });

  it("rotula a confiança em português", () => {
    expect(rotuloConfianca("baixa")).toBe("Confiança baixa");
    expect(rotuloConfianca("media")).toBe("Confiança média");
    expect(rotuloConfianca("alta")).toBe("Confiança alta");
  });

  it("relê enquanto há fila", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const comFila: EstadoMente = {
        ...ATIVA, fila: { rodando: null, na_fila: [{ id: "q1", tipo: "estudos", posicao: 1 }] },
      };
      const estado = vi.fn<FontesMente["estado"]>().mockResolvedValue(comFila);
      render(<Mente canal="UC1" fontes={fontes(ATIVA, { estado })} />);
      await screen.findByRole("region", { name: "Linha de estado da Mente" });
      expect(estado).toHaveBeenCalledTimes(1);
      await vi.advanceTimersByTimeAsync(5000);
      await waitFor(() => expect(estado.mock.calls.length).toBeGreaterThan(1));
    } finally {
      vi.useRealTimers();
    }
  });

  it("pedir vídeo fica ativo com sessão em andamento", async () => {
    const emAndamento: EstadoMente = { ...ATIVA, sessao_em_andamento: { id: "s9", tipo: "produtor" } };
    render(<Mente canal="UC1" fontes={fontes(emAndamento)} />);
    expect((await screen.findByRole("button", { name: "Pedir vídeo" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("a linha de estado mostra o agente rodando e a fila", () => {
    const estado: EstadoMente = {
      ...ATIVA, sessao_em_andamento: { id: "s9", tipo: "produtor" },
      fila: { rodando: { id: "s9", tipo: "produtor" }, na_fila: [{ id: "q1", tipo: "shorts", posicao: 1 }, { id: "q2", tipo: "conversa", posicao: 2 }] },
    };
    render(<MenteLinhaEstado estado={estado} />);
    expect(screen.getByText("Rodando: Produtor")).not.toBeNull();
    expect(screen.getByText("2 na fila")).not.toBeNull();
    expect(screen.getByText(/Próxima rodada/)).not.toBeNull();
  });

  it("recusa de rodar agente diz agente, não ciclo", () => {
    const erro = new ApiError({ status: 409, code: "mente_pausada", message: "x" });
    expect(mensagemDeErro(erro, "padrão")).toMatch(/rodar um agente/);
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

      await screen.findByText("Ciclo diário em andamento");
      // O ciclo de leitura dispara uma consulta que fica pendurada até depois da ação.
      await vi.advanceTimersByTimeAsync(5000);
      await waitFor(() => expect(estado).toHaveBeenCalledTimes(2));

      await user.click(screen.getAllByRole("button", { name: "Pausar mente" })[0]);
      expect(f.acao).toHaveBeenCalledWith("UC1", "pausar");
      expect((await screen.findAllByRole("button", { name: "Retomar" }))[0]).not.toBeNull();

      soltarAntiga(emAndamento);
      await act(async () => { await antiga; });
      expect(screen.getAllByText("Pausada").length).toBeGreaterThan(0);
      expect(screen.queryAllByRole("button", { name: "Pausar mente" })).toHaveLength(0);
      expect(screen.queryByText("Ciclo diário em andamento")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("esconde o aviso de conexão quando o canal já foi reconectado depois da falha", async () => {
    const f = fontes({ ...ATIVA, conexao_dono: "ok" }, {
      ultimaSessao: vi.fn(async () => sessao({ estado: "falhou", erro_codigo: "reconectar", erro: "Credencial expirada." })),
    });
    render(<Mente canal="UC1" fontes={f} />);
    await screen.findByRole("region", { name: "Último relatório" });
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

  it("Ver no Histórico da conversa abre a aba Log com a sessão", async () => {
    const user = userEvent.setup();
    const detalhe = { ...sessao({ id: "c1", tipo: "conversa" }), mensagens: [], passos: [] };
    const f = fontes(ATIVA, { sessao: vi.fn(async () => detalhe) });
    render(<Mente canal="UC1" fontes={f} />);
    await user.click(await screen.findByRole("button", { name: "Perguntar à Mente" }));
    await user.type(screen.getByRole("textbox", { name: "Sua pergunta" }), "Oi");
    await user.click(screen.getByRole("button", { name: "Enviar" }));
    await user.click(await screen.findByRole("button", { name: "Ver no Histórico" }));
    expect(screen.getByRole("tab", { name: "Histórico" }).getAttribute("aria-selected")).toBe("true");
    await waitFor(() => expect(f.sessao).toHaveBeenCalledWith("UC1", "c1"));
  });

  it("falha ao carregar mostra erro com nova tentativa", async () => {
    const user = userEvent.setup();
    const estado = vi.fn<FontesMente["estado"]>().mockRejectedValueOnce(new Error("rede")).mockResolvedValue(DESLIGADA);
    render(<Mente canal="UC1" fontes={fontes(DESLIGADA, { estado })} />);

    await user.click(await screen.findByRole("button", { name: "Tentar novamente" }));
    await waitFor(() => expect(screen.getAllByText("Desligada").length).toBeGreaterThan(0));
  });
});

describe("aba Estudos", () => {
  it("aba Estudos aparece e navega por teclado", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ decisoes: [], pendentes: 0, agendados: [], em_producao: [], prontos: [], uso_semana: null, referencias: [], canais: [], videos: [], licoes: [], versoes: [], atualizado_em: null }))));
    const user = userEvent.setup();
    render(<Mente canal="UC1" fontes={fontes(ATIVA)} />);
    const abas = (await screen.findAllByRole("tab")).map((a) => a.textContent);
    expect(abas).toEqual(["Hoje", "Decisões e agenda", "Experimentos", "Estudos", "Histórico"]);

    screen.getByRole("tab", { name: "Hoje" }).focus();
    await user.keyboard("{ArrowRight}{ArrowRight}{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Estudos" }).getAttribute("aria-selected")).toBe("true");
    expect(document.activeElement).toBe(screen.getByRole("tab", { name: "Estudos" }));
    expect(await screen.findByRole("button", { name: "sonda perguntar" })).not.toBeNull();
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Histórico" }).getAttribute("aria-selected")).toBe("true");
    await user.keyboard("{ArrowLeft}{ArrowLeft}{ArrowLeft}{ArrowLeft}");
    expect(screen.getByRole("tab", { name: "Hoje" }).getAttribute("aria-selected")).toBe("true");
    vi.unstubAllGlobals();
  });
});

describe("abas do plano", () => {
  it("segue a ordem da spec e Ver todas leva às Decisões", async () => {
    const decisao = (n: number) => ({ id: `d${n}`, canal_id: "UC1", tipo: "video", estado: "pendente", run_id: `r${n}`, fluxo_id: null, versao: null,
      sessao_id: null, titulo: `Decisão ${n}`, detalhe: {}, motivo: null, decidido_por: null, decidido_em: null, criada_em: "2026-11-27T09:00:00+00:00" });
    vi.stubGlobal("fetch", vi.fn(async (entrada: RequestInfo | URL) => {
      const caminho = new URL(String(entrada), "http://localhost").pathname;
      if (caminho.endsWith("/decisoes")) return new Response(JSON.stringify({ decisoes: [1, 2, 3, 4].map(decisao), pendentes: 4 }));
      throw new Error("sem rede");
    }));
    const estado: EstadoMente = {
      ...ATIVA, decisoes_pendentes: 4,
      uso_semana: { geracoes: 1, max_geracoes: 7, geracoes_hoje: 0, meta_dia: 1, shorts: 2, max_shorts: 7, publicacoes_7_dias: 2, max_publicacoes: 14 },
    };
    render(<Mente canal="UC1" fontes={fontes(estado)} />);
    await screen.findByRole("tablist", { name: "Seções da Mente" });
    expect(screen.getAllByRole("tab").map((t) => t.textContent))
      .toEqual(["Hoje", "Decisões e agenda", "Experimentos", "Estudos", "Histórico"]);
    expect(await screen.findByText("Decisão 1")).not.toBeNull();
    expect(screen.getByText("Vídeo do dia 0 de 1")).not.toBeNull();
    await userEvent.setup().click(screen.getByRole("button", { name: "Ver todas (4)" }));
    expect(screen.getByRole("tab", { name: "Decisões e agenda" }).getAttribute("aria-selected")).toBe("true");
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
    const aba = await screen.findByRole("tab", { name: "Decisões e agenda" });
    await waitFor(() => expect(aba.getAttribute("aria-selected")).toBe("true"));
  });

  it("aba desconhecida cai em Hoje", async () => {
    vazio();
    window.history.replaceState(null, "", "/canais/UC1/mente?aba=nada");
    render(<Mente canal="UC1" fontes={fontes(ATIVA)} />);
    const aba = await screen.findByRole("tab", { name: "Hoje" });
    expect(aba.getAttribute("aria-selected")).toBe("true");
  });

  it("?aba=log&sessao=<id> abre a sessão no Histórico", async () => {
    const f = fontes(ATIVA, { sessao: vi.fn(async () => { throw new Error("sem detalhe"); }) });
    window.history.replaceState(null, "", "/canais/UC1/mente?aba=log&sessao=s7");
    render(<Mente canal="UC1" fontes={f} />);
    await waitFor(() => expect(screen.getByRole("tab", { name: "Histórico" }).getAttribute("aria-selected")).toBe("true"));
    await waitFor(() => expect(f.sessao).toHaveBeenCalledWith("UC1", "s7"));
  });
});

describe("esqueleto novo", () => {
  afterEach(() => { window.history.replaceState(null, "", "/"); vi.unstubAllGlobals(); });
  const vazio = () => vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ decisoes: [], pendentes: 0, agendados: [], em_producao: [], prontos: [], uso_semana: null, versoes: [], atualizado_em: null }))));

  it("linha de estado mostra custo e vídeo do dia", () => {
    const estado: EstadoMente = {
      ...ATIVA,
      uso_semana: { geracoes: 3, max_geracoes: 10, geracoes_hoje: 1, meta_dia: 1, shorts: 2, max_shorts: 7, publicacoes_7_dias: 4, max_publicacoes: 14 },
    };
    render(<MenteLinhaEstado estado={estado} />);
    expect(screen.getByText(/US\$\s0,42 de US\$\s5,00/)).not.toBeNull();
    expect(screen.getByText("Vídeo do dia 1 de 1")).not.toBeNull();
    expect(screen.getByText(/Shorts 2 de 7/)).not.toBeNull();
    expect(screen.getByTitle(/claude-sonnet-5-5/)).not.toBeNull();
  });

  it("sem uso da semana só mostra estado, próximo ciclo e custo", () => {
    render(<MenteLinhaEstado estado={ATIVA} />);
    expect(screen.queryByText(/Vídeo do dia/)).toBeNull();
    expect(screen.queryByText(/na semana/)).toBeNull();
  });

  it("abrir o porquê fecha a conversa e Esc devolve o foco", async () => {
    vazio();
    const user = userEvent.setup();
    render(<Mente canal="UC1" fontes={fontes(ATIVA)} />);
    await user.click(await screen.findByRole("button", { name: "Perguntar à Mente" }));
    expect(screen.getByRole("complementary", { name: "Perguntar à Mente" })).not.toBeNull();
    await user.click(screen.getByRole("tab", { name: "Estudos" }));
    const sonda = await screen.findByRole("button", { name: "sonda porque" });
    await user.click(sonda);
    expect(screen.queryByRole("complementary", { name: "Perguntar à Mente" })).toBeNull();
    expect(screen.getByRole("dialog", { name: "Por que este vídeo" })).not.toBeNull();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "Por que este vídeo" })).toBeNull();
    expect(document.activeElement).toBe(sonda);
  });

  it("?porque= abre o painel e, ao fechar, o foco vai para a aba ativa", async () => {
    vazio();
    const user = userEvent.setup();
    window.history.replaceState(null, "", "/canais/UC1/mente?aba=experimentos&porque=r1");
    render(<Mente canal="UC1" fontes={fontes(ATIVA)} />);
    await screen.findByRole("dialog", { name: "Por que este vídeo" });
    await user.click(screen.getByRole("button", { name: "Fechar" }));
    expect(screen.queryByRole("dialog", { name: "Por que este vídeo" })).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("tab", { name: "Experimentos" }));
  });

  it("onPerguntar abre a conversa com o texto escrito sem enviar", async () => {
    vazio();
    const user = userEvent.setup();
    const f = fontes(ATIVA);
    render(<Mente canal="UC1" fontes={f} />);
    await user.click(await screen.findByRole("tab", { name: "Estudos" }));
    await user.click(await screen.findByRole("button", { name: "sonda perguntar" }));
    const campo = screen.getByRole("textbox", { name: "Sua pergunta" }) as HTMLTextAreaElement;
    expect(campo.value).toBe("Por que o vídeo X foi bem?");
    expect(document.activeElement).toBe(campo);
    expect(f.perguntar).not.toHaveBeenCalled();
  });

  it("Esc na conversa aberta por Perguntar sobre isto devolve o foco a esse botão", async () => {
    vazio();
    const user = userEvent.setup();
    render(<Mente canal="UC1" fontes={fontes(ATIVA)} />);
    await user.click(await screen.findByRole("tab", { name: "Estudos" }));
    const sonda = await screen.findByRole("button", { name: "sonda perguntar" });
    await user.click(sonda);
    await screen.findByRole("textbox", { name: "Sua pergunta" });
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("complementary", { name: "Perguntar à Mente" })).toBeNull();
    expect(document.activeElement).toBe(sonda);
  });

  it("fechar o porquê aberto por ?porque= tira o parâmetro da URL e mantém os outros", async () => {
    vazio();
    const user = userEvent.setup();
    window.history.replaceState(null, "", "/canais/UC1/mente?aba=experimentos&porque=r1");
    render(<Mente canal="UC1" fontes={fontes(ATIVA)} />);
    await screen.findByRole("dialog", { name: "Por que este vídeo" });
    await user.click(screen.getByRole("button", { name: "Fechar" }));
    expect(window.location.search).toBe("?aba=experimentos");
  });

  it("?aba=calendario abre Decisões e agenda", async () => {
    vazio();
    window.history.replaceState(null, "", "/canais/UC1/mente?aba=calendario");
    render(<Mente canal="UC1" fontes={fontes(ATIVA)} />);
    const aba = await screen.findByRole("tab", { name: "Decisões e agenda" });
    await waitFor(() => expect(aba.getAttribute("aria-selected")).toBe("true"));
    expect(document.getElementById("mente-agenda")).not.toBeNull();
  });

  it("Perguntar à Mente é a ação primária com a Mente ativa", async () => {
    render(<Mente canal="UC1" fontes={fontes(ATIVA)} />);
    const botao = await screen.findByRole("button", { name: "Perguntar à Mente" });
    expect(botao.className).toContain("btn-primary");
  });
});
