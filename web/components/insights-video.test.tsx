import { afterEach, it, expect, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { InsightsVideo } from "./insights-video";

const { push } = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

afterEach(() => { vi.unstubAllGlobals(); push.mockClear(); });

const detalhe = {
  video: {video_id: "ext", titulo: "Externo", thumbnail: null, publicado_em: "2026-11-24", views_total: 50, comentarios_total: 0, curtidas_total: 1},
  estado: "atualizado", inicio: "2026-11-24", fim: "2026-11-30", ultima_atualizacao: null,
  serie: [], observacoes: [], retencao: [], janelas: {d7: [], d28: []},
};

const curva = Array.from({length: 100}, (_, i) => ({ponto: i + 1, proporcao: Math.max(0.03, 1 - i / 50), relativa: null}));
const historico = {
  video_id: "ext", fluxo_id: "padrao", fluxo_nome: "Padrão", formato: "longo", duracao_s: 700, publicado_em: "2026-11-24", periodo: "d7",
  inicio: "2026-11-24", fim: "2026-11-30", fechado: true,
  totais: {views: 43, views_engajadas: 40, minutos: 42, duracao_media_s: 82, percentual_assistido: 11.7, comentarios: 0, curtidas: 1,
    compartilhamentos: 0, inscritos_ganhos: 0, inscritos_perdidos: 0, origem: "janela", janela_origem: "analytics"},
  mediana_formato: {valor: 16, n: 5}, razao: 2.7,
  dias: [{dia: "2026-11-24", views: 31, minutos: 30}, {dia: "2026-11-25", views: 4, minutos: 5}], dias_gravados: 2,
  retencao: {pontos: curva, abertura: 0.391, abertura_segundos: 30, lida_em: "2026-12-01T10:00:00Z"},
  trafego: [{origem: "YT_SEARCH", rotulo: "Pesquisa do YouTube", views: 16, minutos: 10}, {origem: "SHORTS", rotulo: "Feed de Shorts", views: 5, minutos: 2}],
  trafego_periodo: {inicio: "2026-11-24", fim: "2026-11-30"},
  secoes: [{secao: "Gancho", titulo: "Gancho", inicio_s: 0, fim_s: 60}, {secao: "Nucleo", titulo: "Núcleo", inicio_s: 60, fim_s: 700}],
  coleta: {coletado_em: "2026-12-01T10:00:00Z", dias_lidos_ate: "2026-11-30"},
};

const servir = (h: object = historico, d: object = detalhe) => {
  const chamadas: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    chamadas.push(url);
    return Response.json(url.includes("/historico") ? h : d);
  }));
  return chamadas;
};
const indicador = (nome: string) =>
  screen.getAllByText(nome).find((e) => e.classList.contains("indicador-rotulo"))!.closest(".indicador") as HTMLElement;

it("retorna à mesma página de resultados e distingue medidas ausentes", async () => {
  servir({...historico, retencao: null, trafego: [], dias: []});
  render(<InsightsVideo canal="A" videoId="ext" consulta="cursor=dois&busca=externo"/>);
  await screen.findByRole("heading", {name: "Externo"});
  expect(screen.getByRole("link", {name: "Voltar ao catálogo"}).getAttribute("href")).toBe("/canais/A?cursor=dois&busca=externo");
});

it("seletor de período vai à URL e mostra o intervalo e a janela aberta", async () => {
  const chamadas = servir({...historico, fechado: false});
  render(<InsightsVideo canal="A" videoId="ext" consulta="busca=x&periodo=d28"/>);
  await screen.findByRole("heading", {name: "Externo"});
  await screen.findByText("Janela ainda aberta");
  expect(chamadas.some((u) => u.includes("/videos/ext/historico?periodo=d28"))).toBe(true);
  expect(screen.getByRole("button", {name: "28 primeiros dias"}).getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByText("24/11 a 30/11")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: "Desde a publicação"}));
  const destino = push.mock.calls[0][0] as string;
  expect(destino).toContain("/canais/A/videos/ext?");
  expect(destino).toContain("periodo=tudo");
  expect(destino).toContain("busca=x");
});

it("indicadores: views com razão, abertura, duração média, minutos e comentários", async () => {
  servir();
  render(<InsightsVideo canal="A" videoId="ext" consulta=""/>);
  await screen.findByRole("group", {name: "Curva de retenção do vídeo"});
  expect(within(indicador("Views")).getByText("43")).toBeTruthy();
  expect(within(indicador("Views")).getByText("2,7× a mediana dos longos (16)")).toBeTruthy();
  expect(within(indicador("Ainda assistindo aos 30 s")).getByText("39%")).toBeTruthy();
  expect(within(indicador("Duração média")).getByText("1:22")).toBeTruthy();
  expect(within(indicador("Duração média")).getByText("11,7% do vídeo")).toBeTruthy();
  expect(within(indicador("Minutos assistidos")).getByText("42")).toBeTruthy();
  expect(within(indicador("Comentários")).getByText("1 curtida")).toBeTruthy();
  expect(screen.queryByText("Soma dos dias lidos")).toBeNull();
});

it("sem razão não há comparação; Short usa 3 s; sem duração some o % do vídeo", async () => {
  servir({...historico, formato: "short", duracao_s: null, razao: null,
    retencao: {...historico.retencao, abertura_segundos: 3, abertura: null}});
  render(<InsightsVideo canal="A" videoId="ext" consulta=""/>);
  await screen.findByRole("group", {name: "Curva de retenção do vídeo"});
  expect(screen.queryByText(/a mediana dos/)).toBeNull();
  expect(within(indicador("Ainda assistindo aos 3 s")).getByText("—")).toBeTruthy();
  expect(screen.queryByText(/% do vídeo$/)).toBeNull();
  // sem duração: eixo em % do vídeo, sem marcador de abertura nem faixas
  expect(document.querySelector("[data-marcador]")).toBeNull();
  expect(document.querySelector("[data-faixa]")).toBeNull();
});

it("origem dias ou misto avisa a soma dos dias", async () => {
  servir({...historico, totais: {...historico.totais, origem: "misto"}});
  render(<InsightsVideo canal="A" videoId="ext" consulta=""/>);
  expect(await screen.findByText("Soma dos dias lidos")).toBeTruthy();
});

it("retenção: marcador da abertura, seções como faixas, nota de amostra pequena e tabela gêmea", async () => {
  servir();
  render(<InsightsVideo canal="A" videoId="ext" consulta=""/>);
  await screen.findByRole("group", {name: "Curva de retenção do vídeo"});
  expect(document.querySelector("[data-marcador]")).toBeTruthy();
  expect(screen.getAllByText("30 s").length).toBeGreaterThan(0);
  expect(document.querySelectorAll("[data-faixa]").length).toBe(2);
  // rótulo da faixa é o nome da seção; o título do capítulo fica na dica
  const rotulos = [...document.querySelectorAll(".grafico-banda-rotulo")].map(t => t.textContent);
  expect(rotulos[0]).toBe("Gancho");
  expect(rotulos[1]).not.toBe("Núcleo");
  expect([...document.querySelectorAll("[data-faixa] title")].map(t => t.textContent)).toEqual(["Gancho", "Núcleo"]);
  expect(screen.getByText(/Com 43 views, cada degrau da curva é uma ou duas pessoas/)).toBeTruthy();
  const painel = screen.getByRole("region", {name: "Retenção: quem continua assistindo"});
  fireEvent.click(within(painel).getByRole("button", {name: "Ver como tabela"}));
  expect(within(painel).getByRole("table")).toBeTruthy();
  expect(screen.queryByText("Retenção por posição no vídeo")).toBeNull();
});

it("sem nota de amostra pequena com 100 views ou mais", async () => {
  servir({...historico, totais: {...historico.totais, views: 150}});
  render(<InsightsVideo canal="A" videoId="ext" consulta=""/>);
  await screen.findByRole("group", {name: "Curva de retenção do vídeo"});
  expect(screen.queryByText(/cada degrau da curva/)).toBeNull();
});

it("estados vazios de curva, tráfego e dias", async () => {
  servir({...historico, retencao: null, trafego: [], trafego_periodo: null, dias: []});
  render(<InsightsVideo canal="A" videoId="ext" consulta=""/>);
  expect(await screen.findByText("Curva ainda não coletada")).toBeTruthy();
  expect(screen.getByText("Origem do tráfego ainda não coletada")).toBeTruthy();
  expect(screen.getByText("Dias ainda não coletados")).toBeTruthy();
});

it("views por dia com marca de 16/11 e tráfego em português com o período lido", async () => {
  servir({...historico, periodo: "tudo", inicio: "2026-11-14", fim: "2026-11-18",
    dias: ["2026-11-14", "2026-11-15", "2026-11-16", "2026-11-17", "2026-11-18"].map((dia, i) => ({dia, views: i + 1, minutos: i}))});
  render(<InsightsVideo canal="A" videoId="ext" consulta="periodo=tudo"/>);
  await screen.findByRole("group", {name: "Views por dia"});
  expect(screen.getByText("Contagem de views mudou")).toBeTruthy();
  expect(screen.getByRole("group", {name: "Origem do tráfego"})).toBeTruthy();
  const painel = screen.getByRole("region", {name: "De onde vieram as views"});
  fireEvent.click(within(painel).getByRole("button", {name: "Ver como tabela"}));
  expect(within(painel).getByText("Pesquisa do YouTube")).toBeTruthy();
  expect(within(painel).getByText(/24\/11 a 30\/11/)).toBeTruthy();
  const dias = screen.getByRole("region", {name: "Views por dia"});
  fireEvent.click(within(dias).getByRole("button", {name: "Ver como tabela"}));
  expect(within(dias).getByRole("table")).toBeTruthy();
});

it("mantém pauta de origem e medições manuais", async () => {
  const manual = {medida: "views", valor: 12, unidade: "views", origem: "Medição manual", inicio: "2026-11-24", fim: "2026-11-30",
    inicio_efetivo: null, fim_efetivo: null, cobertura: null, lido_em: "2026-12-01T10:00:00Z", video_id: "ext", evidencia: ""};
  servir(historico, {...detalhe, janelas: {d7: [manual], d28: []},
    episodio_board: {aprovacao_id: "1", revisao: 2, titulo: "T", promessa: "Promessa X", recorte: "Recorte Y", abertura: "Abertura Z", decisao: null, abertura_sha256: null}});
  render(<InsightsVideo canal="A" videoId="ext" consulta=""/>);
  expect(await screen.findByText("Pauta de origem")).toBeTruthy();
  expect(screen.getByText("Promessa X")).toBeTruthy();
  expect(screen.getByText("Medições manuais")).toBeTruthy();
  expect(screen.getByText(/Visualizações · 12/)).toBeTruthy();
});

it("diz a fonte e a data de leitura dos indicadores e rotula os totais do cabeçalho", async () => {
  servir();
  render(<InsightsVideo canal="A" videoId="ext" consulta=""/>);
  await screen.findByRole("group", {name: "Curva de retenção do vídeo"});
  expect(screen.getByText(/Fonte: YouTube Analytics, janela fechada de 7 dias · lido em /)).toBeTruthy();
  expect(screen.getByText(/Totais no YouTube, desde a publicação/)).toBeTruthy();
});

it("origem em dias muda a fonte; sem data de leitura omite o 'lido em'", async () => {
  servir({...historico, totais: {...historico.totais, origem: "dias"}, coleta: {coletado_em: null, dias_lidos_ate: null}});
  render(<InsightsVideo canal="A" videoId="ext" consulta=""/>);
  const linha = await screen.findByText("Fonte: YouTube Analytics, soma dos dias lidos");
  expect(linha.textContent).not.toContain("lido em");
});

it("mais de 93 dias não repete a tabela e 'tudo' não mostra janela aberta", async () => {
  const dias = Array.from({length: 100}, (_, i) => ({dia: new Date(Date.UTC(2026, 5, 1 + i)).toISOString().slice(0, 10), views: 1, minutos: 1}));
  servir({...historico, periodo: "tudo", fechado: false, inicio: "2026-06-01", fim: dias[99].dia, dias});
  render(<InsightsVideo canal="A" videoId="ext" consulta="periodo=tudo"/>);
  const painel = await screen.findByRole("region", {name: "Views por dia"});
  expect(within(painel).getAllByRole("table").length).toBe(1);
  expect(within(painel).queryByRole("button", {name: "Ver como tabela"})).toBeNull();
  expect(screen.queryByText("Janela ainda aberta")).toBeNull();
});

it("o selo de fluxo vem do histórico e a fonte diz Medição manual", async () => {
  servir({...historico, fluxo_nome: "Fluxo do canal", totais: {...historico.totais, janela_origem: "manual"}});
  render(<InsightsVideo canal="A" videoId="ext" consulta=""/>);
  expect(await screen.findByText("Fluxo Fluxo do canal")).toBeTruthy();
  expect(screen.getByText(/Fonte: Medição manual, janela fechada de 7 dias/)).toBeTruthy();
  expect(screen.queryByText(/Fonte: YouTube Analytics, janela/)).toBeNull();
});

it("a nota de dias conta só os gravados, não os preenchidos com zero", async () => {
  servir({...historico, dias_gravados: 0,
    dias: ["2026-11-24", "2026-11-25", "2026-11-26"].map(dia => ({dia, views: 0, minutos: 0}))});
  render(<InsightsVideo canal="A" videoId="ext" consulta=""/>);
  expect(await screen.findByText(/0 dias com registro/)).toBeTruthy();
});
