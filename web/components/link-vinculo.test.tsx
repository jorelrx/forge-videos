import { afterEach, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { LinkVinculo } from "./link-vinculo";
import { hrefVinculo, mensagemVinculo, semVinculo } from "../lib/vinculo";

afterEach(() => window.history.replaceState(null, "", "/"));

it("leva ao passo do canal com retorno para a página atual, sem o aviso anterior", () => {
  window.history.replaceState(null, "", "/canais/UC1/mente?aba=log&vinculo=falhou#topo");
  render(<LinkVinculo canalId="UC1">Reconectar</LinkVinculo>);
  const href = screen.getByRole("link", { name: "Reconectar" }).getAttribute("href")!;
  const params = new URLSearchParams(href.split("?")[1]);
  expect(href.startsWith("/api/youtube/google?")).toBe(true);
  expect(params.get("retorno")).toBe("/canais/UC1/mente?aba=log#topo");
  expect(params.get("canal")).toBe("UC1");
});

it("vincular canal novo não fixa canal", () => {
  expect(new URLSearchParams(hrefVinculo("/").split("?")[1]).has("canal")).toBe(false);
});

it("traduz o resultado do Google e trata código desconhecido como falha", () => {
  expect(mensagemVinculo(null)).toBeNull();
  expect(mensagemVinculo("ok")?.ok).toBe(true);
  expect(mensagemVinculo("escopo")?.texto).toMatch(/permissões/);
  expect(mensagemVinculo("estranho")).toEqual(mensagemVinculo("falhou"));
  expect(semVinculo("/x", "?vinculo=ok", "")).toBe("/x");
});
