"use client";

import { empilharPontos, escalaLinear, marcasDeEixo, mediana, numeroCompacto } from "../../lib/graficos";
import { useDica } from "./dica";
import { useLargura } from "./largura";
import { GradeDeValor, RotuloDeLinha, colunaDeRotulos, larguraDeTexto, limpo } from "./eixos";

export interface PontoFaixa { id: string; valor: number; titulo: string; detalhe?: string; falhou?: string }
// `mediana`: ausente = calculada (só com `medianaMinima` ou mais concluídos); número = desenhada nesse valor
// (com a mesma condição); `null` = não desenhada.
export interface LinhaFaixa { id: string; nome: string; nota?: string; pontos: PontoFaixa[]; mediana?: number | null }

const DIREITA = 16;
const ALTURA_LINHA = 60;
const TOPO = 26;
const PASSO_PILHA = 10;


export function GraficoFaixa({ linhas, rotulo, unidade, max, formatar = numeroCompacto, referencia, medianaMinima = 3, unidadeEixo }: {
  linhas: LinhaFaixa[]; rotulo: string; unidade: string;
  max?: number; formatar?: (v: number) => string;
  referencia?: { valor: number; rotulo: string };
  medianaMinima?: number;
  /** Sufixo da última marca do eixo ("rodadas"); sem ele o eixo não leva unidade. */
  unidadeEixo?: string;
}) {
  const { refRaiz, alvo, dica } = useDica();
  const largura = useLargura(refRaiz);
  const coluna = colunaDeRotulos(largura);
  // `max` é piso, nunca teto: dado ou referência maiores esticam o domínio.
  const maior = Math.max(
    max ?? 0,
    referencia ? limpo(referencia.valor) : 0,
    ...linhas.flatMap((l) => l.pontos.map((p) => limpo(p.valor))),
  );
  const marcas = marcasDeEixo(maior);
  const teto = marcas[marcas.length - 1];
  const x0 = coluna;
  const x1 = largura - DIREITA;
  const escala = escalaLinear([0, teto], [x0, x1]);
  const y1 = TOPO - 8;
  const y2 = TOPO + ALTURA_LINHA * linhas.length - 8;
  const altura = y2 + 28;
  const xRef = referencia ? escala(limpo(referencia.valor)) : 0;
  const textoReferencia = referencia ? `${referencia.rotulo} · ${formatar(referencia.valor)}` : "";
  // Texto de referência (11 px); vira para a esquerda da linha se estouraria a borda direita.
  const viraEsquerda = xRef + 4 + larguraDeTexto(textoReferencia, "referencia") > largura;
  const rotuloX = viraEsquerda ? xRef - 4 : xRef + 4;

  return (
    <div className="grafico grafico-faixa" ref={refRaiz}>
      <svg viewBox={`0 0 ${largura} ${altura}`} width={largura} height={altura} role="group" aria-label={rotulo}>
        <GradeDeValor marcas={marcas} escala={escala} y1={y1} y2={y2} formatar={formatar} sufixo={unidadeEixo} />
        {referencia ? (
          <g>
            <text className="grafico-referencia-rotulo" x={rotuloX} y={y1 - 4} textAnchor={viraEsquerda ? "end" : "start"}>{textoReferencia}</text>
            <line className="grafico-referencia" data-referencia="" x1={escala(limpo(referencia.valor))} x2={escala(limpo(referencia.valor))} y1={y1} y2={y2}>
              <title>{`${referencia.rotulo}: ${formatar(referencia.valor)}`}</title>
            </line>
          </g>
        ) : null}
        {linhas.map((linha, i) => {
          const cy = TOPO + ALTURA_LINHA * i + ALTURA_LINHA / 2 - 8;
          const concluidos = linha.pontos.filter((p) => !p.falhou).map((p) => limpo(p.valor));
          const calculada = concluidos.length >= medianaMinima ? mediana(concluidos) : null;
          const med = linha.mediana === null ? null : linha.mediana !== undefined && calculada !== null ? limpo(linha.mediana) : calculada;
          const grupos = empilharPontos(linha.pontos.map((p) => ({ ...p, valor: limpo(p.valor) })));
          return (
            <g key={linha.id} data-linha={linha.id}>
              {i > 0 ? <line className="grafico-grade-linha" x1={0} x2={largura} y1={y1 + ALTURA_LINHA * i} y2={y1 + ALTURA_LINHA * i} /> : null}
              <RotuloDeLinha nome={linha.nome} nota={linha.nota} y={cy} largura={coluna} />
              {med !== null ? (
                <line className="grafico-mediana" data-mediana="" x1={escala(med)} x2={escala(med)} y1={cy - 20} y2={cy + 20}>
                  <title>{`Mediana: ${formatar(med)} ${unidade}`}</title>
                </line>
              ) : null}
              {grupos.map((g) => {
                const x = escala(g.valor);
                if (g.agrupado) {
                  const falhas = g.itens.filter((p) => p.falhou).length;
                  const contagem = `${g.itens.length} vídeos${falhas ? ` · ${falhas === 1 ? "1 falhou" : `${falhas} falharam`}` : ""}`;
                  const dicaGrupo = { valor: `${formatar(g.valor)} ${unidade}`, linhas: [linha.nome, contagem, ...g.itens.slice(0, 5).map((p) => p.titulo)] };
                  return (
                    <g key={`g${g.valor}`} data-agrupado={g.itens.length} data-falhas={falhas > 0 ? falhas : undefined} {...alvo(dicaGrupo)}>
                      <circle className="grafico-marca" cx={x} cy={cy} r={6} />
                      {falhas > 0 ? <circle className="grafico-marca-grupo-falha" cx={x} cy={cy} r={8} /> : null}
                      <text className="grafico-contagem" x={x + 11} y={cy + 4}>{g.itens.length}</text>
                      <circle className="grafico-acerto" cx={x} cy={cy} r={12} />
                    </g>
                  );
                }
                return g.itens.map((p, k) => {
                  const y = cy + (k - (g.itens.length - 1) / 2) * PASSO_PILHA;
                  const linhasDica = [linha.nome, p.titulo, p.detalhe ?? "", p.falhou ? `Falhou: ${p.falhou}` : ""].filter(Boolean);
                  return (
                    <g key={p.id} data-ponto={p.id} data-falhou={p.falhou ? "" : undefined} {...alvo({ valor: `${formatar(p.valor)} ${unidade}`, linhas: linhasDica })}>
                      <circle className="grafico-acerto" cx={x} cy={y} r={12} />
                      {p.falhou ? (
                        <>
                          <circle className="grafico-marca-falha" cx={x} cy={y} r={5} />
                          <path className="grafico-marca-x" d={`M${x - 2} ${y - 2}l4 4m0 -4l-4 4`} />
                        </>
                      ) : (
                        <circle className="grafico-marca" cx={x} cy={y} r={5} />
                      )}
                    </g>
                  );
                });
              })}
            </g>
          );
        })}
      </svg>
      {dica}
    </div>
  );
}
