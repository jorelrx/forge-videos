"use client";

import { escalaLinear, marcasDeEixo, numeroCompacto } from "../../lib/graficos";
import { useDica } from "./dica";
import { useLargura } from "./largura";
import { caminhoDeColuna, caminhoDeColunaParaBaixo, larguraDeTexto, medirTrechos, reservaDeTexto, rotulosSemColisao } from "./eixos";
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
  // Ausente e não finito valem 0; negativo é valor (desce da linha do zero).
  const num = (v: number | null | undefined): number => (typeof v === "number" && Number.isFinite(v) ? v : 0);
  const somasPos = colunas.map((c) => series.reduce((s, sr) => s + Math.max(0, num(c.valores[sr.id])), 0));
  const somasNeg = colunas.map((c) => series.reduce((s, sr) => s + Math.max(0, -num(c.valores[sr.id])), 0));
  const somas = colunas.map((c) => series.reduce((s, sr) => s + num(c.valores[sr.id]), 0));
  const maiorPos = Math.max(0, ...somasPos);
  const maiorNeg = Math.max(0, ...somasNeg);
  // O passo vem do maior dos dois lados; cada lado cobre o seu extremo. O domínio inclui o zero.
  const base = marcasDeEixo(Math.max(maiorPos, maiorNeg));
  const passoEixo = base.length > 1 ? base[1] - base[0] : 1;
  const nPos = maiorPos > 0 ? Math.ceil(maiorPos / passoEixo - 1e-9) : maiorNeg > 0 ? 0 : base.length - 1;
  const nNeg = maiorNeg > 0 ? Math.ceil(maiorNeg / passoEixo - 1e-9) : 0;
  const marcas = Array.from({ length: nPos + nNeg + 1 }, (_, i) => Number(((i - nNeg) * passoEixo).toPrecision(12)));
  const piso = marcas[0];
  const teto = marcas[marcas.length - 1];
  const x0 = reservaDeTexto(marcas.map((m) => formatar(m)));
  const x1 = Math.max(x0 + 1, largura - DIREITA);
  const y1 = TOPO;
  const y2 = TOPO + ALTURA_AREA;
  const altura = y2 + 28;
  const escalaY = escalaLinear([piso, teto], [y2, y1]);
  const yZero = escalaY(0);
  const passo = Math.max(1, (x1 - x0) / Math.max(1, colunas.length));
  const espessura = Math.max(1, Math.min(COLUNA_MAXIMA, passo - 2));

  const n = colunas.length;
  const maiorRotulo = Math.max(0, ...colunas.map((c) => larguraDeTexto(c.rotulo, "referencia")));
  const salto = Math.max(n > MAX_ROTULOS_TODOS ? Math.ceil(n / 7) : 1, Math.ceil((maiorRotulo + 8) / passo));
  const candidato = (i: number) =>
    i === 0 || i === n - 1 || (i % salto === 0 && n - 1 - i >= Math.ceil(salto / 2));
  // Sobre os candidatos, um rótulo que encostaria no anterior desenhado sai; o último sempre fica.
  const candidatos = colunas.map((_, i) => i).filter(candidato);
  const livres = rotulosSemColisao(candidatos.map((i) => ({ x: x0 + passo * i + passo / 2, texto: colunas[i].rotulo })));
  const desenhados = new Set(candidatos.filter((_, k) => livres[k]));
  const comRotulo = (i: number) => desenhados.has(i);

  return (
    <div className="grafico grafico-colunas" ref={refRaiz}>
      <svg viewBox={`0 0 ${largura} ${altura}`} width={largura} height={altura} role="group" aria-label={rotulo}>
        <g className="grafico-grade" aria-hidden="true">
          {marcas.map((m) => {
            const y = escalaY(m);
            return (
              <g key={m}>
                <line
                  className={m === 0 ? "grafico-eixo" : "grafico-grade-linha"}
                  data-linha-zero={m === 0 ? "" : undefined}
                  x1={x0} x2={x1} y1={y} y2={y}
                />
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
          const positivos = series.filter((s) => num(coluna.valores[s.id]) > 0);
          const negativos = series.filter((s) => num(coluna.valores[s.id]) < 0);
          const medidosPos = medirTrechos(positivos.map((s) => num(coluna.valores[s.id])), (c) => yZero - escalaY(c));
          const medidosNeg = medirTrechos(negativos.map((s) => -num(coluna.valores[s.id])), (c) => escalaY(-c) - yZero);
          const linhas = [coluna.rotulo, ...(series.length > 1
            ? series.filter((s) => coluna.valores[s.id] != null).map((s) => `${s.rotulo}: ${formatar(num(coluna.valores[s.id]))}`)
            : [])];
          return (
            <g key={coluna.id} data-coluna={coluna.id}>
              {positivos.map((serie, k) => {
                const m = medidosPos[k];
                return (
                  <path
                    key={serie.id}
                    data-trecho={serie.id}
                    data-sinal="positivo"
                    data-comprimento={m.comprimento}
                    data-fim={m.fim}
                    data-base={yZero - m.inicio}
                    data-ponta={yZero - m.inicio - m.comprimento}
                    className="grafico-trecho"
                    fill={serie.cor}
                    d={caminhoDeColuna(esquerda, yZero - m.inicio, espessura, m.comprimento, k === positivos.length - 1)}
                  />
                );
              })}
              {negativos.map((serie, k) => {
                const m = medidosNeg[k];
                return (
                  <path
                    key={serie.id}
                    data-trecho={serie.id}
                    data-sinal="negativo"
                    data-comprimento={m.comprimento}
                    data-fim={m.fim}
                    data-base={yZero + m.inicio}
                    data-ponta={yZero + m.inicio + m.comprimento}
                    className="grafico-trecho"
                    fill={serie.cor}
                    d={caminhoDeColunaParaBaixo(esquerda, yZero + m.inicio, espessura, m.comprimento, k === negativos.length - 1)}
                  />
                );
              })}
              {destaque?.id === coluna.id ? (
                <>
                  <line className="grafico-destaque-marca" data-destaque-marca="" aria-hidden="true"
                    x1={cx} x2={cx} y1={y1} y2={y2} />
                  <text
                    className="grafico-destaque"
                    data-destaque=""
                    x={cx + 6 + larguraDeTexto(destaque.texto, "referencia") > x1 ? cx - 6 : cx + 6}
                    y={y1 + 12}
                    textAnchor={cx + 6 + larguraDeTexto(destaque.texto, "referencia") > x1 ? "end" : "start"}
                  >{destaque.texto}</text>
                </>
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
