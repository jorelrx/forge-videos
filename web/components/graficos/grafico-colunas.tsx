"use client";

import { escalaLinear, marcasDeEixo, numeroCompacto } from "../../lib/graficos";
import { useDica } from "./dica";
import { useLargura } from "./largura";
import { caminhoDeColuna, larguraDeTexto, limpo, medirTrechos, reservaDeTexto } from "./eixos";
import type { SerieGrafico } from "./grafico-barras-empilhadas";

export interface Coluna { id: string; rotulo: string; valores: Record<string, number | null> }

const ALTURA_AREA = 160;
const TOPO = 12;
const DIREITA = 16;
const COLUNA_MAXIMA = 24;
const MAX_ROTULOS_TODOS = 14;

export function GraficoColunas({ series, colunas, rotulo, unidade, unidadeSingular, formatar = numeroCompacto, destaque }: {
  series: SerieGrafico[]; colunas: Coluna[]; rotulo: string; unidade: string;
  /** Usada no lugar de `unidade` quando o total da coluna é exatamente 1. */
  unidadeSingular?: string;
  formatar?: (v: number) => string;
  destaque?: { id: string; texto: string };
}) {
  const { refRaiz, alvo, dica } = useDica();
  const largura = useLargura(refRaiz);
  const somas = colunas.map((c) => series.reduce((s, sr) => s + limpo(c.valores[sr.id]), 0));
  const marcas = marcasDeEixo(Math.max(0, ...somas));
  const teto = marcas[marcas.length - 1];
  const x0 = reservaDeTexto(marcas.map((m) => formatar(m)));
  const x1 = Math.max(x0 + 1, largura - DIREITA);
  const y1 = TOPO;
  const y2 = TOPO + ALTURA_AREA;
  const altura = y2 + 28;
  const escalaY = escalaLinear([0, teto], [y2, y1]);
  const passo = Math.max(1, (x1 - x0) / Math.max(1, colunas.length));
  const espessura = Math.max(1, Math.min(COLUNA_MAXIMA, passo - 2));

  const n = colunas.length;
  const maiorRotulo = Math.max(0, ...colunas.map((c) => larguraDeTexto(c.rotulo, "referencia")));
  const salto = Math.max(n > MAX_ROTULOS_TODOS ? Math.ceil(n / 7) : 1, Math.ceil((maiorRotulo + 8) / passo));
  const comRotulo = (i: number) =>
    i === 0 || i === n - 1 || (i % salto === 0 && n - 1 - i >= Math.ceil(salto / 2));

  return (
    <div className="grafico grafico-colunas" ref={refRaiz}>
      <svg viewBox={`0 0 ${largura} ${altura}`} width={largura} height={altura} role="group" aria-label={rotulo}>
        <g className="grafico-grade" aria-hidden="true">
          {marcas.map((m, i) => {
            const y = escalaY(m);
            return (
              <g key={m}>
                <line className={i === 0 ? "grafico-eixo" : "grafico-grade-linha"} x1={x0} x2={x1} y1={y} y2={y} />
                <text x={x0 - 8} y={y + 4} textAnchor="end">{formatar(m)}</text>
              </g>
            );
          })}
        </g>
        {colunas.map((coluna, i) => {
          const cx = x0 + passo * i + passo / 2;
          const esquerda = cx - espessura / 2;
          const total = somas[i];
          const semDado = series.every((s) => coluna.valores[s.id] == null);
          const desenhados = series.filter((s) => limpo(coluna.valores[s.id]) > 0);
          const medidos = medirTrechos(desenhados.map((s) => limpo(coluna.valores[s.id])), (c) => escalaY(0) - escalaY(c));
          const linhas = [coluna.rotulo, ...(series.length > 1
            ? series.filter((s) => coluna.valores[s.id] != null).map((s) => `${s.rotulo}: ${formatar(limpo(coluna.valores[s.id]))}`)
            : [])];
          return (
            <g key={coluna.id} data-coluna={coluna.id}>
              {desenhados.map((serie, k) => {
                const m = medidos[k];
                return (
                  <path
                    key={serie.id}
                    data-trecho={serie.id}
                    data-comprimento={m.comprimento}
                    data-fim={m.fim}
                    className="grafico-trecho"
                    fill={serie.cor}
                    d={caminhoDeColuna(esquerda, y2 - m.inicio, espessura, m.comprimento, k === desenhados.length - 1)}
                  />
                );
              })}
              {destaque?.id === coluna.id ? (
                <text
                  className="grafico-destaque"
                  data-destaque=""
                  x={cx > largura * 0.7 ? esquerda - 6 : esquerda + espessura + 6}
                  y={escalaY(total) + 4}
                  textAnchor={cx > largura * 0.7 ? "end" : "start"}
                >{destaque.texto}</text>
              ) : null}
              {comRotulo(i) ? (
                <text data-rotulo-x="" x={cx} y={y2 + 18} textAnchor="middle">{coluna.rotulo}</text>
              ) : null}
              <rect
                data-acerto=""
                className="grafico-acerto"
                x={x0 + passo * i}
                y={y1}
                width={passo}
                height={ALTURA_AREA}
                {...alvo({ valor: semDado ? "Sem dado" : `${formatar(total)} ${total === 1 && unidadeSingular ? unidadeSingular : unidade}`, linhas })}
              />
            </g>
          );
        })}
      </svg>
      {dica}
    </div>
  );
}
