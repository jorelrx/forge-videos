import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";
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

  it("renderiza negrito, itálico e código", () => {
    const raiz = html("Isso é **forte**, *leve* e `codigo()`.");
    expect(raiz.querySelector("strong")!.textContent).toBe("forte");
    expect(raiz.querySelector("em")!.textContent).toBe("leve");
    expect(raiz.querySelector("code")!.textContent).toBe("codigo()");
    expect(raiz.textContent).not.toContain("**");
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
