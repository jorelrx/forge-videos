import { afterEach, describe, expect, it, vi } from "vitest";
import {
  agruparPorDia, agruparVizinhos, destinoDoMarco, diaLocal, fontesAtividades, fundirGemeos, horaLocal,
  juntarMarcos, resumoDoDia, tituloDoDia, type Marco,
} from "./atividades";

let seq = 0;
function marco(extra: Partial<Marco> & { ocorrido_em: string; tipo: string }): Marco {
  seq += 1;
  return {
    id: seq, chave: "k" + seq, categoria: "producao", ator: "criador", conta_id: null, run_id: null,
    sessao_id: null, fluxo_id: null, versao: null, titulo: "t" + seq, detalhe: {}, estado: null,
    origem: "ao_vivo", ...extra,
  };
}

describe("fundirGemeos", () => {
  it("esconde a pauta quando o vídeo criado da mesma execução está na lista", () => {
    const lista = [
      marco({ tipo: "video.criado", run_id: "r1", ocorrido_em: "2026-12-04T10:00:00+00:00" }),
      marco({ tipo: "pauta.aprovada", run_id: "r1", ocorrido_em: "2026-12-04T10:00:00+00:00" }),
      marco({ tipo: "shorts.proposta_aprovada", run_id: "r1", ocorrido_em: "2026-12-04T10:00:00+00:00" }),
    ];
    expect(fundirGemeos(lista).map((m) => m.tipo)).toEqual(["video.criado"]);
  });
  it("mantém a pauta sem execução ou sem o vídeo criado", () => {
    const lista = [
      marco({ tipo: "video.criado", run_id: "r1", ocorrido_em: "2026-12-04T10:00:00+00:00" }),
      marco({ tipo: "pauta.aprovada", run_id: null, ocorrido_em: "2026-12-04T10:00:00+00:00" }),
      marco({ tipo: "pauta.aprovada", run_id: "r2", ocorrido_em: "2026-12-04T10:00:00+00:00" }),
      marco({ tipo: "shorts.proposta_aprovada", run_id: "r3", ocorrido_em: "2026-12-04T10:00:00+00:00" }),
    ];
    expect(fundirGemeos(lista)).toHaveLength(4);
  });
});

describe("agruparVizinhos", () => {
  const ref = (hhmm: string, extra: Partial<Marco> = {}) =>
    marco({ tipo: "referencia.adicionada", categoria: "estudo", ator: "criador", titulo: "Canal " + hhmm,
      detalhe: { texto: "txt " + hhmm }, ocorrido_em: `2026-12-04T${hhmm}:00+00:00`, ...extra });

  it("junta mesmo tipo e autor dentro de 5 minutos", () => {
    const linhas = agruparVizinhos([ref("16:54"), ref("16:53"), ref("16:51")]);
    expect(linhas).toHaveLength(1);
    expect(linhas[0].titulo).toBe("3 canais de referência adicionados");
    expect(linhas[0].marcos).toHaveLength(3);
    expect(linhas[0].texto).toBe("txt 16:54 · txt 16:53 · txt 16:51");
    expect(linhas[0].notas).toEqual([]);
  });
  it("junta só os textos distintos e não vazios", () => {
    const a = ref("16:54", { detalhe: { texto: "igual" } });
    const b = ref("16:53", { detalhe: { texto: "igual" } });
    const c = ref("16:52", { detalhe: { texto: null } });
    expect(agruparVizinhos([a, b, c])[0].texto).toBe("igual");
  });
  it("marco único mantém título, texto e notas; tipo sem plural usa '{n} × {titulo}'", () => {
    const um = marco({ tipo: "x.sem_plural", titulo: "Algo", detalhe: { texto: "T", notas: ["n1"] }, ocorrido_em: "2026-12-04T10:00:00+00:00" });
    expect(agruparVizinhos([um])[0]).toMatchObject({ titulo: "Algo", texto: "T", notas: ["n1"], chave: um.chave });
    const dois = [
      marco({ tipo: "x.sem_plural", titulo: "Algo", ocorrido_em: "2026-12-04T10:01:00+00:00" }),
      marco({ tipo: "x.sem_plural", titulo: "Algo", ocorrido_em: "2026-12-04T10:00:00+00:00" }),
    ];
    expect(agruparVizinhos(dois)[0].titulo).toBe("2 × Algo");
  });
  it("usa os plurais da tabela", () => {
    const g = (tipo: string) => agruparVizinhos([
      marco({ tipo, ocorrido_em: "2026-12-04T10:01:00+00:00" }), marco({ tipo, ocorrido_em: "2026-12-04T10:00:00+00:00" }),
    ])[0].titulo;
    expect(g("video.criado")).toBe("2 vídeos entraram na fila");
    expect(g("video.concluido")).toBe("2 vídeos concluídos");
    expect(g("video.falhou")).toBe("2 vídeos falharam");
    expect(g("decisao.aprovada")).toBe("2 decisões aprovadas");
    expect(g("decisao.dispensada")).toBe("2 avisos dispensados");
    expect(g("licao.registrada")).toBe("2 lições registradas");
    expect(g("shorts.proposta_aprovada")).toBe("2 propostas de Short aprovadas");
    expect(g("shorts.proposta_descartada")).toBe("2 propostas de Short descartadas");
  });
  it("não junta autores diferentes, tipos diferentes nem intervalo de 6 minutos", () => {
    expect(agruparVizinhos([ref("10:01", { ator: "mente" }), ref("10:00")])).toHaveLength(2);
    expect(agruparVizinhos([ref("10:01"), ref("10:00", { tipo: "referencia.aceita" })])).toHaveLength(2);
    expect(agruparVizinhos([ref("10:06"), ref("10:00")])).toHaveLength(2);
  });
  it("encadeia: 0, 4 e 8 minutos ficam no mesmo grupo", () => {
    expect(agruparVizinhos([ref("10:08"), ref("10:04"), ref("10:00")])).toHaveLength(1);
  });
  it("com fuso, uma rajada não atravessa a meia-noite local", () => {
    // 23:58 e 00:03 em São Paulo (UTC-3): 5 minutos de distância, dias locais diferentes.
    const depois = ref("03:03", { ocorrido_em: "2026-12-04T03:03:00+00:00" });
    const antes = ref("02:58", { ocorrido_em: "2026-12-04T02:58:00+00:00" });
    expect(agruparVizinhos([depois, antes])).toHaveLength(1);
    const linhas = agruparVizinhos([depois, antes], "America/Sao_Paulo");
    expect(linhas).toHaveLength(2);
    expect(agruparPorDia(linhas, "America/Sao_Paulo").map((d) => d.dia)).toEqual(["2026-12-04", "2026-12-03"]);
  });
});

describe("agruparPorDia", () => {
  it("usa o fuso: 02:30Z cai no dia anterior em São Paulo", () => {
    const linhas = agruparVizinhos([
      marco({ tipo: "a.a", titulo: "A", ocorrido_em: "2026-12-04T02:30:00+00:00" }),
      marco({ tipo: "b.b", titulo: "B", ocorrido_em: "2026-12-03T20:00:00+00:00" }),
      marco({ tipo: "c.c", titulo: "C", ocorrido_em: "2026-12-03T10:00:00+00:00" }),
    ]);
    const dias = agruparPorDia(linhas, "America/Sao_Paulo");
    expect(dias.map((d) => d.dia)).toEqual(["2026-12-03"]);
    expect(dias[0].linhas).toHaveLength(3);
    expect(agruparPorDia(linhas, "UTC").map((d) => d.dia)).toEqual(["2026-12-04", "2026-12-03"]);
  });
  it("diaLocal e horaLocal seguem o fuso", () => {
    expect(diaLocal("2026-12-04T02:30:00+00:00", "America/Sao_Paulo")).toBe("2026-12-03");
    expect(horaLocal("2026-12-04T02:30:00+00:00", "America/Sao_Paulo")).toBe("23:30");
  });
});

describe("juntarMarcos", () => {
  it("une por id e mantém a ordem do tempo", () => {
    const a = marco({ tipo: "a.a", ocorrido_em: "2026-12-04T10:00:00+00:00" });
    const b = marco({ tipo: "a.a", ocorrido_em: "2026-12-04T12:00:00+00:00" });
    const c = marco({ tipo: "a.a", ocorrido_em: "2026-12-04T12:00:00+00:00" });
    const novoB = { ...b, titulo: "novo" };
    const r = juntarMarcos([a, b], [novoB, c]);
    expect(r.map((m) => m.id)).toEqual([c.id, b.id, a.id]);
    expect(r.find((m) => m.id === b.id)?.titulo).toBe("novo");
  });
});

describe("resumoDoDia", () => {
  it("monta as partes com singular e plural e some com as vazias", () => {
    expect(resumoDoDia({ dia: "d", tipos: { "video.criado": 2, "video.concluido": 2, "video.falhou": 1,
      "publicacao.enviada": 1, "decisao.aprovada": 1 }, videos: { concluidos: 2, falhas: 1 } }))
      .toBe("2 vídeos criados · 2 concluídos · 1 falha · 1 envio ao YouTube · 1 decisão");
    expect(resumoDoDia({ dia: "d", tipos: { "video.criado": 1, "video.concluido": 1, "video.falhou": 2,
      "publicacao.enviada": 1, "publicacao.agendada": 1,
      "decisao.aprovada": 1, "decisao.recusada": 1, "decisao.dispensada": 1 }, videos: { concluidos: 1, falhas: 2 } }))
      .toBe("1 vídeo criado · 1 concluído · 2 falhas · 2 envios ao YouTube · 3 decisões");
    expect(resumoDoDia({ dia: "d", tipos: { "decisao.recusada": 1 }, videos: { concluidos: 0, falhas: 0 } })).toBe("1 decisão");
    expect(resumoDoDia({ dia: "d", tipos: {}, videos: { concluidos: 0, falhas: 0 } })).toBe("");
    expect(resumoDoDia(undefined)).toBe("");
  });
  it("concluídos e falhas vêm dos marcos do dia, não da contagem por criação", () => {
    expect(resumoDoDia({ dia: "d", tipos: { "video.concluido": 1 }, videos: { concluidos: 4, falhas: 3 } })).toBe("1 concluído");
    expect(resumoDoDia({ dia: "d", tipos: {}, videos: { concluidos: 4, falhas: 3 } })).toBe("");
  });
});

describe("tituloDoDia", () => {
  it("fala Hoje, Ontem e o dia da semana", () => {
    expect(tituloDoDia("2026-12-04", "2026-12-04")).toBe("Hoje · sexta, 4 de dezembro");
    expect(tituloDoDia("2026-12-03", "2026-12-04")).toBe("Ontem · quinta, 3 de dezembro");
    expect(tituloDoDia("2026-12-02", "2026-12-04")).toBe("quarta, 2 de dezembro");
    expect(tituloDoDia("2026-01-01", "2026-01-01")).toBe("Hoje · quinta, 1 de janeiro");
    expect(tituloDoDia("2026-02-28", "2026-03-01")).toBe("Ontem · sábado, 28 de fevereiro");
  });
});

describe("destinoDoMarco", () => {
  const m = (extra: Partial<Marco>) => marco({ tipo: "a.a", ocorrido_em: "2026-12-04T10:00:00+00:00", ...extra });
  it("aponta execução, sessão, decisões, fluxo e estudos com a aba na URL", () => {
    expect(destinoDoMarco("c1", m({ categoria: "decisao", run_id: "r1" }))).toBe("/canais/c1/mente?aba=decisoes");
    expect(destinoDoMarco("c1", m({ categoria: "fluxo", run_id: "r1" }))).toBe("/canais/c1/mente?aba=experimentos");
    expect(destinoDoMarco("c1", m({ categoria: "estudo" }))).toBe("/canais/c1/mente?aba=estudos");
    expect(destinoDoMarco("c1", m({ categoria: "mente", sessao_id: "s 1", run_id: "r1" }))).toBe("/canais/c1/mente?aba=log&sessao=s%201");
    expect(destinoDoMarco("c1", m({ categoria: "mente", run_id: "r 1" }))).toBe("/canais/c1/producao#/producao?run=r%201");
    expect(destinoDoMarco("c1", m({ categoria: "producao", run_id: "r1", sessao_id: "s1" }))).toBe("/canais/c1/producao#/producao?run=r1");
    expect(destinoDoMarco("c1", m({ categoria: "publicacao" }))).toBeNull();
  });
});

describe("fontesAtividades", () => {
  afterEach(() => vi.unstubAllGlobals());
  const stub = (corpo: unknown) => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(corpo), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  };
  it("lista monta a consulta com categorias repetidas", async () => {
    const f = stub({ itens: [], proximo: null });
    await fontesAtividades.lista("c 1", { categorias: ["fluxo", "estudo"], ator: "mente", de: "2026-12-01", ate: "2026-12-04", limite: 50, antes: 7 });
    const url = String((f.mock.calls[0] as unknown[])[0]);
    expect(url.startsWith("/api/canais/c%201/atividades?")).toBe(true);
    const q = new URL(url, "http://x").searchParams;
    expect(q.getAll("categoria")).toEqual(["fluxo", "estudo"]);
    expect(url).toContain("categoria=fluxo&categoria=estudo");
    expect(q.get("ator")).toBe("mente");
    expect(q.get("antes")).toBe("7");
    expect(q.get("limite")).toBe("50");
    expect(q.get("de")).toBe("2026-12-01");
    expect(q.has("depois")).toBe(false);
  });
  it("sem filtro não leva consulta; depois zero ainda vai", async () => {
    const f = stub({ itens: [], proximo: null });
    await fontesAtividades.lista("c", {});
    expect(String((f.mock.calls[0] as unknown[])[0])).toBe("/api/canais/c/atividades");
    await fontesAtividades.lista("c", { depois: 0 });
    expect(String((f.mock.calls[1] as unknown[])[0])).toBe("/api/canais/c/atividades?depois=0");
  });
  it("resumo passa de e ate", async () => {
    const f = stub({ fuso: "UTC", dias: [] });
    const r = await fontesAtividades.resumo("c", "2026-12-01", "2026-12-04");
    expect(String((f.mock.calls[0] as unknown[])[0])).toBe("/api/canais/c/atividades/resumo?de=2026-12-01&ate=2026-12-04");
    expect(r.fuso).toBe("UTC");
  });
});
