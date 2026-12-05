import { describe, expect, it } from "vitest";
import { cortarTexto, duracaoCurta, empilharPontos, escalaLinear, marcasDeEixo, mediana, numeroCompacto, percentual, tempoDeVideo } from "./graficos";

describe("escalaLinear", () => {
  it("aceita valor negativo dentro do dominio", () => {
    const sx = escalaLinear([-10, 10], [0, 100]);
    expect(sx(-5)).toBe(25);
    expect(sx(Number.NaN)).toBe(0);
    expect(sx(Number.POSITIVE_INFINITY)).toBe(0);
  });
  it("mapeia o domínio na faixa", () => {
    const sx = escalaLinear([0, 50], [100, 600]);
    expect(sx(0)).toBe(100); expect(sx(25)).toBe(350); expect(sx(50)).toBe(600);
  });
  it("domínio degenerado devolve o início da faixa, nunca NaN", () => {
    const sx = escalaLinear([0, 0], [100, 600]);
    expect(sx(0)).toBe(100); expect(sx(7)).toBe(100);
  });
  it("negativo e não finito viram o início do domínio", () => {
    const sx = escalaLinear([0, 10], [0, 100]);
    expect(sx(-3)).toBe(0); expect(sx(Number.NaN)).toBe(0);
  });
});

describe("marcasDeEixo", () => {
  it("usa passos redondos e cobre o máximo", () => {
    expect(marcasDeEixo(5)).toEqual([0, 1, 2, 3, 4, 5]);
    expect(marcasDeEixo(42)).toEqual([0, 10, 20, 30, 40, 50]);
    expect(marcasDeEixo(122)).toEqual([0, 25, 50, 75, 100, 125]);
    expect(marcasDeEixo(0.39)).toEqual([0, 0.1, 0.2, 0.3, 0.4]);
  });
  it("máximo zero, negativo ou NaN devolve [0, 1]", () => {
    expect(marcasDeEixo(0)).toEqual([0, 1]);
    expect(marcasDeEixo(-4)).toEqual([0, 1]);
    expect(marcasDeEixo(Number.NaN)).toEqual([0, 1]);
  });
});

describe("mediana", () => {
  it("ímpar, par e vazio", () => {
    expect(mediana([5, 1, 3])).toBe(3);
    expect(mediana([1, 2, 3, 4])).toBe(2.5);
    expect(mediana([])).toBeNull();
  });
  it("não altera a lista recebida", () => {
    const v = [3, 1, 2]; mediana(v); expect(v).toEqual([3, 1, 2]);
  });
});

describe("empilharPontos", () => {
  it("agrupa por valor na ordem crescente", () => {
    const g = empilharPontos([{ valor: 3, id: "a" }, { valor: 1, id: "b" }, { valor: 3, id: "c" }]);
    expect(g.map((x) => x.valor)).toEqual([1, 3]);
    expect(g[1].itens.map((x) => x.id)).toEqual(["a", "c"]);
    expect(g[1].agrupado).toBe(false);
  });
  it("acima do limite marca o grupo como agrupado e mantém todos os itens", () => {
    const pontos = Array.from({ length: 40 }, (_, i) => ({ valor: 0, id: String(i) }));
    const [g] = empilharPontos(pontos);
    expect(g.agrupado).toBe(true); expect(g.itens).toHaveLength(40);
    expect(empilharPontos(pontos.slice(0, 5))[0].agrupado).toBe(false);
    expect(empilharPontos(pontos.slice(0, 3), 2)[0].agrupado).toBe(true);
  });
});

describe("formatos", () => {
  it("numeroCompacto", () => {
    expect(numeroCompacto(null)).toBe("—");
    expect(numeroCompacto(0)).toBe("0");
    expect(numeroCompacto(1284)).toBe("1.284");
    expect(numeroCompacto(12900)).toBe("12,9 mil");
    expect(numeroCompacto(178000)).toBe("178 mil");
    expect(numeroCompacto(4200000)).toBe("4,2 mi");
    expect(numeroCompacto(2.5)).toBe("2,5");
  });
  it("numeroCompacto mantém o sinal do negativo e não escreve -0", () => {
    expect(numeroCompacto(-2)).toBe("-2");
    expect(numeroCompacto(-12900)).toBe("-12,9 mil");
    expect(numeroCompacto(-0.04)).toBe("0");
    expect(numeroCompacto(-0)).toBe("0");
  });
  it("numeroCompacto troca de unidade quando o arredondamento cruza a fronteira", () => {
    expect(numeroCompacto(999_949)).toBe("999,9 mil");
    expect(numeroCompacto(999_950)).toBe("1 mi");
    expect(numeroCompacto(999_999)).toBe("1 mi");
    expect(numeroCompacto(1_000_000)).toBe("1 mi");
    expect(numeroCompacto(9_999.94)).toBe("9.999,9");
    expect(numeroCompacto(9_999.95)).toBe("10 mil");
    expect(numeroCompacto(10_000)).toBe("10 mil");
  });
  it("duracaoCurta", () => {
    expect(duracaoCurta(null)).toBe("—");
    expect(duracaoCurta(46)).toBe("46 min");
    expect(duracaoCurta(118.3)).toBe("1 h 58");
    expect(duracaoCurta(60)).toBe("1 h 00");
    expect(duracaoCurta(0.4)).toBe("menos de 1 min");
  });
  it("tempoDeVideo", () => {
    expect(tempoDeVideo(0)).toBe("0:00");
    expect(tempoDeVideo(82)).toBe("1:22");
    expect(tempoDeVideo(700)).toBe("11:40");
  });
  it("percentual", () => {
    expect(percentual(0.391)).toBe("39%");
    expect(percentual(0.1172, 1)).toBe("11,7%");
    expect(percentual(null)).toBe("—");
    expect(percentual(1.68)).toBe("168%");
  });
  it("cortarTexto", () => {
    expect(cortarTexto("Padrão", 20)).toBe("Padrão");
    expect(cortarTexto("Disponibilidade fora do expediente", 16)).toBe("Disponibilidade…");
  });
});
