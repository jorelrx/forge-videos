import { expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { DecisaoPauta } from "./board-decisao";
import type { Board } from "../lib/board-criativo";

const board = {
  fluxo_id: "padrao", pendencias: [], operacao: null,
  fluxos: [
    {id: "padrao", nome: "Padrão", descricao: "d", disponivel: true, motivo: null, estado: "aprovado"},
    {id: "novo", nome: "Dilemas", descricao: "d2", disponivel: true, motivo: null, estado: "experimental"},
    {id: "velho", nome: "Antigo", descricao: "d3", disponivel: true, motivo: null},
  ],
} as unknown as Board;
const pauta = {tema: "T", promessa: "P", blocos: [], perguntas_pesquisa: []} as never;

it("mostra o estado do fluxo ao lado do nome e não bloqueia nenhum", () => {
  render(<DecisaoPauta board={board} pauta={pauta} pendenteLocal={false} ocupado={false} escolherFluxo={() => {}}/>);
  expect(screen.getByRole("option", {name: "Padrão · Aprovado"})).toBeTruthy();
  const experimental = screen.getByRole("option", {name: "Dilemas · Experimental"}) as HTMLOptionElement;
  expect(experimental.disabled).toBe(false);
  expect(screen.getByRole("option", {name: "Antigo"})).toBeTruthy();
});
