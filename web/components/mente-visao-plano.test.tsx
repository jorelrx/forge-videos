import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MenteVisaoPlano } from "./mente-visao-plano";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a>,
}));

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const USO = { geracoes: 1, max_geracoes: 7, geracoes_hoje: 0, meta_dia: 1, shorts: 2, max_shorts: 7, publicacoes_7_dias: 2, max_publicacoes: 14 };
const bloco = (razao: number | null) => ({ amostra: 4, mediana: 1, mediana_canal: 1, razao, pct_mediana: null });
const versao = (extra: object = {}) => ({
  fluxo_id: "padrao", versao: "aaaaaaaaaaaa", nome: "Fluxo padrão", descricao: "", instrucoes: "", estado: "aprovado", origem: "embutido",
  raciocinio: null, licoes: [], base_fluxo_id: null, decidido_por: null, decidido_em: null, motivo: null, atual: true, runs: [],
  placar: [{ fluxo_id: "padrao", versao: "aaaaaaaaaaaa", formato: "longo", videos: [], d7: bloco(1.6), d28: bloco(null), confianca_maxima: "media" }],
  atualizado_em: null, ...extra,
});

function instalar(cal: object, exp: object) {
  vi.stubGlobal("fetch", vi.fn<typeof fetch>(async (entrada) => {
    const caminho = new URL(String(entrada), "http://localhost").pathname;
    const corpo = caminho.endsWith("/calendario") ? cal : caminho.endsWith("/experimentos") ? exp : null;
    if (!corpo) throw new Error("rota não prevista " + caminho);
    return new Response(JSON.stringify(corpo), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
}

const emDias = (dias: number) => new Date(Date.now() + dias * 86400000).toISOString();

describe("Visão geral: plano", () => {
  it("mostra pendentes com atalho, uso da semana, próximos 7 dias e placar", async () => {
    const agendado = (id: string, titulo: string, dias: number) => ({
      run_id: id, titulo, formato: "longo", publicar_em: emDias(dias), video_id: "v", etapa: "concluida",
      origem: "mente", fluxo: {}, pode_cancelar: true,
    });
    instalar(
      { agendados: [agendado("r1", "Dentro", 3), agendado("r2", "Fora", 20)], em_producao: [], prontos: [], uso_semana: USO },
      { versoes: [versao(), versao({ versao: "bbbbbbbbbbbb", nome: "Outro", estado: "experimental", placar: [] })], atualizado_em: null },
    );
    const abrir = vi.fn();
    const user = userEvent.setup();
    render(<MenteVisaoPlano canal="UC1" pendentes={2} uso={USO} onAbrirDecisoes={abrir}/>);
    const precisa = screen.getByRole("region", { name: "Precisa de você" });
    expect(within(precisa).getByText(/2 decisões pendentes/)).not.toBeNull();
    await user.click(within(precisa).getByRole("button", { name: "Abrir Decisões" }));
    expect(abrir).toHaveBeenCalled();
    const uso = screen.getByRole("region", { name: "Uso da semana" });
    expect(within(uso).getByText("Vídeo do dia")).not.toBeNull();
    expect(within(uso).getByText("0 de 1")).not.toBeNull();
    expect(within(uso).getByText("1 de 7")).not.toBeNull();
    expect(within(uso).getByText("2 de 7")).not.toBeNull();
    expect(within(uso).getByText("2 de 14")).not.toBeNull();
    const prox = screen.getByRole("region", { name: "Próximos 7 dias" });
    expect(await within(prox).findByText("Dentro")).not.toBeNull();
    expect(within(prox).queryByText("Fora")).toBeNull();
    const placar = screen.getByRole("region", { name: "Placar dos experimentos" });
    expect(await within(placar).findByText("1,6× a mediana")).not.toBeNull();
    expect(within(placar).getByText("Confiança média")).not.toBeNull();
    expect(within(placar).queryByText("Outro")).toBeNull();
  });

  it("sem pendentes diz que nada espera por você", () => {
    instalar({ agendados: [], em_producao: [], prontos: [], uso_semana: USO }, { versoes: [], atualizado_em: null });
    render(<MenteVisaoPlano canal="UC1" pendentes={0} uso={null} onAbrirDecisoes={() => {}}/>);
    expect(screen.getByText("Nada espera por você.")).not.toBeNull();
    expect(screen.queryByRole("button", { name: "Abrir Decisões" })).toBeNull();
  });
});
