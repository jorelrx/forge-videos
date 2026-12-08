import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AcoesMenteContext } from "./mente-acoes";
import { MenteHoje } from "./mente-hoje";
import type { EstadoMente, SessaoResumo } from "../lib/mente";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a>,
}));

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const BASE = "/api/canais/UC1/mente";
const emDias = (dias: number) => new Date(Date.now() + dias * 86400000).toISOString();

const ATIVA: EstadoMente = {
  ativa: true, pausada: false, dono: "pessoa", modelo: "m", proximo_ciclo: null, custo_hoje_usd: 0, limite_dia_usd: 5,
  sessao_em_andamento: null, ultimo_relatorio: null,
};
const achado = (titulo: string, confianca: "baixa" | "media" | "alta", extra: object = {}) =>
  ({ titulo, evidencia: `Evidência de ${titulo}`, confianca, amostra: 3, videos: [], ...extra });
const comRelatorio = (relatorio: object): EstadoMente => ({
  ...ATIVA,
  ultimo_relatorio: {
    sessao_id: "s1", criado_em: "2026-11-26T09:03:00+00:00",
    relatorio: { resumo: "Resumo curto.", achados: [], recomendacoes: [], ...relatorio },
  } as EstadoMente["ultimo_relatorio"],
});

const decisao = (n: number) => ({
  id: `d${n}`, canal_id: "UC1", tipo: "video", estado: "pendente", run_id: `run-${n}`, fluxo_id: "padrao", versao: "aaaaaaaaaaaa",
  sessao_id: "s1", titulo: `Decisão ${n}`, detalhe: {}, motivo: null, decidido_por: null, decidido_em: null, criada_em: "2026-11-27T09:00:00+00:00",
});
const bloco = (razao: number | null, amostra = 4) => ({ amostra, mediana: 1, mediana_canal: 1, razao, pct_mediana: null });
const versao = (nome: string, formatos: ("longo" | "short")[], extra: object = {}) => ({
  fluxo_id: nome, versao: "aaaaaaaaaaaa", nome, descricao: "", instrucoes: "", estado: "aprovado", origem: "embutido", raciocinio: null,
  licoes: [], base_fluxo_id: null, decidido_por: null, decidido_em: null, motivo: null, atual: true, runs: [],
  placar: formatos.map((formato) => ({ fluxo_id: nome, versao: "aaaaaaaaaaaa", formato, videos: [], d7: bloco(1.6), d28: bloco(null), confianca_maxima: "media" })),
  atualizado_em: null, ...extra,
});

interface Cenario { decisoes?: object[]; agendados?: object[]; versoes?: object[]; falha?: string[]; referencias?: object[] }
function instalar({ decisoes = [], agendados = [], versoes = [], falha = [], referencias = [] }: Cenario = {}) {
  vi.stubGlobal("fetch", vi.fn<typeof fetch>(async (entrada) => {
    const caminho = decodeURIComponent(new URL(String(entrada), "http://localhost").pathname.replace(BASE, ""));
    if (falha.includes(caminho)) throw new Error("rede");
    const corpo = caminho === "/decisoes" ? { decisoes, pendentes: decisoes.length }
      : caminho === "/calendario" ? { agendados, em_producao: [], prontos: [], uso_semana: null }
      : caminho === "/experimentos" ? { versoes, atualizado_em: null }
      : caminho === "/titulos" ? { referencias } : null;
    if (!corpo) throw new Error("rota não prevista " + caminho);
    return new Response(JSON.stringify(corpo), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
}

function montar(estado: EstadoMente, extra: Partial<{ ultimaSessao: SessaoResumo | null }> = {}) {
  const acoes = { onPorque: vi.fn(), onPerguntar: vi.fn() };
  const props = { onAbrirSessao: vi.fn(), onAbrirDecisoes: vi.fn(), onAbrirExperimentos: vi.fn(), onMudou: vi.fn() };
  render(<AcoesMenteContext.Provider value={acoes}>
    <MenteHoje canal="UC1" estado={estado} ultimaSessao={extra.ultimaSessao ?? null} {...props}/>
  </AcoesMenteContext.Provider>);
  return { ...acoes, ...props };
}

describe("Hoje: Precisa de você", () => {
  it("sem pendência e sem aviso não há a seção", async () => {
    instalar();
    montar(ATIVA);
    await screen.findByRole("region", { name: "Próximos 7 dias" });
    expect(screen.queryByRole("region", { name: "Precisa de você" })).toBeNull();
  });

  it("pendência da Agenda abre Precisa de você sem decisões pendentes", async () => {
    instalar();
    montar({ ...ATIVA, agenda: { ligada: true, suspensa: null, pendencias: [
      { run_id: "run-9", titulo: "Vídeo preso", codigo: "reconectar", mensagem: "x", proxima_em: "2026-12-10T21:30:00+00:00" },
    ] } });
    const secao = await screen.findByRole("region", { name: "Precisa de você" });
    const bloco = within(secao).getByRole("region", { name: "Agenda de publicação" });
    expect(within(bloco).getByRole("link", { name: "Vídeo preso" }).getAttribute("href")).toContain("run=run-9");
    expect(within(bloco).getByText(/Reconecte o canal ao YouTube/)).not.toBeNull();
    expect(within(bloco).getByText(/próxima tentativa \d{2}:\d{2}/)).not.toBeNull();
  });

  it("Agenda suspensa não promete nova tentativa", async () => {
    instalar();
    montar({ ...ATIVA, pausada: true, agenda: { ligada: true, suspensa: "pausada", pendencias: [
      { run_id: "run-9", titulo: "Sem cota", codigo: "cota_youtube", mensagem: "x", proxima_em: "2026-12-10T21:30:00+00:00" },
    ] } });
    const secao = await screen.findByRole("region", { name: "Precisa de você" });
    const bloco = within(secao).getByRole("region", { name: "Agenda de publicação" });
    expect(within(bloco).getByText(/Cota do YouTube esgotada/)).not.toBeNull();
    expect(within(bloco).queryByText(/tenta de novo/)).toBeNull();
    expect(within(bloco).queryByText(/próxima tentativa/)).toBeNull();
  });

  it("sem pendências e sem decisões não há Precisa de você", async () => {
    instalar();
    montar({ ...ATIVA, agenda: { ligada: true, suspensa: null, pendencias: [] } });
    await screen.findByRole("region", { name: "Próximos 7 dias" });
    expect(screen.queryByRole("region", { name: "Precisa de você" })).toBeNull();
  });

  it("com 5 pendentes mostra 3 cartões e Ver todas (5)", async () => {
    instalar({ decisoes: [1, 2, 3, 4, 5].map(decisao) });
    const { onAbrirDecisoes } = montar({ ...ATIVA, decisoes_pendentes: 5 });
    const secao = await screen.findByRole("region", { name: "Precisa de você" });
    await within(secao).findByText("Decisão 1");
    expect(within(secao).getAllByRole("listitem")).toHaveLength(3);
    expect(within(secao).queryByText("Decisão 4")).toBeNull();
    await userEvent.setup().click(within(secao).getByRole("button", { name: "Ver todas (5)" }));
    expect(onAbrirDecisoes).toHaveBeenCalled();
  });

  it("aviso de conexão aparece sem pendência e some com a conexão ok", async () => {
    instalar();
    const falha = { id: "s1", estado: "falhou", erro_codigo: "reconectar", erro: "x", iniciada_em: "2026-11-26T09:00:00+00:00", terminada_em: null } as unknown as SessaoResumo;
    montar({ ...ATIVA, conexao_dono: "reconectar" }, { ultimaSessao: falha });
    expect(within(await screen.findByRole("region", { name: "Conexão do canal" })).queryByRole("button")).toBeNull();
    cleanup();
    montar({ ...ATIVA, conexao_dono: "ok" }, { ultimaSessao: falha });
    await screen.findByRole("region", { name: "Próximos 7 dias" });
    expect(screen.queryByRole("region", { name: "Conexão do canal" })).toBeNull();
  });

  it("falha das decisões mantém a seção com aviso e atalho, sem esconder o resto", async () => {
    instalar({ falha: ["/decisoes"] });
    const { onAbrirDecisoes } = montar({ ...ATIVA, decisoes_pendentes: 2 });
    const secao = await screen.findByRole("region", { name: "Precisa de você" });
    expect(within(secao).getByText(/Não foi possível carregar as decisões\./)).not.toBeNull();
    await userEvent.setup().click(within(secao).getByRole("button", { name: "Abrir Decisões e agenda" }));
    expect(onAbrirDecisoes).toHaveBeenCalled();
    expect(screen.getByRole("region", { name: "Último relatório" })).not.toBeNull();
  });

  it("com exatamente 3 pendentes não há Ver todas", async () => {
    instalar({ decisoes: [1, 2, 3].map(decisao) });
    montar({ ...ATIVA, decisoes_pendentes: 3 });
    const secao = await screen.findByRole("region", { name: "Precisa de você" });
    await within(secao).findByText("Decisão 3");
    expect(within(secao).queryByRole("button", { name: /Ver todas/ })).toBeNull();
  });

  it("Por que este vídeo de um cartão chama onPorque", async () => {
    instalar({ decisoes: [decisao(1)] });
    const { onPorque } = montar({ ...ATIVA, decisoes_pendentes: 1 });
    const botao = await screen.findByRole("button", { name: "Por que este vídeo" });
    await userEvent.setup().click(botao);
    expect(onPorque).toHaveBeenCalledWith("run-1", botao);
  });
});

describe("Hoje: Vídeo de hoje", () => {
  const recente = (criado_em: string) => ({
    ...ATIVA,
    video_recente: { run_id: "run-9", titulo: "A Lua", criado_em, situacao: "agendado" as const, fluxo: { id: "padrao", nome: "Fluxo padrão", estado: "aprovado" } },
  });

  it("do dia local: título, fluxo, situação, link e porquê", async () => {
    instalar();
    const { onPorque } = montar(recente(new Date().toISOString()));
    const secao = await screen.findByRole("region", { name: "Vídeo de hoje" });
    expect(within(secao).getByText("A Lua")).not.toBeNull();
    expect(within(secao).getByText(/Fluxo padrão/)).not.toBeNull();
    expect(within(secao).getByText("Agendado")).not.toBeNull();
    expect(within(secao).getByRole("link", { name: "Abrir execução" }).getAttribute("href")).toBe("/canais/UC1/producao#/producao?run=run-9");
    const botao = within(secao).getByRole("button", { name: "Por que este vídeo" });
    await userEvent.setup().click(botao);
    expect(onPorque).toHaveBeenCalledWith("run-9", botao);
  });

  it("de outro dia vira Vídeo mais recente com a data; sem vídeo não há a seção", async () => {
    instalar();
    montar(recente("2026-01-10T12:00:00+00:00"));
    expect(await screen.findByRole("region", { name: "Vídeo mais recente" })).not.toBeNull();
    cleanup();
    montar(ATIVA);
    await screen.findByRole("region", { name: "Próximos 7 dias" });
    expect(screen.queryByRole("region", { name: /Vídeo/ })).toBeNull();
  });
});

describe("Hoje: Último relatório", () => {
  it("ordena achados por confiança, mostra 3 e expande", async () => {
    instalar();
    montar(comRelatorio({ achados: [achado("A1", "baixa"), achado("A2", "media"), achado("A3", "alta"), achado("A4", "alta"), achado("A5", "media")] }));
    const rel = await screen.findByRole("region", { name: "Último relatório" });
    const titulos = () => within(rel).getAllByRole("heading", { level: 4 }).map((h) => h.textContent);
    expect(titulos()).toEqual(["A3", "A4", "A2"]);
    await userEvent.setup().click(within(rel).getByRole("button", { name: "Ver os 5 achados" }));
    expect(titulos()).toEqual(["A3", "A4", "A2", "A5", "A1"]);
  });

  it("relatório antigo sem achados e sem recomendações não mostra Achados nem Próximos passos", async () => {
    instalar();
    montar(comRelatorio({ achados: undefined, recomendacoes: undefined }));
    const rel = await screen.findByRole("region", { name: "Último relatório" });
    expect(within(rel).getByText("Resumo curto.")).not.toBeNull();
    expect(within(rel).queryByRole("heading", { name: "Achados" })).toBeNull();
    expect(within(rel).queryByRole("heading", { name: "Próximos passos" })).toBeNull();
  });

  it("achado sem videos não quebra; Perguntar sobre isto envia o título; evidência fica em details", async () => {
    instalar();
    const { onPerguntar } = montar(comRelatorio({ achados: [achado("Gancho forte", "alta", { videos: undefined })], recomendacoes: ["Fazer mais."] }));
    const rel = await screen.findByRole("region", { name: "Último relatório" });
    await userEvent.setup().click(within(rel).getByRole("button", { name: "Perguntar sobre isto" }));
    expect(onPerguntar).toHaveBeenCalledWith("Gancho forte", expect.any(HTMLElement));
    expect(within(rel).getByText("Ver evidência").closest("details")?.textContent).toContain("Evidência de Gancho forte");
    expect(within(rel).getByText("Confiança alta")).not.toBeNull();
    expect(within(rel).getByRole("heading", { name: "Próximos passos" })).not.toBeNull();
  });

  it("a evidência do achado resolve ids para o título", async () => {
    instalar({ referencias: [{ id: "9eca060c", tipo: "run", id_completo: "9eca060c-7017-4000-8000-000000000000", titulo: "Vídeo do Sol" }] });
    montar(comRelatorio({ achados: [achado("A1", "alta", { evidencia: "Veja a execução 9eca060c que foi bem." })] }));
    const link = await screen.findByRole("link", { name: "Vídeo do Sol" });
    expect(link.closest("details")).not.toBeNull();
  });

  it("Perguntar sobre isto some com a Mente desligada", async () => {
    instalar();
    montar({ ...comRelatorio({ achados: [achado("A1", "alta")] }), ativa: false });
    await screen.findByRole("region", { name: "Último relatório" });
    expect(screen.queryByRole("button", { name: "Perguntar sobre isto" })).toBeNull();
  });

  it("agendado sem título mostra Vídeo sem título, nunca o id", async () => {
    instalar({ agendados: [{ run_id: "run-xyz", titulo: null, publicar_em: new Date(Date.now() + 3600_000).toISOString() }] });
    montar(ATIVA);
    const prox = await screen.findByRole("region", { name: "Próximos 7 dias" });
    await within(prox).findByText("Vídeo sem título");
    expect(prox.textContent).not.toContain("run-xyz");
  });

  it("resumo longo ganha Ler tudo / Mostrar menos; Como a Mente chegou abre a sessão", async () => {
    instalar();
    const { onAbrirSessao } = montar(comRelatorio({ resumo: "palavra ".repeat(80) }));
    const rel = await screen.findByRole("region", { name: "Último relatório" });
    const user = userEvent.setup();
    await user.click(within(rel).getByRole("button", { name: "Ler tudo" }));
    expect(within(rel).getByRole("button", { name: "Mostrar menos" })).not.toBeNull();
    await user.click(within(rel).getByRole("button", { name: "Como a Mente chegou a isto" }));
    expect(onAbrirSessao).toHaveBeenCalledWith("s1");
  });

  it("sem relatório diz que ainda não emitiu; desligada explica", async () => {
    instalar();
    montar(ATIVA);
    expect(await screen.findByText("A Mente ainda não emitiu relatório.")).not.toBeNull();
    cleanup();
    montar({ ...ATIVA, ativa: false });
    expect(await screen.findByText(/não gasta nada até ser ativada/)).not.toBeNull();
  });

  it("sessão em andamento mostra o aviso e Ver no Histórico", async () => {
    instalar();
    const { onAbrirSessao } = montar({ ...ATIVA, sessao_em_andamento: { id: "s9", tipo: "ciclo_manual" } });
    expect(await screen.findByText("Ciclo manual em andamento")).not.toBeNull();
    await userEvent.setup().click(screen.getByRole("button", { name: "Ver no Histórico" }));
    expect(onAbrirSessao).toHaveBeenCalledWith("s9");
  });
});

describe("Hoje: Agentes", () => {
  const agentes = ["produtor", "shorts", "estudos", "experimentos", "analista"].map((agente) => ({
    agente, ligado: true, proximo: null, rodada: null,
  })) as EstadoMente["agentes"];

  it("mostra o bloco Agentes", async () => {
    instalar();
    montar({ ...ATIVA, agentes });
    const bloco = await screen.findByRole("region", { name: "Agentes" });
    expect(within(bloco).getAllByRole("listitem")).toHaveLength(5);
    expect(within(bloco).getByRole("switch", { name: "Agendar Estudos" })).not.toBeNull();
  });

  it("última sessão expirada não vira aviso de falha", async () => {
    instalar();
    const sessao = { id: "s7", canal_id: "UC1", tipo: "estudos", estado: "expirada", conta_id: null, modelo: "m", tokens_entrada: 0,
      tokens_saida: 0, custo_usd: 0, ferramentas: 0, erro_codigo: "dia_vencido", erro: null,
      iniciada_em: "2026-11-26T09:00:00+00:00", terminada_em: null } as SessaoResumo;
    montar(ATIVA, { ultimaSessao: sessao });
    await screen.findByRole("region", { name: "Próximos 7 dias" });
    expect(screen.queryByText(/Última sessão/)).toBeNull();
    cleanup();
    montar(ATIVA, { ultimaSessao: { ...sessao, estado: "na_fila" } });
    await screen.findByRole("region", { name: "Próximos 7 dias" });
    expect(screen.queryByText(/Última sessão/)).toBeNull();
  });
});

describe("Hoje: agenda e placar", () => {
  it("próximos 7 dias lista só o que cabe; vazio diz uma linha", async () => {
    const ag = (id: string, titulo: string, dias: number) => ({ run_id: id, titulo, formato: "longo", publicar_em: emDias(dias), video_id: "v", etapa: "concluida", origem: "mente", fluxo: {}, pode_cancelar: true });
    instalar({ agendados: [ag("r1", "Dentro", 3), ag("r2", "Fora", 20)] });
    montar(ATIVA);
    const prox = await screen.findByRole("region", { name: "Próximos 7 dias" });
    expect(await within(prox).findByText("Dentro")).not.toBeNull();
    expect(within(prox).queryByText("Fora")).toBeNull();
    cleanup();
    instalar();
    montar(ATIVA);
    expect(await screen.findByText("Nenhuma publicação agendada.")).not.toBeNull();
  });

  it("falha do calendário esconde só a agenda", async () => {
    instalar({ falha: ["/calendario"] });
    montar(ATIVA);
    await screen.findByRole("region", { name: "Placar dos fluxos" });
    expect(screen.queryByRole("region", { name: "Próximos 7 dias" })).toBeNull();
  });

  it("placar com dois formatos desenha dois gráficos e o link vai para Experimentos", async () => {
    instalar({ versoes: [versao("padrao", ["longo", "short"]), versao("velho", ["longo"], { atual: false })] });
    const { onAbrirExperimentos } = montar(ATIVA);
    const placar = await screen.findByRole("region", { name: "Placar dos fluxos" });
    await waitFor(() => expect(placar.querySelectorAll("svg")).toHaveLength(2));
    expect(within(placar).getByRole("heading", { name: "Longo" })).not.toBeNull();
    expect(within(placar).getByRole("heading", { name: "Short" })).not.toBeNull();
    await userEvent.setup().click(within(placar).getByRole("button", { name: "Ver em Experimentos" }));
    expect(onAbrirExperimentos).toHaveBeenCalled();
  });

  it("sem razão D+7 diz que ainda não há vídeos com D+7 lido", async () => {
    instalar({ versoes: [versao("padrao", ["longo"], { placar: [{ fluxo_id: "padrao", versao: "a", formato: "longo", videos: [], d7: bloco(null), d28: bloco(null), confianca_maxima: "baixa" }] })] });
    montar(ATIVA);
    expect(await screen.findByText("Ainda sem vídeos com D+7 lido.")).not.toBeNull();
  });
});
