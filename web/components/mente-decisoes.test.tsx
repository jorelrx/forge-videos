import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AcoesMenteContext } from "./mente-acoes";
import { MenteDecisoes } from "./mente-decisoes";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a>,
}));

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const BASE = "/api/canais/UC1/mente";

const decisao = (extra: object = {}) => ({
  id: "d1", canal_id: "UC1", tipo: "video", estado: "pendente", run_id: "run-1", fluxo_id: "padrao", versao: "aaaaaaaaaaaa",
  sessao_id: "s1", titulo: "Por que a Lua se afasta",
  detalhe: { fluxo_id: "padrao", versao: "aaaaaaaaaaaa", estado_fluxo: "experimental", formato: "longo" },
  motivo: null, decidido_por: null, decidido_em: null, criada_em: "2026-11-27T09:00:00+00:00", ...extra,
});

const bloco = (extra: object = {}) => ({ amostra: 4, mediana: 1600, mediana_canal: 1000, razao: 1.6, pct_mediana: 42.3, ...extra });

function resposta(corpo: unknown, status = 200) {
  return new Response(JSON.stringify(corpo), { status, headers: { "Content-Type": "application/json" } });
}

const VISAO = { ligada: false, suspensa: null, hora_publicacao: "18:00", fuso: "America/Sao_Paulo", itens: [], pendencias: [] };

type Tratador = (url: URL, init?: RequestInit) => unknown;
function instalar(cenario: Record<string, Tratador>) {
  const f = vi.fn<typeof fetch>(async (entrada, init) => {
    const url = new URL(String(entrada), "http://localhost");
    const chave = `${init?.method ?? "GET"} ${decodeURIComponent(url.pathname.replace(BASE, ""))}`;
    const t = ({ "GET /agenda": () => VISAO, "GET /calendario": () => ({ agendados: [], em_producao: [], prontos: [], uso_semana: {} }), ...cenario } as Record<string, Tratador>)[chave];
    if (!t) throw new Error("rota não prevista: " + chave);
    const saida = await t(url, init);
    return saida instanceof Response ? saida : resposta(saida);
  });
  vi.stubGlobal("fetch", f);
  return f;
}

const lista = (decisoes: object[]) => ({
  decisoes, pendentes: decisoes.filter((d) => (d as { estado: string }).estado === "pendente").length,
});

describe("aba Decisões da Mente", () => {
  it("lista pendentes com tipo, fluxo, versão, estado e link para a run", async () => {
    instalar({ "GET /decisoes": () => lista([decisao()]) });
    render(<MenteDecisoes canal="UC1" />);
    expect(await screen.findByText("Por que a Lua se afasta")).not.toBeNull();
    expect(screen.getByText(/Vídeo pronto/)).not.toBeNull();
    expect(screen.getByText(/padrao/)).not.toBeNull();
    expect(screen.getByText("aaaaaaaaaaaa")).not.toBeNull();
    expect(screen.getByText("Experimental")).not.toBeNull();
    expect(screen.getByRole("link", { name: /Ver a execução/ }).getAttribute("href")).toBe("/canais/UC1/producao#/producao?run=run-1");
  });

  it("promoção mostra argumento e números do placar", async () => {
    instalar({ "GET /decisoes": () => lista([decisao({
      id: "d2", tipo: "promocao", run_id: null, titulo: "Promover Fluxo B",
      detalhe: { argumento: "Retém mais no D+7.", placar: [{ formato: "longo", confianca_maxima: "media", d7: bloco(), d28: bloco({ razao: 0.8 }) }] },
    })]) });
    render(<MenteDecisoes canal="UC1" />);
    expect(await screen.findByText("Retém mais no D+7.")).not.toBeNull();
    expect(screen.getByText("1,6× a mediana")).not.toBeNull();
    expect(screen.getByText("0,8× a mediana")).not.toBeNull();
    expect(screen.getAllByText(/amostra: 4/).length).toBe(2);
    expect(screen.getByText("Confiança média")).not.toBeNull();
  });

  it("promoção nova (D+28 compacto sem pct_mediana) não mostra NaN nem % assistido no D+28", async () => {
    instalar({ "GET /decisoes": () => lista([decisao({
      id: "d3", tipo: "promocao", run_id: null, titulo: "Promover Fluxo C",
      detalhe: { placar: [{
        formato: "longo", confianca_maxima: "media", d7: bloco(),
        d28: { amostra: 3, mediana: 1500, razao: null },
        abertura: [3, 0.6, 1.1],
      }] },
    })]) });
    const { container } = render(<MenteDecisoes canal="UC1" />);
    expect(await screen.findByText("Promover Fluxo C")).not.toBeNull();
    expect(container.textContent).not.toContain("NaN");
    expect(screen.getAllByText(/% assistido/).length).toBe(1);
    expect(screen.getByText("sem base de comparação")).not.toBeNull();
  });

  it("decisão antiga com o dicionário cheio ainda mostra o % assistido dos dois blocos", async () => {
    instalar({ "GET /decisoes": () => lista([decisao({
      id: "d4", tipo: "promocao", run_id: null, titulo: "Promover Fluxo D",
      detalhe: { placar: [{ formato: "longo", confianca_maxima: "media", d7: bloco(), d28: bloco() }] },
    })]) });
    render(<MenteDecisoes canal="UC1" />);
    expect(await screen.findByText("Promover Fluxo D")).not.toBeNull();
    expect(screen.getAllByText(/% assistido: 42,3%/).length).toBe(2);
  });

  it("aprovar chama a rota certa e recarrega", async () => {
    let aprovada = false;
    const f = instalar({
      "GET /decisoes": () => lista([decisao({ estado: aprovada ? "aprovada" : "pendente", decidido_por: aprovada ? "ana@x.com" : null })]),
      "POST /decisoes/d1/aprovar": () => { aprovada = true; return decisao({ estado: "aprovada" }); },
    });
    const user = userEvent.setup();
    render(<MenteDecisoes canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: /Aprovar Por que a Lua/ }));
    const chamada = f.mock.calls.find(([u]) => String(u).endsWith("/decisoes/d1/aprovar"))!;
    expect(chamada[1]?.method).toBe("POST");
    expect(await screen.findByText(/ana@x.com/)).not.toBeNull();
  });

  it("recusar exige motivo, não chama a API vazio e envia o motivo digitado", async () => {
    const f = instalar({
      "GET /decisoes": () => lista([decisao()]),
      "POST /decisoes/d1/recusar": () => decisao({ estado: "recusada" }),
    });
    const user = userEvent.setup();
    render(<MenteDecisoes canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: /Recusar Por que a Lua/ }));
    await user.click(screen.getByRole("button", { name: /Confirmar recusa/ }));
    expect(screen.getByText("Explique o motivo da recusa.")).not.toBeNull();
    expect(f.mock.calls.some(([u]) => String(u).endsWith("/recusar"))).toBe(false);
    await user.type(screen.getByLabelText("Motivo da recusa"), "Roteiro fraco");
    await user.click(screen.getByRole("button", { name: /Confirmar recusa/ }));
    const chamada = f.mock.calls.find(([u]) => String(u).endsWith("/recusar"))!;
    expect(JSON.parse(String(chamada[1]?.body))).toEqual({ motivo: "Roteiro fraco" });
  });

  it("erro da API aparece no item e preserva o motivo digitado", async () => {
    instalar({
      "GET /decisoes": () => lista([decisao()]),
      "POST /decisoes/d1/recusar": () => resposta({ error: { code: "decisao_invalida", message: "x" } }, 409),
    });
    const user = userEvent.setup();
    render(<MenteDecisoes canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: /Recusar Por que a Lua/ }));
    await user.type(screen.getByLabelText("Motivo da recusa"), "Roteiro fraco");
    await user.click(screen.getByRole("button", { name: /Confirmar recusa/ }));
    const item = (await screen.findByText("Por que a Lua se afasta")).closest("li")!;
    expect((await within(item).findByRole("alert")).textContent).toMatch(/já foi resolvida/);
    expect((screen.getByLabelText("Motivo da recusa") as HTMLInputElement).value).toBe("Roteiro fraco");
  });

  it("run reprovada tem Dispensar, que chama a rota", async () => {
    const f = instalar({
      "GET /decisoes": () => lista([decisao({ id: "d3", tipo: "run_reprovada", titulo: "Execução caiu", detalhe: { status: "failed" } })]),
      "POST /decisoes/d3/dispensar": () => decisao({ id: "d3", estado: "dispensada" }),
    });
    const user = userEvent.setup();
    render(<MenteDecisoes canal="UC1" />);
    const botao = await screen.findByRole("button", { name: /Dispensar Execução caiu/ });
    expect(screen.queryByRole("button", { name: /Aprovar/ })).toBeNull();
    await user.click(botao);
    expect(f.mock.calls.some(([u]) => String(u).endsWith("/decisoes/d3/dispensar"))).toBe(true);
  });

  it("histórico mostra quem decidiu e o motivo", async () => {
    instalar({ "GET /decisoes": () => lista([
      decisao({ id: "d9", estado: "recusada", titulo: "Antigo", motivo: "Roteiro fraco", decidido_por: "ana@x.com", decidido_por_nome: "Ana Souza", decidido_em: "2026-11-26T12:00:00+00:00" }),
    ]) });
    render(<MenteDecisoes canal="UC1" />);
    const hist = await screen.findByRole("region", { name: "Resolvidas" });
    expect(within(hist).getByText("Antigo")).not.toBeNull();
    expect(within(hist).getByText(/Por Ana Souza/)).not.toBeNull();
    expect(within(hist).getByText(/Roteiro fraco/)).not.toBeNull();
    expect(screen.getByText("Nenhuma decisão pendente.")).not.toBeNull();
  });

  it("Por que este vídeo chama onPorque com a run e o botão; promoção não tem o botão", async () => {
    instalar({ "GET /decisoes": () => lista([decisao(), decisao({ id: "d2", tipo: "promocao", run_id: null, titulo: "Promover" })]) });
    const onPorque = vi.fn();
    render(<AcoesMenteContext.Provider value={{ onPorque, onPerguntar: () => {} }}><MenteDecisoes canal="UC1" /></AcoesMenteContext.Provider>);
    const botoes = await screen.findAllByRole("button", { name: "Por que este vídeo" });
    expect(botoes).toHaveLength(1);
    await userEvent.setup().click(botoes[0]);
    expect(onPorque).toHaveBeenCalledWith("run-1", botoes[0]);
  });

  it("resolvidas começam fechadas com a contagem; agenda tem id mente-agenda", async () => {
    instalar({ "GET /decisoes": () => lista([decisao({ id: "d9", estado: "recusada", titulo: "Antigo" }), decisao({ id: "d8", estado: "aprovada", titulo: "Outro" })]) });
    const { container } = render(<MenteDecisoes canal="UC1" />);
    const resumo = await screen.findByText("Resolvidas (2)");
    expect(resumo.tagName).toBe("SUMMARY");
    expect((resumo.parentElement as HTMLDetailsElement).open).toBe(false);
    expect(container.querySelectorAll("#mente-agenda")).toHaveLength(1);
  });

  it("cartões com run_id UUID não mostram o UUID no texto visível", async () => {
    const uuid = "12345678-abcd-4ef0-9abc-def012345678";
    instalar({ "GET /decisoes": () => lista([decisao({ run_id: uuid }), decisao({ id: "d9", estado: "recusada", run_id: uuid, titulo: "Antigo" })]) });
    const { container } = render(<MenteDecisoes canal="UC1" />);
    await screen.findByText("Resolvidas (1)");
    expect(container.textContent).not.toContain(uuid);
    expect(container.textContent).not.toMatch(/[0-9a-f]{8}-[0-9a-f]{4}/);
  });

  it("agenda: Por que este vídeo só em agendado da Mente, em produção e pronto; sem ids visíveis", async () => {
    const fluxo = { id: "padrao", versao: "a", nome: "Padrão", estado: "aprovado" };
    instalar({
      "GET /decisoes": () => lista([decisao({ run_id: null })]),
      "GET /calendario": () => ({
        agendados: [
          { run_id: "11111111-2222-3333-4444-555555555555", titulo: null, formato: "longo", publicar_em: "2026-12-30T21:00:00+00:00", video_id: null, etapa: "x", origem: "mente", fluxo, pode_cancelar: false },
          { run_id: "66666666-2222-3333-4444-555555555555", titulo: "Do criador", formato: "longo", publicar_em: "2026-12-31T21:00:00+00:00", video_id: null, etapa: "x", origem: "criador", fluxo, pode_cancelar: false },
        ],
        em_producao: [{ run_id: "77777777-2222-3333-4444-555555555555", titulo: "Em prod", formato: "longo", status: "running", fluxo }],
        prontos: [{ run_id: "88888888-2222-3333-4444-555555555555", titulo: "Pronto", formato: "longo", fluxo, decisao: null }],
        uso_semana: {},
      }),
    });
    const onPorque = vi.fn();
    const { container } = render(<AcoesMenteContext.Provider value={{ onPorque, onPerguntar: () => {} }}><MenteDecisoes canal="UC1" /></AcoesMenteContext.Provider>);
    await screen.findByText("Em prod");
    expect(screen.getAllByRole("button", { name: "Por que este vídeo" })).toHaveLength(3);
    expect(screen.getByText("Vídeo sem título")).not.toBeNull();
    expect(container.textContent).not.toMatch(/[0-9a-f]{8}-[0-9a-f]{4}/);
  });
});

describe("Agenda na aba", () => {
  it("a seção Agenda traz a Agenda de publicação antes do calendário", async () => {
    instalar({ "GET /decisoes": () => ({ decisoes: [], pendentes: 0 }) });
    render(<AcoesMenteContext.Provider value={{ onPorque: vi.fn(), onPerguntar: vi.fn() }}><MenteDecisoes canal="UC1"/></AcoesMenteContext.Provider>);
    const secao = await screen.findByRole("region", { name: "Agenda" });
    const agenda = await within(secao).findByRole("region", { name: "Agenda de publicação" });
    const agendados = await within(secao).findByRole("region", { name: "Agendados" });
    expect(agenda.compareDocumentPosition(agendados) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});
