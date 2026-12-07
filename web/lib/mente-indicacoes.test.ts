import { describe, expect, it } from "vitest";
import { ROTULO_ESTADO_INDICACAO, rotuloMotivo, rotuloTrava, urlVideoDoCanal } from "./mente-indicacoes";

describe("indicações", () => {
  it("rotuloTrava cobre as três travas", () => {
    expect(rotuloTrava("eixo_repetido")).toBe("Eixo travado agora");
    expect(rotuloTrava("autor_repetido")).toBe("Autor travado agora");
    expect(rotuloTrava("familia_repetida")).toBe("Família usada nos últimos longos");
    expect(rotuloTrava("outra")).toBe("outra");
  });

  it("rotuloMotivo cobre os motivos de fechamento", () => {
    expect(rotuloMotivo("tema_parecido")).toBe("Mesmo assunto de um vídeo do canal");
    expect(rotuloMotivo("nao_sustentado")).toBe("O acervo não sustentou");
    expect(rotuloMotivo("pedido_sem_video")).not.toBe("pedido_sem_video");
    expect(rotuloMotivo("pedido_encerrado")).not.toBe("pedido_encerrado");
    expect(rotuloMotivo("vencida")).not.toBe("vencida");
    expect(rotuloMotivo("xyz")).toBe("xyz");
    expect(ROTULO_ESTADO_INDICACAO.aberta).toBe("Aberta");
  });

  it("url do vídeo do canal", () => {
    expect(urlVideoDoCanal("UC1", "abc DEF")).toBe("/canais/UC1/videos/abc%20DEF");
  });
});
