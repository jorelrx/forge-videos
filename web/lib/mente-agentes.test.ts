import { describe, expect, it } from "vitest";
import { linhaDoAgente, rotuloSessao, ROTULO_AGENTE } from "./mente-agentes";
import type { ItemAgente, RodadaAgente } from "./mente";

const AGORA = new Date("2026-12-07T12:00:00+00:00");
const hora = (iso: string) => new Date(iso).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });

function rodada(parcial: Partial<RodadaAgente> = {}): RodadaAgente {
  return {
    sessao_id: "s1", estado: "concluida", iniciada_em: "2026-12-07T09:00:00+00:00",
    terminada_em: "2026-12-07T09:04:00+00:00", resultado: null, erro_codigo: null, posicao: null, ...parcial,
  };
}
function item(parcial: Partial<ItemAgente> = {}): ItemAgente {
  return { agente: "produtor", ligado: true, proximo: null, rodada: null, ...parcial };
}

describe("linhaDoAgente", () => {
  it("linha concluída mostra hora e resultado", () => {
    const l = linhaDoAgente(item({ rodada: rodada({ resultado: "Gerou o vídeo." }) }), AGORA);
    expect(l.situacao).toBe("concluído " + hora("2026-12-07T09:04:00+00:00"));
    expect(l.detalhe).toBe("Gerou o vídeo.");
    expect(l.podeRodar).toBe(true);
  });

  it("linha na fila mostra a posição e não deixa rodar", () => {
    const l = linhaDoAgente(item({ rodada: rodada({ estado: "na_fila", terminada_em: null, posicao: 2 }) }), AGORA);
    expect(l.situacao).toBe("na fila (2º)");
    expect(l.podeRodar).toBe(false);
    const r = linhaDoAgente(item({ rodada: rodada({ estado: "em_andamento", terminada_em: null }) }), AGORA);
    expect(r.situacao).toBe("rodando");
    expect(r.podeRodar).toBe(false);
  });

  it("experimentos fora do dia mostra o dia da semana", () => {
    const l = linhaDoAgente(item({ agente: "experimentos", proximo: "2026-12-13T12:00:00+00:00" }), AGORA);
    expect(l.situacao).toBe("domingo");
    expect(l.podeRodar).toBe(true);
  });

  it("agente desligado sem rodada diz desligado e ainda pode rodar", () => {
    const l = linhaDoAgente(item({ ligado: false }), AGORA);
    expect(l.situacao).toBe("desligado");
    expect(l.podeRodar).toBe(true);
  });

  it("falha usa o texto do erro", () => {
    const l = linhaDoAgente(item({ rodada: rodada({ estado: "falhou", erro_codigo: "sem_video_do_dia" }) }), AGORA);
    expect(l.situacao).toBe("falhou " + hora("2026-12-07T09:04:00+00:00"));
    expect(l.detalhe).toMatch(/vídeo/);
    expect(l.detalhe).not.toMatch(/não reconhecida/);
  });
});

describe("rotuloSessao", () => {
  it("rotuloSessao cobre os tipos antigos", () => {
    expect(rotuloSessao("ciclo_diario")).toBe("Ciclo diário");
    expect(rotuloSessao("ciclo_semanal")).toBe("Ciclo semanal");
    expect(rotuloSessao("ciclo_manual")).toBe("Ciclo manual");
    expect(rotuloSessao("pedido_video")).toBe("Pedido de vídeo");
    expect(rotuloSessao("conversa")).toBe("Conversa");
    expect(rotuloSessao("produtor")).toBe(ROTULO_AGENTE.produtor);
    expect(ROTULO_AGENTE.analista).toBe("Analista");
  });
});
