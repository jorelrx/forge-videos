import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ShortsRun } from "./shorts-run";
import { Queue } from "./queue";
import type { RunSummary } from "../lib/contracts";

function proposta(id: string, status = "proposta", short_run_id: string | null = null) {
  return {
    id, indice: 0, status, short_run_id,
    proposta: {
      gancho: `Gancho ${id}`, ideia: `Ideia ${id}`,
      trecho_base: { secao: "Prova", trecho: `Trecho ${id}` },
      fontes: [`livro/${id}`],
    },
  };
}

function lote(over: Record<string, unknown> = {}) {
  return {
    id: "l1", run_id: "run-1", status: "pronto", roteiro_sha256: "x", descartes: [],
    erro: null, criado_em: "2026-11-23T10:00:00+00:00", concluido_em: null,
    propostas: [proposta("p1"), proposta("p2")], desatualizado: false, ...over,
  };
}

function corpo(lotes: unknown[], elegivel = true) {
  return { elegivel, roteiro_sha256: "x", lotes };
}

type Resposta = { status?: number; body: unknown };

function stubApi(respostas: Record<string, Resposta | Resposta[]>) {
  const mock = vi.fn(async (url: string, init?: RequestInit) => {
    const chave = `${init?.method ?? "GET"} ${String(url).split("?")[0]}`;
    const r = respostas[chave];
    const atual = Array.isArray(r) ? (r.length > 1 ? r.shift()! : r[0]) : r;
    if (!atual) throw new Error(`sem stub para ${chave}`);
    const status = atual.status ?? 200;
    return { ok: status < 400, status, json: async () => atual.body };
  });
  vi.stubGlobal("fetch", mock);
  return mock;
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const GET = "GET /api/runs/run-1/shorts";
const POST_LOTES = "POST /api/runs/run-1/shorts/lotes";
const APROVAR = "POST /api/runs/run-1/shorts/propostas/aprovar";
const DESCARTAR = "POST /api/runs/run-1/shorts/propostas/descartar";

describe("ShortsRun", () => {
  it("mostra a seção só para run elegível", async () => {
    stubApi({ [GET]: { body: corpo([], false) } });
    const { container } = render(<ShortsRun runId="run-1" />);
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    await act(async () => {});
    expect(container.textContent).toBe("");
  });

  it("mostra a seção para run elegível", async () => {
    stubApi({ [GET]: { body: corpo([]) } });
    render(<ShortsRun runId="run-1" />);
    expect(await screen.findByRole("button", { name: "Gerar propostas" })).not.toBeNull();
  });

  it("gerar desabilita enquanto há lote gerando e recarrega a cada 5 s", async () => {
    const mock = stubApi({ [GET]: [{ body: corpo([lote({ status: "gerando", propostas: [] })]) }] });
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    render(<ShortsRun runId="run-1" />);
    const botao = await screen.findByRole("button", { name: "Gerando propostas…" });
    expect((botao as HTMLButtonElement).disabled).toBe(true);
    const antes = mock.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(5100); });
    expect(mock.mock.calls.length).toBeGreaterThan(antes);
  });

  it("com lotes existentes o rótulo vira Gerar outras propostas", async () => {
    stubApi({ [GET]: { body: corpo([lote()]) } });
    render(<ShortsRun runId="run-1" />);
    expect(await screen.findByRole("button", { name: "Gerar outras propostas" })).not.toBeNull();
  });

  it("produzir selecionados envia os ids marcados e recarrega", async () => {
    const mock = stubApi({
      [GET]: [{ body: corpo([lote()]) }, { body: corpo([lote({ propostas: [proposta("p1", "aprovada", "short-9"), proposta("p2")] })]) }],
      [APROVAR]: { body: { aprovadas: { p2: "short-9" } } },
    });
    render(<ShortsRun runId="run-1" />);
    fireEvent.click(await screen.findByLabelText("Selecionar Gancho p2"));
    fireEvent.click(screen.getByRole("button", { name: "Produzir selecionados" }));
    await waitFor(() => {
      const chamada = mock.mock.calls.find(([, init]) => init?.method === "POST");
      expect(JSON.parse(String(chamada![1]!.body))).toEqual({ proposta_ids: ["p2"] });
    });
    expect(await screen.findByRole("link", { name: /Abrir Short/ })).not.toBeNull();
  });

  it("lote desatualizado não tem checkbox e mostra a marca", async () => {
    stubApi({ [GET]: { body: corpo([lote({
      desatualizado: true,
      descartes: [{ indice: 3, codigo: "fonte_inexistente", motivo: "fonte fora da pesquisa: x" }],
    })]) } });
    render(<ShortsRun runId="run-1" />);
    expect(await screen.findByText("Desatualizado")).not.toBeNull();
    expect(screen.queryAllByRole("checkbox")).toHaveLength(0);
    expect(screen.getByText(/fonte fora da pesquisa: x/)).not.toBeNull();
  });

  it("proposta aprovada mostra link da run e abre pelo callback", async () => {
    stubApi({ [GET]: { body: corpo([lote({ propostas: [proposta("p1", "aprovada", "short-1")] })]) } });
    const abrir = vi.fn();
    render(<ShortsRun runId="run-1" onOpenRun={abrir} />);
    fireEvent.click(await screen.findByRole("link", { name: /Abrir Short/ }));
    expect(abrir).toHaveBeenCalledWith("short-1");
    expect(screen.queryAllByRole("checkbox")).toHaveLength(0);
  });

  it("descartar envia só a proposta e recarrega", async () => {
    const mock = stubApi({
      [GET]: { body: corpo([lote()]) },
      [DESCARTAR]: { body: corpo([lote({ propostas: [proposta("p1", "descartada"), proposta("p2")] })]) },
    });
    render(<ShortsRun runId="run-1" />);
    fireEvent.click((await screen.findAllByRole("button", { name: /Descartar/ }))[0]);
    await waitFor(() => {
      const chamada = mock.mock.calls.find(([url]) => String(url).includes("descartar"));
      expect(JSON.parse(String(chamada![1]!.body))).toEqual({ proposta_ids: ["p1"] });
    });
  });

  it("erro da API aparece sem apagar a seção", async () => {
    stubApi({
      [GET]: { body: corpo([lote()]) },
      [POST_LOTES]: { status: 409, body: { detail: { error: { code: "lote_em_andamento", message: "Já existe um lote em geração." } } } },
    });
    render(<ShortsRun runId="run-1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Gerar outras propostas" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Já existe um lote de propostas em geração");
    expect(screen.getByText("Gancho p1")).not.toBeNull();
  });

  it("lista o estado da run de cada Short produzido", async () => {
    stubApi({
      [GET]: { body: corpo([lote({ propostas: [proposta("p1", "aprovada", "short-1"), proposta("p2", "aprovada", "short-2")] })]) },
      "GET /api/runs/short-1": { body: { run: { id: "short-1", status: "running" } } },
      "GET /api/runs/short-2": { body: { run: { id: "short-2", status: "completed" } } },
    });
    render(<ShortsRun runId="run-1" />);
    expect(await screen.findByText("Em execução")).not.toBeNull();
    expect(screen.getByText("Concluído")).not.toBeNull();
  });

  it("traduz o código de erro conhecido para português", async () => {
    stubApi({
      [GET]: { body: corpo([lote()]) },
      [POST_LOTES]: { status: 409, body: { detail: { error: { code: "run_inelegivel_shorts", message: "raw" } } } },
    });
    render(<ShortsRun runId="run-1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Gerar outras propostas" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Só um vídeo longo concluído oferece propostas de Short.");
  });

  it("traduz a mensagem de validação do Pydantic", async () => {
    stubApi({
      [GET]: { body: corpo([lote()]) },
      [APROVAR]: { status: 422, body: { detail: [{ msg: "List should have at most 5 items after validation, not 6" }] } },
    });
    render(<ShortsRun runId="run-1" />);
    fireEvent.click(await screen.findByLabelText("Selecionar Gancho p1"));
    fireEvent.click(screen.getByRole("button", { name: "Produzir selecionados" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Escolha no máximo 5 propostas por vez.");
  });

  it("não deixa marcar mais de 5 propostas", async () => {
    const muitas = ["a", "b", "c", "d", "e", "f"].map((id) => proposta(id));
    stubApi({ [GET]: { body: corpo([lote({ propostas: muitas })]) } });
    render(<ShortsRun runId="run-1" />);
    for (const id of ["a", "b", "c", "d", "e"]) fireEvent.click(await screen.findByLabelText(`Selecionar Gancho ${id}`));
    expect((screen.getByLabelText("Selecionar Gancho f") as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByLabelText("Selecionar Gancho a") as HTMLInputElement).disabled).toBe(false);
    expect(screen.getByText(/Máximo de 5 propostas por vez/)).not.toBeNull();
  });

  it("mostra o erro quando a primeira consulta falha", async () => {
    stubApi({ [GET]: { status: 500, body: { detail: { error: { code: "boom", message: "API caiu" } } } } });
    render(<ShortsRun runId="run-1" />);
    expect((await screen.findByRole("alert")).textContent).toBe("API caiu");
    expect(screen.getByRole("button", { name: "Tentar de novo" })).not.toBeNull();
  });
});

describe("polling dos Shorts produzidos", () => {
  const comShort = () => corpo([lote({ propostas: [proposta("p1", "aprovada", "short-1")] })]);
  const RUN_SHORT = "GET /api/runs/short-1";
  const contar = (mock: ReturnType<typeof stubApi>) =>
    mock.mock.calls.filter(([url]) => String(url).includes("/api/runs/short-1")).length;

  it("para de consultar depois de 3 falhas seguidas", async () => {
    const mock = stubApi({
      [GET]: { body: comShort() },
      [RUN_SHORT]: { status: 404, body: { detail: { error: { code: "run_not_found", message: "sumiu" } } } },
    });
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    render(<ShortsRun runId="run-1" />);
    await screen.findByText("Gancho p1");
    for (let i = 0; i < 6; i++) await act(async () => { await vi.advanceTimersByTimeAsync(5100); });
    expect(contar(mock)).toBe(3);
  });

  it.each(["paused", "interrupted"])("Short em %s não entra em polling", async (status) => {
    const mock = stubApi({
      [GET]: { body: comShort() },
      [RUN_SHORT]: { body: { run: { id: "short-1", status } } },
    });
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    render(<ShortsRun runId="run-1" />);
    await screen.findByText("Gancho p1");
    for (let i = 0; i < 3; i++) await act(async () => { await vi.advanceTimersByTimeAsync(5100); });
    expect(contar(mock)).toBe(1);
  });

  it("resposta que chega depois do unmount não dispara novas consultas", async () => {
    let liberar!: () => void;
    const porta = new Promise<void>((resolve) => { liberar = resolve; });
    const mock = vi.fn(async (url: string) => {
      if (String(url).includes("/api/runs/short-1")) {
        return { ok: true, status: 200, json: async () => ({ run: { id: "short-1", status: "completed" } }) };
      }
      await porta;
      return { ok: true, status: 200, json: async () => comShort() };
    });
    vi.stubGlobal("fetch", mock);
    const { unmount } = render(<ShortsRun runId="run-1" />);
    await waitFor(() => expect(mock).toHaveBeenCalledTimes(1));
    unmount();
    await act(async () => { liberar(); await porta; });
    expect(contar(mock)).toBe(0);
  });

  it("troca de runId durante a ação não deixa o recarregamento antigo sobrescrever a run nova", async () => {
    let liberar!: () => void;
    const porta = new Promise<void>((resolve) => { liberar = resolve; });
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      const u = String(url);
      let corpoResp: unknown;
      if (init?.method === "POST") {
        await porta;
        corpoResp = corpo([]);
      } else if (u.endsWith("/api/runs/run-1/shorts")) {
        corpoResp = corpo([lote({ propostas: [proposta("velha")] })]);
      } else {
        corpoResp = corpo([lote({ propostas: [proposta("nova")] })]);
      }
      return { ok: true, status: 200, json: async () => corpoResp };
    }));
    const { rerender } = render(<ShortsRun runId="run-1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Gerar outras propostas" }));
    rerender(<ShortsRun runId="run-2" />);
    expect(await screen.findByText("Gancho nova")).not.toBeNull();
    await act(async () => { liberar(); await porta; });
    await act(async () => {});
    expect(screen.queryByText("Gancho velha")).toBeNull();
    expect(screen.getByText("Gancho nova")).not.toBeNull();
  });

  it("troca de runId durante a ação libera os botões da run nova", async () => {
    let liberar!: () => void;
    const porta = new Promise<void>((resolve) => { liberar = resolve; });
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === "POST") await porta;
      const corpoResp = corpo([lote({ propostas: [proposta(String(url).includes("run-2") ? "nova" : "velha")] })]);
      return { ok: true, status: 200, json: async () => corpoResp };
    }));
    const { rerender } = render(<ShortsRun runId="run-1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Gerar outras propostas" }));
    rerender(<ShortsRun runId="run-2" />);
    await screen.findByText("Gancho nova");
    const botao = screen.getByRole("button", { name: "Gerar outras propostas" }) as HTMLButtonElement;
    expect(botao.disabled).toBe(false);
    await act(async () => { liberar(); await porta; });
  });

  it("para o polling depois de 3 falhas da consulta dos lotes e deixa tentar de novo", async () => {
    let falhar = false;
    const mock = vi.fn(async () => {
      if (falhar) return { ok: false, status: 500, json: async () => ({ detail: { error: { code: "boom", message: "API caiu" } } }) };
      return { ok: true, status: 200, json: async () => corpo([lote({ status: "gerando", propostas: [] })]) };
    });
    vi.stubGlobal("fetch", mock);
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    render(<ShortsRun runId="run-1" />);
    await screen.findByText("Gerando…");
    falhar = true;
    for (let i = 0; i < 6; i++) await act(async () => { await vi.advanceTimersByTimeAsync(5100); });
    expect(mock).toHaveBeenCalledTimes(4);
    expect(screen.getByRole("alert").textContent).toBe("API caiu");
    falhar = false;
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Tentar de novo" })); });
    expect(screen.queryByRole("alert")).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(5100); });
    expect(mock.mock.calls.length).toBeGreaterThan(5);
  });

  it("troca de runId descarta a resposta da run anterior", async () => {
    let liberar!: () => void;
    const porta = new Promise<void>((resolve) => { liberar = resolve; });
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      const u = String(url);
      if (u.endsWith("/api/runs/run-1/shorts")) {
        await porta;
        return { ok: true, status: 200, json: async () => corpo([lote({ propostas: [proposta("velha")] })]) };
      }
      return { ok: true, status: 200, json: async () => corpo([lote({ propostas: [proposta("nova")] })]) };
    }));
    const { rerender } = render(<ShortsRun runId="run-1" />);
    rerender(<ShortsRun runId="run-2" />);
    expect(await screen.findByText("Gancho nova")).not.toBeNull();
    await act(async () => { liberar(); await porta; });
    expect(screen.queryByText("Gancho velha")).toBeNull();
    expect(screen.getByText("Gancho nova")).not.toBeNull();
  });
});

describe("origem do derivado", () => {
  it("fila mostra origem do derivado", () => {
    const derivado = {
      video: { tema: "Short A" },
      run: { id: "r1", status: "queued", config_snapshot: { formato: "short", origem_tema: "O tédio" } },
      progress: 0,
    } as unknown as RunSummary;
    render(<Queue runs={[derivado]} />);
    expect(screen.getByText("Short")).not.toBeNull();
    expect(screen.getByText("do vídeo: O tédio")).not.toBeNull();
  });
});
