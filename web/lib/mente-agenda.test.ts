import { describe, expect, it } from "vitest";
import { formatarDataHora } from "./mente";
import { rotuloLigar, textoItem, textoPendencia, type ItemAgenda } from "./mente-agenda";

const item = (extra: Partial<ItemAgenda>): ItemAgenda =>
  ({ run_id: "r", titulo: "T", formato: "longo", publicar_em: null, motivo: null, espera_ate: null, pendencia: null, ...extra });

describe("mente-agenda", () => {
  it("textoPendencia cobre os códigos do criador", () => {
    const p = (codigo: string, mensagem = "falhou") => ({ run_id: "r", titulo: "T", codigo, mensagem });
    expect(textoPendencia(p("reconectar"))).toBe("Reconecte o canal ao YouTube: a Agenda não conseguiu enviar este vídeo.");
    expect(textoPendencia(p("cota_youtube"))).toBe("Cota do YouTube esgotada; a Agenda tenta de novo depois.");
    expect(textoPendencia(p("titulo_invalido"))).toBe("O YouTube ou o forge recusaram o envio: falhou. Publique pela aba Publicação.");
    expect(textoPendencia(p("publicacao_recusada"))).toBe("O YouTube ou o forge recusaram o envio: falhou. Publique pela aba Publicação.");
    expect(textoPendencia(p("ordem_do_short"))).toBe("O Short ainda não pode subir: falhou");
    expect(textoPendencia(p("retomar_envio"))).toBe("O envio parou no meio; retome-o na aba Publicação.");
  });

  it("suspensa, a cota não promete nova tentativa", () => {
    const p = { run_id: "r", titulo: "T", codigo: "cota_youtube", mensagem: "x" };
    expect(textoPendencia(p, "pausada")).toBe("Cota do YouTube esgotada; a Agenda está suspensa.");
    expect(textoPendencia(p, null)).toBe("Cota do YouTube esgotada; a Agenda tenta de novo depois.");
  });

  it("rótulo do botão de ligar diz quando a Agenda está suspensa", () => {
    expect(rotuloLigar(2, null)).toBe("Ligar e agendar 2 vídeos");
    expect(rotuloLigar(1, null)).toBe("Ligar e agendar 1 vídeo");
    expect(rotuloLigar(2, "pausada")).toBe("Ligar (suspensa: Mente pausada)");
    expect(rotuloLigar(0, "inativa")).toBe("Ligar (suspensa: Mente inativa)");
    expect(rotuloLigar(0, "sem_agendador")).toBe("Ligar (suspensa: agendador da API desligado)");
  });

  it("item sem data diz o motivo", () => {
    expect(textoItem(item({ motivo: "video_do_longo" }))).toBe("depois que o longo subir");
    expect(textoItem(item({ motivo: "sem_vaga" }))).toBe("sem vaga no limite da semana");
  });

  it("item com data usa hora local", () => {
    const quando = "2026-12-10T21:00:00+00:00";
    expect(textoItem(item({ publicar_em: quando }))).toBe(formatarDataHora(quando));
  });
});
