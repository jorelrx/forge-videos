import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MenteAgenda } from "./mente-agenda";
import type { VisaoAgenda } from "../lib/mente-agenda";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a>,
}));

afterEach(() => cleanup());

const visao = (extra: Partial<VisaoAgenda> = {}): VisaoAgenda => ({
  ligada: false, suspensa: null, hora_publicacao: "18:00", fuso: "America/Sao_Paulo", itens: [], pendencias: [], ...extra,
});
const item = (n: number, extra: object = {}) => ({
  run_id: `run-${n}`, titulo: `Vídeo ${n}`, formato: "longo", publicar_em: `2026-12-1${n}T21:00:00+00:00`, motivo: null, espera_ate: null, pendencia: null, ...extra,
});
const fontes = (v: VisaoAgenda) => ({
  ler: vi.fn(async () => v),
  ligar: vi.fn(async (_c: string, ligada: boolean) => ({ ...v, ligada })),
});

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
