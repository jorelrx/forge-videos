import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MentePorque } from "./mente-porque";
import { ApiError } from "../lib/api";
import type { FontesPorque, PorqueVideo } from "../lib/mente-porque";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a>,
}));

afterEach(cleanup);

const COMPLETO: PorqueVideo = {
  run_id: "r1", titulo: "O cálculo de Newton", formato: "longo",
  sessao: { id: "s1", tipo: "pedido_video", iniciada_em: "2026-12-04T09:00:00+00:00", pedido: "Newton e a maçã" },
  pauta: { pergunta: "Quem inventou o cálculo?", recorte: "Newton contra Leibniz", promessa: "Você vai entender a disputa", blocos: ["Gancho", "Disputa"] },
  justificativa: "Tema pedido pelo público.",
  licoes: [{ id: 3, texto: "Perguntas no gancho retêm mais" }],
  fluxo: { id: "padrao", nome: "Padrão", versao: "abc", estado: "aprovado", metrica_alvo_efetiva: "views_d7" },
  acervo: { consultas: ["newton"], sustentado: true, recebidas: 40, aprovadas: 9, livros: ["Principia", "Opticks", "A", "B"],
    passagens: [{ path: "principia/1", trecho: "Trecho sobre fluxões" }] },
  demanda: {
    verificacao: { termo: "newton", total_sugestoes: 0, interrogativas: [], mediana_views: 805541.5, videos_concorrentes: 20 },
    pesquisas: [{ termo: "dizer não sem culpa", total_sugestoes: 2, interrogativas: ["como dizer nao sem culpa"], mediana_views: 30700, videos_concorrentes: 20 }],
  },
  variedade: null,
  sinais: ["Shorts em alta", "Queda de retenção"],
  tese: { texto: "Newton e Leibniz chegaram juntos.", eixo: null },
  short: null,
};

const fontes = (v: PorqueVideo | Error): FontesPorque => ({
  referencias: vi.fn().mockResolvedValue({ referencias: [] }),
  porque: vi.fn(() => (v instanceof Error ? Promise.reject(v) : Promise.resolve(v))),
});

const montar = (v: PorqueVideo | Error, extra: Partial<Parameters<typeof MentePorque>[0]> = {}) =>
  render(<MentePorque canal="UC1" runId="r1" fontes={fontes(v)} onFechar={vi.fn()} onAbrirSessao={vi.fn()} {...extra} />);

describe("MentePorque", () => {
  it("mostra os cinco passos, acervo, demanda, legenda da promessa e link da execução", async () => {
    montar(COMPLETO);
    for (const t of ["1. O que a Mente leu", "2. Por que este tema", "3. O acervo sustenta?", "4. A pauta", "5. A tese do roteiro"]) {
      expect(await screen.findByRole("heading", { name: t })).not.toBeNull();
    }
    expect(screen.getByText("Seu pedido: Newton e a maçã")).not.toBeNull();
    expect(screen.getByText("9 de 40 passagens aprovadas, 4 livros")).not.toBeNull();
    expect(screen.getByText(/sinais relativos, sem volume de busca/)).not.toBeNull();
    expect(screen.getByText(/a tese que a Mente propôs/)).not.toBeNull();
    expect(screen.getByText(/a tese que o roteirista escreveu a partir da pauta e da pesquisa/)).not.toBeNull();
    expect(screen.getByRole("link", { name: "Abrir execução" })).not.toBeNull();
    expect(screen.getByText(/"dizer não sem culpa": 2 sugestões do YouTube; perguntas: "como dizer nao sem culpa"; concorrência: mediana de 30,7 mil views em 20 vídeos/)).not.toBeNull();
    expect(screen.getByText(/"newton": nenhuma sugestão do YouTube; concorrência: mediana de 805,5 mil views em 20 vídeos/)).not.toBeNull();
    expect(screen.getByText(/Fluxo: Padrão \(Aprovado\) · métrica-alvo: Views D\+7/)).not.toBeNull();
  });

  it("mostra origem, eixo, família e novidade", async () => {
    montar({ ...COMPLETO, variedade: { origem: "reserva_acervo", eixo: "ciencia", familia: "disputas",
      autores_principais: ["Newton", "Leibniz"], novidade: "julgada", motivo: "Eixo novo." } });
    await screen.findByRole("heading", { name: "2. Por que este tema" });
    expect(screen.getByText("Origem: Reserva do acervo")).not.toBeNull();
    expect(screen.getByText("Eixo: ciencia")).not.toBeNull();
    expect(screen.getByText("Família de assunto: disputas")).not.toBeNull();
    expect(screen.getByText("Autores principais: Newton, Leibniz")).not.toBeNull();
    expect(screen.getByText("Novidade: julgada")).not.toBeNull();
  });

  it("novidade não julgada avisa que o juiz falhou", async () => {
    montar({ ...COMPLETO, variedade: { origem: "criador", eixo: null, familia: null,
      autores_principais: [], novidade: "nao_julgada", motivo: null } });
    await screen.findByRole("heading", { name: "2. Por que este tema" });
    expect(screen.getByText("Origem: Pedido ou ideia do criador")).not.toBeNull();
    expect(screen.getByText("Novidade não julgada (o juiz falhou)")).not.toBeNull();
    expect(screen.queryByText(/^Eixo:/)).toBeNull();
  });

  it("mostra o motivo do juiz e as travas do momento da escolha", async () => {
    montar({ ...COMPLETO, variedade: { origem: "estudo", eixo: "estoicismo", familia: "morte",
      autores_principais: ["Seneca"], novidade: "julgada", motivo: "Assunto novo no canal.",
      travas: { eixos_travados: ["autoconhecimento"], autores_travados: ["Epictetus", "Laozi"],
        familias_recentes: ["trabalho", "lazer"] } } });
    await screen.findByRole("heading", { name: "2. Por que este tema" });
    expect(screen.getByText("Motivo do juiz: Assunto novo no canal.")).not.toBeNull();
    expect(screen.getByText("Travas no momento: eixos autoconhecimento; autores Epictetus, Laozi; "
      + "famílias recentes trabalho, lazer")).not.toBeNull();
  });

  it("travas vazias dizem nenhuma e partes vazias somem", async () => {
    montar({ ...COMPLETO, variedade: { origem: "estudo", eixo: "estoicismo", familia: null,
      autores_principais: [], novidade: "julgada", motivo: null,
      travas: { eixos_travados: [], autores_travados: ["Epictetus"], familias_recentes: [] } } });
    await screen.findByRole("heading", { name: "2. Por que este tema" });
    expect(screen.getByText("Travas no momento: autores Epictetus")).not.toBeNull();
    expect(screen.queryByText(/Motivo do juiz/)).toBeNull();
  });

  it("travas sem nada travado dizem nenhuma; run antiga sem travas não mostra a linha", async () => {
    const { unmount } = montar({ ...COMPLETO, variedade: { origem: "estudo", eixo: "estoicismo", familia: null,
      autores_principais: [], novidade: "julgada", motivo: "m",
      travas: { eixos_travados: [], autores_travados: [], familias_recentes: [] } } });
    await screen.findByRole("heading", { name: "2. Por que este tema" });
    expect(screen.getByText("Travas no momento: nenhuma")).not.toBeNull();
    unmount();
    montar({ ...COMPLETO, variedade: { origem: "estudo", eixo: "estoicismo", familia: null,
      autores_principais: [], novidade: "julgada", motivo: "m" } });
    await screen.findByRole("heading", { name: "2. Por que este tema" });
    expect(screen.queryByText(/Travas no momento/)).toBeNull();
  });

  it("sem variedade não mostra o bloco", async () => {
    montar(COMPLETO);
    await screen.findByRole("heading", { name: "2. Por que este tema" });
    expect(screen.queryByText(/^Origem:/)).toBeNull();
    expect(screen.queryByText(/Novidade/)).toBeNull();
  });

  it("sem contagem de passagens não mostra interrogação", async () => {
    montar({ ...COMPLETO, acervo: { ...COMPLETO.acervo!, aprovadas: null, recebidas: null } });
    await screen.findByRole("heading", { name: "3. O acervo sustenta?" });
    expect(screen.queryByText(/\?\sde/)).toBeNull();
    expect(screen.queryByText(/passagens aprovadas/)).toBeNull();
  });

  it("sem passo gerar_video mostra a nota de raciocínio e mantém os passos 4 e 5", async () => {
    montar({ ...COMPLETO, justificativa: null, acervo: null, demanda: null });
    expect(await screen.findByText("O raciocínio desta escolha não foi gravado.")).not.toBeNull();
    expect(screen.queryByRole("heading", { name: "2. Por que este tema" })).toBeNull();
    expect(screen.getByRole("heading", { name: "4. A pauta" })).not.toBeNull();
    expect(screen.getByRole("heading", { name: "5. A tese do roteiro" })).not.toBeNull();
  });

  it("plano não rodado", async () => {
    montar({ ...COMPLETO, tese: null });
    expect(await screen.findByText("O plano ainda não rodou.")).not.toBeNull();
  });

  it("Short tem a proposta e o link do longo de origem", async () => {
    montar({ ...COMPLETO, formato: "short", pauta: null, justificativa: null, acervo: null, demanda: null,
      short: { gancho: "Você sabia?", ideia: "A disputa", trecho: "trecho literal", origem_run_id: "r0", origem_titulo: "Longo de origem" } });
    expect(await screen.findByRole("heading", { name: "2. A proposta de Short" })).not.toBeNull();
    expect(screen.getByRole("heading", { name: "3. A tese do roteiro" })).not.toBeNull();
    expect(screen.getByRole("link", { name: "Longo de origem" })).not.toBeNull();
  });

  it("404 diz que não foi gerado pela Mente", async () => {
    montar(new ApiError({ status: 404, code: "x", message: "m" }));
    expect(await screen.findByText("Este vídeo não foi gerado pela Mente.")).not.toBeNull();
  });

  it("outro erro oferece tentar novamente", async () => {
    const f = fontes(new ApiError({ status: 500, code: "x", message: "m" }));
    render(<MentePorque canal="UC1" runId="r1" fontes={f} onFechar={vi.fn()} onAbrirSessao={vi.fn()} />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Tentar novamente" }));
    await waitFor(() => expect(f.porque).toHaveBeenCalledTimes(2));
  });

  it("Esc chama onFechar e o rodapé abre a sessão", async () => {
    const onFechar = vi.fn();
    const onAbrirSessao = vi.fn();
    montar(COMPLETO, { onFechar, onAbrirSessao });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Ver a sessão no Histórico" }));
    expect(onAbrirSessao).toHaveBeenCalledWith("s1");
    await user.keyboard("{Escape}");
    expect(onFechar).toHaveBeenCalledTimes(1);
  });
});

describe("MentePorque: indicação", () => {
  const IND = {
    id: "i1", estado: "usada", origem: "estudo", agente: "estudos", tema: "T", titulo: "T", promessa: "P",
    eixo: "ciencia", familia: "disputas", autores_principais: ["Newton"], livros: ["Principia"],
    verificada_em: "2026-12-03T12:00:00+00:00", criada_em: "2026-12-02T12:00:00+00:00",
    novidade: { julgada: true, motivo: "Assunto novo.", julgada_em: "2026-12-03T12:00:00+00:00", mesmo_assunto_de_titulo: null },
    evidencia: {
      licoes: [{ id: 3, texto: "Regra da lição" }], videos: [{ video_id: "abcdefghijk", titulo: "Vídeo estudado X" }],
      dado_canal: { video_id: "zzzzzzzzzzz", medida: "views", periodo: "D+7", amostra: 12, video_titulo: "Meu vídeo" },
      ideia_board: "Ideia guardada", demanda: { total_sugestoes: 4 }, pedido: null,
    },
  };

  it("mostra quem indicou e a evidência com link", async () => {
    montar({ ...COMPLETO, indicacao: IND });
    expect(await screen.findByRole("heading", { name: "Indicação" })).not.toBeNull();
    // A origem igual ao agente não se repete entre parênteses.
    expect(screen.getByText(/^Indicada por Estudos em/)).not.toBeNull();
    expect(screen.queryByText(/\(Estudos\)/)).toBeNull();
    expect(screen.getByText("Regra da lição")).not.toBeNull();
    expect(screen.getByRole("link", { name: "Vídeo estudado X" }).getAttribute("href")).toBe("https://www.youtube.com/watch?v=abcdefghijk");
    expect(screen.getByRole("link", { name: "Meu vídeo" }).getAttribute("href")).toBe("/canais/UC1/videos/zzzzzzzzzzz");
    expect(screen.getByText(/views · D\+7 · n=12/)).not.toBeNull();
    expect(screen.getByText(/Ideia do Board: Ideia guardada/)).not.toBeNull();
    expect(screen.getByText(/4 sugestões do YouTube/)).not.toBeNull();
    expect(screen.getByText(/: Principia · autores principais: Newton/)).not.toBeNull();
    expect(screen.getByText(/Juiz: julgada · família disputas/)).not.toBeNull();
  });

  it("indicação do pedido ou da conversa usa o nome da sessão", async () => {
    montar({ ...COMPLETO, indicacao: { ...IND, origem: "criador", agente: "pedido_video" } });
    expect(await screen.findByText(/^Indicada por Pedido de vídeo \(Pedido ou ideia do criador\) em/)).not.toBeNull();
    cleanup();
    montar({ ...COMPLETO, indicacao: { ...IND, origem: "criador", agente: "conversa" } });
    expect(await screen.findByText(/^Indicada por Conversa \(Pedido ou ideia do criador\) em/)).not.toBeNull();
  });

  it("run sem indicação não mostra o passo", async () => {
    montar({ ...COMPLETO, indicacao: null });
    await screen.findByRole("heading", { name: "2. Por que este tema" });
    expect(screen.queryByRole("heading", { name: "Indicação" })).toBeNull();
  });

  it("indicação não julgada diz que o juiz falhou", async () => {
    montar({ ...COMPLETO, indicacao: { ...IND, novidade: { ...IND.novidade, julgada: false, motivo: null, julgada_em: null } } });
    await screen.findByRole("heading", { name: "Indicação" });
    expect(screen.getByText("Indicação não julgada: o juiz falhou")).not.toBeNull();
  });
});
