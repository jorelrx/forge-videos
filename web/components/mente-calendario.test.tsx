import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MenteCalendario } from "./mente-calendario";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a>,
}));

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const BASE = "/api/canais/UC1/mente";
const fluxo = { id: "padrao", versao: "aaaaaaaaaaaa", nome: "Fluxo padrão", estado: "aprovado" };
const USO = { geracoes: 1, max_geracoes: 7, geracoes_hoje: 0, meta_dia: 1, shorts: 2, max_shorts: 7, publicacoes_7_dias: 2, max_publicacoes: 14 };

const cal = (extra: object = {}) => ({
  agendados: [{ run_id: "r1", titulo: "Eclipse em casa", formato: "longo", publicar_em: "2026-12-01T21:00:00+00:00", video_id: "vid1",
    etapa: "concluida", origem: "mente", fluxo, pode_cancelar: true }],
  em_producao: [{ run_id: "r2", titulo: "Marte vermelho", formato: "short", status: "running", fluxo: { ...fluxo, estado: "experimental" } }],
  prontos: [{ run_id: "r3", titulo: "Saturno", formato: "longo", fluxo, decisao: { id: "d1", estado: "pendente" } }],
  uso_semana: USO, ...extra,
});

function resposta(corpo: unknown, status = 200) {
  return new Response(JSON.stringify(corpo), { status, headers: { "Content-Type": "application/json" } });
}
function instalar(cenario: Record<string, (url: URL, init?: RequestInit) => unknown>) {
  const f = vi.fn<typeof fetch>(async (entrada, init) => {
    const url = new URL(String(entrada), "http://localhost");
    const chave = `${init?.method ?? "GET"} ${decodeURIComponent(url.pathname.replace(BASE, ""))}`;
    const t = cenario[chave];
    if (!t) throw new Error("rota não prevista: " + chave);
    const saida = await t(url, init);
    return saida instanceof Response ? saida : resposta(saida);
  });
  vi.stubGlobal("fetch", f);
  return f;
}

describe("aba Calendário da Mente", () => {
  it("mostra as três listas com fluxo, estado, formato e origem", async () => {
    instalar({ "GET /calendario": () => cal() });
    render(<MenteCalendario canal="UC1" />);
    const ag = await screen.findByRole("region", { name: "Agendados" });
    expect(within(ag).getByText("Eclipse em casa")).not.toBeNull();
    expect(within(ag).getByText(/Fluxo padrão/)).not.toBeNull();
    expect(within(ag).getByText("Aprovado")).not.toBeNull();
    expect(within(ag).getByText("Longo")).not.toBeNull();
    expect(within(ag).getByText("pela Mente")).not.toBeNull();
    expect(within(ag).getByText(/01\/12\/2026/)).not.toBeNull();
    const prod = screen.getByRole("region", { name: "Em produção" });
    expect(within(prod).getByText("Marte vermelho")).not.toBeNull();
    expect(within(prod).getByText("Em andamento")).not.toBeNull();
    const prontos = screen.getByRole("region", { name: "Prontos" });
    expect(within(prontos).getByText("Saturno")).not.toBeNull();
  });

  it("cancelar pede confirmação e só então chama a API", async () => {
    let cancelado = false;
    const f = instalar({
      "GET /calendario": () => (cancelado ? cal({ agendados: [] }) : cal()),
      "POST /calendario/r1/cancelar": () => { cancelado = true; return { run_id: "r1" }; },
    });
    const user = userEvent.setup();
    render(<MenteCalendario canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: /Cancelar agendamento de Eclipse/ }));
    expect(f.mock.calls.some(([u]) => String(u).includes("/cancelar"))).toBe(false);
    await user.click(screen.getByRole("button", { name: /Confirmar cancelamento/ }));
    expect(f.mock.calls.some(([u]) => String(u).endsWith("/calendario/r1/cancelar"))).toBe(true);
    expect(await screen.findByText("Nenhum vídeo agendado.")).not.toBeNull();
  });

  it("voltar na confirmação não cancela", async () => {
    const f = instalar({ "GET /calendario": () => cal() });
    const user = userEvent.setup();
    render(<MenteCalendario canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: /Cancelar agendamento de Eclipse/ }));
    await user.click(screen.getByRole("button", { name: "Voltar" }));
    expect(f.mock.calls.length).toBe(1);
    expect(screen.queryByRole("button", { name: /Confirmar cancelamento/ })).toBeNull();
  });

  it.each([
    ["reconectar", 409, /Reconecte o canal/],
    ["cota_youtube", 429, /cota do YouTube/],
  ])("erro %s aparece em pt-BR no item", async (code, status, texto) => {
    instalar({
      "GET /calendario": () => cal(),
      "POST /calendario/r1/cancelar": () => resposta({ error: { code, message: "x" } }, status),
    });
    const user = userEvent.setup();
    render(<MenteCalendario canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: /Cancelar agendamento de Eclipse/ }));
    await user.click(screen.getByRole("button", { name: /Confirmar cancelamento/ }));
    expect((await screen.findByRole("alert")).textContent).toMatch(texto);
  });

  it("sem pode_cancelar não oferece cancelamento", async () => {
    instalar({ "GET /calendario": () => cal({ agendados: [{ run_id: "r1", titulo: "X", formato: "longo", publicar_em: "2026-12-01T21:00:00+00:00",
      video_id: null, etapa: "enviando", origem: "criador", fluxo, pode_cancelar: false }] }) });
    render(<MenteCalendario canal="UC1" />);
    expect(await screen.findByText("pelo criador")).not.toBeNull();
    expect(screen.queryByRole("button", { name: /Cancelar agendamento/ })).toBeNull();
  });
});
