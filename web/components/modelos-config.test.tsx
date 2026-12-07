import React from "react";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ModelosConfig } from "./modelos-config";
import { ApiError } from "../lib/api";
import type { FontesModelos, ModelosConfiguracao } from "../lib/modelos";

afterEach(cleanup);

function base(): ModelosConfiguracao {
  return {
    producao: { provider: "codex", modelo: "gpt-6.1-sol", modelo_salvo: null, origem: "env", atualizado_por_nome: null, atualizado_em: null },
    mente: {
      provider: "claude", modelo: "claude-sonnet-5-5", modelo_salvo: null, origem: "env", atualizado_por_nome: null,
      atualizado_em: null, preco_entrada_usd_mtok: null, preco_saida_usd_mtok: null, preco_da_tabela: true,
    },
    opcoes: {
      producao: {
        providers: ["anthropic", "lm-studio", "openai", "codex", "claude"],
        sugestoes: { anthropic: ["claude-opus-4-8"], "lm-studio": [], openai: ["gpt-5-nano"], codex: ["gpt-6.1-sol"], claude: ["claude-opus-5-5"] },
        chave_presente: { anthropic: false, openai: true },
      },
      mente: {
        providers: ["claude", "anthropic", "openai"],
        sugestoes: { claude: ["claude-sonnet-5-5"], anthropic: ["claude-sonnet-5-5"], openai: [] },
        chave_presente: { anthropic: false, openai: true },
      },
    },
  };
}

function fonte(dados = base(), extra: Partial<FontesModelos> = {}): FontesModelos {
  return {
    ler: vi.fn().mockResolvedValue(dados),
    salvar: vi.fn().mockResolvedValue(dados.producao),
    restaurar: vi.fn().mockResolvedValue(undefined),
    ...extra,
  };
}

async function abrir(f: FontesModelos) {
  render(<ModelosConfig fontes={f} />);
  const producao = await screen.findByRole("region", { name: /Produção/ });
  const mente = screen.getByRole("region", { name: "Mente do canal" });
  return { producao, mente };
}

describe("ModelosConfig", () => {
  it("mostra o modelo efetivo e a origem", async () => {
    const { producao } = await abrir(fonte());
    const campo = within(producao).getByLabelText("Modelo") as HTMLInputElement;
    expect(campo.value).toBe("");
    expect(campo.placeholder).toBe("gpt-6.1-sol");
    expect(within(producao).getByText("Do .env")).not.toBeNull();
  });

  it("trocar o provider nao herda o modelo anterior", async () => {
    const f = fonte();
    const user = userEvent.setup();
    const { producao, mente } = await abrir(f);
    await user.selectOptions(within(producao).getByLabelText("Provider"), "claude");
    await user.click(within(producao).getByRole("button", { name: "Salvar" }));
    await waitFor(() => expect(f.salvar).toHaveBeenCalledWith("producao", { provider: "claude", modelo: null }));
    await user.selectOptions(within(mente).getByLabelText("Provider"), "openai");
    await user.click(within(mente).getByRole("button", { name: "Salvar" }));
    await waitFor(() => expect(f.salvar).toHaveBeenCalledWith("mente", { provider: "openai", modelo: null }));
  });

  it("trocar o provider limpa o modelo digitado, salvo o que o novo provider oferece", async () => {
    const user = userEvent.setup();
    const { producao } = await abrir(fonte());
    const campo = within(producao).getByLabelText("Modelo") as HTMLInputElement;
    await user.type(campo, "gpt-6.1-sol");
    await user.selectOptions(within(producao).getByLabelText("Provider"), "claude");
    expect(campo.value).toBe("");
    await user.type(campo, "claude-opus-5-5");
    await user.selectOptions(within(producao).getByLabelText("Provider"), "claude");
    expect(campo.value).toBe("claude-opus-5-5");
  });

  it("salvar chama a fonte com provider e modelo nulo quando vazio", async () => {
    const f = fonte();
    const user = userEvent.setup();
    const { producao } = await abrir(f);
    await user.selectOptions(within(producao).getByLabelText("Provider"), "claude");
    await user.click(within(producao).getByRole("button", { name: "Salvar" }));
    await waitFor(() => expect(f.salvar).toHaveBeenCalledWith("producao", { provider: "claude", modelo: null }));
    expect((await within(producao).findByRole("status")).textContent).toBe("Modelo salvo.");
  });

  it("mente fora da tabela exige preço", async () => {
    const user = userEvent.setup();
    const { mente } = await abrir(fonte());
    expect(within(mente).queryByLabelText(/Preço de entrada/)).toBeNull();
    await user.selectOptions(within(mente).getByLabelText("Provider"), "openai");
    await user.type(within(mente).getByLabelText("Modelo"), "gpt-x");
    expect((within(mente).getByLabelText(/Preço de entrada/) as HTMLInputElement).required).toBe(true);
    expect((within(mente).getByLabelText(/Preço de saída/) as HTMLInputElement).required).toBe(true);
  });

  it("avisa provider sem chave", async () => {
    const user = userEvent.setup();
    const { producao } = await abrir(fonte());
    await user.selectOptions(within(producao).getByLabelText("Provider"), "anthropic");
    expect(within(producao).getByText("Defina FORGE_ANTHROPIC_API_KEY no .env.")).not.toBeNull();
  });

  it("mostra erro 409 legível", async () => {
    const f = fonte(base(), {
      salvar: vi.fn().mockRejectedValue(new ApiError({ status: 409, code: "chave_ausente", message: "Chave ausente para anthropic." })),
    });
    const user = userEvent.setup();
    const { producao } = await abrir(f);
    await user.click(within(producao).getByRole("button", { name: "Salvar" }));
    expect((await within(producao).findByRole("alert")).textContent).toContain("Chave ausente para anthropic.");
  });

  it("Voltar ao .env só aparece com origem tela e chama restaurar", async () => {
    const dados = base();
    dados.producao = { ...dados.producao, origem: "tela", atualizado_por_nome: "Joel", atualizado_em: "2026-12-07T10:00:00+00:00" };
    const f = fonte(dados);
    const user = userEvent.setup();
    const { producao, mente } = await abrir(f);
    expect(within(mente).queryByRole("button", { name: "Voltar ao .env" })).toBeNull();
    expect(within(producao).getByText(/Alterado por Joel em/)).not.toBeNull();
    await user.click(within(producao).getByRole("button", { name: "Voltar ao .env" }));
    await waitFor(() => expect(f.restaurar).toHaveBeenCalledWith("producao"));
  });

  it("depois de salvar, os campos refletem o dado novo e o foco fica no botao", async () => {
    const novo = base();
    novo.producao = { ...novo.producao, provider: "claude", modelo: "claude-opus-5-5", modelo_salvo: "claude-opus-5-5", origem: "tela", atualizado_por_nome: "Joel", atualizado_em: "2026-12-07T10:00:00+00:00" };
    const ler = vi.fn().mockResolvedValueOnce(base()).mockResolvedValue(novo);
    const f = fonte(base(), { ler });
    const user = userEvent.setup();
    const { producao } = await abrir(f);
    const status = within(producao).getByRole("status");
    expect(status.textContent).toBe("");
    const salvar = within(producao).getByRole("button", { name: "Salvar" });
    await user.click(salvar);
    await waitFor(() => expect((within(producao).getByLabelText("Provider") as HTMLSelectElement).value).toBe("claude"));
    expect((within(producao).getByLabelText("Modelo") as HTMLInputElement).value).toBe("claude-opus-5-5");
    expect(within(producao).getByRole("status")).toBe(status);
    expect(status.textContent).toBe("Modelo salvo.");
    expect(document.activeElement).toBe(salvar);
  });

  it("depois de voltar ao .env, os campos refletem o .env e a mensagem e propria", async () => {
    const antes = base();
    antes.producao = { ...antes.producao, provider: "claude", modelo: "claude-opus-5-5", modelo_salvo: "claude-opus-5-5", origem: "tela", atualizado_por_nome: "Joel", atualizado_em: "2026-12-07T10:00:00+00:00" };
    const ler = vi.fn().mockResolvedValueOnce(antes).mockResolvedValue(base());
    const user = userEvent.setup();
    const { producao } = await abrir(fonte(base(), { ler }));
    await user.click(within(producao).getByRole("button", { name: "Voltar ao .env" }));
    await waitFor(() => expect((within(producao).getByLabelText("Modelo") as HTMLInputElement).placeholder).toBe("gpt-6.1-sol"));
    expect((within(producao).getByLabelText("Modelo") as HTMLInputElement).value).toBe("");
    expect((within(producao).getByLabelText("Provider") as HTMLSelectElement).value).toBe("codex");
    expect(within(producao).getByText("Do .env")).not.toBeNull();
    expect(within(producao).getByRole("status").textContent).toBe("Voltou ao .env.");
    expect(document.activeElement).toBe(within(producao).getByRole("button", { name: "Salvar" }));
  });

  it("mente envia precos como numero para modelo fora da tabela", async () => {
    const f = fonte();
    const user = userEvent.setup();
    const { mente } = await abrir(f);
    await user.selectOptions(within(mente).getByLabelText("Provider"), "openai");
    await user.type(within(mente).getByLabelText("Modelo"), "gpt-x");
    await user.type(within(mente).getByLabelText(/Preço de entrada/), "1.5");
    await user.type(within(mente).getByLabelText(/Preço de saída/), "6");
    expect((within(mente).getByLabelText(/Preço de entrada/) as HTMLInputElement).min).toBe("0.000001");
    await user.click(within(mente).getByRole("button", { name: "Salvar" }));
    await waitFor(() => expect(f.salvar).toHaveBeenCalledWith("mente", {
      provider: "openai", modelo: "gpt-x", preco_entrada_usd_mtok: 1.5, preco_saida_usd_mtok: 6,
    }));
  });
});
