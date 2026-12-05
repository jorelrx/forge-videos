import { afterEach, it, expect, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { InsightsCanal } from "./insights-canal";

const { push } = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

afterEach(() => { vi.unstubAllGlobals(); push.mockClear(); });

const resumo = {inicio:"2026-10-01",fim:"2026-10-28",views:120,minutos:0,estado:"atualizado",observacoes:[],contribuicoes:[],serie:[]};
const indicador = (nome: string) =>
  screen.getAllByText(nome).find((e) => e.classList.contains("indicador-rotulo"))!.closest(".indicador") as HTMLElement;
const semVideos = {videos: [], proximo_cursor: null, fluxos: []};
const servir = (r: object, videos: object = semVideos) =>
  vi.stubGlobal("fetch", vi.fn(async (url: string) => Response.json(url.includes("/resumo") ? r : videos)));

it("preserva busca, cursor e período no link do vídeo externo; zero é observado", async () => {
  const parametros = "busca=externo&cursor=pagina-2&inicio=2026-10-01&fim=2026-10-28";
  servir({...resumo, minutos: null}, {videos:[{video_id:"ext",titulo:"Externo",publicado_em:"2026-09-01",views:0}],proximo_cursor:null,fluxos:[]});
  render(<InsightsCanal canal="A" consulta={parametros}/>);
  const link = await screen.findByRole("link",{name:"Externo"});
  expect(link.getAttribute("href")).toBe("/canais/A/videos/ext?"+parametros);
  expect(screen.getByText("120")).toBeTruthy();
  expect(screen.getByText("0")).toBeTruthy();
  expect(screen.getByText("01/09/2026")).toBeTruthy();
});

it("mostra variação em percentual, nome dos vídeos do ranking e alterna a medida diária", async () => {
  servir({
    ...resumo, comparacao: {views: 100, minutos: 0}, amostra: 1,
    contribuicoes: [{video_id: "a", titulo: "Um episódio do canal", views: 120}],
    serie: [{dia: "2026-10-01", views: 120, minutos: 0}],
  });
  render(<InsightsCanal canal="A" consulta=""/>);
  await screen.findByRole("group", {name: "Mais vistos do período"});
  fireEvent.click(within(screen.getByRole("region", {name: "Mais vistos no período"})).getByRole("button", {name: "Ver como tabela"}));
  expect(screen.getByRole("link", {name: "Um episódio do canal"}).getAttribute("href")).toContain("/videos/a");
  expect(screen.getByText("+20% contra o período anterior")).toBeTruthy();
  const minutos = screen.getByRole("button", {name: "Minutos assistidos"});
  fireEvent.click(minutos);
  expect(minutos.getAttribute("aria-pressed")).toBe("true");
});

const completo = {
  ...resumo, views: 120, minutos: 300, views_engajadas: 90, curtidas: 8, comentarios: 5,
  inscritos_ganhos: 10, inscritos_perdidos: 7, inscritos_liquidos: 3,
  comparacao: {views: 100, minutos: 600, inscritos_liquidos: 0, comentarios: 4},
  serie: [
    {dia: "2026-10-01", views: 60, minutos: 100, views_engajadas: 40, curtidas: 4, comentarios: 2, inscritos_ganhos: 6, inscritos_perdidos: 2},
    {dia: "2026-10-02", views: 60, minutos: 200, views_engajadas: 50, curtidas: 4, comentarios: 3, inscritos_ganhos: 4, inscritos_perdidos: 5},
  ],
};

it("indicadores com variação em percentual, diferença absoluta e queda", async () => {
  servir(completo);
  render(<InsightsCanal canal="A" consulta=""/>);
  await screen.findByRole("group", {name: "Evolução diária"});
  expect(screen.getByText("+20% contra o período anterior")).toBeTruthy();
  expect(screen.getByText("-50% contra o período anterior")).toBeTruthy();
  expect(screen.getByText("+3 contra o período anterior")).toBeTruthy();
  expect(screen.getByText("+25% contra o período anterior")).toBeTruthy();
});

it("inscritos líquidos negativos aparecem com sinal; base negativa dá a diferença", async () => {
  servir({...completo, inscritos_liquidos: -4, comparacao: {...completo.comparacao, inscritos_liquidos: -6}});
  render(<InsightsCanal canal="A" consulta=""/>);
  expect(await screen.findByText("-4")).toBeTruthy();
  expect(screen.getByText("+2 contra o período anterior")).toBeTruthy();
});

it("saldo que cruza o zero mostra a diferença com sinal, nunca percentual", async () => {
  servir({...completo, inscritos_liquidos: -4, comparacao: {...completo.comparacao, inscritos_liquidos: 3}});
  render(<InsightsCanal canal="A" consulta=""/>);
  expect(await screen.findByText("-7 contra o período anterior")).toBeTruthy();
});

it("relatório antigo sem inscritos líquidos mostra traço e nenhuma variação", async () => {
  const antigo: Record<string, unknown> = {...completo};
  for (const chave of ["inscritos_liquidos", "inscritos_ganhos", "inscritos_perdidos", "comentarios"]) delete antigo[chave];
  servir({...antigo, comparacao: {views: 100, minutos: 600}});
  render(<InsightsCanal canal="A" consulta=""/>);
  await screen.findByRole("group", {name: "Evolução diária"});
  const alvo = indicador("Inscritos líquidos");
  expect(alvo.querySelector("strong")?.textContent).toBe("—");
  expect(alvo.querySelector(".indicador-variacao")).toBeNull();
});

it("o indicador leva o minigráfico da série diária", async () => {
  servir(completo);
  const { container } = render(<InsightsCanal canal="A" consulta=""/>);
  await screen.findByRole("group", {name: "Evolução diária"});
  expect(container.querySelectorAll(".indicador svg").length).toBe(4);
});

it("ranking dos mais vistos em barras ordenadas com tabela gêmea", async () => {
  servir({...completo, amostra: 2, contribuicoes: [
    {video_id: "a", titulo: "Primeiro", views: 90}, {video_id: "b", titulo: "Segundo", views: 30}]});
  const { container } = render(<InsightsCanal canal="A" consulta=""/>);
  await screen.findByRole("group", {name: "Mais vistos do período"});
  expect(container.querySelectorAll(".grafico-barras-ordenadas [data-item]")).toHaveLength(2);
  const painel = screen.getByRole("region", {name: "Mais vistos no período"});
  fireEvent.click(within(painel).getByRole("button", {name: "Ver como tabela"}));
  expect(within(painel).getByRole("link", {name: "Primeiro"}).getAttribute("href")).toContain("/videos/a");
  expect(within(painel).getByText(/Amostra de 2 vídeos/)).toBeTruthy();
});

it("Fontes e cobertura traz as medidas novas com nome em português", async () => {
  const obs = (medida: string, valor: number) => ({medida, valor, unidade: "x", origem: "YouTube Analytics", inicio: "2026-10-01", fim: "2026-10-28",
    inicio_efetivo: null, fim_efetivo: null, cobertura: 28, lido_em: "2026-10-29T10:00:00Z", video_id: null, evidencia: ""});
  servir({...completo, observacoes: [obs("views", 120)],
    observacoes_metricas: [obs("views_engajadas", 90), obs("curtidas", 8), obs("comentarios", 5), obs("inscritos_ganhos", 10), obs("inscritos_perdidos", 7)]});
  render(<InsightsCanal canal="A" consulta=""/>);
  await screen.findByText(/Visualizações engajadas · 90/);
  for (const nome of [/Curtidas · 8/, /Comentários · 5/, /Inscritos ganhos · 10/, /Inscritos perdidos · 7/]) expect(screen.getByText(nome)).toBeTruthy();
});

const video = {
  video_id: "v1", titulo: "Vídeo Um", thumbnail: null, publicado_em: "2026-09-01", views: 500, run_id: "r1",
  views_total: 900, comentarios_total: 12, curtidas_total: 30, formato: "longo", fluxo_id: "padrao", fluxo_nome: "Padrão",
  views_d7: 300, percentual_assistido: 41.5, retencao_abertura: 0.8,
};
const semMedidas = {
  video_id: "v2", titulo: "Vídeo Dois", thumbnail: null, publicado_em: "2026-09-02", views: null, run_id: null,
  formato: null, fluxo_id: null, fluxo_nome: null, views_d7: null, percentual_assistido: null, retencao_abertura: null, comentarios_total: null,
};

it("catálogo em tabela: colunas, traço no ausente, percentual e retenção", async () => {
  servir(resumo, {videos: [video, semMedidas], proximo_cursor: null, fluxos: [{id: "padrao", nome: "Padrão"}]});
  render(<InsightsCanal canal="A" consulta="inicio=2026-10-01&fim=2026-10-28"/>);
  const tabela = await screen.findByRole("table", {name: /Catálogo de vídeos/});
  const titulos = within(tabela).getAllByRole("columnheader").map((c) => c.textContent?.replace(/[▲▼]/g, ""));
  expect(titulos).toEqual(["Vídeo", "Publicação", "Formato", "Fluxo", "Views no período", "Views D+7", "% assistido", "Retenção na abertura", "Comentários"]);
  const um = within(tabela).getByRole("link", {name: "Vídeo Um"}).closest("tr") as HTMLElement;
  expect(within(um).getByText("Longo")).toBeTruthy();
  expect(within(um).getByText("Padrão")).toBeTruthy();
  expect(within(um).getByText("41,5%")).toBeTruthy();
  expect(within(um).getByText("80%")).toBeTruthy();
  expect(within(um).getByText("300")).toBeTruthy();
  const dois = within(tabela).getByRole("link", {name: "Vídeo Dois"}).closest("tr") as HTMLElement;
  expect(within(dois).getAllByText("—").length).toBeGreaterThanOrEqual(7);
});

it("retenção na abertura de Short acima de 100% aparece como percentual", async () => {
  servir(resumo, {videos: [{...video, formato: "short", retencao_abertura: 1.36}], proximo_cursor: null, fluxos: []});
  render(<InsightsCanal canal="A" consulta=""/>);
  expect(await screen.findByText("136%")).toBeTruthy();
  expect(within(screen.getByRole("table", {name: /Catálogo de vídeos/})).getByText("Short")).toBeTruthy();
});

it("a seta da ordenação segue a ordem da URL e o clique troca a ordem sem cursor", async () => {
  servir(resumo, {videos: [video], proximo_cursor: null, fluxos: []});
  render(<InsightsCanal canal="A" consulta="inicio=2026-10-01&fim=2026-10-28&ordem=views_d7&cursor=abc&formato=longo"/>);
  const d7 = await screen.findByRole("button", {name: /Views D\+7/});
  expect(d7.closest("th")?.getAttribute("aria-sort")).toBe("descending");
  fireEvent.click(screen.getByRole("button", {name: /% assistido/}));
  expect(push).toHaveBeenCalledTimes(1);
  const url = new URL(push.mock.calls[0][0], "http://x");
  expect(url.pathname).toBe("/canais/A");
  expect(url.searchParams.get("ordem")).toBe("percentual_assistido");
  expect(url.searchParams.has("cursor")).toBe(false);
  expect(url.searchParams.get("formato")).toBe("longo");
  expect(url.searchParams.get("inicio")).toBe("2026-10-01");
});

it("só colunas ordenáveis têm botão; formato e fluxo não", async () => {
  servir(resumo, {videos: [video], proximo_cursor: null, fluxos: []});
  render(<InsightsCanal canal="A" consulta=""/>);
  const tabela = await screen.findByRole("table", {name: /Catálogo de vídeos/});
  const botoes = within(tabela).getAllByRole("button").map((b) => b.textContent?.replace(/[▲▼]/g, ""));
  expect(botoes).toEqual(["Vídeo", "Publicação", "Views no período", "Views D+7", "% assistido", "Retenção na abertura", "Comentários"]);
});

it("ordenar por percentual ou abertura sem formato avisa que longos e Shorts se misturam", async () => {
  servir(resumo, {videos: [video], proximo_cursor: null, fluxos: []});
  const { unmount } = render(<InsightsCanal canal="A" consulta="ordem=percentual_assistido"/>);
  expect(await screen.findByText("Longos e Shorts juntos: filtre por formato para comparar.")).toBeTruthy();
  unmount();
  render(<InsightsCanal canal="A" consulta="ordem=retencao_abertura&formato=short"/>);
  await screen.findByRole("table", {name: /Catálogo de vídeos/});
  expect(screen.queryByText(/Longos e Shorts juntos/)).toBeNull();
});

it("filtros de formato e fluxo na URL; fluxo repetido aparece uma vez e vazio não vai à API", async () => {
  const fetcher = vi.fn(async (url: string) => Response.json(url.includes("/resumo") ? resumo :
    {videos: [video], proximo_cursor: null, fluxos: [{id: "padrao", nome: "Padrão"}, {id: "padrao", nome: "Padrão (antigo)"}, {id: "gancho", nome: "Gancho"}]}));
  vi.stubGlobal("fetch", fetcher);
  render(<InsightsCanal canal="A" consulta="formato=&fluxo=&inicio=2026-10-01&fim=2026-10-28"/>);
  await screen.findByLabelText("Fluxo");
  await waitFor(() => expect((screen.getByLabelText("Fluxo") as HTMLSelectElement).options.length).toBe(3));
  const fluxo = screen.getByLabelText("Fluxo") as HTMLSelectElement;
  expect([...fluxo.options].map((o) => o.textContent)).toEqual(["Todos os fluxos", "Padrão", "Gancho"]);
  expect(fluxo.name).toBe("fluxo");
  const formato = screen.getByLabelText("Formato") as HTMLSelectElement;
  expect([...formato.options].map((o) => o.value)).toEqual(["", "longo", "short"]);
  const chamada = fetcher.mock.calls.map((c) => c[0]).find((u) => u.includes("/videos?"))!;
  expect(chamada).not.toContain("fluxo=");
  expect(chamada).not.toContain("formato=");
});

it("clicar na linha abre a página do vídeo e preserva o período", async () => {
  servir(resumo, {videos: [video], proximo_cursor: null, fluxos: []});
  render(<InsightsCanal canal="A" consulta="inicio=2026-10-01&fim=2026-10-28"/>);
  const link = await screen.findByRole("link", {name: "Vídeo Um"});
  fireEvent.click(link.closest("tr")!.querySelectorAll("td")[3]);
  expect(push).toHaveBeenCalledWith("/canais/A/videos/v1?inicio=2026-10-01&fim=2026-10-28");
});

it("descarta leitura lenta de A depois da troca para B", async () => {
  let liberar!: (value: Response)=>void;
  vi.stubGlobal("fetch",vi.fn((url:string)=>{
    if(url.startsWith("/api/canais/A/resumo")) return new Promise<Response>(ok=>{liberar=ok;});
    return Promise.resolve(Response.json(url.includes("/resumo") ? {...resumo, views:99} : semVideos));
  }));
  const view=render(<InsightsCanal canal="A" consulta=""/>);
  view.rerender(<InsightsCanal canal="B" consulta=""/>);
  await screen.findByText("99");
  await act(async()=>liberar(Response.json(resumo)));
  expect(screen.queryByText("120")).toBeNull();
  expect(screen.getByText("99")).toBeTruthy();
});

it("recupera falha transitória e consulta o novo período", async () => {
  let tentativa=0;
  const fetcher=vi.fn(async (url:string)=>{
    if(!url.includes("/resumo")) return Response.json(semVideos);
    if(++tentativa===1) return Response.json({detail:"Fonte indisponível"},{status:503});
    return Response.json(resumo);
  });
  vi.stubGlobal("fetch",fetcher);
  const view=render(<InsightsCanal canal="A" consulta="inicio=2026-10-01&fim=2026-10-28"/>);
  fireEvent.click(await screen.findByRole("button",{name:"Tentar novamente"}));
  await screen.findByText("120");
  view.rerender(<InsightsCanal canal="A" consulta="inicio=2026-09-01&fim=2026-09-28"/>);
  expect(fetcher.mock.calls.map(c=>c[0])).toContain("/api/canais/A/resumo?inicio=2026-09-01&fim=2026-09-28");
});

it("oferece primeira página com filtros quando o cursor fica desatualizado", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.includes("/resumo") ? Response.json(resumo) :
    Response.json({error: {code: "cursor_desatualizado", message: "Os resultados foram atualizados."}}, {status: 409})));
  const filtros = "busca=externo&ordem=resultado&inicio=2026-10-01&fim=2026-10-28";
  render(<InsightsCanal canal="A" consulta={filtros + "&cursor=antigo"}/>);

  expect((await screen.findByRole("alert")).textContent).toContain("Os resultados foram atualizados.");
  const primeira = screen.getByRole("link", {name: "Primeira página"});
  expect(primeira.getAttribute("href")).toBe("/canais/A?" + filtros);
  expect(screen.queryByRole("button", {name: "Tentar novamente"})).toBeNull();
});

it("mostra indisponibilidade do ranking junto aos totais válidos", async () => {
  servir({...resumo, estado_ranking: "falha_temporaria"});
  render(<InsightsCanal canal="A" consulta=""/>);

  expect(await screen.findByText(/Ranking temporariamente indisponível/)).toBeTruthy();
  expect(screen.getByText("120")).toBeTruthy();
});
