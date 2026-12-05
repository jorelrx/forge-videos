"use client";

import { useRef, useState } from "react";
import type { KeyboardEvent, PointerEvent } from "react";
import { cortarTexto, escalaLinear, marcasDeEixo } from "../../lib/graficos";
import { useDica } from "./dica";
import type { ConteudoDica } from "./dica";
import { useLargura } from "./largura";
import { PX_POR_CARACTERE, larguraDeTexto, limpo, reservaDeTexto, rotulosSemColisao } from "./eixos";
import type { SerieGrafico } from "./grafico-barras-empilhadas";

export interface PontoLinha { x: number; y: number | null }
export interface SerieLinha extends SerieGrafico { pontos: PontoLinha[]; area?: boolean; fina?: boolean }
export interface MarcadorX { x: number; rotulo: string; detalhe?: string }
export interface FaixaX { de: number; ate: number; rotulo: string; detalhe?: string }

const ALTURA_AREA = 220;
const TOPO = 12;
const DIREITA = 16;
const FAIXA_MINIMA_ROTULO = 28;
const MARCAS_X_PADRAO = 5;

type PontoValido = { x: number; y: number };

const valido = (p: PontoLinha): p is PontoValido => p.y !== null && Number.isFinite(p.y) && Number.isFinite(p.x);

// Trechos contínuos: um `y` nulo encerra o trecho; nunca se liga por cima da lacuna.
function trechos(pontos: PontoLinha[]): PontoValido[][] {
  const saida: PontoValido[][] = [];
  let atual: PontoValido[] = [];
  for (const p of pontos) {
    if (valido(p)) atual.push(p);
    else if (atual.length) { saida.push(atual); atual = []; }
  }
  if (atual.length) saida.push(atual);
  return saida;
}

export function GraficoLinha({ series, rotulo, dominioX, maxY, formatarX, formatarY, marcasX, marcadores = [], faixas = [] }: {
  series: SerieLinha[]; rotulo: string;
  dominioX: [number, number]; maxY?: number;
  formatarX: (x: number) => string; formatarY: (y: number) => string;
  marcasX?: number[]; marcadores?: MarcadorX[]; faixas?: FaixaX[];
}) {
  const { refRaiz, mostrar, esconder, dica } = useDica();
  const refSvg = useRef<SVGSVGElement | null>(null);
  const largura = useLargura(refRaiz);
  const [posicao, setPosicao] = useState<number | null>(null);

  const maiorDado = Math.max(0, ...series.flatMap((s) => s.pontos.map((p) => limpo(p.y))));
  const marcasY = marcasDeEixo(Math.max(maxY ?? 0, maiorDado));
  const teto = marcasY[marcasY.length - 1];
  const x0 = reservaDeTexto(marcasY.map(formatarY));
  const x1 = Math.max(x0 + 1, largura - DIREITA);
  const y1 = TOPO;
  const y2 = TOPO + ALTURA_AREA;
  const altura = y2 + 28;
  const [d0, d1] = dominioX;
  const escalaX = escalaLinear([d0, d1], [x0, x1]);
  const escalaY = escalaLinear([0, teto], [y2, y1]);
  const px = (x: number) => Math.min(x1, Math.max(x0, escalaX(x)));
  const py = (y: number | null) => escalaY(limpo(y));

  const ticksX = marcasX ?? Array.from({ length: MARCAS_X_PADRAO }, (_, i) => d0 + ((d1 - d0) * i) / (MARCAS_X_PADRAO - 1));
  const ancoraX = (x: number) => (x > x1 - 20 ? "end" : x < x0 + 20 ? "start" : "middle") as "start" | "middle" | "end";
  const mostrarTick = rotulosSemColisao(ticksX.map((t) => ({ x: px(t), texto: formatarX(t), ancora: ancoraX(px(t)) })));
  const [lo, hi] = [Math.min(d0, d1), Math.max(d0, d1)];
  // A mira percorre a união dos X em que alguma série tem valor, em ordem crescente.
  const xs = [...new Set(series.flatMap((s) => s.pontos.filter(valido).map((p) => p.x)))].sort((a, b) => a - b);

  // O que cada série vale em `x`, na ordem das séries; série sem valor ali fica de fora.
  const valoresEm = (x: number) => series.flatMap((s) => {
    const p = s.pontos.find((q) => valido(q) && q.x === x);
    return p && p.y !== null ? [{ serie: s, y: p.y }] : [];
  });
  // Uma série: o valor é o Y e a linha é o X. Duas ou mais: o valor é o X e há uma linha por série.
  const conteudoEm = (x: number): ConteudoDica => {
    const vals = valoresEm(x);
    if (series.length >= 2) return { valor: formatarX(x), linhas: vals.map((v) => `${v.serie.rotulo}: ${formatarY(v.y)}`) };
    return { valor: vals[0] ? formatarY(vals[0].y) : formatarX(x), linhas: [formatarX(x)] };
  };

  const selecionar = (pos: number) => {
    const i = Math.min(xs.length - 1, Math.max(0, pos));
    const x = xs[i];
    if (x === undefined) return;
    setPosicao(i);
    const escala = refSvg.current && refSvg.current.getBoundingClientRect().width > 0
      ? refSvg.current.getBoundingClientRect().width / largura : 1;
    const topo = Math.min(...valoresEm(x).map((v) => py(v.y)));
    mostrar(conteudoEm(x), { x: px(x) * escala, y: topo * escala });
  };

  const aoMover = (e: PointerEvent<SVGRectElement>) => {
    if (xs.length === 0) return;
    const caixa = (refSvg.current ?? e.currentTarget).getBoundingClientRect();
    const xSvg = caixa.width > 0 ? ((e.clientX - caixa.left) * largura) / caixa.width : e.clientX;
    let melhor = 0;
    for (let i = 1; i < xs.length; i++) {
      if (Math.abs(px(xs[i]) - xSvg) < Math.abs(px(xs[melhor]) - xSvg)) melhor = i;
    }
    selecionar(melhor);
  };

  const aoTeclar = (e: KeyboardEvent<SVGRectElement>) => {
    // Sem posição (depois de Escape ou de perder o foco), a primeira seta cai numa ponta, não no segundo ponto.
    if (e.key === "ArrowRight") selecionar(posicao === null ? 0 : posicao + 1);
    else if (e.key === "ArrowLeft") selecionar(posicao === null ? xs.length - 1 : posicao - 1);
    else if (e.key === "Home") selecionar(0);
    else if (e.key === "End") selecionar(xs.length - 1);
    else if (e.key === "Escape") { sair(); return; }
    else return;
    e.preventDefault();
  };

  const sair = () => { setPosicao(null); esconder(); };
  const escolhido = posicao !== null && xs.length > 0 ? xs[Math.min(posicao, xs.length - 1)] : undefined;
  const conteudoEscolhido = escolhido !== undefined ? conteudoEm(escolhido) : null;
  const textoVivo = conteudoEscolhido ? [conteudoEscolhido.valor, ...(conteudoEscolhido.linhas ?? [])].join(". ") : "";

  return (
    <div className="grafico grafico-linha" ref={refRaiz}>
      <svg ref={refSvg} viewBox={`0 0 ${largura} ${altura}`} width={largura} height={altura} role="group" aria-label={rotulo}>
        {faixas.map((f, i) => {
          // Recortada ao domínio; inteira fora dele não se desenha.
          if (f.ate < lo || f.de > hi) return null;
          const a = px(Math.max(f.de, lo));
          const b = px(Math.min(f.ate, hi));
          const w = Math.max(0, b - a);
          return (
            <g key={`${f.rotulo}-${i}`}>
              <rect data-faixa="" className="grafico-banda" x={a} y={y1} width={w} height={ALTURA_AREA}
                fill={i % 2 === 0 ? "var(--surface-2)" : "transparent"}>
                {f.detalhe ? <title>{f.detalhe}</title> : null}
              </rect>
              {w >= FAIXA_MINIMA_ROTULO ? (
                <text className="grafico-banda-rotulo" x={a + 6} y={y1 + 14}>{cortarTexto(f.rotulo, Math.max(3, Math.floor((w - 12) / PX_POR_CARACTERE.referencia)))}</text>
              ) : null}
            </g>
          );
        })}
        <g className="grafico-grade" aria-hidden="true">
          {marcasY.map((m, i) => {
            const y = escalaY(m);
            return (
              <g key={m}>
                <line className={i === 0 ? "grafico-eixo" : "grafico-grade-linha"} x1={x0} x2={x1} y1={y} y2={y} />
                <text x={x0 - 8} y={y + 4} textAnchor="end">{formatarY(m)}</text>
              </g>
            );
          })}
          {ticksX.map((t, i) => {
            if (!mostrarTick[i]) return null;
            const x = px(t);
            return (
              <text key={t} data-rotulo-x="" x={x} y={y2 + 18} textAnchor={ancoraX(x)}>{formatarX(t)}</text>
            );
          })}
        </g>
        {series.map((s) => {
          const partes = trechos(s.pontos);
          const corridas = partes.filter((t) => t.length >= 2);
          const linha = corridas.map((t) => t.map((p, i) => `${i === 0 ? "M" : "L"}${px(p.x)} ${py(p.y)}`).join("")).join("");
          const area = corridas.map((t) =>
            `${t.map((p, i) => `${i === 0 ? "M" : "L"}${px(p.x)} ${py(p.y)}`).join("")}L${px(t[t.length - 1].x)} ${y2}L${px(t[0].x)} ${y2}Z`).join("");
          return (
            <g key={s.id}>
              {s.area && area ? <path data-area={s.id} className="grafico-area" fill={s.cor} d={area} /> : null}
              {linha ? (
                <path data-serie={s.id} className="grafico-curva" stroke={s.cor} strokeWidth={s.fina ? 1 : 2} d={linha} />
              ) : null}
              {partes.filter((t) => t.length === 1).map((t) => (
                <circle key={t[0].x} data-ponto-unico={s.id} className="grafico-ponto-unico" fill={s.cor} cx={px(t[0].x)} cy={py(t[0].y)} r={3} />
              ))}
            </g>
          );
        })}
        {marcadores.map((m, i) => {
          if (m.x < lo || m.x > hi) return null;
          const x = px(m.x);
          const larg = Math.max(larguraDeTexto(m.rotulo, "valor"), larguraDeTexto(m.detalhe ?? "", "referencia"));
          const esquerda = x + 8 + larg > x1;
          return (
            <g key={`${m.rotulo}-${i}`}>
              <line data-marcador="" className="grafico-marcador" x1={x} x2={x} y1={y1} y2={y2} />
              <text className="grafico-marcador-rotulo" x={esquerda ? x - 6 : x + 6} y={y1 + 34} textAnchor={esquerda ? "end" : "start"}>{m.rotulo}</text>
              {m.detalhe ? (
                <text className="grafico-marcador-detalhe" x={esquerda ? x - 6 : x + 6} y={y1 + 48} textAnchor={esquerda ? "end" : "start"}>{m.detalhe}</text>
              ) : null}
            </g>
          );
        })}
        {escolhido ? (
          <g className="grafico-mira-grupo">
            <line data-mira="" className="grafico-mira" x1={px(escolhido)} x2={px(escolhido)} y1={y1} y2={y2} />
            {valoresEm(escolhido).map(({ serie, y }) => (
              <circle key={serie.id} className="grafico-mira-ponto" fill={serie.cor} cx={px(escolhido)} cy={py(y)} r={5} />
            ))}
          </g>
        ) : null}
        <rect
          data-plano=""
          className="grafico-plano"
          x={x0}
          y={y1}
          width={Math.max(0, x1 - x0)}
          height={ALTURA_AREA}
          tabIndex={0}
          role="img"
          aria-label={`${rotulo}. Use as setas para percorrer os pontos.`}
          onPointerMove={aoMover}
          onPointerLeave={sair}
          onFocus={() => selecionar(posicao ?? 0)}
          onBlur={sair}
          onKeyDown={aoTeclar}
        />
      </svg>
      <div className="sr-only" aria-live="polite">{textoVivo}</div>
      {dica}
    </div>
  );
}
