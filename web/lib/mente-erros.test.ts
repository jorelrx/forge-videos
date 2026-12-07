import { describe, expect, it } from "vitest";
import { ApiError } from "./api";
import { mensagemDeErro, type RodadaEnfileirada } from "./mente";
import { textoDoErro } from "./mente-erros";

describe("textoDoErro", () => {
  it("fala de rodada, não de ciclo", () => {
    for (const codigo of ["custo_ciclo", "tokens", "ferramentas"]) {
      expect(textoDoErro(codigo)).toMatch(/por rodada\.$/);
      expect(textoDoErro(codigo)).not.toMatch(/ciclo/);
    }
    expect(textoDoErro("sem_video_do_dia")).toBe("A rodada do Produtor terminou sem gerar o vídeo longo do dia.");
  });

  it("sessão de tipo legado tem texto próprio", () => {
    expect(textoDoErro("tipo_legado")).toBe("Sessão de um ciclo antigo; não roda mais.");
  });
});

describe("mensagemDeErro", () => {
  it("mente_ocupada só vem de reabrir uma conversa que ainda responde", () => {
    const erro = new ApiError({ status: 409, code: "mente_ocupada", message: "x" });
    expect(mensagemDeErro(erro, "padrão")).toBe("Essa conversa ainda está respondendo; espere terminar.");
  });
});

describe("RodadaEnfileirada", () => {
  it("rodando é a sessão (id e tipo), como a API devolve", () => {
    const rodada: RodadaEnfileirada = {
      sessao_id: "n", estado: "na_fila", posicao: 2, rodando: { id: "s9", tipo: "produtor" }, existente: false,
    };
    expect(rodada.rodando?.tipo).toBe("produtor");
  });
});
