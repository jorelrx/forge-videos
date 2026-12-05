"use client";

import { cortarTexto } from "../../lib/graficos";

export function GradeDeValor({ marcas, escala, y1, y2, formatar, sufixo }: {
  marcas: number[]; escala: (v: number) => number; y1: number; y2: number;
  formatar: (v: number) => string; sufixo?: string;
}) {
  return (
    <g className="grafico-grade" aria-hidden="true">
      {marcas.map((m, i) => {
        const x = escala(m);
        return (
          <g key={m}>
            <line className={i === 0 ? "grafico-eixo" : "grafico-grade-linha"} x1={x} x2={x} y1={y1} y2={y2} />
            <text x={x} y={y2 + 16} textAnchor="middle">
              {formatar(m) + (sufixo && i === marcas.length - 1 ? ` ${sufixo}` : "")}
            </text>
          </g>
        );
      })}
    </g>
  );
}

// Largura da coluna de rótulos das linhas (px) para um gráfico de `largura` px.
export function colunaDeRotulos(largura: number): number {
  return Math.min(180, Math.round(largura * 0.36));
}

export const FOLGA_TRECHO = 2;

export interface TrechoMedido { inicio: number; comprimento: number; fim: number }

// Trechos de uma pilha (só valores > 0, na ordem). `posicao(acumulado)` é a distância, em px, da origem até o
// acumulado. Os limites vêm da escala acumulada: o fim da pilha fica exatamente em `posicao(total)`. Dentro de
// um trecho: com 3 px ou mais ele perde 2 px de folga na frente; abaixo disso desenha sem folga, com ao menos
// 1 px e preso ao fim do seu limite. Só o primeiro trecho de uma pilha menor que 1 px passa do fim da escala.
export function medirTrechos(valores: number[], posicao: (acumulado: number) => number): TrechoMedido[] {
  let acumulado = 0;
  return valores.map((v, k) => {
    const de = posicao(acumulado);
    acumulado += v;
    const ate = posicao(acumulado);
    const natural = Math.max(0, ate - de);
    if (k === 0) {
      const c = Math.max(1, natural);
      return { inicio: de, comprimento: c, fim: natural >= 1 ? ate : de + c };
    }
    if (natural >= FOLGA_TRECHO + 1) return { inicio: de + FOLGA_TRECHO, comprimento: natural - FOLGA_TRECHO, fim: ate };
    const c = Math.max(1, natural);
    return { inicio: ate - c, comprimento: c, fim: ate };
  });
}

// Valor desenhável: ausente, NaN e negativo valem 0.
export const limpo = (v: number | null | undefined): number => (typeof v === "number" && Number.isFinite(v) ? Math.max(0, v) : 0);

// Única estimativa de largura de texto, em px por caractere conforme o papel (numerais tabulares):
// nome 13 px/600, nota e valor 11,5 px, referência 11 px (o tamanho de cada um está em globals.css).
export type PapelDeTexto = "nome" | "nota" | "valor" | "referencia";
export const PX_POR_CARACTERE: Record<PapelDeTexto, number> = { nome: 7, nota: 6.5, valor: 6.5, referencia: 6 };

export function larguraDeTexto(texto: string, papel: PapelDeTexto = "valor"): number {
  return Math.ceil(texto.length * PX_POR_CARACTERE[papel]);
}

// Espaço à direita da área do gráfico para o maior texto escrito na ponta das barras (8 px de folga + texto + margem).
export function reservaDeTexto(textos: string[]): number {
  const maior = Math.max(0, ...textos.map((t) => larguraDeTexto(t)));
  return Math.max(24, maior + 12);
}

// Barra horizontal de `x` a `x + comprimento`, centrada em `y`. Só a ponta do dado (direita) é arredondada;
// o raio nunca passa de 4, da metade da espessura nem do comprimento.
export function caminhoDeBarra(x: number, y: number, comprimento: number, espessura: number, arredondar: boolean): string {
  const c = Math.max(0, comprimento);
  const r = arredondar ? Math.max(0, Math.min(4, espessura / 2, c)) : 0;
  const t = y - espessura / 2;
  const b = y + espessura / 2;
  const f = x + c;
  if (r === 0) return `M${x} ${t}H${f}V${b}H${x}Z`;
  return `M${x} ${t}H${f - r}A${r} ${r} 0 0 1 ${f} ${t + r}V${b - r}A${r} ${r} 0 0 1 ${f - r} ${b}H${x}Z`;
}

// Coluna vertical de `x` a `x + largura`, com a base em `yBase` e `altura` para cima. Só o topo (lado do dado)
// é arredondado; o raio nunca passa de 4, da metade da largura nem da altura.
export function caminhoDeColuna(x: number, yBase: number, largura: number, altura: number, arredondar: boolean): string {
  const w = Math.max(0, largura);
  const h = Math.max(0, altura);
  const r = arredondar ? Math.max(0, Math.min(4, w / 2, h)) : 0;
  const t = yBase - h;
  const f = x + w;
  if (r === 0) return `M${x} ${yBase}V${t}H${f}V${yBase}Z`;
  return `M${x} ${yBase}V${t + r}A${r} ${r} 0 0 1 ${x + r} ${t}H${f - r}A${r} ${r} 0 0 1 ${f} ${t + r}V${yBase}Z`;
}

// Coluna vertical que desce de `yBase`: o lado do dado é a ponta de baixo, e só ela é arredondada.
export function caminhoDeColunaParaBaixo(x: number, yBase: number, largura: number, altura: number, arredondar: boolean): string {
  const w = Math.max(0, largura);
  const h = Math.max(0, altura);
  const r = arredondar ? Math.max(0, Math.min(4, w / 2, h)) : 0;
  const b = yBase + h;
  const f = x + w;
  if (r === 0) return `M${x} ${yBase}V${b}H${f}V${yBase}Z`;
  return `M${x} ${yBase}V${b - r}A${r} ${r} 0 0 0 ${x + r} ${b}H${f - r}A${r} ${r} 0 0 0 ${f} ${b - r}V${yBase}Z`;
}

export const FOLGA_ENTRE_ROTULOS = 4;

export interface RotuloDeEixo { x: number; texto: string; ancora?: "start" | "middle" | "end" }

// Quais rótulos do eixo X se desenham: o primeiro fica; um rótulo cuja caixa (pela `larguraDeTexto`, com
// 4 px de folga) encostaria no anterior desenhado é omitido; o último sempre fica, e quem sai é o vizinho dele.
export function rotulosSemColisao(rotulos: RotuloDeEixo[]): boolean[] {
  const caixa = (r: RotuloDeEixo): [number, number] => {
    const w = larguraDeTexto(r.texto, "referencia");
    return r.ancora === "end" ? [r.x - w, r.x] : r.ancora === "start" ? [r.x, r.x + w] : [r.x - w / 2, r.x + w / 2];
  };
  const mantidos: number[] = [];
  const ultimo = rotulos.length - 1;
  for (let i = 0; i < ultimo; i++) {
    const anterior = mantidos[mantidos.length - 1];
    if (anterior === undefined || caixa(rotulos[i])[0] - caixa(rotulos[anterior])[1] >= FOLGA_ENTRE_ROTULOS) mantidos.push(i);
  }
  if (ultimo >= 0) {
    while (mantidos.length > 0 && caixa(rotulos[ultimo])[0] - caixa(rotulos[mantidos[mantidos.length - 1]])[1] < FOLGA_ENTRE_ROTULOS) mantidos.pop();
    mantidos.push(ultimo);
  }
  const saida = rotulos.map(() => false);
  for (const i of mantidos) saida[i] = true;
  return saida;
}

// `largura` é a largura da coluna de rótulos em px; dela sai o corte do nome quando `max` não vem.
export function RotuloDeLinha({ nome, nota, y, largura, max }: {
  nome: string; nota?: string; y: number; largura: number; max?: number;
}) {
  const util = Math.max(0, largura - 12);
  // `max` é teto: o corte nunca passa do que a coluna comporta.
  const corteNome = Math.min(max ?? Infinity, Math.max(8, Math.floor(util / PX_POR_CARACTERE.nome)));
  const corteNota = Math.max(8, Math.floor(util / PX_POR_CARACTERE.nota));
  return (
    <g className="grafico-linha-rotulo">
      <text className="grafico-linha-nome" x={0} y={y - 2}>
        <title>{nome}</title>
        {cortarTexto(nome, corteNome)}
      </text>
      {nota ? <text className="grafico-linha-nota" x={0} y={y + 14}>{cortarTexto(nota, corteNota)}</text> : null}
    </g>
  );
}
