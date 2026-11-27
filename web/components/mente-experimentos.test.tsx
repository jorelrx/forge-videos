import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MenteExperimentos } from "./mente-experimentos";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const BASE = "/api/canais/UC1/mente";

const bloco = (extra: object = {}) => ({ amostra: 4, mediana: 1600, mediana_canal: 1000, razao: 1.6, pct_mediana: 42.3, ...extra });
const vazio = { amostra: null, mediana: null, mediana_canal: null, razao: null, pct_mediana: null };

const versao = (extra: object = {}) => ({
  fluxo_id: "padrao", versao: "aaaaaaaaaaaa", nome: "Fluxo padrão", descricao: "d", instrucoes: "i", estado: "experimental",
  origem: "embutido", raciocinio: null, licoes: [], base_fluxo_id: null, decidido_por: null, decidido_em: null, motivo: null,
  atual: true, runs: [], placar: [], atualizado_em: "2026-11-27T09:00:00+00:00", ...extra,
});

function resposta(corpo: unknown, status = 200) {
  return new Response(JSON.stringify(corpo), { status, headers: { "Content-Type": "application/json" } });
}

type Tratador = (url: URL, init?: RequestInit) => unknown;
function instalar(cenario: Record<string, Tratador>) {
  const f = vi.fn<typeof fetch>(async (entrada, init) => {
    const url = new URL(String(entrada), "http://localhost");
    const chave = `${init?.method ?? "GET"} ${decodeURIComponent(url.pathname.replace(BASE, ""))}`;
    const t = cenario[chave];
    if (!t) throw new Error("rota não prevista: " + chave);
    const saida = t(url, init);
    return saida instanceof Response ? saida : resposta(saida);
  });
  vi.stubGlobal("fetch", f);
  return f;
}

const lista = (versoes: object[]) => ({ versoes, atualizado_em: "2026-11-27T09:00:00+00:00" });

describe("aba Experimentos da Mente", () => {
  it("mostra versões com estado, origem e versão anterior", async () => {
    instalar({ "GET /experimentos": () => lista([
      versao({ atual: false, versao: "bbbbbbbbbbbb", estado: "rebaixado", origem: "criador" }),
      versao({ estado: "aprovado", origem: "embutido" }),
    ]) });
    render(<MenteExperimentos canal="UC1" />);
    expect(await screen.findByText("aaaaaaaaaaaa")).not.toBeNull();
    expect(screen.getByText("Aprovado", { selector: ".badge" })).not.toBeNull();
    expect(screen.getByText("Rebaixado", { selector: ".badge" })).not.toBeNull();
    expect(screen.getByText("Embutido")).not.toBeNull();
    expect(screen.getByText("Criador")).not.toBeNull();
    expect(screen.getByText("versão anterior")).not.toBeNull();
  });

  it("origem Mente mostra raciocínio, lições e fluxo base", async () => {
    instalar({ "GET /experimentos": () => lista([
      versao({ origem: "mente", raciocinio: "Gancho com pergunta retém mais.", licoes: [3, 7], base_fluxo_id: "padrao" }),
    ]) });
    render(<MenteExperimentos canal="UC1" />);
    expect(await screen.findByText("Gancho com pergunta retém mais.")).not.toBeNull();
    expect(screen.getByText(/Lições citadas: 3, 7/)).not.toBeNull();
    expect(screen.getByText(/Fluxo base: padrao/)).not.toBeNull();
  });

  it("formata a razão com vírgula e mostra runs com links", async () => {
    instalar({ "GET /experimentos": () => lista([versao({
      runs: [{ run_id: "r1", formato: "longo", status: "completed", video_id: "vid12345678" }],
      placar: [{ fluxo_id: "padrao", versao: "aaaaaaaaaaaa", formato: "longo", videos: ["vid12345678"],
        d7: bloco(), d28: bloco({ razao: 0.8, pct_mediana: 38 }), confianca_maxima: "media" }],
    })]) });
    render(<MenteExperimentos canal="UC1" />);
    expect(await screen.findByText("1,6× a mediana")).not.toBeNull();
    expect(screen.getByText("0,8× a mediana")).not.toBeNull();
    expect(screen.getByText("% assistido: 42,3%")).not.toBeNull();
    expect(screen.getByText("% assistido: 38,0%")).not.toBeNull();
    expect(screen.getByText("Confiança média")).not.toBeNull();
    const run = screen.getByRole("link", { name: "r1" });
    expect(run.getAttribute("href")).toBe("/canais/UC1/producao#/producao?run=r1");
    expect(screen.getByRole("link", { name: "Vídeo" }).getAttribute("href")).toBe("https://youtu.be/vid12345678");
  });

  it("sem base de comparação mostra o texto", async () => {
    instalar({ "GET /experimentos": () => lista([versao({
      placar: [{ fluxo_id: "padrao", versao: "aaaaaaaaaaaa", formato: "short", videos: ["v"],
        d7: vazio, d28: vazio, confianca_maxima: "baixa" }],
    })]) });
    render(<MenteExperimentos canal="UC1" />);
    expect((await screen.findAllByText("sem base de comparação (menos de 3 vídeos no formato)")).length).toBe(2);
  });

  it("Rebaixar sem motivo não envia", async () => {
    const user = userEvent.setup();
    const f = instalar({ "GET /experimentos": () => lista([versao({ estado: "aprovado" })]) });
    render(<MenteExperimentos canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: "Rebaixar" }));
    await user.click(screen.getByRole("button", { name: "Confirmar rebaixamento" }));
    expect(f.mock.calls.some(([, i]) => i?.method === "POST")).toBe(false);
    expect(screen.getByText("Explique o motivo do rebaixamento.")).not.toBeNull();
  });

  it("Rebaixar com motivo envia e recarrega", async () => {
    const user = userEvent.setup();
    let estado = "aprovado";
    const f = instalar({
      "GET /experimentos": () => lista([versao({ estado })]),
      "POST /experimentos/padrao/aaaaaaaaaaaa/rebaixar": (_u, init) => {
        expect(JSON.parse(String(init?.body))).toEqual({ motivo: "piorou" });
        estado = "rebaixado";
        return versao({ estado });
      },
    });
    render(<MenteExperimentos canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: "Rebaixar" }));
    await user.type(screen.getByLabelText("Motivo do rebaixamento"), "piorou");
    await user.click(screen.getByRole("button", { name: "Confirmar rebaixamento" }));
    expect(await screen.findByText("Rebaixado", { selector: ".badge" })).not.toBeNull();
    expect(f.mock.calls.filter(([, i]) => i?.method === "POST").length).toBe(1);
  });

  it("Aprovar envia POST e re-renderiza como Aprovado", async () => {
    const user = userEvent.setup();
    let estado = "experimental";
    instalar({
      "GET /experimentos": () => lista([versao({ estado })]),
      "POST /experimentos/padrao/aaaaaaaaaaaa/aprovar": () => { estado = "aprovado"; return versao({ estado }); },
    });
    render(<MenteExperimentos canal="UC1" />);
    expect(screen.queryByRole("button", { name: "Rebaixar" })).toBeNull();
    await user.click(await screen.findByRole("button", { name: "Aprovar" }));
    expect(await screen.findByText("Aprovado", { selector: ".badge" })).not.toBeNull();
    expect(screen.queryByRole("button", { name: "Aprovar" })).toBeNull();
  });

  it("409 de transição mostra a mensagem do servidor", async () => {
    const user = userEvent.setup();
    instalar({
      "GET /experimentos": () => lista([versao()]),
      "POST /experimentos/padrao/aaaaaaaaaaaa/aprovar": () =>
        resposta({ error: { code: "transicao_invalida", message: "Versão já decidida." } }, 409),
    });
    render(<MenteExperimentos canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: "Aprovar" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Versão já decidida.");
  });

  it("Atualizar números mostra gravadas, pendentes e recarrega", async () => {
    const user = userEvent.setup();
    const f = instalar({
      "GET /experimentos": () => lista([versao()]),
      "POST /experimentos/atualizar": () => ({ lidas: 5, gravadas: 3, pendentes: 2, unidades: 4 }),
    });
    render(<MenteExperimentos canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: "Atualizar números" }));
    expect(await screen.findByText(/3 gravadas/)).not.toBeNull();
    expect(screen.getByText(/2 pendentes/)).not.toBeNull();
    expect(f.mock.calls.filter(([, i]) => !i?.method || i.method === "GET").length).toBe(2);
    expect(screen.getByText(/Atualizado em/)).not.toBeNull();
  });

  it("erro de carga mostra alerta com tentar novamente", async () => {
    instalar({ "GET /experimentos": () => resposta({ error: { code: "x", message: "falhou" } }, 500) });
    render(<MenteExperimentos canal="UC1" />);
    const alerta = await screen.findByRole("alert");
    expect(within(alerta).getByRole("button", { name: "Tentar novamente" })).not.toBeNull();
  });
});
