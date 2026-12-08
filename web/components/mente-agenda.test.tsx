import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MenteAgenda } from "./mente-agenda";
import type { VisaoAgenda } from "../lib/mente-agenda";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a>,
}));

afterEach(() => cleanup());

const visao = (extra: Partial<VisaoAgenda> = {}): VisaoAgenda => ({
  ligada: false, suspensa: null, hora_publicacao: 18, fuso: "America/Sao_Paulo", itens: [], pendencias: [], ...extra,
});
const item = (n: number, extra: object = {}) => ({
  run_id: `run-${n}`, titulo: `Vídeo ${n}`, formato: "longo", publicar_em: `2026-12-1${n}T21:00:00+00:00`, motivo: null, espera_ate: null, pendencia: null, ...extra,
});
/** O servidor guarda o interruptor: uma releitura depois de ligar devolve o valor novo. */
const fontes = (v: VisaoAgenda) => {
  let atual = v;
  return {
    ler: vi.fn(async () => atual),
    ligar: vi.fn(async (_c: string, ligada: boolean) => (atual = { ...atual, ligada })),
  };
};

describe("MenteAgenda", () => {
  it("ligar mostra a prévia e só grava na confirmação", async () => {
    const f = fontes(visao({ itens: [item(1), item(2), item(3, { publicar_em: null, motivo: "sem_vaga" })] }));
    render(<MenteAgenda canal="UC1" fontes={f}/>);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Ligar a Agenda" }));
    expect(f.ligar).not.toHaveBeenCalled();
    expect(screen.getByText("sem vaga no limite da semana")).not.toBeNull();
    await user.click(screen.getByRole("button", { name: "Ligar e agendar 2 vídeos" }));
    expect(f.ligar).toHaveBeenCalledTimes(1);
    expect(f.ligar).toHaveBeenCalledWith("UC1", true);
    expect(await screen.findByRole("button", { name: "Desligar a Agenda" })).not.toBeNull();
  });

  it("prévia vazia diz que não há nada", async () => {
    render(<MenteAgenda canal="UC1" fontes={fontes(visao())}/>);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Ligar a Agenda" }));
    expect(screen.getByText("Nada liberado para agendar agora.")).not.toBeNull();
  });

  it("voltar na prévia não liga", async () => {
    const f = fontes(visao({ itens: [item(1)] }));
    render(<MenteAgenda canal="UC1" fontes={f}/>);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Ligar a Agenda" }));
    await user.click(screen.getByRole("button", { name: "Voltar" }));
    expect(f.ligar).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Ligar a Agenda" })).not.toBeNull();
  });

  it("ligada oferece desligar em um clique", async () => {
    const f = fontes(visao({ ligada: true, itens: [item(1)] }));
    render(<MenteAgenda canal="UC1" fontes={f}/>);
    expect(await screen.findByText("Próximos da Agenda")).not.toBeNull();
    await userEvent.setup().click(screen.getByRole("button", { name: "Desligar a Agenda" }));
    expect(f.ligar).toHaveBeenCalledWith("UC1", false);
    expect(await screen.findByRole("button", { name: "Ligar a Agenda" })).not.toBeNull();
  });

  it("pausada mostra suspensa", async () => {
    render(<MenteAgenda canal="UC1" fontes={fontes(visao({ ligada: true, suspensa: "pausada" }))}/>);
    expect(await screen.findByText("Suspensa enquanto a Mente estiver pausada.")).not.toBeNull();
    expect(screen.getByText("Ligada")).not.toBeNull();
  });

  it("pendência mostra o texto e o link da run", async () => {
    const f = fontes(visao({ ligada: true, pendencias: [
      { run_id: "run-7", titulo: "Preso", codigo: "retomar_envio", mensagem: "", proxima_em: null },
    ] }));
    render(<MenteAgenda canal="UC1" fontes={f}/>);
    const lista = await screen.findByRole("list", { name: "Pendências da Agenda" });
    expect(within(lista).getByRole("link", { name: "Preso" }).getAttribute("href")).toContain("run=run-7");
    expect(within(lista).getByText("O envio parou no meio; retome-o na aba Publicação.")).not.toBeNull();
  });

  it("abrir a confirmação relê a prévia, e ligar relê uma vez", async () => {
    const f = fontes(visao({ itens: [item(1)] }));
    f.ler.mockResolvedValueOnce(visao({ itens: [item(1)] }))
      .mockResolvedValueOnce(visao({ itens: [item(1), item(2)] }));
    render(<MenteAgenda canal="UC1" fontes={f}/>);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Ligar a Agenda" }));
    expect(f.ler).toHaveBeenCalledTimes(2);
    expect(await screen.findByRole("button", { name: "Ligar e agendar 2 vídeos" })).not.toBeNull();
    await user.click(screen.getByRole("button", { name: "Ligar e agendar 2 vídeos" }));
    await screen.findByRole("button", { name: "Desligar a Agenda" });
    await waitFor(() => expect(f.ler).toHaveBeenCalledTimes(3));
  });

  it("suspensa, o botão de ligar diz por quê e a pendência não promete tentativa", async () => {
    const f = fontes(visao({ suspensa: "pausada", itens: [item(1)], pendencias: [
      { run_id: "run-7", titulo: "Sem cota", codigo: "cota_youtube", mensagem: "", proxima_em: "2026-12-10T21:30:00+00:00" },
    ] }));
    render(<MenteAgenda canal="UC1" fontes={f}/>);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Ligar a Agenda" }));
    expect(await screen.findByRole("button", { name: "Ligar (suspensa: Mente pausada)" })).not.toBeNull();
    const lista = screen.getByRole("list", { name: "Pendências da Agenda" });
    expect(within(lista).queryByText(/tenta de novo/)).toBeNull();
    expect(within(lista).queryByText(/Próxima tentativa/)).toBeNull();
  });

  it("mostra a hora de publicação com h", async () => {
    render(<MenteAgenda canal="UC1" fontes={fontes(visao())}/>);
    expect(await screen.findByText(/às 18h \(America\/Sao_Paulo\)/)).not.toBeNull();
  });

  it("erro ao ligar mostra alerta e mantém desligada", async () => {
    const f = fontes(visao());
    f.ligar.mockRejectedValueOnce(new Error("rede"));
    render(<MenteAgenda canal="UC1" fontes={f}/>);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Ligar a Agenda" }));
    await user.click(screen.getByRole("button", { name: /Ligar e agendar/ }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/Não foi possível mudar a Agenda/);
  });
});
