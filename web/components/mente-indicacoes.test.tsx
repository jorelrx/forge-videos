import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MenteIndicacoes } from "./mente-indicacoes";
import type { Indicacao } from "../lib/mente-indicacoes";

afterEach(() => cleanup());

const ind = (extra: Partial<Indicacao> = {}): Indicacao => ({
  id: "a".repeat(32), estado: "aberta", origem: "estudo", agente: "estudos", tema: "Origem das marés",
  titulo: "Por que o mar sobe", promessa: "p", angulo: "a", eixo: "cosmos", familia: "mecanica",
  autores_principais: ["Kepler"], livros: ["Astronomia Nova"], verificada_em: "2026-12-07T10:00:00+00:00",
  novidade: { julgada: true, motivo: "ninguém tratou disso", julgada_em: null, mesmo_assunto: false, mesmo_assunto_de_titulo: null },
  pedido_em_andamento: false,
  evidencia: {
    licoes: [{ id: 3, texto: "Abrir com pergunta" }], videos: [{ video_id: "v1", titulo: "Vídeo estudado" }],
    dado_canal: null, ideia_board: null, demanda: null, pedido: null,
  },
  trava: { codigo: "eixo_repetido", mensagem: "eixo" }, run: null, motivo_codigo: null, motivo: null,
  decidida_por: null, criada_em: "2026-12-07T09:00:00+00:00", fechada_em: null, ...extra,
} as Indicacao);

const fontes = (lista: Indicacao[] = [ind()]) => ({
  listar: vi.fn(async () => ({ indicacoes: lista, abertas: lista.length })),
  descartar: vi.fn(async () => ind({ estado: "descartada" })),
});

describe("MenteIndicacoes", () => {
  it("lista as abertas com evidência e link", async () => {
    render(<MenteIndicacoes canal="UC1" fontes={fontes()}/>);
    expect(await screen.findByText("Origem das marés")).toBeTruthy();
    expect(screen.getByText(/Abrir com pergunta/)).toBeTruthy();
    const link = screen.getByRole("link", { name: "Vídeo estudado" });
    expect(link.getAttribute("href")).toBe("https://www.youtube.com/watch?v=v1");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(screen.getByText(/ninguém tratou disso/)).toBeTruthy();
    expect(screen.getByText("Eixo travado agora")).toBeTruthy();
    expect(screen.getByText(/Kepler/)).toBeTruthy();
  });

  it("descartar pede confirmação, manda o motivo e relê", async () => {
    const user = userEvent.setup();
    const f = fontes();
    render(<MenteIndicacoes canal="UC1" fontes={f}/>);
    await user.click(await screen.findByRole("button", { name: /^Descartar/ }));
    expect(f.descartar).not.toHaveBeenCalled();
    await user.type(screen.getByLabelText("Motivo (opcional)"), "repetido");
    await user.click(screen.getByRole("button", { name: "Confirmar descarte" }));
    await waitFor(() => expect(f.descartar).toHaveBeenCalledWith("UC1", "a".repeat(32), "repetido"));
    await waitFor(() => expect(f.listar).toHaveBeenCalledTimes(2));
  });

  it("dado do canal liga à página do vídeo do canal", async () => {
    const f = fontes([ind({ evidencia: { ...ind().evidencia, videos: [], licoes: [],
      dado_canal: { video_id: "own1", video_titulo: "Meu vídeo", medida: "views", periodo: "28d", amostra: 5 } } })]);
    render(<MenteIndicacoes canal="UC1" fontes={f}/>);
    const link = await screen.findByRole("link", { name: "Meu vídeo" });
    expect(link.getAttribute("href")).toBe("/canais/UC1/videos/own1");
  });

  it("falha ao descartar mantém a confirmação aberta", async () => {
    const user = userEvent.setup();
    const f = fontes();
    f.descartar = vi.fn(async () => { throw new Error("x"); });
    render(<MenteIndicacoes canal="UC1" fontes={f}/>);
    await user.click(await screen.findByRole("button", { name: /^Descartar/ }));
    await user.click(screen.getByRole("button", { name: "Confirmar descarte" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/Não foi possível descartar a pauta/);
    expect(screen.getByRole("button", { name: "Confirmar descarte" })).toBeTruthy();
  });

  it("filtro de estado chama a fonte com o estado", async () => {
    const user = userEvent.setup();
    const f = fontes();
    render(<MenteIndicacoes canal="UC1" fontes={f}/>);
    await screen.findByText("Origem das marés");
    expect(f.listar).toHaveBeenLastCalledWith("UC1", "aberta");
    await user.selectOptions(screen.getByLabelText("Estado"), "usada");
    await waitFor(() => expect(f.listar).toHaveBeenLastCalledWith("UC1", "usada"));
    await user.selectOptions(screen.getByLabelText("Estado"), "todas");
    await waitFor(() => expect(f.listar).toHaveBeenLastCalledWith("UC1", undefined));
  });

  it("fechada mostra o motivo e não oferece descartar", async () => {
    const f = fontes([ind({ estado: "reprovada", trava: null, motivo_codigo: "nao_sustentado", motivo: "poucas fontes" })]);
    render(<MenteIndicacoes canal="UC1" fontes={f}/>);
    expect(await screen.findByText(/O acervo não sustentou/)).toBeTruthy();
    expect(screen.getByText(/poucas fontes/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Descartar/ })).toBeNull();
  });

  it("reprovada pelo mesmo assunto não diz assunto novo", async () => {
    const nov = { julgada: true, motivo: "repete o vídeo X", julgada_em: null, mesmo_assunto: true };
    const f = fontes([
      ind({ id: "1".repeat(32), tema: "Sem título", estado: "reprovada", trava: null, motivo_codigo: "tema_parecido",
        novidade: { ...nov, mesmo_assunto_de_titulo: null } }),
      ind({ id: "2".repeat(32), tema: "Com título", estado: "reprovada", trava: null, motivo_codigo: "tema_parecido",
        novidade: { ...nov, mesmo_assunto_de_titulo: "Vídeo antigo" } }),
      // Fechada pela gêmea reprovada: o veredicto gravado é antigo, o código diz o mesmo assunto.
      ind({ id: "3".repeat(32), tema: "Gêmea", estado: "reprovada", trava: null, motivo_codigo: "tema_parecido",
        novidade: { julgada: true, motivo: "novo", julgada_em: null, mesmo_assunto: false, mesmo_assunto_de_titulo: null } }),
    ]);
    render(<MenteIndicacoes canal="UC1" fontes={f}/>);
    await screen.findByText("Sem título");
    expect(screen.queryByText(/Assunto novo/)).toBeNull();
    expect(screen.getAllByText("Mesmo assunto de um vídeo do canal", { selector: "dd" })).toHaveLength(2);
    expect(screen.getByText("Mesmo assunto de Vídeo antigo")).toBeTruthy();
  });

  it("pedido em andamento aparece rotulado e sem descartar", async () => {
    const f = fontes([ind({ origem: "criador", agente: "pedido_video", trava: null, pedido_em_andamento: true })]);
    render(<MenteIndicacoes canal="UC1" fontes={f}/>);
    expect(await screen.findByText("Pedido em andamento")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Descartar/ })).toBeNull();
  });

  it("usada liga à execução", async () => {
    const f = fontes([ind({ estado: "usada", trava: null, run: { id: "run1", titulo: "Vídeo gerado" } })]);
    render(<MenteIndicacoes canal="UC1" fontes={f}/>);
    const link = await screen.findByRole("link", { name: /Abrir execução/ });
    expect(link.getAttribute("href")).toContain("run=run1");
  });

  it("falha ao listar mostra a mensagem", async () => {
    const f = { listar: vi.fn(async () => { throw new Error("x"); }), descartar: vi.fn() };
    render(<MenteIndicacoes canal="UC1" fontes={f as never}/>);
    expect((await screen.findByRole("alert")).textContent).toMatch(/Não foi possível carregar as pautas/);
  });
});
