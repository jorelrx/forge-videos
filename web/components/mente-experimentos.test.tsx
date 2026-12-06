import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AcoesMenteContext } from "./mente-acoes";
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
    const saida = await t(url, init);
    return saida instanceof Response ? saida : resposta(saida);
  });
  vi.stubGlobal("fetch", f);
  return f;
}

const lista = (versoes: object[]) => ({ versoes, atualizado_em: "2026-11-27T09:00:00+00:00" });

describe("aba Experimentos da Mente", () => {
  it("liga à análise completa na tela Fluxos", async () => {
    instalar({ "GET /experimentos": () => lista([versao()]) });
    render(<MenteExperimentos canal="UC1" />);
    const link = await screen.findByRole("link", { name: "Ver análise completa" });
    expect(link.getAttribute("href")).toBe("/canais/UC1/fluxos");
  });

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
      runs: [{ run_id: "r1", formato: "longo", status: "completed", video_id: "vid12345678", titulo: "Eclipse" }],
      placar: [{ fluxo_id: "padrao", versao: "aaaaaaaaaaaa", formato: "longo", videos: ["vid12345678"],
        d7: bloco(), d28: bloco({ razao: 0.8, pct_mediana: 38 }), confianca_maxima: "media" }],
    })]) });
    render(<MenteExperimentos canal="UC1" />);
    expect(await screen.findByText("1,6× a mediana")).not.toBeNull();
    expect(screen.getByText("0,8× a mediana")).not.toBeNull();
    expect(screen.getByText("% assistido: 42,3%")).not.toBeNull();
    expect(screen.getByText("% assistido: 38,0%")).not.toBeNull();
    expect(screen.getByText("Confiança média")).not.toBeNull();
    const run = screen.getByRole("link", { name: "Execução" });
    expect(run.getAttribute("href")).toBe("/canais/UC1/producao#/producao?run=r1");
    expect(screen.getByRole("link", { name: "Vídeo" }).getAttribute("href")).toBe("https://youtu.be/vid12345678");
  });

  it("sem base de comparação mostra o texto", async () => {
    instalar({ "GET /experimentos": () => lista([versao({
      placar: [{ fluxo_id: "padrao", versao: "aaaaaaaaaaaa", formato: "short", videos: ["v"],
        d7: bloco({ razao: null, amostra: 2 }), d28: bloco({ razao: null, amostra: 1 }), confianca_maxima: "baixa" }],
    })]) });
    render(<MenteExperimentos canal="UC1" />);
    expect((await screen.findAllByText("sem base de comparação (menos de 3 vídeos no formato)")).length).toBe(2);
  });

  it("Rebaixar sem motivo não envia", async () => {
    const user = userEvent.setup();
    const f = instalar({ "GET /experimentos": () => lista([versao({ estado: "aprovado" })]) });
    render(<MenteExperimentos canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: /^Rebaixar / }));
    await user.click(screen.getByRole("button", { name: /^Confirmar rebaixamento/ }));
    expect(f.mock.calls.some(([, i]) => i?.method === "POST")).toBe(false);
    expect(screen.getByRole("alert").textContent).toBe("Explique o motivo do rebaixamento.");
    expect(screen.getByLabelText("Motivo do rebaixamento").getAttribute("aria-invalid")).toBe("true");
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
    await user.click(await screen.findByRole("button", { name: /^Rebaixar / }));
    await user.type(screen.getByLabelText("Motivo do rebaixamento"), "piorou");
    await user.click(screen.getByRole("button", { name: /^Confirmar rebaixamento/ }));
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
    expect(screen.queryByRole("button", { name: /^Rebaixar / })).toBeNull();
    await user.click(await screen.findByRole("button", { name: /^Aprovar / }));
    expect(await screen.findByText("Aprovado", { selector: ".badge" })).not.toBeNull();
    expect(screen.queryByRole("button", { name: /^Aprovar / })).toBeNull();
  });

  it("409 de transição mostra a mensagem do servidor", async () => {
    const user = userEvent.setup();
    const f = instalar({
      "GET /experimentos": () => lista([versao()]),
      "POST /experimentos/padrao/aaaaaaaaaaaa/aprovar": () =>
        resposta({ error: { code: "transicao_invalida", message: "Versão já decidida." } }, 409),
    });
    render(<MenteExperimentos canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: /^Aprovar / }));
    const alerta = await screen.findByRole("alert");
    expect(alerta.textContent).toContain("Versão já decidida.");
    // O erro fica no cartão da versão, e a lista foi relida.
    expect(alerta.closest("li")).not.toBeNull();
    expect(f.mock.calls.filter(([, i]) => !i?.method || i.method === "GET").length).toBe(2);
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

  it("mostra resultado mesmo com 0 gravadas", async () => {
    const user = userEvent.setup();
    instalar({
      "GET /experimentos": () => lista([versao()]),
      "POST /experimentos/atualizar": () => ({ lidas: 0, gravadas: 0, pendentes: 5, unidades: 0 }),
    });
    render(<MenteExperimentos canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: "Atualizar números" }));
    expect(await screen.findByText("0 gravadas, 5 pendentes")).not.toBeNull();
  });

  it("falha 500 com corpo de texto mostra erro legível e botão ocupado enquanto roda", async () => {
    const user = userEvent.setup();
    let soltar: (r: Response) => void = () => {};
    instalar({
      "GET /experimentos": () => lista([versao()]),
      "POST /experimentos/atualizar": () => new Promise<Response>((res) => { soltar = res; }) as unknown as Response,
    });
    render(<MenteExperimentos canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: "Atualizar números" }));
    const ocupado = await screen.findByRole("button", { name: "Atualizando…" });
    expect((ocupado as HTMLButtonElement).disabled).toBe(true);
    soltar(new Response("Internal Server Error", { status: 500 }));
    expect((await screen.findByRole("alert")).textContent).toBe("Falha ao atualizar os números (HTTP 500). Tente de novo.");
    expect(screen.getByRole("button", { name: "Atualizar números" })).not.toBeNull();
  });

  it("erro de rede também mostra mensagem", async () => {
    const user = userEvent.setup();
    instalar({
      "GET /experimentos": () => lista([versao()]),
      "POST /experimentos/atualizar": () => { throw new TypeError("fetch failed"); },
    });
    render(<MenteExperimentos canal="UC1" />);
    await user.click(await screen.findByRole("button", { name: "Atualizar números" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Falha ao atualizar os números. Tente de novo.");
  });

  it("janela sem medição, com amostra e sem razão, e status da run em português", async () => {
    instalar({ "GET /experimentos": () => lista([versao({
      runs: [{ run_id: "r1", formato: "longo", status: "failed", video_id: null }],
      placar: [{ fluxo_id: "padrao", versao: "aaaaaaaaaaaa", formato: "longo", videos: ["v"],
        d7: bloco({ razao: null, amostra: 2, pct_mediana: null }), d28: vazio, confianca_maxima: "baixa" }],
    })]) });
    render(<MenteExperimentos canal="UC1" />);
    expect(await screen.findByText("sem base de comparação (menos de 3 vídeos no formato)")).not.toBeNull();
    expect(screen.getByText("ainda sem medição")).not.toBeNull();
    expect(screen.getByText("amostra: 2")).not.toBeNull();
    expect(screen.getByText(/Falhou/)).not.toBeNull();
  });

  it("erro de carga mostra alerta com tentar novamente", async () => {
    instalar({ "GET /experimentos": () => resposta({ error: { code: "x", message: "falhou" } }, 500) });
    render(<MenteExperimentos canal="UC1" />);
    const alerta = await screen.findByRole("alert");
    expect(within(alerta).getByRole("button", { name: "Tentar novamente" })).not.toBeNull();
  });

  it("execuções num details fechado com títulos, sem UUID, e Por que só da Mente", async () => {
    const uuid = (n: number) => `${String(n).padStart(8, "0")}-aaaa-bbbb-cccc-dddddddddddd`;
    const runs = Array.from({ length: 17 }, (_, i) => ({
      run_id: uuid(i), formato: "longo", status: "completed", video_id: null,
      titulo: i === 0 ? null : `Vídeo ${i}`, da_mente: i === 1, criado_em: i === 2 ? "2026-11-26T09:00:00+00:00" : null,
    }));
    instalar({ "GET /experimentos": () => lista([versao({
      runs, placar: [{ fluxo_id: "padrao", versao: "aaaaaaaaaaaa", formato: "longo", videos: [], d7: bloco({ razao: 3.6 }), d28: vazio, confianca_maxima: "baixa" }],
    })]) });
    const onPorque = vi.fn();
    const { container } = render(<AcoesMenteContext.Provider value={{ onPorque, onPerguntar: () => {} }}><MenteExperimentos canal="UC1" /></AcoesMenteContext.Provider>);
    const resumo = await screen.findByText("Ver 17 execuções");
    expect((resumo.parentElement as HTMLDetailsElement).open).toBe(false);
    expect(screen.getByText("Vídeo 5")).not.toBeNull();
    expect(screen.getByText("Execução sem título")).not.toBeNull();
    expect(container.textContent).not.toMatch(/[0-9a-f]{8}-[0-9a-f]{4}/);
    expect(container.querySelectorAll(".mente-exp-runs time")).toHaveLength(1);
    expect(container.querySelector(".mente-exp-runs time")?.getAttribute("datetime")).toBe("2026-11-26T09:00:00+00:00");
    const botoes = screen.getAllByRole("button", { name: "Por que este vídeo" });
    expect(botoes).toHaveLength(1);
    await userEvent.setup().click(botoes[0]);
    expect(onPorque).toHaveBeenCalledWith(uuid(1), botoes[0]);
    const barra = container.querySelector(".mente-exp-barra > span") as HTMLElement;
    expect(barra.style.width).toBe("100%");
  });
});
