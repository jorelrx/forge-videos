# Analytics P1: base de gráficos e tabelas — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Dar ao painel uma base própria de gráficos, indicadores, tabela e filtros, usada por todas as telas novas de Analytics, e migrar o gráfico diário existente para ela.

**Architecture:** Componentes React cliente em `web/components/graficos/`, desenhados em SVG à mão, sem biblioteca. Toda a matemática (escala, marcas de eixo, mediana, empilhamento, formatos) fica em funções puras em `web/lib/graficos.ts`. Os componentes recebem dados prontos por props, não buscam nada e não conhecem a API.

**Tech Stack:** Next 16.3.4, React 19.2, TypeScript estrito, CSS global em `web/app/globals.css`, Vitest 5 com jsdom e Testing Library.

**Spec:** `docs/superpowers/specs/2026-12-04-analytics-insights-design.md` (seção "Projeto 1"). Telas-modelo em `docs/superpowers/specs/2026-12-04-analytics-insights/`; o `<style>` de `tela-fluxos.html` é a referência de medidas e cores (troque `--fs-x` pelo token `--x` do painel).

## Global Constraints

- Nenhuma dependência nova em `web/package.json`.
- Todo arquivo de componente começa com `"use client";`. Antes de usar qualquer API do Next, leia o guia em `web/node_modules/next/dist/docs/` (`web/AGENTS.md`). Este plano não usa API do Next.
- Painel só escuro. Não crie tema claro nem `prefers-color-scheme`.
- Tokens existentes de `:root` não mudam. Só entram tokens novos.
- Nomes de componentes, props e classes CSS em português, como o resto do painel.
- Texto (valores, rótulos, legenda, eixos) usa `--text`, `--text-2` ou `--muted`. Nunca a cor da série.
- Marcas: barra com no máximo 24 px de espessura, ponta arredondada em 4 px no lado do dado e reta na base; linha de 2 px; ponto de raio 5 com anel de 2 px em `var(--surface)`; área a 10% de opacidade; 2 px de `var(--surface)` entre trechos empilhados.
- Grade e eixos em traço contínuo de 1 px (`--grid`, `--axis`). Nunca tracejado.
- Um eixo de valor por gráfico.
- Raio da ponta de qualquer barra: `min(4, espessura / 2, comprimento)`. Coluna de 3 px e trecho de 2 px não podem gerar arco maior que a própria barra.
- Raiz de cada gráfico: `<div className="grafico grafico-<nome>" ref={refRaiz}>`, com `<nome>` igual a `faixa`, `barras-empilhadas`, `barras-ordenadas`, `colunas` ou `linha`.
- Largura: todo gráfico chama `useLargura(refRaiz)` (`web/components/graficos/largura.ts`, padrão 640 quando não há medida) e desenha com `viewBox="0 0 {largura} {altura}"`, `width={largura}` e `height={altura}`. Uma unidade do SVG é 1 px, e o texto mantém o tamanho do CSS (nome de linha 13 px, nota 11,5 px, marcas de eixo 11 px). `.grafico svg` é `display: block; max-width: 100%; height: auto`. Nunca um `viewBox` de largura fixa esticado com `width: 100%`: num painel largo o texto dobra de tamanho.
- Coluna de rótulos de linha, quando existe: `Math.min(180, Math.round(largura * 0.36))`.
- Domínio de valor: a prop `max` é piso, nunca teto. O topo do domínio é o maior entre `max`, os dados e a referência, e nada é desenhado fora da área do gráfico.
- Toda marca interativa é alcançável pelo teclado e mostra no foco a mesma dica do mouse. Foco itinerante: cada gráfico é uma única parada de Tab (uma marca com `tabIndex={0}`, as outras com `-1`), e setas, Home e End andam entre as marcas na ordem do DOM. O `<svg>` tem `role="group"` com `aria-label`, e cada marca focável tem `role="img"` com `aria-label` próprio (decisão da revisão final: uma parada por marca punha até 93 paradas de Tab na evolução diária, e `role="img"` no `<svg>` esconde os filhos do leitor de tela). Ponto e coluna têm um elemento de acerto próprio, de pelo menos 24 px, e é ele que leva o `data-*`, o foco e a dica, como diz o contrato de cada tarefa. Trecho de barra horizontal recebe foco e dica no próprio `path`: o comprimento da barra é o alvo.
- Galeria: cada tarefa de componente acrescenta o seu exemplar a `Galeria` em `web/components/graficos/galeria.test.tsx`, com os dados de `galeria-dados.ts`, e uma asserção de que a classe raiz do componente aparece na galeria. O controlador gera o HTML da galeria e olha o desenho antes de aceitar a tarefa.
- Rótulos vindos de dados entram como filho de texto do React. Nunca `dangerouslySetInnerHTML`.
- Mediana só é desenhada com 3 ou mais pontos.
- Valor `null` é dado ausente: não desenha marca. Não é zero.
- Valores negativos não existem nestas métricas: trate como 0.
- Formato de número em `pt-BR`.
- Testes ficam ao lado do arquivo (`*.test.ts`, `*.test.tsx`), sem rede.
- Base medida em 2026-12-04 nesta worktree: `npx vitest run` passa com 360 testes; `npm run lint` tem 1 erro e 8 avisos que já existiam (`texto-mente.test.tsx:66` e outros); `npx tsc --noEmit` tem 4 erros que já existiam (3 `PageProps` e 1 `LayoutProps` em `app/canais/[canal]/layout.tsx`). Nenhuma tarefa pode aumentar esses números.
- Dependências: `npm ci --legacy-peer-deps` (o `npm ci` puro falha por conflito de peer do eslint).
- Commits em português, no formato dos existentes (`feat(web): ...`), terminando com `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.

## Review Focus

1. **Tudo zero ou série vazia.** Escala com máximo 0 não pode dividir por zero nem gerar `NaN` em atributo SVG; o gráfico desenha os eixos e nenhuma marca. Testes nas Tarefas 1, 3, 4, 5 e 6.
2. **Um ponto só.** Linha com um ponto, coluna única, linha de faixa com um vídeo: desenha a marca, sem mediana e sem erro. Testes nas Tarefas 3, 5 e 6.
3. **Muitos pontos no mesmo valor.** Quarenta vídeos com 0 comentários na mesma linha não podem empilhar para fora da faixa: acima de 5 no mesmo valor vira uma marca só com a contagem. Testes nas Tarefas 1 e 3.
4. **Valor ausente no meio da série.** Dia com `null` não vira barra de altura zero nem quebra a linha; a tabela mostra "—". Testes nas Tarefas 5 e 6.
5. **Nome comprido.** Título de vídeo ou nome de fluxo longo não pode invadir a área do gráfico: o texto é cortado e o nome inteiro fica acessível. Testes nas Tarefas 3 e 4.

---

## File Structure

| Arquivo | Responsabilidade |
|---|---|
| `web/lib/graficos.ts` | Funções puras: escala, marcas de eixo, mediana, empilhamento, formatos |
| `web/components/graficos/dica.tsx` | Estado e desenho da dica única de um gráfico |
| `web/components/graficos/painel-grafico.tsx` | Moldura do painel, legenda, rodapé de fonte, alternância para tabela |
| `web/components/graficos/indicador.tsx` | Indicador e a grade de indicadores |
| `web/components/graficos/minigrafico.tsx` | Linha sem eixos |
| `web/components/graficos/largura.ts` | `useLargura`: largura medida do contêiner |
| `web/components/graficos/eixos.tsx` | Peças SVG compartilhadas: grade de valor, rótulos de linha |
| `web/components/graficos/grafico-faixa.tsx` | Um ponto por item, uma linha por grupo |
| `web/components/graficos/grafico-barras-empilhadas.tsx` | Barras horizontais empilhadas |
| `web/components/graficos/grafico-barras-ordenadas.tsx` | Barras horizontais de um matiz |
| `web/components/graficos/grafico-colunas.tsx` | Colunas por categoria ou dia |
| `web/components/graficos/grafico-linha.tsx` | Linha com área, mira, marcadores e faixas |
| `web/components/graficos/tabela-dados.tsx` | Tabela ordenável |
| `web/components/graficos/filtros-painel.tsx` | Linha de filtros |
| `web/components/graficos/index.ts` | Reexporta tudo |
| `web/components/graficos/galeria-dados.ts` | Dados fixos da galeria (só usados em teste) |
| `web/components/graficos/galeria.test.tsx` | Fumaça de todos os componentes juntos; exporta HTML para conferência visual |
| `web/app/globals.css` | Tokens novos e a seção `/* Gráficos */` |
| `web/components/leitura-insights.tsx` | `SerieDiaria` passa a usar `GraficoColunas` |
| `web/components/mente-estudos.tsx`, `web/components/mente-heatmap.tsx` | Cor de marca pelo token |

Todos os comandos rodam de `web/`.

---

### Task 1: Tokens de tinta e funções puras

**Files:**
- Modify: `web/app/globals.css` (bloco `:root`, depois de `--tint-fail`)
- Create: `web/lib/graficos.ts`
- Test: `web/lib/graficos.test.ts`

**Interfaces:**
- Consumes: nada.
- Produces:
  - Tokens CSS: `--mark: #00aeb5; --mark-crit: #e94f55; --mark-neutral: #6f7389; --grid: #21243c; --axis: #373a57; --e-pesquisa: #ca8a00; --e-roteiro: #886acf; --e-audio: #db5fa1; --e-imagens: #2f8adc; --e-montagem: #00b593;`
  - `escalaLinear(dominio: [number, number], faixa: [number, number]): (v: number) => number`
  - `marcasDeEixo(max: number, alvo?: number): number[]`
  - `mediana(valores: number[]): number | null`
  - `interface GrupoEmpilhado<T> { valor: number; itens: T[]; agrupado: boolean }`
  - `empilharPontos<T extends { valor: number }>(pontos: T[], limite?: number): GrupoEmpilhado<T>[]`
  - `numeroCompacto(v: number | null | undefined): string`
  - `duracaoCurta(minutos: number | null | undefined): string`
  - `tempoDeVideo(segundos: number): string`
  - `percentual(proporcao: number | null | undefined, casas?: number): string`
  - `cortarTexto(texto: string, max: number): string`

- [ ] **Step 1: Write the failing tests**

```ts
import { describe, expect, it } from "vitest";
import { cortarTexto, duracaoCurta, empilharPontos, escalaLinear, marcasDeEixo, mediana, numeroCompacto, percentual, tempoDeVideo } from "./graficos";

describe("escalaLinear", () => {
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
```

- [ ] **Step 2: Run to verify it fails**

Run: `npx vitest run lib/graficos.test.ts`
Expected: FAIL, módulo `./graficos` não encontrado.

- [ ] **Step 3: Add the tokens to `:root` in `web/app/globals.css`**

Os dez tokens da lista Produces, com um comentário de uma linha dizendo que são a tinta de gráfico (mesmos matizes do painel, um degrau abaixo, validados contra `--surface`).

- [ ] **Step 4: Implement `web/lib/graficos.ts`**

Decisões que os testes não fixam:
- `marcasDeEixo(max, alvo = 5)`: passo é o menor de `{1, 2, 2.5, 5} × 10^n` que dá no máximo `alvo` intervalos; a última marca é o primeiro múltiplo do passo maior ou igual a `max`. Arredonde cada marca para evitar `0.30000000000000004`.
- `empilharPontos(pontos, limite = 5)`: `agrupado` é verdadeiro quando o grupo tem mais itens que `limite`.
- `numeroCompacto`: abaixo de 10.000 usa `toLocaleString("pt-BR", { maximumFractionDigits: 1 })`; de 10.000 a 999.999 usa "mil" com uma casa, sem ",0"; de 1.000.000 em diante usa "mi".
- `cortarTexto`: corta em `max - 1` caracteres, apara espaço à direita e acrescenta "…".

- [ ] **Step 5: Run to verify it passes**

Run: `npx vitest run lib/graficos.test.ts`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add web/app/globals.css web/lib/graficos.ts web/lib/graficos.test.ts
git commit -m "feat(web): tinta de grafico e funcoes puras de escala e formato"
```

---

### Task 2: Moldura — dica, painel, indicador e minigráfico

**Files:**
- Create: `web/components/graficos/dica.tsx`, `painel-grafico.tsx`, `indicador.tsx`, `minigrafico.tsx`, `galeria-dados.ts`
- Modify: `web/app/globals.css` (nova seção `/* Gráficos */` no fim do arquivo)
- Test: `web/components/graficos/moldura.test.tsx`, `web/components/graficos/galeria.test.tsx`

**Interfaces:**
- Consumes: `escalaLinear` da Tarefa 1.
- Produces:

```ts
// dica.tsx
export interface ConteudoDica { valor: string; linhas?: string[] }
export interface PropsDeAlvo {
  tabIndex: 0; "aria-label": string;
  onPointerEnter: (e: React.PointerEvent) => void; onPointerLeave: () => void;
  onFocus: (e: React.FocusEvent) => void; onBlur: () => void;
}
export function useDica(): {
  refRaiz: React.RefObject<HTMLDivElement | null>;
  alvo: (conteudo: ConteudoDica) => PropsDeAlvo;   // espalhar na marca interativa
  // âncora: um elemento (a dica fica acima da caixa dele) ou um ponto em px relativo a refRaiz
  mostrar: (conteudo: ConteudoDica, ancora: Element | { x: number; y: number }) => void;
  esconder: () => void;
  dica: React.ReactNode;                            // renderizar dentro de refRaiz
};

// painel-grafico.tsx
export interface ItemLegenda { rotulo: string; cor: string; forma?: "quadrado" | "ponto" | "anel" | "traco" }
export function PainelGrafico(props: {
  titulo: string; subtitulo?: string; legenda?: ItemLegenda[];
  fonte: string; lidoEm?: string | null; nota?: string;
  tabela?: React.ReactNode; carregando?: boolean; vazio?: string | null;
  children: React.ReactNode;
}): React.JSX.Element;

// indicador.tsx
export function Indicadores(props: { children: React.ReactNode }): React.JSX.Element;
export function Indicador(props: {
  rotulo: string; valor: string; detalhe?: string;
  variacao?: { texto: string; sentido: "bom" | "ruim" | "neutro" };
  serie?: number[];
}): React.JSX.Element;

// minigrafico.tsx
export function Minigrafico(props: { valores: number[]; rotulo: string; largura?: number; altura?: number }): React.JSX.Element | null;
```

Contrato de marcação que as outras tarefas e os testes usam:
- A raiz de todo gráfico é `<div className="grafico" ref={refRaiz}>`, com `position: relative`.
- A dica é `<div role="tooltip" className="grafico-dica">`, com o `valor` em `<strong>` e cada linha num `<span>`. Só existe no DOM enquanto visível.
- `alvo()` monta o `aria-label` como `valor` seguido das `linhas`, separados por ". ".
- `PainelGrafico` é `<section className="panel painel-grafico" aria-label={titulo}>` com o título em `<h3>`.
- O rodapé mostra `Fonte: {fonte}` e, com `lidoEm`, ` · lido em {dd/mm/aaaa hh:mm}` (`toLocaleString("pt-BR")`).
- Com `tabela`, o rodapé tem um `<button aria-expanded>` rotulado "Ver como tabela" que troca para "Ver como gráfico"; a tabela substitui o gráfico no corpo.
- Com `vazio` (texto), o corpo mostra `<p className="empty-state">{vazio}</p>` no lugar de `children`.
- Com `carregando`, o corpo ganha `aria-busy="true"` e a classe `recarregando` (opacidade 0,5): mantém o desenho anterior.
- `Indicador` é `<div className="indicador">` com o rótulo, o valor em `<strong>`, o detalhe, a variação em `<span data-sentido>` e, com `serie` de 2 ou mais valores, um `Minigrafico`.
- `Minigrafico` é `<svg role="img" aria-label={rotulo}>` com um `<polyline>`; devolve `null` com menos de 2 valores.

- [ ] **Step 1: Write the failing tests**

```tsx
import { describe, expect, it } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useDica } from "./dica";
import { PainelGrafico } from "./painel-grafico";
import { Indicador, Indicadores } from "./indicador";
import { Minigrafico } from "./minigrafico";

function Marca() {
  const { refRaiz, alvo, dica } = useDica();
  return <div className="grafico" ref={refRaiz}>
    <svg><circle data-testid="marca" r={5} {...alvo({ valor: "3 rodadas", linhas: ["Vídeo A", "Concluído"] })}/></svg>{dica}
  </div>;
}

describe("useDica", () => {
  it("mostra no foco, com valor em destaque, e some ao sair", () => {
    render(<Marca/>);
    expect(screen.queryByRole("tooltip")).toBeNull();
    fireEvent.focus(screen.getByTestId("marca"));
    const dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("3 rodadas");
    expect(dica.textContent).toContain("Vídeo A");
    fireEvent.blur(screen.getByTestId("marca"));
    expect(screen.queryByRole("tooltip")).toBeNull();
  });
  it("mostra com o ponteiro e leva o conteúdo ao aria-label", () => {
    render(<Marca/>);
    const marca = screen.getByTestId("marca");
    expect(marca.getAttribute("aria-label")).toBe("3 rodadas. Vídeo A. Concluído");
    expect(marca.getAttribute("tabindex")).toBe("0");
    fireEvent.pointerEnter(marca);
    expect(screen.getByRole("tooltip")).toBeTruthy();
    fireEvent.pointerLeave(marca);
    expect(screen.queryByRole("tooltip")).toBeNull();
  });
});

describe("PainelGrafico", () => {
  it("título, legenda, fonte e data de leitura", () => {
    render(<PainelGrafico titulo="Rodadas" subtitulo="por vídeo" fonte="arquivos de revisão" lidoEm="2026-12-04T15:00:00Z"
      legenda={[{ rotulo: "Concluído", cor: "var(--mark)", forma: "ponto" }, { rotulo: "Falhou", cor: "var(--mark-crit)", forma: "anel" }]}>
      <p>corpo</p></PainelGrafico>);
    expect(screen.getByRole("region", { name: "Rodadas" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Rodadas" })).toBeTruthy();
    expect(screen.getByText("Concluído")).toBeTruthy();
    expect(screen.getByText(/Fonte: arquivos de revisão/)).toBeTruthy();
    expect(screen.getByText(/lido em 04\/12\/2026/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Ver como tabela" })).toBeNull();
  });
  it("alterna entre gráfico e tabela", async () => {
    render(<PainelGrafico titulo="T" fonte="f" tabela={<table><tbody><tr><td>linha</td></tr></tbody></table>}><p>desenho</p></PainelGrafico>);
    const botao = screen.getByRole("button", { name: "Ver como tabela" });
    expect(botao.getAttribute("aria-expanded")).toBe("false");
    await userEvent.click(botao);
    expect(screen.getByText("linha")).toBeTruthy();
    expect(screen.queryByText("desenho")).toBeNull();
    expect(screen.getByRole("button", { name: "Ver como gráfico" }).getAttribute("aria-expanded")).toBe("true");
  });
  it("estado vazio substitui o corpo e recarregando mantém o desenho", () => {
    const { rerender } = render(<PainelGrafico titulo="T" fonte="f" vazio="Nenhum vídeo com 7 dias fechados."><p>desenho</p></PainelGrafico>);
    expect(screen.getByText("Nenhum vídeo com 7 dias fechados.")).toBeTruthy();
    expect(screen.queryByText("desenho")).toBeNull();
    rerender(<PainelGrafico titulo="T" fonte="f" carregando><p>desenho</p></PainelGrafico>);
    expect(screen.getByText("desenho").closest("[aria-busy='true']")).toBeTruthy();
  });
});

describe("Indicador e Minigrafico", () => {
  it("valor, detalhe e variação com sentido", () => {
    render(<Indicadores><Indicador rotulo="Views" valor="43" detalhe="2,7× a mediana" variacao={{ texto: "+20%", sentido: "bom" }}/></Indicadores>);
    expect(screen.getByText("43").tagName).toBe("STRONG");
    expect(screen.getByText("2,7× a mediana")).toBeTruthy();
    expect(screen.getByText("+20%").getAttribute("data-sentido")).toBe("bom");
  });
  it("minigráfico só com 2 ou mais valores e sem NaN com série constante", () => {
    const { container, rerender } = render(<Minigrafico valores={[4]} rotulo="views"/>);
    expect(container.querySelector("svg")).toBeNull();
    rerender(<Minigrafico valores={[0, 0, 0]} rotulo="views"/>);
    expect(screen.getByRole("img", { name: "views" })).toBeTruthy();
    expect(container.querySelector("polyline")?.getAttribute("points")).not.toContain("NaN");
  });
});
```

- [ ] **Step 2: Run to verify it fails**

Run: `npx vitest run components/graficos/moldura.test.tsx`
Expected: FAIL, módulos não encontrados.

- [ ] **Step 3: Implement the four components**

- `useDica`: estado `{ conteudo, x, y } | null`. A posição vem de `getBoundingClientRect()` do elemento e de `refRaiz`, centrada acima da marca; se não couber acima, vai abaixo; nunca passa das bordas laterais da raiz.
- Em jsdom `getBoundingClientRect` devolve zeros: a posição vira 0, o que não pode impedir a dica de aparecer.

- [ ] **Step 4: Add the `/* Gráficos */` CSS section at the end of `web/app/globals.css`**

Classes: `.painel-grafico` (cabeçalho, corpo, rodapé), `.legenda-grafico` e suas quatro formas, `.grafico`, `.grafico svg`, `.grafico svg text` (cor `--muted`, 11 px, `tabular-nums`), `.grafico-dica`, `.recarregando`, `.indicadores` (grade `repeat(auto-fit, minmax(150px, 1fr))`), `.indicador`. Copie medidas, raios e pesos do `<style>` de `tela-fluxos.html` (`.kpi`, `.panel`, `.legend`, `.tip`). O valor do indicador usa algarismos proporcionais, não `tabular-nums`. A variação usa `--ok` para `bom`, `--fail` para `ruim` e `--muted` para `neutro`.

- [ ] **Step 5: Run to verify it passes**

Run: `npx vitest run components/graficos/moldura.test.tsx`
Expected: PASS.

- [ ] **Step 6: Create the gallery fixture and harness**

`web/components/graficos/galeria-dados.ts` (dados fixos, tirados das telas-modelo; as tarefas seguintes só consomem):

```ts
export const ETAPAS = [
  { id: "pesquisa", rotulo: "Pesquisa", cor: "var(--e-pesquisa)" },
  { id: "roteiro", rotulo: "Roteiro e plano", cor: "var(--e-roteiro)" },
  { id: "audio", rotulo: "Áudio", cor: "var(--e-audio)" },
  { id: "imagens", rotulo: "Imagens", cor: "var(--e-imagens)" },
  { id: "montagem", rotulo: "Montagem", cor: "var(--e-montagem)" },
];
export const TEMPO_POR_ETAPA = [
  { id: "padrao", nome: "Padrão", nota: "7 vídeos", valores: { pesquisa: 4, roteiro: 22, audio: 38, imagens: 41, montagem: 13.3 } },
  { id: "gancho-inicial", nome: "Gancho inicial", nota: "2 vídeos", valores: { pesquisa: 3, roteiro: 18, audio: 31, imagens: 34, montagem: 9.8 } },
  { id: "comentarios", nome: "Comentários", nota: "1 vídeo", valores: { pesquisa: 3, roteiro: 14, audio: 28, imagens: 30, montagem: 8 } },
];
const v = (id: string, valor: number, falhou?: string) => ({ id, valor, titulo: "Vídeo " + id, detalhe: falhou ? undefined : "concluído em 02/12", falhou });
export const RODADAS = [
  { id: "padrao", nome: "Padrão", nota: "10 vídeos", pontos: [v("p1", 3), v("p2", 3), v("p3", 5), v("p4", 1), v("p5", 2), v("p6", 3), v("p7", 4), v("p8", 8, "roteiro reprovado"), v("p9", 2, "áudio"), v("p10", 6, "roteiro reprovado")] },
  { id: "gancho-inicial", nome: "Gancho inicial", nota: "2 vídeos", pontos: [v("g1", 3), v("g2", 3)] },
  { id: "comentarios", nome: "Comentários", nota: "2 vídeos", pontos: [v("c1", 2), v("c2", 4, "roteiro reprovado")] },
];
export const VIEWS_D7 = [
  { id: "padrao", nome: "Padrão", nota: "4 vídeos", pontos: [v("p1", 11), v("p2", 20), v("p3", 16), v("p4", 42)] },
  { id: "gancho-inicial", nome: "Gancho inicial", nota: "1 vídeo", pontos: [v("g1", 12)] },
  { id: "comentarios", nome: "Comentários", nota: "sem vídeo com 7 dias", pontos: [] },
];
export const MEDIANA_CANAL_D7 = 16;
export const NOTAS_POR_DIMENSAO = [
  { id: "fact_check", rotulo: "Checagem de fatos", valor: 53 }, { id: "story", rotulo: "História", valor: 25 },
  { id: "retention", rotulo: "Retenção", valor: 23 }, { id: "canal", rotulo: "Voz do canal", valor: 12 },
  { id: "pauta", rotulo: "Pauta", valor: 8 }, { id: "fluxo", rotulo: "Instruções do fluxo", valor: 4 },
  { id: "outras", rotulo: "Outras", valor: 3 },
];
const DIAS = ["20/11", "21/11", "22/11", "23/11", "24/11", "25/11", "26/11", "27/11", "28/11", "29/11", "30/11", "01/12", "02/12", "03/12"];
const VIEWS: (number | null)[] = [9, 14, 6, 4, 3, null, 2, 1, 0, 1, 2, null, 1, 0];
export const VIEWS_POR_DIA = DIAS.map((rotulo, i) => ({ chave: "2026-" + rotulo.slice(3) + "-" + rotulo.slice(0, 2), rotulo, valores: { views: VIEWS[i] } }));
export const RETENCAO = Array.from({ length: 100 }, (_, i) => {
  const x = (i + 1) / 100;
  return { x, video: 0.24 + 0.76 * Math.exp(-x * 9), canal: 0.2 + 0.7 * Math.exp(-x * 7) };
});
export const SECOES = [
  { de: 0, ate: 0.05, rotulo: "Gancho" }, { de: 0.05, ate: 0.14, rotulo: "Estaca" },
  { de: 0.14, ate: 0.52, rotulo: "Desenvolvimento" }, { de: 0.52, ate: 0.9, rotulo: "Virada" }, { de: 0.9, ate: 1, rotulo: "Fecho" },
];
export interface ResumoFluxo { id: string; nome: string; videos: number; concluidos: number; tempo: number; viewsD7: number | null }
export const RESUMO_POR_FLUXO: ResumoFluxo[] = [
  { id: "padrao", nome: "Padrão", videos: 10, concluidos: 7, tempo: 118.3, viewsD7: 18 },
  { id: "gancho-inicial", nome: "Gancho inicial", videos: 2, concluidos: 2, tempo: 95.8, viewsD7: 12 },
  { id: "comentarios", nome: "Comentários", videos: 2, concluidos: 1, tempo: 83.0, viewsD7: null },
];
```

`web/components/graficos/galeria.test.tsx` define `function Galeria()` e dois testes. Nesta tarefa a galeria tem uma linha de `Indicadores` (três indicadores, um deles com `serie`) e um `PainelGrafico` com `legenda`, `fonte`, `lidoEm` e um `Minigrafico` no corpo.

```tsx
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";

it("a galeria desenha sem NaN nem undefined", () => {
  const { container } = render(<Galeria/>);
  expect(container.innerHTML).not.toContain("NaN");
  expect(container.innerHTML).not.toContain("undefined");
  expect(container.querySelector(".indicadores .indicador")).toBeTruthy();
  expect(container.querySelector(".painel-grafico")).toBeTruthy();
});

it("exporta a galeria em HTML quando GALERIA_SAIDA está definida", () => {
  const saida = process.env.GALERIA_SAIDA;
  if (!saida) return;
  const css = readFileSync(resolve(__dirname, "../../app/globals.css"), "utf-8");
  const corpo = renderToStaticMarkup(<Galeria/>);
  writeFileSync(saida, `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>Galeria de gráficos</title><style>${css}</style></head><body><main style="max-width:1100px;margin:0 auto;padding:24px;display:grid;gap:16px">${corpo}</main></body></html>`, "utf-8");
  expect(existsSync(saida)).toBe(true);
});
```

Run: `npx vitest run components/graficos/galeria.test.tsx`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add web/app/globals.css web/components/graficos
git commit -m "feat(web): moldura de grafico, dica, indicador e minigrafico"
```

---

### Task 3: GraficoFaixa

**Files:**
- Create: `web/components/graficos/largura.ts`, `web/components/graficos/eixos.tsx`, `web/components/graficos/grafico-faixa.tsx`
- Modify: `web/app/globals.css` (seção Gráficos)
- Test: `web/components/graficos/grafico-faixa.test.tsx`

**Interfaces:**
- Consumes: `escalaLinear`, `marcasDeEixo`, `mediana`, `empilharPontos`, `cortarTexto`, `numeroCompacto` (Tarefa 1); `useDica` (Tarefa 2).
- Produces:

```ts
// largura.ts
export function useLargura(ref: React.RefObject<HTMLElement | null>, padrao?: number): number;   // padrão 640

// eixos.tsx
export function GradeDeValor(props: { marcas: number[]; escala: (v: number) => number; y1: number; y2: number; formatar: (v: number) => string; sufixo?: string }): React.JSX.Element;
export function RotuloDeLinha(props: { nome: string; nota?: string; y: number; largura: number; max?: number }): React.JSX.Element;   // largura: largura da coluna de rótulos em px; max: caracteres antes de cortar, padrão derivado da largura

// grafico-faixa.tsx
export interface PontoFaixa { id: string; valor: number; titulo: string; detalhe?: string; falhou?: string }
export interface LinhaFaixa { id: string; nome: string; nota?: string; pontos: PontoFaixa[] }
export function GraficoFaixa(props: {
  linhas: LinhaFaixa[]; rotulo: string; unidade: string;
  max?: number; formatar?: (v: number) => string;
  referencia?: { valor: number; rotulo: string };
  medianaMinima?: number;   // padrão 3
}): React.JSX.Element;
```

Contrato de marcação:
- `<div className="grafico grafico-faixa">` com `<svg role="img" aria-label={rotulo}>`.
- Cada linha é `<g data-linha={linha.id}>`. `RotuloDeLinha` escreve o nome cortado (`cortarTexto`, `max` caracteres) num `<text className="grafico-linha-nome">` com um `<title>` de filho levando o nome inteiro.
- Cada ponto é `<g data-ponto={ponto.id} {...alvo(...)}>` com dois filhos: um círculo transparente de raio 12 (o acerto) e a marca visível. Concluído: círculo de raio 5 preenchido com `--mark` e anel de 2 px em `var(--surface)`. Com `falhou`: o `<g>` leva também `data-falhou`, e a marca é um anel em `--mark-crit` com um "×" dentro.
- Grupo `agrupado` (mais de 5 no mesmo valor) vira uma marca só, `<g data-agrupado={n} {...alvo(...)}>`, sem nenhum `data-ponto`, com o número de itens escrito ao lado. A dica dele mostra "{n} vídeos" e os títulos dos 5 primeiros.
- A mediana da linha é calculada sobre os pontos sem `falhou` e desenhada como `<line data-mediana>` só com `medianaMinima` ou mais deles. Fica atrás dos pontos.
- `referencia` desenha `<line data-referencia>` em `--warn`, da primeira à última linha.
- Dica de um ponto: valor `"{formatar(valor)} {unidade}"`; linhas `[titulo, detalhe ou (falhou ? "Falhou: " + falhou : "")]`, sem entradas vazias.
- `max` ausente: usa o maior valor entre pontos e referência.

- [ ] **Step 1: Write the failing tests**

```tsx
import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { GraficoFaixa, type LinhaFaixa } from "./grafico-faixa";

const p = (id: string, valor: number, falhou?: string) => ({ id, valor, titulo: "Vídeo " + id, falhou });
const linhas: LinhaFaixa[] = [
  { id: "padrao", nome: "Padrão", nota: "5 vídeos", pontos: [p("a", 3), p("b", 3), p("c", 5), p("d", 1), p("e", 2, "roteiro reprovado")] },
  { id: "gancho", nome: "Gancho inicial", pontos: [p("f", 3), p("g", 3)] },
  { id: "vazio", nome: "Comentários", pontos: [] },
];

describe("GraficoFaixa", () => {
  it("um ponto por vídeo, falha com marca própria", () => {
    const { container } = render(<GraficoFaixa linhas={linhas} rotulo="Rodadas por vídeo" unidade="rodadas"/>);
    expect(screen.getByRole("img", { name: "Rodadas por vídeo" })).toBeTruthy();
    expect(container.querySelectorAll("[data-ponto]")).toHaveLength(7);
    expect(container.querySelectorAll("[data-falhou]")).toHaveLength(1);
    expect(container.querySelectorAll("[data-linha]")).toHaveLength(3);
  });
  it("mediana só com 3 ou mais concluídos", () => {
    const { container } = render(<GraficoFaixa linhas={linhas} rotulo="r" unidade="rodadas"/>);
    expect(container.querySelector("[data-linha='padrao'] [data-mediana]")).toBeTruthy();
    expect(container.querySelector("[data-linha='gancho'] [data-mediana]")).toBeNull();
    expect(container.querySelector("[data-linha='vazio'] [data-mediana]")).toBeNull();
  });
  it("dica no foco com valor, título e motivo da falha", () => {
    const { container } = render(<GraficoFaixa linhas={linhas} rotulo="r" unidade="rodadas"/>);
    fireEvent.focus(container.querySelector("[data-ponto='e']")!);
    const dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("2 rodadas");
    expect(dica.textContent).toContain("Vídeo e");
    expect(dica.textContent).toContain("Falhou: roteiro reprovado");
  });
  it("linha de referência", () => {
    const { container } = render(<GraficoFaixa linhas={linhas} rotulo="r" unidade="views" referencia={{ valor: 16, rotulo: "Mediana do canal" }}/>);
    expect(container.querySelector("[data-referencia]")).toBeTruthy();
  });
  it("tudo zero e sem pontos: desenha sem NaN", () => {
    const { container } = render(<GraficoFaixa linhas={[{ id: "z", nome: "Zero", pontos: [p("a", 0)] }, { id: "v", nome: "Vazio", pontos: [] }]} rotulo="r" unidade="u"/>);
    expect(container.innerHTML).not.toContain("NaN");
    expect(container.querySelectorAll("[data-ponto]")).toHaveLength(1);
  });
  it("mais de 5 no mesmo valor vira uma marca com a contagem", () => {
    const muitos = Array.from({ length: 40 }, (_, i) => p("s" + i, 0));
    const { container } = render(<GraficoFaixa linhas={[{ id: "s", nome: "Shorts", pontos: muitos }]} rotulo="r" unidade="comentários"/>);
    const grupo = container.querySelector("[data-agrupado]")!;
    expect(grupo.getAttribute("data-agrupado")).toBe("40");
    expect(container.querySelectorAll("[data-ponto]")).toHaveLength(0);
    expect(grupo.getAttribute("tabindex")).toBe("0");
    fireEvent.focus(grupo);
    expect(screen.getByRole("tooltip").querySelector("strong")?.textContent).toBe("40 vídeos");
  });
  it("nome comprido é cortado e fica inteiro no title", () => {
    const nome = "Um fluxo de nome muito comprido criado pela Mente do canal";
    const { container } = render(<GraficoFaixa linhas={[{ id: "l", nome, pontos: [p("a", 1)] }]} rotulo="r" unidade="u"/>);
    const texto = container.querySelector(".grafico-linha-nome")!;
    expect(texto.querySelector("title")?.textContent).toBe(nome);
    expect(texto.textContent).toContain("…");
  });
});
```

- [ ] **Step 2: Run to verify it fails**

Run: `npx vitest run components/graficos/grafico-faixa.test.tsx`
Expected: FAIL, módulo não encontrado.

- [ ] **Step 3: Implement `eixos.tsx` and `grafico-faixa.tsx`**

Geometria: largura por `useLargura` (ver Global Constraints), linha de 60 de altura, pontos empilhados a cada 10 na vertical e centrados na linha (5 pontos de raio 6 cabem em 52), área de acerto transparente de raio 12 por ponto. A altura do `viewBox` cresce com o número de linhas. A linha de referência leva um rótulo de texto no topo, `{rotulo} · {valor}`, em `--text-2`.

- [ ] **Step 4: Add two exemplars to the gallery**

Em `galeria.test.tsx`: um `PainelGrafico` "Rodadas de revisão por vídeo" com `GraficoFaixa` de `RODADAS` (`unidade="rodadas"`, legenda Concluído/Falhou) e outro "Views em 7 dias" com `VIEWS_D7` e `referencia={{ valor: MEDIANA_CANAL_D7, rotulo: "Mediana do canal" }}`. Asserção nova no primeiro teste: `container.querySelectorAll(".grafico-faixa")` tem 2 elementos.

- [ ] **Step 5: Run to verify it passes**

Run: `npx vitest run components/graficos/grafico-faixa.test.tsx components/graficos/galeria.test.tsx`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add web/app/globals.css web/components/graficos
git commit -m "feat(web): grafico de faixa, um ponto por video"
```

---

### Task 4: Barras horizontais — empilhadas e ordenadas

**Files:**
- Create: `web/components/graficos/grafico-barras-empilhadas.tsx`, `web/components/graficos/grafico-barras-ordenadas.tsx`
- Test: `web/components/graficos/grafico-barras.test.tsx`

**Interfaces:**
- Consumes: Tarefa 1; `useDica` (Tarefa 2); `GradeDeValor`, `RotuloDeLinha` (Tarefa 3).
- Produces:

```ts
export interface SerieGrafico { id: string; rotulo: string; cor: string }
export interface LinhaEmpilhada { id: string; nome: string; nota?: string; valores: Record<string, number | null> }
export function GraficoBarrasEmpilhadas(props: {
  series: SerieGrafico[]; linhas: LinhaEmpilhada[]; rotulo: string; unidade: string;
  formatar?: (v: number) => string; comTotal?: boolean;   // padrão false
}): React.JSX.Element;

export interface ItemOrdenado { id: string; rotulo: string; valor: number; detalhe?: string }
export function GraficoBarrasOrdenadas(props: {
  itens: ItemOrdenado[]; rotulo: string; unidade: string;
  formatar?: (v: number) => string; cor?: string;   // padrão "var(--mark)"
  limite?: number;                                   // padrão 8
}): React.JSX.Element;
```

`SerieGrafico` é exportada de `grafico-barras-empilhadas.tsx` e reusada pelas Tarefas 5 e 6.

Contrato de marcação:
- Empilhadas: cada trecho é `<path data-trecho={serie.id}>` dentro de `<g data-linha>`, na ordem de `series`. Trecho com valor `null` ou 0 não é desenhado. Só o último trecho desenhado da linha tem a ponta arredondada. Entre trechos há 2 px de superfície. A barra tem 16 px de espessura.
- Dica do trecho: valor `"{formatar(v)} {unidade}"`; linhas `[serie.rotulo, "{linha.nome} · {n}% do total da linha"]`.
- `comTotal` escreve a soma na ponta da barra, em `<text data-total>`. Sem ele, nenhum total é escrito.
- Ordenadas: ordena por valor decrescente. Além de `limite`, os itens restantes viram um só, `id: "outros"`, `rotulo: "Outros"`, com a soma. Cada item é `<g data-item={id} {...alvo(...)}>` com a barra (`<path>` de 14 px, ausente quando o valor é 0), o valor formatado em `<text data-valor>` na ponta e o rótulo à esquerda por `RotuloDeLinha` com `max={24}`. Dica do item: valor `"{formatar(valor)} {unidade}"`; linhas `[rotulo, detalhe]`, sem entrada vazia.

- [ ] **Step 1: Write the failing tests**

```tsx
import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { GraficoBarrasEmpilhadas } from "./grafico-barras-empilhadas";
import { GraficoBarrasOrdenadas } from "./grafico-barras-ordenadas";

const series = [
  { id: "pesquisa", rotulo: "Pesquisa", cor: "var(--e-pesquisa)" },
  { id: "roteiro", rotulo: "Roteiro e plano", cor: "var(--e-roteiro)" },
  { id: "audio", rotulo: "Áudio", cor: "var(--e-audio)" },
];
const linhas = [
  { id: "padrao", nome: "Padrão", nota: "7 vídeos", valores: { pesquisa: 2, roteiro: 8, audio: 30 } },
  { id: "coment", nome: "Comentários", valores: { pesquisa: 1, roteiro: null, audio: 0 } },
];

describe("GraficoBarrasEmpilhadas", () => {
  it("um trecho por série com valor, na ordem das séries", () => {
    const { container } = render(<GraficoBarrasEmpilhadas series={series} linhas={linhas} rotulo="Tempo por etapa" unidade="min"/>);
    expect(screen.getByRole("img", { name: "Tempo por etapa" })).toBeTruthy();
    const padrao = [...container.querySelectorAll("[data-linha='padrao'] [data-trecho]")].map((e) => e.getAttribute("data-trecho"));
    expect(padrao).toEqual(["pesquisa", "roteiro", "audio"]);
    expect(container.querySelectorAll("[data-linha='coment'] [data-trecho]")).toHaveLength(1);
    expect(container.querySelector("[data-total]")).toBeNull();
  });
  it("dica com valor, série e parcela da linha", () => {
    const { container } = render(<GraficoBarrasEmpilhadas series={series} linhas={linhas} rotulo="r" unidade="min"/>);
    fireEvent.focus(container.querySelector("[data-linha='padrao'] [data-trecho='audio']")!);
    const dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("30 min");
    expect(dica.textContent).toContain("Áudio");
    expect(dica.textContent).toContain("75% do total da linha");
  });
  it("comTotal escreve a soma; linha toda nula não quebra", () => {
    const { container } = render(<GraficoBarrasEmpilhadas series={series} comTotal rotulo="r" unidade="min"
      linhas={[...linhas, { id: "nada", nome: "Sem dado", valores: { pesquisa: null, roteiro: null, audio: null } }]}/>);
    expect(container.querySelector("[data-linha='padrao'] [data-total]")?.textContent).toBe("40 min");
    expect(container.querySelectorAll("[data-linha='nada'] [data-trecho]")).toHaveLength(0);
    expect(container.innerHTML).not.toContain("NaN");
  });
});

describe("GraficoBarrasOrdenadas", () => {
  const itens = [
    { id: "story", rotulo: "story", valor: 25 }, { id: "fact", rotulo: "fact_check", valor: 53 }, { id: "ret", rotulo: "retention", valor: 23 },
  ];
  it("ordena da maior para a menor e escreve o valor", () => {
    const { container } = render(<GraficoBarrasOrdenadas itens={itens} rotulo="Notas por dimensão" unidade="notas"/>);
    expect([...container.querySelectorAll("[data-item]")].map((e) => e.getAttribute("data-item"))).toEqual(["fact", "story", "ret"]);
    expect([...container.querySelectorAll("[data-valor]")].map((e) => e.textContent)).toEqual(["53", "25", "23"]);
  });
  it("dica com valor, rótulo e detalhe", () => {
    const { container } = render(<GraficoBarrasOrdenadas itens={[{ id: "fact", rotulo: "Checagem de fatos", valor: 53, detalhe: "41% das notas" }]} rotulo="r" unidade="notas"/>);
    fireEvent.focus(container.querySelector("[data-item='fact']")!);
    const dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("53 notas");
    expect(dica.textContent).toContain("Checagem de fatos");
    expect(dica.textContent).toContain("41% das notas");
  });
  it("além do limite, o resto vira Outros com a soma", () => {
    const { container } = render(<GraficoBarrasOrdenadas itens={itens} limite={2} rotulo="r" unidade="notas"/>);
    expect([...container.querySelectorAll("[data-item]")].map((e) => e.getAttribute("data-item"))).toEqual(["fact", "story", "outros"]);
    expect(container.querySelector("[data-item='outros'] [data-valor]")?.textContent).toBe("23");
  });
  it("lista vazia e tudo zero não geram NaN; rótulo comprido tem title", () => {
    const nome = "Origem de tráfego com um nome bem mais comprido que a coluna";
    const { container, rerender } = render(<GraficoBarrasOrdenadas itens={[]} rotulo="r" unidade="u"/>);
    expect(container.innerHTML).not.toContain("NaN");
    rerender(<GraficoBarrasOrdenadas itens={[{ id: "a", rotulo: nome, valor: 0 }]} rotulo="r" unidade="u"/>);
    expect(container.innerHTML).not.toContain("NaN");
    expect([...container.querySelectorAll("title")].some((t) => t.textContent === nome)).toBe(true);
  });
});
```

- [ ] **Step 2: Run to verify it fails**

Run: `npx vitest run components/graficos/grafico-barras.test.tsx`
Expected: FAIL, módulos não encontrados.

- [ ] **Step 3: Implement both components**

A escala das empilhadas usa a maior soma de linha. Barra de valor 0 nas ordenadas não desenha `path`, mas mantém o rótulo e o valor "0".

- [ ] **Step 4: Add two exemplars to the gallery**

Em `galeria.test.tsx`: "Tempo de máquina por etapa" com `GraficoBarrasEmpilhadas` (`series={ETAPAS}`, `linhas={TEMPO_POR_ETAPA}`, `unidade="min"`, legenda das cinco etapas em forma `quadrado`) e "Notas do revisor por dimensão" com `GraficoBarrasOrdenadas` (`itens={NOTAS_POR_DIMENSAO}`, `unidade="notas"`). Asserções novas: `.grafico-barras-empilhadas` e `.grafico-barras-ordenadas` existem na galeria.

- [ ] **Step 5: Run to verify it passes**

Run: `npx vitest run components/graficos/grafico-barras.test.tsx components/graficos/galeria.test.tsx`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add web/app/globals.css web/components/graficos
git commit -m "feat(web): barras horizontais empilhadas e ordenadas"
```

---

### Task 5: GraficoColunas e migração do gráfico diário

**Files:**
- Create: `web/components/graficos/grafico-colunas.tsx`
- Modify: `web/components/leitura-insights.tsx` (função `SerieDiaria`), `web/components/mente-heatmap.tsx` (atributo `fill`), `web/app/globals.css` (remove `.trend-figure`, `.trend-scale`, `.trend-bars`, `.trend-day`, `.trend-bar`, `.trend-dates`; `.mente-estudos-curva` passa a `color: var(--mark)`)
- Test: `web/components/graficos/grafico-colunas.test.tsx`, `web/components/leitura-insights.test.tsx` (novo)

**Interfaces:**
- Consumes: Tarefa 1; `useDica`; `SerieGrafico` (Tarefa 4).
- Produces:

```ts
export interface Coluna { chave: string; rotulo: string; valores: Record<string, number | null> }
export function GraficoColunas(props: {
  series: SerieGrafico[]; colunas: Coluna[]; rotulo: string; unidade: string;
  formatar?: (v: number) => string;
  destaque?: { chave: string; texto: string };
}): React.JSX.Element;
```

Contrato de marcação:
- Cada coluna é `<g data-coluna={chave}>`. Cada trecho desenhado é `<path data-trecho={serie.id}>`, empilhado na ordem de `series`, com 2 px de superfície entre trechos. Só o trecho de cima tem a ponta arredondada. Valor `null` ou 0 não desenha trecho.
- A largura da coluna é `min(24, passo - 2)`, com `passo` igual à largura útil dividida pelo número de colunas.
- A área de acerto é um `<rect data-acerto>` com a largura do passo (atributo `width` numérico, sempre maior que 0) e a altura da área de desenho; ele recebe o foco e a dica.
- Dica: valor é a soma da coluna com a unidade (`"3 vídeos"`); linhas `[coluna.rotulo]` e, com mais de uma série, uma linha por série com valor (`"Concluído: 2"`). Coluna sem nenhum valor (tudo `null`) mostra valor "Sem dado".
- Rótulos do eixo X: todos quando cabem; quando são mais de 14 colunas, um a cada `ceil(n / 7)`, sempre incluindo o primeiro e o último.
- `destaque` escreve `texto` ao lado do topo da coluna de `chave`, em `<text data-destaque>`.

`SerieDiaria` depois da migração:
- A seção, o cabeçalho, o alternador de medida, a regra de 93 dias e o `<details>` com a tabela continuam iguais.
- O bloco `.trend-figure` é trocado por `<GraficoColunas>` com uma série (`id` igual à medida, `rotulo` "Visualizações" ou "Minutos assistidos", `cor: "var(--mark)"`), uma coluna por dia do período (`chave` ISO, `rotulo` `dd/mm` montado da própria string ISO, `dia.slice(8, 10) + "/" + dia.slice(5, 7)`, sem `new Date`, que desloca o dia no fuso do Brasil), valor `null` nos dias sem registro, `unidade` "views" ou "min". A lista de dias do período continua saindo da conta de datas que o componente já faz hoje.

`mente-heatmap.tsx`: `fill={pico ? "var(--mark)" : "currentColor"}`.

- [ ] **Step 1: Write the failing tests**

```tsx
// grafico-colunas.test.tsx
import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { GraficoColunas } from "./grafico-colunas";

const series = [{ id: "ok", rotulo: "Concluído", cor: "var(--mark)" }, { id: "falha", rotulo: "Falhou", cor: "var(--mark-crit)" }];
const colunas = [
  { chave: "2026-12-01", rotulo: "01/12", valores: { ok: 1, falha: 0 } },
  { chave: "2026-12-02", rotulo: "02/12", valores: { ok: 2, falha: 1 } },
  { chave: "2026-12-03", rotulo: "03/12", valores: { ok: null, falha: null } },
];

describe("GraficoColunas", () => {
  it("empilha as séries e não desenha valor ausente", () => {
    const { container } = render(<GraficoColunas series={series} colunas={colunas} rotulo="Vídeos por dia" unidade="vídeos"/>);
    expect(screen.getByRole("img", { name: "Vídeos por dia" })).toBeTruthy();
    expect(container.querySelectorAll("[data-coluna='2026-12-01'] [data-trecho]")).toHaveLength(1);
    expect(container.querySelectorAll("[data-coluna='2026-12-02'] [data-trecho]")).toHaveLength(2);
    expect(container.querySelectorAll("[data-coluna='2026-12-03'] [data-trecho]")).toHaveLength(0);
  });
  it("dica com a soma e cada série; coluna sem dado diz isso", () => {
    const { container } = render(<GraficoColunas series={series} colunas={colunas} rotulo="r" unidade="vídeos"/>);
    fireEvent.focus(container.querySelector("[data-coluna='2026-12-02'] [data-acerto]")!);
    const dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("3 vídeos");
    expect(dica.textContent).toContain("02/12");
    expect(dica.textContent).toContain("Concluído: 2");
    expect(dica.textContent).toContain("Falhou: 1");
    fireEvent.focus(container.querySelector("[data-coluna='2026-12-03'] [data-acerto]")!);
    expect(screen.getByRole("tooltip").querySelector("strong")?.textContent).toBe("Sem dado");
  });
  it("coluna única, tudo zero e lista vazia não geram NaN", () => {
    const uma = [{ id: "v", rotulo: "Views", cor: "var(--mark)" }];
    const { container, rerender } = render(<GraficoColunas series={uma} colunas={[{ chave: "a", rotulo: "a", valores: { v: 0 } }]} rotulo="r" unidade="views"/>);
    expect(container.innerHTML).not.toContain("NaN");
    rerender(<GraficoColunas series={uma} colunas={[]} rotulo="r" unidade="views"/>);
    expect(container.innerHTML).not.toContain("NaN");
  });
  it("93 colunas: largura nunca negativa e rótulos espaçados com primeiro e último", () => {
    const uma = [{ id: "v", rotulo: "Views", cor: "var(--mark)" }];
    const muitas = Array.from({ length: 93 }, (_, i) => ({ chave: "d" + i, rotulo: "r" + i, valores: { v: i } }));
    const { container } = render(<GraficoColunas series={uma} colunas={muitas} rotulo="r" unidade="views"/>);
    expect(container.querySelectorAll("[data-trecho]")).toHaveLength(92);
    for (const r of container.querySelectorAll("[data-acerto]")) expect(Number(r.getAttribute("width"))).toBeGreaterThan(0);
    expect(container.innerHTML).not.toContain("NaN");
    const rotulos = [...container.querySelectorAll("[data-rotulo-x]")].map((e) => e.textContent);
    expect(rotulos.length).toBeLessThanOrEqual(10);
    expect(rotulos[0]).toBe("r0"); expect(rotulos.at(-1)).toBe("r92");
  });
  it("destaque escreve o texto", () => {
    const { container } = render(<GraficoColunas series={series} colunas={colunas} rotulo="r" unidade="vídeos" destaque={{ chave: "2026-12-02", texto: "pico" }}/>);
    expect(container.querySelector("[data-destaque]")?.textContent).toBe("pico");
  });
});
```

```tsx
// leitura-insights.test.tsx
import { expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { SerieDiaria } from "./leitura-insights";

const serie = [{ dia: "2026-11-24", views: 31, minutos: 20 }, { dia: "2026-11-26", views: 4, minutos: 3 }];

it("desenha uma coluna por dia do período, com dia sem registro vazio", () => {
  const { container } = render(<SerieDiaria serie={serie} inicio="2026-11-24" fim="2026-11-26"/>);
  expect(container.querySelectorAll("[data-coluna]")).toHaveLength(3);
  expect(container.querySelectorAll("[data-coluna='2026-11-25'] [data-trecho]")).toHaveLength(0);
  fireEvent.focus(container.querySelector("[data-coluna='2026-11-24'] [data-acerto]")!);
  expect(screen.getByRole("tooltip").querySelector("strong")?.textContent).toBe("31 views");
  expect(screen.getByRole("tooltip").textContent).toContain("24/11");
});
it("alterna para minutos e mantém a tabela de dados", () => {
  const { container } = render(<SerieDiaria serie={serie} inicio="2026-11-24" fim="2026-11-26"/>);
  fireEvent.click(screen.getByRole("button", { name: "Minutos assistidos" }));
  fireEvent.focus(container.querySelector("[data-coluna='2026-11-24'] [data-acerto]")!);
  expect(screen.getByRole("tooltip").querySelector("strong")?.textContent).toBe("20 min");
  expect(screen.getByText(/Dados por dia · 2 dias com registro/)).toBeTruthy();
});
it("período acima de 93 dias não desenha colunas e abre a tabela", () => {
  const { container } = render(<SerieDiaria serie={serie} inicio="2026-08-01" fim="2026-11-26"/>);
  expect(container.querySelectorAll("[data-coluna]")).toHaveLength(0);
  expect(container.querySelector("details")?.open).toBe(true);
});
```

- [ ] **Step 2: Run to verify it fails**

Run: `npx vitest run components/graficos/grafico-colunas.test.tsx components/leitura-insights.test.tsx`
Expected: FAIL (módulo ausente; `data-coluna` não existe em `SerieDiaria`).

- [ ] **Step 3: Implement `GraficoColunas`**

- [ ] **Step 4: Migrate `SerieDiaria`, the heatmap fill and the CSS**

- [ ] **Step 5: Add one exemplar to the gallery**

Em `galeria.test.tsx`: "Views por dia" com `GraficoColunas` (`series={[{ id: "views", rotulo: "Views", cor: "var(--mark)" }]}`, `colunas={VIEWS_POR_DIA}`, `unidade="views"`). Asserção nova: `.grafico-colunas` existe na galeria.

- [ ] **Step 6: Run the affected tests**

Run: `npx vitest run components`
Expected: PASS em todos.

- [ ] **Step 7: Commit**

```bash
git add web/app/globals.css web/components
git commit -m "feat(web): grafico de colunas; evolucao diaria passa a usa-lo"
```

---

### Task 6: GraficoLinha

**Files:**
- Create: `web/components/graficos/grafico-linha.tsx`
- Modify: `web/app/globals.css` (seção Gráficos)
- Test: `web/components/graficos/grafico-linha.test.tsx`

**Interfaces:**
- Consumes: Tarefa 1; `useDica` (a mira usa `mostrar(conteudo, { x, y })` com o ponto em px relativo à raiz, para a dica acompanhar o X escolhido; `esconder()` no `pointerleave` e no `blur`); `SerieGrafico` de `grafico-barras-empilhadas.tsx`.
- Produces:

```ts
export interface PontoLinha { x: number; y: number | null }
export interface SerieLinha extends SerieGrafico { pontos: PontoLinha[]; area?: boolean; fina?: boolean }
export interface MarcadorX { x: number; rotulo: string; detalhe?: string }
export interface FaixaX { de: number; ate: number; rotulo: string }
export function GraficoLinha(props: {
  series: SerieLinha[]; rotulo: string;
  dominioX: [number, number]; maxY?: number;
  formatarX: (x: number) => string; formatarY: (y: number) => string;
  marcasX?: number[]; marcadores?: MarcadorX[]; faixas?: FaixaX[];
}): React.JSX.Element;
```

Contrato de marcação:
- Cada série é `<path data-serie={id}>` de 2 px (1 px com `fina`), sem preenchimento. Com `area`, há também `<path data-area={id}>` na cor da série a 10% de opacidade.
- Ponto com `y: null` quebra a linha: o caminho recomeça com `M` no ponto seguinte. Nunca liga por cima da lacuna.
- Série com um ponto só desenha um `<circle data-ponto-unico={id}>`.
- Cada `FaixaX` é `<rect data-faixa>` de fundo alternado (`--surface-2`, transparente) com o rótulo no topo. Faixas ficam atrás de tudo.
- Cada `MarcadorX` é `<line data-marcador>` vertical em `--text`, com `rotulo` em destaque e `detalhe` abaixo, ao lado da linha.
- A mira: um `<rect data-plano tabIndex={0}>` cobre a área de desenho. `pointermove` escolhe o X de dado mais próximo do ponteiro na primeira série; `ArrowRight` e `ArrowLeft` andam um ponto. No X escolhido aparecem `<line data-mira>` e um círculo por série.
- Dica da mira: valor é o Y formatado da primeira série; linhas `[formatarX(x)]` e, com mais de uma série, uma linha `"{rotulo}: {formatarY(y)}"` para cada uma das outras que tem valor naquele X.
- `maxY` ausente: o maior Y entre as séries. Eixo Y com `marcasDeEixo`. `marcasX` ausente: cinco marcas igualmente espaçadas no domínio.

- [ ] **Step 1: Write the failing tests**

```tsx
import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { GraficoLinha } from "./grafico-linha";

const pct = (v: number) => Math.round(v * 100) + "%";
const seg = (x: number) => Math.round(x * 700) + " s";
const curva = { id: "video", rotulo: "Este vídeo", cor: "var(--mark)", area: true,
  pontos: [{ x: 0.01, y: 1 }, { x: 0.02, y: 0.55 }, { x: 0.03, y: 0.48 }, { x: 0.04, y: 0.42 }] };
const canal = { id: "canal", rotulo: "Mediana do canal", cor: "var(--mark-neutral)",
  pontos: [{ x: 0.01, y: 0.9 }, { x: 0.02, y: 0.6 }, { x: 0.03, y: 0.5 }, { x: 0.04, y: 0.45 }] };

describe("GraficoLinha", () => {
  it("linha, área, marcador e faixas", () => {
    const { container } = render(<GraficoLinha series={[curva, canal]} rotulo="Retenção" dominioX={[0, 1]} formatarX={seg} formatarY={pct}
      marcadores={[{ x: 30 / 700, rotulo: "39% aos 30 s", detalhe: "fim do Gancho" }]}
      faixas={[{ de: 0, ate: 0.05, rotulo: "Gancho" }, { de: 0.05, ate: 0.14, rotulo: "Estake" }]}/>);
    expect(screen.getByRole("img", { name: "Retenção" })).toBeTruthy();
    expect(container.querySelector("[data-serie='video']")).toBeTruthy();
    expect(container.querySelector("[data-area='video']")).toBeTruthy();
    expect(container.querySelector("[data-area='canal']")).toBeNull();
    expect(container.querySelectorAll("[data-faixa]")).toHaveLength(2);
    expect(container.querySelector("[data-marcador]")).toBeTruthy();
    expect(container.textContent).toContain("39% aos 30 s");
    expect(container.textContent).toContain("Gancho");
  });
  it("mira pelo teclado mostra todas as séries no mesmo X", () => {
    const { container } = render(<GraficoLinha series={[curva, canal]} rotulo="r" dominioX={[0, 1]} formatarX={seg} formatarY={pct}/>);
    const plano = container.querySelector("[data-plano]")!;
    fireEvent.focus(plano);
    let dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("100%");
    expect(dica.textContent).toContain("7 s");
    expect(dica.textContent).toContain("Mediana do canal: 90%");
    fireEvent.keyDown(plano, { key: "ArrowRight" });
    dica = screen.getByRole("tooltip");
    expect(dica.querySelector("strong")?.textContent).toBe("55%");
    expect(container.querySelector("[data-mira]")).toBeTruthy();
    fireEvent.keyDown(plano, { key: "ArrowLeft" }); fireEvent.keyDown(plano, { key: "ArrowLeft" });
    expect(screen.getByRole("tooltip").querySelector("strong")?.textContent).toBe("100%");
  });
  it("valor ausente quebra a linha em dois trechos", () => {
    const comLacuna = { ...curva, area: false, pontos: [{ x: 0.1, y: 0.5 }, { x: 0.2, y: 0.4 }, { x: 0.3, y: null }, { x: 0.4, y: 0.3 }, { x: 0.5, y: 0.2 }] };
    const { container } = render(<GraficoLinha series={[comLacuna]} rotulo="r" dominioX={[0, 1]} formatarX={seg} formatarY={pct}/>);
    const d = container.querySelector("[data-serie='video']")!.getAttribute("d")!;
    expect(d.match(/M/g)).toHaveLength(2);
    expect(d).not.toContain("NaN");
  });
  it("um ponto só, tudo zero e série vazia não geram NaN", () => {
    const um = { ...curva, area: false, pontos: [{ x: 0.5, y: 0.3 }] };
    const { container, rerender } = render(<GraficoLinha series={[um]} rotulo="r" dominioX={[0, 1]} formatarX={seg} formatarY={pct}/>);
    expect(container.querySelector("[data-ponto-unico='video']")).toBeTruthy();
    rerender(<GraficoLinha series={[{ ...curva, pontos: [{ x: 0, y: 0 }, { x: 1, y: 0 }] }]} rotulo="r" dominioX={[0, 1]} formatarX={seg} formatarY={pct}/>);
    expect(container.innerHTML).not.toContain("NaN");
    rerender(<GraficoLinha series={[{ ...curva, pontos: [] }]} rotulo="r" dominioX={[0, 0]} formatarX={seg} formatarY={pct}/>);
    expect(container.innerHTML).not.toContain("NaN");
  });
});
```

- [ ] **Step 2: Run to verify it fails**

Run: `npx vitest run components/graficos/grafico-linha.test.tsx`
Expected: FAIL, módulo não encontrado.

- [ ] **Step 3: Implement `GraficoLinha`**

O índice da mira começa no primeiro ponto com valor da primeira série e não sai dos limites. A conversão do ponteiro para X de dado usa `getBoundingClientRect()` do `<svg>` e a largura do `viewBox`.

- [ ] **Step 4: Add one exemplar to the gallery**

Em `galeria.test.tsx`: "Retenção ao longo do vídeo" com `GraficoLinha` de duas séries tiradas de `RETENCAO` ("Este vídeo", `--mark`, `area`; "Mediana do canal", `--mark-neutral`, `fina`), `dominioX={[0, 1]}`, `maxY={1}`, `faixas={SECOES}`, um marcador em `x: 30 / 700` com rótulo "39% aos 30 s", `formatarX` com `tempoDeVideo(x * 700)` e `formatarY` com `percentual`. Asserção nova: `.grafico-linha` existe na galeria.

- [ ] **Step 5: Run to verify it passes**

Run: `npx vitest run components/graficos/grafico-linha.test.tsx components/graficos/galeria.test.tsx`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add web/app/globals.css web/components/graficos
git commit -m "feat(web): grafico de linha com mira, marcadores e faixas"
```

---

### Task 7: TabelaDados e FiltrosPainel

**Files:**
- Create: `web/components/graficos/tabela-dados.tsx`, `web/components/graficos/filtros-painel.tsx`
- Modify: `web/app/globals.css` (seção Gráficos)
- Test: `web/components/graficos/tabela-filtros.test.tsx`

**Interfaces:**
- Consumes: nada das outras tarefas.
- Produces:

```ts
export type Sentido = "asc" | "desc";
export interface ColunaTabela<T> {
  id: string; titulo: string; numerica?: boolean; ordenavel?: boolean;
  valor: (linha: T) => string | number | null;        // usado para ordenar e, sem `celula`, para exibir
  celula?: (linha: T) => React.ReactNode;
}
export function TabelaDados<T>(props: {
  colunas: ColunaTabela<T>[]; linhas: T[]; chave: (linha: T) => string; legenda: string;
  ordemInicial?: { coluna: string; sentido: Sentido };
  aoOrdenar?: (coluna: string, sentido: Sentido) => void;
  aoClicarLinha?: (linha: T) => void;
  vazio?: string;
}): React.JSX.Element;

export interface OpcaoFiltro { valor: string; rotulo: string }
export interface Filtro { id: string; rotulo: string; tipo: "segmentado" | "selecao"; opcoes: OpcaoFiltro[]; valor: string }
export function FiltrosPainel(props: { filtros: Filtro[]; aoMudar: (id: string, valor: string) => void }): React.JSX.Element;
```

Contrato de marcação:
- `TabelaDados` é `<div className="table-wrap"><table className="tabela-dados">` com `<caption className="sr-only">{legenda}</caption>`.
- Coluna `ordenavel` tem um `<button>` no `<th>`; clicar ordena por ela em ordem decrescente se `numerica`, crescente se não; clicar de novo inverte. O `<th>` leva `aria-sort` (`ascending`, `descending` ou `none`).
- Com `aoOrdenar`, a tabela não reordena `linhas`: só chama o retorno e atualiza `aria-sort` (ordenação do servidor).
- Ordenação local: `null` sempre por último, nos dois sentidos; texto com `localeCompare("pt-BR")`.
- Célula numérica tem a classe `num`. Valor `null` aparece como "—". Número aparece com `toLocaleString("pt-BR")`.
- Com `aoClicarLinha`, cada `<tr>` é focável e responde a clique e a Enter.
- Lista vazia: uma linha com `vazio` (padrão "Nenhum dado.") ocupando todas as colunas.
- `FiltrosPainel` é `<div className="filtros-painel" role="group" aria-label="Filtros">`. Segmentado: `<div role="group" aria-label={rotulo}>` com um `<button aria-pressed>` por opção, usando a classe `.segmented` que já existe. Seleção: `<label>` com `<select>`.

- [ ] **Step 1: Write the failing tests**

```tsx
import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { TabelaDados, type ColunaTabela } from "./tabela-dados";
import { FiltrosPainel } from "./filtros-painel";

interface L { id: string; nome: string; views: number | null }
const linhas: L[] = [{ id: "a", nome: "Padrão", views: 18 }, { id: "b", nome: "Comentários", views: null }, { id: "c", nome: "Gancho inicial", views: 1200 }];
const colunas: ColunaTabela<L>[] = [
  { id: "nome", titulo: "Fluxo", ordenavel: true, valor: (l) => l.nome },
  { id: "views", titulo: "Views D+7", numerica: true, ordenavel: true, valor: (l) => l.views },
];
const nomes = () => screen.getAllByRole("row").slice(1).map((r) => within(r).getAllByRole("cell")[0].textContent);

describe("TabelaDados", () => {
  it("mostra número em pt-BR, ausente como travessão e legenda acessível", () => {
    render(<TabelaDados colunas={colunas} linhas={linhas} chave={(l) => l.id} legenda="Resumo por fluxo"/>);
    expect(screen.getByRole("table", { name: "Resumo por fluxo" })).toBeTruthy();
    expect(screen.getByText("1.200").className).toContain("num");
    expect(screen.getByText("—")).toBeTruthy();
    expect(nomes()).toEqual(["Padrão", "Comentários", "Gancho inicial"]);
  });
  it("ordena numérica decrescente primeiro, inverte, e deixa nulo por último", async () => {
    render(<TabelaDados colunas={colunas} linhas={linhas} chave={(l) => l.id} legenda="t"/>);
    const botao = screen.getByRole("button", { name: "Views D+7" });
    await userEvent.click(botao);
    expect(nomes()).toEqual(["Gancho inicial", "Padrão", "Comentários"]);
    expect(botao.closest("th")?.getAttribute("aria-sort")).toBe("descending");
    await userEvent.click(botao);
    expect(nomes()).toEqual(["Padrão", "Gancho inicial", "Comentários"]);
    expect(botao.closest("th")?.getAttribute("aria-sort")).toBe("ascending");
    await userEvent.click(screen.getByRole("button", { name: "Fluxo" }));
    expect(nomes()).toEqual(["Comentários", "Gancho inicial", "Padrão"]);
  });
  it("com aoOrdenar não reordena, só avisa", async () => {
    const aoOrdenar = vi.fn();
    render(<TabelaDados colunas={colunas} linhas={linhas} chave={(l) => l.id} legenda="t" aoOrdenar={aoOrdenar}/>);
    await userEvent.click(screen.getByRole("button", { name: "Views D+7" }));
    expect(aoOrdenar).toHaveBeenCalledWith("views", "desc");
    expect(nomes()).toEqual(["Padrão", "Comentários", "Gancho inicial"]);
  });
  it("linha clicável por mouse e Enter; lista vazia mostra o texto", async () => {
    const aoClicar = vi.fn();
    const { rerender } = render(<TabelaDados colunas={colunas} linhas={linhas} chave={(l) => l.id} legenda="t" aoClicarLinha={aoClicar}/>);
    await userEvent.click(screen.getByText("Padrão"));
    expect(aoClicar).toHaveBeenCalledWith(linhas[0]);
    screen.getAllByRole("row")[3].focus();
    await userEvent.keyboard("{Enter}");
    expect(aoClicar).toHaveBeenLastCalledWith(linhas[2]);
    rerender(<TabelaDados colunas={colunas} linhas={[]} chave={(l) => l.id} legenda="t" vazio="Nenhum fluxo no período."/>);
    expect(screen.getByText("Nenhum fluxo no período.")).toBeTruthy();
  });
});

describe("FiltrosPainel", () => {
  const filtros = [
    { id: "formato", rotulo: "Formato", tipo: "segmentado" as const, valor: "longo", opcoes: [{ valor: "longo", rotulo: "Longo" }, { valor: "short", rotulo: "Short" }] },
    { id: "periodo", rotulo: "Período", tipo: "selecao" as const, valor: "tudo", opcoes: [{ valor: "tudo", rotulo: "Desde o início" }, { valor: "30", rotulo: "Últimos 30 dias" }] },
  ];
  it("segmentado marca o ativo e avisa a troca", async () => {
    const aoMudar = vi.fn();
    render(<FiltrosPainel filtros={filtros} aoMudar={aoMudar}/>);
    const grupo = screen.getByRole("group", { name: "Formato" });
    expect(within(grupo).getByRole("button", { name: "Longo" }).getAttribute("aria-pressed")).toBe("true");
    await userEvent.click(within(grupo).getByRole("button", { name: "Short" }));
    expect(aoMudar).toHaveBeenCalledWith("formato", "short");
  });
  it("seleção com rótulo avisa a troca", async () => {
    const aoMudar = vi.fn();
    render(<FiltrosPainel filtros={filtros} aoMudar={aoMudar}/>);
    await userEvent.selectOptions(screen.getByLabelText("Período"), "30");
    expect(aoMudar).toHaveBeenCalledWith("periodo", "30");
  });
});
```

- [ ] **Step 2: Run to verify it fails**

Run: `npx vitest run components/graficos/tabela-filtros.test.tsx`
Expected: FAIL, módulos não encontrados.

- [ ] **Step 3: Implement both components and their CSS**

`.tabela-dados` segue as medidas de `table`, `th` e `td` de `tela-fluxos.html` (cabeçalho em `--muted` de 12 px com borda `--border-strong`, linhas com borda `--border`, linha clicável com fundo `--surface-2` no hover e no foco). `.filtros-painel` segue `.filters` da tela-modelo.

- [ ] **Step 4: Add exemplars to the gallery**

Em `galeria.test.tsx`: no topo, `FiltrosPainel` com Formato (segmentado: Longo, Short) e Período (seleção), `aoMudar` vazio; no fim, "Resumo por fluxo" com `TabelaDados` de `RESUMO_POR_FLUXO` (colunas Fluxo, Vídeos, Concluídos, Tempo de máquina com `celula` usando `duracaoCurta`, Views D+7). O painel "Views em 7 dias" da galeria passa a receber uma `TabelaDados` na prop `tabela`. Asserções novas: `.filtros-painel` e `.tabela-dados` existem na galeria.

- [ ] **Step 5: Run to verify it passes**

Run: `npx vitest run components/graficos/tabela-filtros.test.tsx components/graficos/galeria.test.tsx`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add web/app/globals.css web/components/graficos
git commit -m "feat(web): tabela de dados ordenavel e linha de filtros"
```

---

### Task 8: Índice e documentação

**Files:**
- Create: `web/components/graficos/index.ts`
- Modify: `web/components/graficos/galeria.test.tsx` (importa de `./index`), `CLAUDE.md` (raiz do repositório)

**Interfaces:**
- Consumes: todos os componentes das Tarefas 2 a 7.
- Produces: `web/components/graficos/index.ts` reexportando todos os componentes e tipos públicos (`useDica`, `ConteudoDica`, `PainelGrafico`, `ItemLegenda`, `Indicadores`, `Indicador`, `Minigrafico`, `GraficoFaixa`, `LinhaFaixa`, `PontoFaixa`, `GraficoBarrasEmpilhadas`, `SerieGrafico`, `LinhaEmpilhada`, `GraficoBarrasOrdenadas`, `ItemOrdenado`, `GraficoColunas`, `Coluna`, `GraficoLinha`, `SerieLinha`, `PontoLinha`, `MarcadorX`, `FaixaX`, `TabelaDados`, `ColunaTabela`, `Sentido`, `FiltrosPainel`, `Filtro`, `OpcaoFiltro`). `galeria-dados.ts` e `eixos.tsx` ficam de fora. Os projetos seguintes importam de `@/components/graficos`.

- [ ] **Step 1: Point the gallery at the index (failing test)**

Troque todos os imports de componentes em `galeria.test.tsx` por um só, de `./index`.

Run: `npx vitest run components/graficos/galeria.test.tsx`
Expected: FAIL, `./index` não encontrado.

- [ ] **Step 2: Create `index.ts`**

Run: `npx vitest run components/graficos/galeria.test.tsx`
Expected: PASS.

- [ ] **Step 3: Add a "Gráficos do painel" subsection to `CLAUDE.md`**

Logo depois da seção "Log detalhado", em português, em prosa curta: onde ficam os componentes e as funções puras, os tokens de tinta e por que são diferentes dos matizes do painel (os matizes do painel reprovam como preenchimento de gráfico: faixa de luminosidade e pares próximos demais), as regras que valem para todo gráfico (lista "Regras de desenho" da spec), e como gerar a galeria (`GALERIA_SAIDA=<caminho absoluto> npx vitest run components/graficos/galeria.test.tsx`, de `web/`).

- [ ] **Step 4: Run the whole panel suite, lint and types**

Run: `npx vitest run`
Expected: PASS, mais de 360 testes, nenhum falhando.

Run: `npm run lint`
Expected: no máximo 1 erro e 8 avisos, os mesmos de antes.

Run: `npx tsc --noEmit`
Expected: só os 4 erros de antes (3 `PageProps`, 1 `LayoutProps`).

- [ ] **Step 5: Commit**

```bash
git add CLAUDE.md web/components/graficos
git commit -m "feat(web): indice dos graficos e documentacao"
```

---

## Pendências deixadas pela revisão final (2026-12-04)

O plano foi executado até o commit `2303026`. A revisão final da branch e a onda única de correções deixaram estes pontos para os planos seguintes; nenhum bloqueia o uso da base.

Entram na Tarefa 11 do plano do Projeto 2 (`2026-12-04-analytics-p2-linha-do-tempo.md`):

- `GraficoColunas`: `destaque.chave` vira `destaque.id`.
- `GraficoLinha`: depois de Escape, a seta para a direita deve ir ao primeiro ponto.
- Teste de foco itinerante num gráfico real (hoje só o componente de teste de `useDica` anda com as setas).

Antes do Projeto 3 (painéis lado a lado e mais gráficos):

- Decidir `contain: inline-size` em `.grafico`, com conferência visual: o SVG de largura fixa em px alimenta `clientWidth` quando o pai se ajusta ao conteúdo. Risco conhecido da correção: largura zero em trilha `auto`.
- Unidade no eixo de valor: só as barras empilhadas põem a unidade na última marca.
- Um único estimador de largura de texto em `eixos.tsx` (hoje há constantes 6, 6,5 e 7 espalhadas).
- Marcadores e faixas fora do domínio já não são desenhados; falta o mesmo cuidado para `escalaLinear` com X negativo.

Antes do Projeto 5 (tabela do catálogo e ranking):

- `TabelaDados` com ordenação controlada por prop, para paginação ordenada no servidor; papel acessível da linha clicável; comparador para colunas mistas.
- Última marca do eixo X pode encostar na vizinha em largura estreita (`GraficoColunas`, `GraficoLinha`).

Sem data:

- Tamanho da dica é estimado, não medido; círculos de acerto empilhados se sobrepõem (alvo de cerca de 10 px); anel de foco depende de `outline` em filho de SVG (Safari); rótulos `dd/mm` da evolução diária ficam ambíguos numa janela que cruza o ano.
- Testes que a revisão pediu e ficaram de fora: âncora por ponto e inversão da dica, arredondamento só do último trecho, geometria das colunas, `ordemInicial` e tecla Espaço da tabela.

Não conferido: foco itinerante, anel de foco e ordem de Tab num navegador de verdade (só jsdom; a galeria é HTML estático), e a evolução diária aberta no painel com os dados do canal.

## Decisões tomadas durante a execução (2026-12-04)

Decisões de quem conduziu o plano, na ordem em que foram tomadas, cada uma com o que custa se estiver errada. O criador não as tomou; qualquer uma pode ser revista.

1. **Raio da ponta de barra limitado a `min(4, espessura / 2, comprimento)`.** Barra de 3 px ou trecho de 2 px geraria arco maior que a barra. Custo: uma fórmula em `eixos.tsx`.
2. **Área de acerto:** trecho de barra horizontal é o próprio alvo (o comprimento é o alvo); ponto e coluna ganham elemento de acerto de 24 px. Custo: trechos muito curtos são alvos pequenos.
3. **Conferência visual por tarefa:** depois de cada gráfico, a galeria foi exportada em HTML e fotografada. O jsdom confere atributos, não geometria. Custo: alguns minutos por tarefa.
4. **Base do `tsc` é 4 erros antigos, não 3** (`LayoutProps` em `app/canais/[canal]/layout.tsx`). Sem custo.
5. **Subtítulo do painel fica sob o título, e "lido em" sem segundos.** Achado da conferência visual. Custo: nenhum.
6. **Largura medida (`useLargura`) no lugar do `viewBox` fixo de 520:** 1 unidade do SVG = 1 px, e o texto mantém o tamanho do CSS. O `viewBox` fixo dobrava o texto em painel largo. Custo: um hook a mais; se a medição falhar, o gráfico usa 640.
7. **Linha de referência com rótulo de texto no topo** (`{rótulo} · {valor}`). Só a legenda deixava a linha sem nome dentro do gráfico. Custo: pode encostar na coluna de rótulos em largura muito estreita.
8. **Pontos empilhados a cada 10 px** (o plano dizia 13): cinco pontos não cabiam na linha de 60. Custo: uma constante.
9. **`max` é piso, nunca teto:** dado acima de `max` alarga o domínio em vez de sair do gráfico. Custo: quem quiser cortar em um teto fixo não consegue.
10. **`RotuloDeLinha.largura` define o corte do nome** (antes era ignorada). Custo: nenhum.
11. **Reserva do texto na ponta da barra calculada do texto desenhado** (antes 56 e 72 px fixos, e o valor saía do SVG). Custo: a largura do texto é estimada, não medida.
12. **Modelos:** haiku na Tarefa 1, sonnet nas Tarefas 2 a 8 e na onda de correções, sonnet nas revisões por tarefa, opus só na revisão final da branch. Pedido do criador: modelos mais leves para implementar. Custo: três tarefas precisaram de uma rodada de correção.
13. **Foco itinerante:** cada gráfico é uma parada de Tab; setas, Home e End andam entre as marcas; Escape fecha a dica. O plano dizia `tabIndex=0` em toda marca, o que punha até 93 paradas na evolução diária. Custo: reverter é mexer em um hook (`useDica`).
14. **Papéis ARIA:** `role="group"` no `<svg>` e `role="img"` em cada marca (o plano punha `role="img"` no `<svg>`, que esconde os filhos do leitor de tela). Não foi testado com leitor de tela real. Custo: dois atributos.
15. **Dica de linha com várias séries abre com o valor de X e lista cada série como "rótulo: valor"**; com uma série fica como estava. A mira anda pela união dos X. Custo: texto da dica de um gráfico.
16. **Valor pequeno e não zero desenha pelo menos 1 px**; em pilha, trecho menor que 3 px perde a folga de 2 px, e a ponta da barra continua em `escala(total)`. A evolução diária antiga tinha `min-height: 1px`. Custo: regra de subpixel em dois gráficos.
17. **Cabeçalho fixo da tabela por CSS, com `alturaMaxima` opcional.** A spec pedia "cabeçalho fixo" e o plano tinha deixado de fora. Custo: uma prop.
18. **`Coluna.chave` virou `Coluna.id`**; `GraficoLinha` mantém `maxY`, `formatarX` e `formatarY` (tem dois eixos). Custo: um nome.
19. **Marca agrupada da faixa tem raio 6** (o ponto tem 5): é outra marca, que carrega a contagem. Custo: uma constante.
20. **`max` de `RotuloDeLinha` é teto sobre o corte calculado da largura.** O 24 fixo invadia as barras em painel estreito. Custo: só o corte do nome.
21. **Sobras da re-revisão vão para a Tarefa 11 do Projeto 2** (`destaque.id`, Escape seguido de seta na linha, teste de foco num gráfico real), porque a onda de correções é única. Custo: três acertos pequenos chegam um projeto depois.
22. **`SerieDiaria` importa o índice dos gráficos por caminho relativo** (`./graficos`): o alias `@/` não resolve no Vitest. Custo: uma linha.
23. **`numeroCompacto` mantém "1.000" para 999,96:** só as viradas de unidade (mil, mi) foram corrigidas. Custo: um ramo numa função pura.
24. **Pontos menores adiados ou descartados na triagem da revisão final:** os adiados estão em "Pendências deixadas"; descartados por não serem problema real: `cortarTexto` com `max <= 0`, `Intl.NumberFormat` por chamada, tabela aberta sobrevivendo ao estado vazio, import de `CSSProperties`, chave de fixture, rótulo final do eixo 7 px para fora, linha longa do `CLAUDE.md`.
