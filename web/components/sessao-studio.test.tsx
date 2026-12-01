import { afterEach, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { SessaoStudio, destinoInicial } from "./sessao-studio";

vi.mock("./dashboard-provider", () => ({DashboardProvider: ({children}: {children: ReactNode}) => children, useSharedDashboard: () => null}));
vi.mock("next/navigation", () => ({
  usePathname: () => location.pathname,
  useRouter: () => ({push: vi.fn()}),
}));

const conta = { id: "p", nome: "Joana", avatar: null };
const canal = (id: string) => ({ id, titulo: "Canal " + id, conectado: true });
afterEach(() => vi.unstubAllGlobals());

it("preserva permalink no login e esconde conteúdo privado", async () => {
  history.replaceState(null, "", "/canais/A/videos/teste?inicio=2026-10-01");
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({}, {status:401})));
  render(<SessaoStudio canalId="A">Privado</SessaoStudio>);
  const login = await screen.findByRole("link", {name:"Entrar com Google"});
  expect(new URL(login.getAttribute("href")!, location.origin).searchParams.get("retorno")).toBe(location.pathname + location.search);
  expect(screen.queryByText("Privado")).toBeNull();
});

it("oferece vínculo para zero canais e seletor para vários", async () => {
  let canais: ReturnType<typeof canal>[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => Response.json(url === "/api/sessao" ? conta : {canais})));
  const primeira = render(<SessaoStudio />);
  const vincular = await screen.findByRole("link", {name:"Vincular canal"});
  // Mesma aba, sem sondagem: o Google volta para o callback do Studio.
  expect(vincular.getAttribute("href")).toMatch(/^\/api\/youtube\/google\?retorno=/);
  primeira.unmount();
  canais = [canal("A"),canal("B")];
  render(<SessaoStudio />);
  expect(await screen.findByRole("combobox", {name:"Canal"})).toBeTruthy();
});

it("restringe permalink, restaura foco e revoga sessão", async () => {
  const fetcher = vi.fn(async (url: string) => url.endsWith("/sair") ? new Response(null,{status:204}) :
    Response.json(url === "/api/sessao" ? conta : {canais:[canal("A")]}));
  vi.stubGlobal("fetch",fetcher);
  const negado = render(<SessaoStudio canalId="B">Privado</SessaoStudio>);
  await screen.findByText("Canal sem acesso");
  expect(screen.queryByText("Privado")).toBeNull();
  negado.unmount();
  render(<SessaoStudio canalId="A">Privado</SessaoStudio>);
  await screen.findByText("Privado");
  const menu = screen.getByRole("button",{name:"Menu"});
  fireEvent.click(menu);
  fireEvent.keyDown(screen.getByRole("navigation",{name:"Canal"}),{key:"Escape"});
  expect(document.activeElement).toBe(menu);
  fireEvent.click(screen.getByRole("button",{name:"Sair"}));
  await waitFor(()=>expect(screen.queryByText("Privado")).toBeNull());
  await screen.findByRole("link",{name:"Entrar com Google"});
});


it("abre o único canal, restaura a última seleção válida e ignora preferência revogada", () => {
  expect(destinoInicial([canal("A")], null)).toBe("A");
  expect(destinoInicial([canal("A"),canal("B")], "B")).toBe("B");
  expect(destinoInicial([canal("A"),canal("B")], "C")).toBeUndefined();
});

it("destaca Próximo vídeo no canal ativo", async () => {
  history.replaceState(null, "", "/canais/A/proximo-video");
  vi.stubGlobal("fetch", vi.fn(async (url: string) => Response.json(url === "/api/sessao" ? conta : {canais: [canal("A")]})));
  render(<SessaoStudio canalId="A">Pauta</SessaoStudio>);
  const link = await screen.findByRole("link", {name: "Próximo vídeo"});
  expect(link.getAttribute("href")).toBe("/canais/A/proximo-video");
  expect(link.getAttribute("aria-current")).toBe("page");
  expect(screen.getByRole("link", {name: "Vídeos e insights"}).getAttribute("aria-current")).toBeNull();
});

it("destaca Mente como primeiro item de Planejar", async () => {
  history.replaceState(null, "", "/canais/A/mente");
  vi.stubGlobal("fetch", vi.fn(async (url: string) => Response.json(url === "/api/sessao" ? conta : {canais: [canal("A")]})));
  render(<SessaoStudio canalId="A">Mente</SessaoStudio>);
  const link = await screen.findByRole("link", {name: "Mente"});
  expect(link.getAttribute("href")).toBe("/canais/A/mente");
  expect(link.getAttribute("aria-current")).toBe("page");
  const grupo = screen.getByRole("group", {name: "Planejar"});
  expect(grupo.querySelector("a")).toBe(link);
  expect(screen.getByRole("link", {name: "Vídeos e insights"}).getAttribute("aria-current")).toBeNull();
});

it("atualiza os canais ao recuperar foco sem desmontar a página", async () => {
  let titulo = "Canal A";
  let consultas = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/api/sessao") return Response.json(conta);
    if (url !== "/api/canais") return Response.json([]);
    consultas++;
    return Response.json({canais:[{...canal("A"), titulo}]});
  }));
  render(<SessaoStudio canalId="A"><input aria-label="Edição" defaultValue="Rascunho"/></SessaoStudio>);
  const campo = await screen.findByRole("textbox", {name:"Edição"});
  fireEvent.change(campo, {target:{value:"Trabalho em andamento"}});
  titulo = "Nome atualizado";
  fireEvent(window, new Event("focus"));
  await waitFor(() => expect(consultas).toBe(2));
  await screen.findByRole("option", {name:titulo});
  expect(screen.getByRole("textbox", {name:"Edição"})).toBe(campo);
  expect((campo as HTMLInputElement).value).toBe("Trabalho em andamento");
});

it("mostra o resultado do vínculo uma vez e o tira da URL", async () => {
  history.replaceState(null, "", "/canais/A?aba=x&vinculo=escopo");
  vi.stubGlobal("fetch", vi.fn(async (url: string) => Response.json(url === "/api/sessao" ? conta : {canais:[canal("A")]})));
  render(<SessaoStudio canalId="A">Conteúdo</SessaoStudio>);
  expect((await screen.findByRole("alert")).textContent).toMatch(/permissões/);
  expect(location.pathname + location.search).toBe("/canais/A?aba=x");
  history.replaceState(null, "", "/");
});

it("canal sem todas as permissões leva ao aviso de reconexão do cabeçalho", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => Response.json(url === "/api/sessao" ? conta
    : {canais:[{...canal("A"), conectado:false}]})));
  render(<SessaoStudio canalId="A">Conteúdo</SessaoStudio>);
  const link = await screen.findByRole("link", {name:"Reconectar"});
  expect(new URLSearchParams(link.getAttribute("href")!.split("?")[1]).get("canal")).toBe("A");
});
