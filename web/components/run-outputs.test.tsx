import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { RunOutputs } from "./run-outputs";
import { ApiError } from "../lib/api";
import type { RunView } from "../lib/contracts";

function artifact(overrides: Record<string, unknown>) {
  return {
    id: "artifact-1", run_id: "run-1", stage_run_id: "stage-1", work_item_id: null,
    kind: "roteiro", relative_path: "video/roteiro.json", mime_type: "application/json",
    size_bytes: 100, sha256: "a".repeat(64), metadata: {}, is_current: true,
    created_at: "2026-10-01T00:00:00Z", ...overrides,
  };
}

function makeRun(overrides: Record<string, unknown> = {}) {
  return {
    run: { id: "run-1", status: "running" },
    video: { id: "video-1", tema: "Tema do vídeo", tese: null },
    progress: 0.5,
    current_stage: "audio",
    artifacts: [],
    stages: {},
    ...overrides,
  } as unknown as RunView;
}

describe("RunOutputs", () => {
  it("separa referências do texto falado no roteiro", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true,
      text: async () => JSON.stringify({
        tese: "A tese",
        fontes: [{ path: "8.f2", titulo: "Obra", autor: "Cohen" }],
        secoes: [{ nome: "Prova", conteudo: "Cohen argumenta. [8.f2]", blocos: [] }],
      }),
    }));
    render(<RunOutputs run={makeRun({ artifacts: [artifact({})] })} />);

    expect(await screen.findByText("Cohen argumenta.")).not.toBeNull();
    expect(screen.queryByText("Cohen argumenta. [8.f2]")).toBeNull();
    fireEvent.click(screen.getByText(/Referências/));
    expect(screen.getByText("8.f2")).not.toBeNull();
    expect(screen.getByText("Cohen · Obra")).not.toBeNull();
  });

  it("preserva aba, seleção e elemento de áudio durante atualização incremental", async () => {
    const audioArtifact = artifact({
      id: "audio-1", work_item_id: "work-b001", kind: "audio.wav",
      relative_path: "video/audio/b001.wav", mime_type: "audio/wav",
    });
    const item = {
      id: "work-b001", stage_run_id: "audio-stage", item_key: "b001", status: "succeeded",
      input: { texto: "Fala limpa.", secao: "Gancho" }, input_hash: "b".repeat(64),
      attempts: 1, duration_ms: 1000, failure_code: null, failure_message: null,
    };
    const initial = makeRun({
      artifacts: [audioArtifact],
      stages: { audio: { stage_run: { status: "running" }, items: [item], metrics: {} } },
    });
    const view = render(<RunOutputs run={initial} />);
    fireEvent.click(screen.getByRole("tab", { name: /Áudios/ }));
    expect(await screen.findByText("Fala limpa.")).not.toBeNull();
    const player = view.container.querySelector("audio");
    expect(player).not.toBeNull();

    view.rerender(<RunOutputs run={makeRun({
      artifacts: [{ ...audioArtifact }],
      stages: { audio: { stage_run: { status: "running" }, items: [{ ...item, duration_ms: 1800 }], metrics: {} } },
    })} />);

    await waitFor(() => expect(screen.getByRole("tab", { name: /Áudios/ }).getAttribute("aria-selected")).toBe("true"));
    expect(view.container.querySelector("audio")).toBe(player);
    expect(screen.getByRole("button", { name: /b001/ }).getAttribute("aria-pressed")).toBe("true");
  });

  it("mostra a tentativa e o tempo de geração do áudio", async () => {
    const item = {
      id: "work-b001", stage_run_id: "audio-stage", item_key: "b001", status: "succeeded",
      input: { texto: "Fala limpa.", secao: "Gancho" }, input_hash: "b".repeat(64),
      attempts: 1, duration_ms: 12400, failure_code: null, failure_message: null,
    };
    const audio = (metadata: Record<string, unknown>) => artifact({
      id: "audio-1", work_item_id: "work-b001", kind: "audio.wav",
      relative_path: "video/audio/b001.wav", mime_type: "audio/wav", metadata,
    });
    const stages = { audio: { stage_run: { status: "running" }, items: [item], metrics: {} } };
    const view = render(<RunOutputs run={makeRun({
      artifacts: [audio({ seed: 1042, tentativa: 2, backend: "vulkan", geracao_ms: 12400 })], stages,
    })} />);
    fireEvent.click(screen.getByRole("tab", { name: /Áudios/ }));

    expect(await screen.findByText("Tentativa 2 · semente 1042 · GPU · gerado em 12,4 s")).not.toBeNull();

    view.rerender(<RunOutputs run={makeRun({
      artifacts: [audio({ seed: 42, tentativa: 4, backend: "cpu", geracao_ms: 65000 })], stages,
    })} />);
    expect(screen.getByText("Tentativa 4 · semente 42 · CPU · gerado em 1 min 05 s")).not.toBeNull();

    view.rerender(<RunOutputs run={makeRun({ artifacts: [audio({ seed: 42 })], stages })} />);
    expect(view.container.querySelector(".audio-generation")).toBeNull();
  });

  it("mostra aguardando e erro de prévia sem criar artefatos", async () => {
    const run = makeRun({
      run: { id: "run-1", status: "failed" },
      stages: { imagens: { stage_run: { status: "pending" }, items: [], metrics: {} } },
    });
    const view = render(<RunOutputs run={run} />);
    fireEvent.click(screen.getByRole("tab", { name: /Imagens/ }));
    expect(screen.getByText("Imagens aguardando")).not.toBeNull();

    const imageArtifact = artifact({
      id: "image-1", kind: "image.png", relative_path: "video/images/i001.png",
      mime_type: "image/png",
    });
    view.rerender(<RunOutputs run={makeRun({ artifacts: [imageArtifact] })} />);
    fireEvent.click(screen.getByRole("tab", { name: /Imagens/ }));
    fireEvent.error(view.container.querySelector("img")!);
    expect(screen.getByText("Imagem indisponível")).not.toBeNull();
  });
  it("mostra o vídeo final de um Short em 9:16", () => {
    const mp4 = artifact({
      id: "video-1", kind: "video.mp4", relative_path: "video/final.mp4", mime_type: "video/mp4",
    });
    const view = render(<RunOutputs run={makeRun({
      run: { id: "run-1", status: "approved", config_snapshot: { formato: "short" } },
      artifacts: [mp4],
    })} />);
    fireEvent.click(screen.getByRole("tab", { name: /Vídeo/ }));
    expect(view.container.querySelector(".video-output")?.getAttribute("data-formato")).toBe("short");

    view.unmount();
    const longo = render(<RunOutputs run={makeRun({ artifacts: [mp4] })} />);
    fireEvent.click(screen.getByRole("tab", { name: /Vídeo/ }));
    expect(longo.container.querySelector(".video-output")?.getAttribute("data-formato")).toBeNull();
  });
});

describe("RunOutputs aba Chamadas", () => {
  it("abre a lista de chamadas", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, text: async () => "[]", json: async () => [] }));
    render(<RunOutputs run={makeRun()} />);
    fireEvent.click(screen.getByRole("tab", { name: "Chamadas" }));
    expect(await screen.findByText("Nenhuma chamada ao modelo registrada nesta execução.")).not.toBeNull();
  });
});

function imageRun(status: string, extra: Record<string, unknown> = {}) {
  const keys = ["b01", "b02", "b03"];
  const items = keys.map((key) => ({
    id: `work-${key}`, stage_run_id: "img-stage", item_key: key, status: "succeeded",
    input: { prompt: `plano ${key}` }, input_hash: "c".repeat(64),
    attempts: 1, duration_ms: 1000, failure_code: null, failure_message: null,
  }));
  const artifacts = keys.map((key) => artifact({
    id: `img-${key}`, work_item_id: `work-${key}`, kind: "image.png",
    relative_path: `video/images/${key}.png`, mime_type: "image/png",
    metadata: { prompt: `efetivo ${key}`, seed: 7 },
  }));
  return makeRun({
    run: { id: "run-1", status, config_snapshot: {} },
    artifacts,
    stages: {
      plano_midia: { stage_run: { status: "succeeded" }, items: [], metrics: {} },
      imagens: { stage_run: { status: "succeeded" }, items, metrics: {} },
    },
    ...extra,
  });
}

describe("RunOutputs edição", () => {
  // Run longa concluída monta o painel de Shorts, que lê lotes da API.
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true, status: 200, json: async () => ({ lotes: [] }), text: async () => JSON.stringify({ lotes: [] }),
    }));
  });
  afterEach(() => { vi.unstubAllGlobals(); });

  it("refazer duas imagens envia um pedido com os dois beats", async () => {
    const onEditar = vi.fn().mockResolvedValue(undefined);
    render(<RunOutputs run={imageRun("completed")} onEditar={onEditar} />);
    fireEvent.click(screen.getByRole("tab", { name: /Imagens/ }));

    fireEvent.click(screen.getByRole("button", { name: /b01/ }));
    fireEvent.click(screen.getByRole("button", { name: "Refazer" }));
    fireEvent.click(screen.getByRole("button", { name: /b03/ }));
    fireEvent.click(screen.getByRole("button", { name: "Refazer" }));

    expect(screen.getByText("2 imagens para refazer")).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Aplicar" }));

    await waitFor(() => expect(onEditar).toHaveBeenCalledTimes(1));
    expect(onEditar).toHaveBeenCalledWith({ beats: [{ id: "b01", prompt: null }, { id: "b03", prompt: null }] });
    await waitFor(() => expect(screen.queryByText(/para refazer/)).toBeNull());
  });

  it("editar prompt envia o texto novo", async () => {
    const onEditar = vi.fn().mockResolvedValue(undefined);
    render(<RunOutputs run={imageRun("paused")} onEditar={onEditar} />);
    fireEvent.click(screen.getByRole("tab", { name: /Imagens/ }));
    fireEvent.click(screen.getByRole("button", { name: /b02/ }));
    fireEvent.click(screen.getByRole("button", { name: "Editar prompt" }));

    const campo = screen.getByLabelText("Prompt da imagem b02") as HTMLTextAreaElement;
    expect(campo.value).toBe("efetivo b02");
    fireEvent.change(campo, { target: { value: "   " } });
    expect((screen.getByRole("button", { name: "Adicionar à lista" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(campo, { target: { value: "novo" } });
    fireEvent.click(screen.getByRole("button", { name: "Adicionar à lista" }));

    expect(screen.getByText("1 imagem para refazer")).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Aplicar" }));
    await waitFor(() => expect(onEditar).toHaveBeenCalledWith({ beats: [{ id: "b02", prompt: "novo" }] }));
  });

  it("a mesma imagem escolhida duas vezes fica com a última escolha", async () => {
    const onEditar = vi.fn().mockResolvedValue(undefined);
    render(<RunOutputs run={imageRun("completed")} onEditar={onEditar} />);
    fireEvent.click(screen.getByRole("tab", { name: /Imagens/ }));
    fireEvent.click(screen.getByRole("button", { name: /b02/ }));
    fireEvent.click(screen.getByRole("button", { name: "Refazer" }));
    fireEvent.click(screen.getByRole("button", { name: "Editar prompt" }));
    fireEvent.change(screen.getByLabelText("Prompt da imagem b02"), { target: { value: "outro" } });
    fireEvent.click(screen.getByRole("button", { name: "Adicionar à lista" }));

    expect(screen.getByText("1 imagem para refazer")).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Aplicar" }));
    await waitFor(() => expect(onEditar).toHaveBeenCalledWith({ beats: [{ id: "b02", prompt: "outro" }] }));
  });

  it("descartar esvazia a lista sem enviar", () => {
    const onEditar = vi.fn().mockResolvedValue(undefined);
    render(<RunOutputs run={imageRun("completed")} onEditar={onEditar} />);
    fireEvent.click(screen.getByRole("tab", { name: /Imagens/ }));
    fireEvent.click(screen.getByRole("button", { name: /b01/ }));
    fireEvent.click(screen.getByRole("button", { name: "Refazer" }));
    fireEvent.click(screen.getByRole("button", { name: "Descartar" }));
    expect(screen.queryByText(/para refazer/)).toBeNull();
    expect(onEditar).not.toHaveBeenCalled();
  });

  it("recusa da API aparece na barra com o código e mantém a lista", async () => {
    const onEditar = vi.fn().mockRejectedValue(new ApiError({ status: 409, code: "plano_midia_pendente", message: "Plano de mídia não concluído" }));
    render(<RunOutputs run={imageRun("failed")} onEditar={onEditar} />);
    fireEvent.click(screen.getByRole("tab", { name: /Imagens/ }));
    fireEvent.click(screen.getByRole("button", { name: /b01/ }));
    fireEvent.click(screen.getByRole("button", { name: "Refazer" }));
    fireEvent.click(screen.getByRole("button", { name: "Aplicar" }));

    expect((await screen.findByRole("alert")).textContent).toContain("Plano de mídia não concluído (plano_midia_pendente)");
    expect(screen.getByText("1 imagem para refazer")).not.toBeNull();
  });

  it("sem plano de mídia concluído não oferece refazer imagem", () => {
    const run = imageRun("failed");
    const semPlano = { ...run, stages: { ...run.stages, plano_midia: { stage_run: { status: "invalidated" }, items: [], metrics: {} } } } as unknown as RunView;
    render(<RunOutputs run={semPlano} onEditar={vi.fn()} />);
    fireEvent.click(screen.getByRole("tab", { name: /Imagens/ }));
    expect((screen.getByRole("button", { name: "Refazer" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText("Refazer imagens exige o plano de mídia concluído.")).not.toBeNull();
  });

  it("acabamento envia só o campo alterado", async () => {
    const onEditar = vi.fn().mockResolvedValue(undefined);
    render(<RunOutputs run={imageRun("completed", { run: { id: "run-1", status: "completed", config_snapshot: { cauda_final_segundos: 3 } } })} onEditar={onEditar} />);
    fireEvent.click(screen.getByRole("tab", { name: /Vídeo/ }));

    const palavras = screen.getByLabelText("Palavras por vez na legenda") as HTMLInputElement;
    const cauda = screen.getByLabelText("Segundos depois da última palavra") as HTMLInputElement;
    expect(palavras.value).toBe("3");
    expect(cauda.value).toBe("3");
    const aplicar = screen.getByRole("button", { name: "Aplicar e remontar" }) as HTMLButtonElement;
    expect(aplicar.disabled).toBe(true);

    fireEvent.change(palavras, { target: { value: "2" } });
    fireEvent.click(aplicar);
    await waitFor(() => expect(onEditar).toHaveBeenCalledWith({ palavras_legenda: 2 }));
  });

  it("acabamento fora da faixa não envia", () => {
    render(<RunOutputs run={imageRun("completed")} onEditar={vi.fn()} />);
    fireEvent.click(screen.getByRole("tab", { name: /Vídeo/ }));
    fireEvent.change(screen.getByLabelText("Palavras por vez na legenda"), { target: { value: "9" } });
    expect((screen.getByRole("button", { name: "Aplicar e remontar" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Palavras por vez na legenda"), { target: { value: "3" } });
    fireEvent.change(screen.getByLabelText("Segundos depois da última palavra"), { target: { value: "2.3" } });
    expect((screen.getByRole("button", { name: "Aplicar e remontar" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("cauda do longo sem valor mostra padrão e a do Short mostra 0", () => {
    const longo = render(<RunOutputs run={imageRun("completed")} onEditar={vi.fn()} />);
    fireEvent.click(screen.getByRole("tab", { name: /Vídeo/ }));
    const cauda = screen.getByLabelText("Segundos depois da última palavra") as HTMLInputElement;
    expect(cauda.value).toBe("");
    expect(cauda.placeholder).toBe("padrão");
    longo.unmount();

    render(<RunOutputs run={imageRun("completed", { run: { id: "run-1", status: "completed", config_snapshot: { formato: "short" } } })} onEditar={vi.fn()} />);
    fireEvent.click(screen.getByRole("tab", { name: /Vídeo/ }));
    expect((screen.getByLabelText("Segundos depois da última palavra") as HTMLInputElement).value).toBe("0");
  });

  it("controles desabilitados com a run rodando", () => {
    render(<RunOutputs run={imageRun("running")} onEditar={vi.fn()} />);
    fireEvent.click(screen.getByRole("tab", { name: /Imagens/ }));
    expect((screen.getByRole("button", { name: "Refazer" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Editar prompt" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText("Pause a run para editar")).not.toBeNull();

    fireEvent.click(screen.getByRole("tab", { name: /Vídeo/ }));
    expect((screen.getByLabelText("Palavras por vez na legenda") as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Aplicar e remontar" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText("Pause a run para editar")).not.toBeNull();
  });

  it("run publicada mostra o aviso do YouTube", () => {
    const aviso = "O vídeo no YouTube não muda; este novo arquivo fica só no Studio.";
    const publicada = imageRun("completed", { publicacao: { video_id: "yt123", publicar_em: null, enviado_em: "2026-11-30T10:00:00Z" } });
    const view = render(<RunOutputs run={publicada} onEditar={vi.fn()} />);
    fireEvent.click(screen.getByRole("tab", { name: /Vídeo/ }));
    expect(screen.getByText(aviso)).not.toBeNull();
    view.unmount();

    render(<RunOutputs run={imageRun("completed")} onEditar={vi.fn()} />);
    fireEvent.click(screen.getByRole("tab", { name: /Vídeo/ }));
    expect(screen.queryByText(aviso)).toBeNull();
  });

  it("sem onEditar não mostra controles de edição", () => {
    render(<RunOutputs run={imageRun("completed")} />);
    fireEvent.click(screen.getByRole("tab", { name: /Imagens/ }));
    expect(screen.queryByRole("button", { name: "Refazer" })).toBeNull();
    fireEvent.click(screen.getByRole("tab", { name: /Vídeo/ }));
    expect(screen.queryByText("Acabamento")).toBeNull();
  });
});
