import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { TextoMente } from "./texto-mente";

function html(texto: string) {
  return render(<TextoMente texto={texto}/>).container.firstElementChild!;
}

describe("TextoMente", () => {
  it("separa parágrafos e mantém quebras simples como <br>", () => {
    const raiz = html("Primeira linha\nsegunda linha\n\nOutro parágrafo");
    const ps = raiz.querySelectorAll("p");
    expect(ps).toHaveLength(2);
    expect(ps[0].querySelectorAll("br")).toHaveLength(1);
    expect(ps[0].textContent).toBe("Primeira linhasegunda linha");
    expect(ps[1].textContent).toBe("Outro parágrafo");
  });

  it("renderiza negrito e código; asteriscos simples seguem como texto (sem itálico)", () => {
    const raiz = html("Isso é **forte**, *leve* e `codigo()`.");
    expect(raiz.querySelector("strong")!.textContent).toBe("forte");
    expect(raiz.querySelector("em")).toBeNull();
    expect(raiz.querySelector("code")!.textContent).toBe("codigo()");
    expect(raiz.textContent).toContain("*leve*");
    expect(raiz.textContent).not.toContain("**");
    expect(html("Arquivos *.md e *.txt").textContent).toBe("Arquivos *.md e *.txt");
  });

  it("renderiza lista com marcadores - e *", () => {
    const raiz = html("Opções:\n- um\n* dois\n\nFim");
    const itens = raiz.querySelectorAll("ul > li");
    expect([...itens].map((li) => li.textContent)).toEqual(["um", "dois"]);
    expect(raiz.querySelectorAll("p")).toHaveLength(2);
  });

  it("renderiza lista ordenada", () => {
    const raiz = html("1. primeiro\n2. segundo\n10. terceiro");
    expect([...raiz.querySelectorAll("ol > li")].map((li) => li.textContent)).toEqual(["primeiro", "segundo", "terceiro"]);
  });

  it("negrito dentro de item de lista", () => {
    const raiz = html("- **Laozi**: sustentado");
    expect(raiz.querySelector("li strong")!.textContent).toBe("Laozi");
  });

  it("mostra HTML como texto, sem injetar", () => {
    const raiz = html('<script>alert(1)</script> e <b>x</b>\n<img src=x onerror=alert(1)>');
    expect(raiz.querySelector("script")).toBeNull();
    expect(raiz.querySelector("b")).toBeNull();
    expect(raiz.querySelector("img")).toBeNull();
    expect(raiz.textContent).toContain("<script>alert(1)</script>");
  });

  it("asteriscos soltos continuam texto", () => {
    expect(html("2 * 3 = 6 e a ** b").textContent).toBe("2 * 3 = 6 e a ** b");
  });
});

describe("TextoMente com referências", () => {
  const mapa = new Map([["9eca060c", { id: "9eca060c", tipo: "run" as const, id_completo: "9eca060c-7017-40b4-9d1a-253c4f496c3c", titulo: "Convite" }]]);
  it("troca id resolvido por link com título e deixa o resto", () => {
    render(<TextoMente canal="UC1" texto="Veja run 9eca060c e deadbeef." referencias={mapa}/>);
    expect(screen.getByRole("link", { name: "Convite" }).getAttribute("title")).toBe("9eca060c");
    expect(screen.getByText(/deadbeef/)).toBeTruthy();
  });
  it("sem as props o id fica texto", () => {
    render(<TextoMente texto="run 9eca060c"/>);
    expect(screen.queryByRole("link")).toBeNull();
  });
});

describe("CSS do Log e da conversa", () => {
  // jsdom não calcula o CSS do app: confere o texto das regras para a lista da Mente não herdar o item do Log.
  const css = readFileSync(resolve(__dirname, "../app/globals.css"), "utf-8");

  it("as regras de mensagem do Log valem só para filhos diretos", () => {
    expect(css).not.toMatch(/\.mente-log-mensagens\s+(li|p)/);
    expect(css).toMatch(/\.mente-log-mensagens > li \{/);
    expect(css).toMatch(/\.mente-log-mensagens > li > p \{/);
  });

  it("a lista do TextoMente tem marcadores próprios", () => {
    expect(css).toMatch(/\.mente-texto ul \{ list-style: disc; \}/);
    expect(css).toMatch(/\.mente-texto ol \{ list-style: decimal; \}/);
  });

  it("o TextoMente fica dentro do item do Log e da conversa sem herdar o p do item", () => {
    const { container } = render(<ol className="mente-log-mensagens"><li data-papel="mente"><TextoMente texto={"- a" + String.fromCharCode(10) + "- b"}/></li></ol>);
    const texto = container.querySelector("li > .mente-texto")!;
    expect(texto.querySelectorAll("ul > li")).toHaveLength(2);
    expect(container.querySelector(".mente-log-mensagens > li > p")).toBeNull();
  });
});
