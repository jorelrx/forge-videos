import { afterEach, describe, expect, it, vi } from "vitest";
import {
  amostraPequena, COR_GRUPO_ETAPA, fontesFluxos, itensNotas, linhasEtapas, linhasPublico, linhasRodadas,
  nomeDoFluxo, ROTULO_DIMENSAO, ROTULO_GRUPO_ETAPA, rotuloFalha, type FluxoAnalise,
} from "./fluxos";

const mn = (mediana: number | null, n: number) => ({ mediana, n });
const NOTAS0 = Object.fromEntries(
  ["fact_check", "story", "retention", "canal", "pauta", "fluxo", "outras"].map((d) => [d, { total: 0, por_video: 0 }]),
);
const D_VAZIO = { amostra: 0, mediana: null, mediana_canal: null, razao: null, pct_mediana: null };

function fluxo(extra: Partial<FluxoAnalise> = {}): FluxoAnalise {
  return {
    fluxo_id: "padrao", versao: "abcdef1234567890", nome: "Padrão", descricao: null, instrucoes: null,
    estado: "aprovado", origem: "embutido", atual: true, versoes_do_fluxo: 1,
    producao: {
      fluxo_id: "padrao", versao: "abcdef1234567890", formato: "longo", gerados: 4, concluidos: 3, falhas: { audio_incomplete: 1 },
      rodadas: mn(2, 3), minutos_maquina: mn(100, 3), minutos_parede: mn(200, 3), tokens: mn(5000, 3),
      etapas: {
        pesquisa: mn(10, 3), roteiro: mn(30, 3), audio: mn(null, 0), imagens: mn(20, 3), montagem: mn(5, 3),
      },
      etapas_tabela: {},
      notas: { ...NOTAS0, story: { total: 3, por_video: 1.5 }, canal: { total: 1, por_video: 0.5 } },
    },
    pontos: [
      { run_id: "r1", status: "completed", tema: "Tema A", criado_em: "2026-12-02T15:00:00+00:00", rodadas: 2, minutos_maquina: 90, tokens: 4000, falha_codigo: null, falha_etapa: null },
      { run_id: "r2", status: "completed", tema: null, criado_em: "2026-12-03T15:00:00+00:00", rodadas: null, minutos_maquina: null, tokens: null, falha_codigo: null, falha_etapa: null },
      { run_id: "r3", status: "failed", tema: "Tema C", criado_em: "2026-12-04T15:00:00+00:00", rodadas: 0, minutos_maquina: 5, tokens: null, falha_codigo: "audio_incomplete", falha_etapa: "audio" },
    ],
    publico: {
      d7: { amostra: 3, mediana: 120, mediana_canal: 100, razao: 1.2, pct_mediana: null },
      d28: D_VAZIO,
      confianca_maxima: "media",
      pontos: [
        { run_id: "r1", video_id: "vid1", views_d7: 100, publicado_em: "2026-12-02T18:00:00+00:00" },
        { run_id: "rx", video_id: "vid2", views_d7: 140, publicado_em: null },
      ],
    },
    ...extra,
  };
}

const pequeno = fluxo({
  fluxo_id: "novo", nome: "Novo", versoes_do_fluxo: 2,
  producao: { ...fluxo().producao, gerados: 2, concluidos: 2, rodadas: mn(1, 2), notas: NOTAS0 },
  pontos: fluxo().pontos.slice(0, 1),
  publico: { d7: D_VAZIO, d28: D_VAZIO, confianca_maxima: "baixa", pontos: [] },
});

describe("nomeDoFluxo", () => {
  it("só o nome com uma versão; com várias, soma a versão curta", () => {
    expect(nomeDoFluxo(fluxo())).toBe("Padrão");
    expect(nomeDoFluxo(pequeno)).toBe("Novo · abcdef12");
  });
});

describe("rotuloFalha", () => {
  it("traduz os três códigos e devolve o resto", () => {
    expect(rotuloFalha("audio_incomplete")).toBe("áudio incompleto");
    expect(rotuloFalha("research_gate_failed")).toBe("pesquisa sem fontes suficientes");
    expect(rotuloFalha("script_gate_failed")).toBe("roteiro reprovado no gate");
    expect(rotuloFalha("xyz")).toBe("xyz");
    expect(rotuloFalha(null)).toBe("falhou");
  });
});

describe("linhasRodadas", () => {
  const [a, b] = linhasRodadas([fluxo(), pequeno]);
  it("um ponto por execução com valor; nulo não desenha; falha leva o valor e o motivo", () => {
    expect(a.pontos.map((p) => p.id)).toEqual(["r1", "r3"]);
    expect(a.pontos[0]).toMatchObject({ valor: 2, titulo: "Tema A", detalhe: "02/12" });
    expect(a.pontos[0].falhou).toBeUndefined();
    expect(a.pontos[1]).toMatchObject({ valor: 0, falhou: "áudio incompleto", titulo: "Tema C", detalhe: "04/12 · Áudio" });
  });
  it("nota conta só os pontos desenhados e a mediana vem só com n >= 3", () => {
    expect(a.nota).toBe("2 vídeos · mediana 2");
    expect(a.mediana).toBe(2);
    expect(b.nota).toBe("1 vídeo");
    expect(b.mediana).toBeNull();
  });
  it("sem tema vira Sem tema", () => {
    const f = fluxo({ pontos: [{ ...fluxo().pontos[0], tema: null }] });
    expect(linhasRodadas([f])[0].pontos[0].titulo).toBe("Sem tema");
  });
});

describe("linhasEtapas", () => {
  it("usa as medianas do grupo; grupo sem mediana vira null", () => {
    const [l] = linhasEtapas([fluxo()]);
    expect(l.valores).toEqual({ pesquisa: 10, roteiro: 30, audio: null, imagens: 20, montagem: 5 });
    expect(l.nota).toBe("3 vídeos");
  });
  it("grupo com menos de 3 vídeos não desenha; a nota usa o menor n e avisa amostra pequena", () => {
    const f = fluxo();
    f.producao.etapas = { pesquisa: mn(10, 2), roteiro: mn(30, 5), audio: mn(null, 0), imagens: mn(20, 4), montagem: mn(5, 5) };
    const [l] = linhasEtapas([f]);
    expect(l.valores).toEqual({ pesquisa: null, roteiro: 30, audio: null, imagens: 20, montagem: 5 });
    expect(l.nota).toBe("2 vídeos · amostra pequena");
    f.producao.etapas = { pesquisa: mn(10, 1) };
    expect(linhasEtapas([f])[0].nota).toBe("1 vídeo · amostra pequena");
    expect(linhasEtapas([f])[0].valores.pesquisa).toBeNull();
  });
  it("a tabela gêmea guarda todo valor com o n", () => {
    const f = fluxo();
    f.producao.etapas = { pesquisa: mn(10, 2), roteiro: mn(30, 5) };
    const [l] = linhasEtapas([f]);
    expect(l.tabela.pesquisa).toEqual({ mediana: 10, n: 2 });
    expect(l.tabela.roteiro).toEqual({ mediana: 30, n: 5 });
  });
});

describe("itensNotas", () => {
  it("só dimensões com total e com por vídeo em pt-BR", () => {
    expect(itensNotas(fluxo())).toEqual([
      { id: "story", rotulo: "História", valor: 3, detalhe: "1,5 por vídeo" },
      { id: "canal", rotulo: "Voz do canal", valor: 1, detalhe: "0,5 por vídeo" },
    ]);
    expect(itensNotas(pequeno)).toEqual([]);
  });
});

describe("linhasPublico", () => {
  it("views D+7 com tema ou id e a data de publicação", () => {
    const [l, v] = linhasPublico([fluxo(), pequeno]);
    expect(l.pontos).toEqual([
      { id: "vid1", valor: 100, titulo: "Tema A", detalhe: "publicado 02/12" },
      { id: "vid2", valor: 140, titulo: "vid2" },
    ]);
    expect(l.nota).toBe("2 vídeos · mediana 120");
    expect(l.mediana).toBe(120);
    expect(v.nota).toBe("nenhum vídeo");
    expect(v.mediana).toBeNull();
  });
  it("mediana só com amostra >= 3", () => {
    const f = fluxo();
    f.publico.d7.amostra = 2;
    const [l] = linhasPublico([f]);
    expect(l.mediana).toBeNull();
    expect(l.nota).toBe("2 vídeos");
  });
});

describe("linhasPublico, 1 vídeo", () => {
  it("singular", () => {
    const f = fluxo();
    f.publico.pontos = f.publico.pontos.slice(0, 1);
    f.publico.d7.amostra = 1;
    expect(linhasPublico([f])[0].nota).toBe("1 vídeo");
  });
});

describe("amostraPequena", () => {
  it("verdadeiro sem fluxo ou só com confiança baixa", () => {
    expect(amostraPequena([])).toBe(true);
    expect(amostraPequena([pequeno])).toBe(true);
    expect(amostraPequena([pequeno, fluxo()])).toBe(false);
  });
});

describe("rótulos", () => {
  it("cobrem as dimensões e os grupos", () => {
    expect(ROTULO_DIMENSAO.fact_check).toBe("Checagem de fatos");
    expect(Object.keys(ROTULO_GRUPO_ETAPA)).toEqual(["pesquisa", "roteiro", "audio", "imagens", "montagem"]);
    expect(COR_GRUPO_ETAPA.roteiro).toBe("var(--e-roteiro)");
  });
});

describe("fontesFluxos.analise", () => {
  afterEach(() => vi.unstubAllGlobals());
  const stub = () => {
    const f = vi.fn(async () => new Response(JSON.stringify({ fluxos: [] }), { status: 200 }));
    vi.stubGlobal("fetch", f);
    return f;
  };
  const consulta = (f: ReturnType<typeof stub>) => {
    const url = String((f.mock.calls[0] as unknown[])[0]);
    return { url, p: new URL(url, "http://x").searchParams };
  };
  const agora = new Date("2026-12-05T02:00:00Z"); // 04/12 23:00 em São Paulo

  it("tudo e todos omitem de, ate e autor", async () => {
    const f = stub();
    await fontesFluxos.analise("c 1", { formato: "longo", periodo: "tudo", autor: "todos" }, agora, "America/Sao_Paulo");
    const { url, p } = consulta(f);
    expect(url.startsWith("/api/canais/c%201/fluxos/analise?")).toBe(true);
    expect(p.get("formato")).toBe("longo");
    expect(p.has("de")).toBe(false);
    expect(p.has("ate")).toBe(false);
    expect(p.has("autor")).toBe(false);
  });
  it("30 dias vira de = hoje - 29 em dias locais", async () => {
    const f = stub();
    await fontesFluxos.analise("c", { formato: "short", periodo: "30", autor: "mente" }, agora, "America/Sao_Paulo");
    const { p } = consulta(f);
    expect(p.get("formato")).toBe("short");
    expect(p.get("ate")).toBe("2026-12-04");
    expect(p.get("de")).toBe("2026-11-05");
    expect(p.get("autor")).toBe("mente");
  });
});
