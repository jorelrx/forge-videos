import type { PublicacaoResumo, RunStatus, RunSummary, PropostaShortView, StageName } from "./contracts";

/**
 * Mapa de conteúdo: cada vídeo longo do Forge é uma família, com os Shorts
 * derivados (e as propostas ainda não aprovadas) ramificados à direita. Shorts
 * feitos do zero ficam num bloco próprio. Tudo aqui é puro: posições em
 * coordenadas do mundo, sem DOM, para o layout ser testável.
 */

export type TipoNo = "longo" | "short" | "proposta";
export type Situacao = "producao" | "atencao" | "falha" | "concluido" | "proposta";

export interface TrechoRoteiro {
  secao: string;
  trecho: string;
}

export interface NoMapa {
  id: string;
  tipo: TipoNo;
  /** Execução que guarda os arquivos deste nó (a do longo, no caso da proposta). */
  runId: string;
  tema: string;
  situacao: Situacao;
  status: RunStatus | "proposta";
  etapa: StageName | null;
  progresso: number;
  criadoEm: string;
  /** Envio ao YouTube gravado pela execução (ausente em proposta e em API antiga). */
  publicacao?: PublicacaoResumo | null;
  /** Longo de onde o Short ou a proposta saiu; null em Short independente. */
  origemId: string | null;
  /** Short que diz ter origem, mas cuja execução de origem não está no catálogo. */
  origemAusente?: string | null;
  trecho: TrechoRoteiro | null;
  ideia: string | null;
  fontes: string[];
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface ArestaMapa {
  id: string;
  de: string;
  para: string;
  proposta: boolean;
}

export interface RotuloMapa {
  id: string;
  texto: string;
  x: number;
  y: number;
}

export interface Mapa {
  nos: NoMapa[];
  arestas: ArestaMapa[];
  rotulos: RotuloMapa[];
  /** Ordem de leitura das famílias: o longo e seus filhos. */
  familias: { longo: string; filhos: string[] }[];
  independentes: string[];
  largura: number;
  altura: number;
}

/** Longo: capa 16:9 em cima do texto. Short: quadro vertical à esquerda. */
export const TAMANHO: Record<TipoNo, { w: number; h: number }> = {
  longo: { w: 320, h: 284 },
  short: { w: 300, h: 132 },
  proposta: { w: 300, h: 92 },
};

const RAMO_X = 120;
const GAP_FILHO = 14;
const GAP_FAMILIA = 56;
const GAP_COLUNA = 120;
const MARGEM = 48;
const ROTULO_H = 36;
const LARGURA_FAMILIA = TAMANHO.longo.w + RAMO_X + TAMANHO.short.w;

const EM_PRODUCAO = new Set(["queued", "preparing", "running", "pausing", "validating"]);

export function situacaoDe(status: string): Situacao {
  if (status === "completed") return "concluido";
  if (status === "failed" || status === "cancelled") return "falha";
  if (status === "paused" || status === "interrupted") return "atencao";
  if (EM_PRODUCAO.has(status)) return "producao";
  return "atencao";
}

function texto(valor: unknown): string | null {
  return typeof valor === "string" && valor.trim() ? valor : null;
}

function dataIso(valor: unknown): string {
  return typeof valor === "string" ? valor : "";
}

function propostaDoSnapshot(snapshot: Record<string, unknown>) {
  const bruta = snapshot.proposta_short;
  if (!bruta || typeof bruta !== "object" || Array.isArray(bruta)) return null;
  const proposta = bruta as Record<string, unknown>;
  const base = proposta.trecho_base as Record<string, unknown> | undefined;
  return {
    gancho: texto(proposta.gancho),
    ideia: texto(proposta.ideia),
    trecho: base && texto(base.trecho) ? { secao: texto(base.secao) ?? "Roteiro", trecho: String(base.trecho) } : null,
    fontes: Array.isArray(proposta.fontes) ? proposta.fontes.filter((f): f is string => typeof f === "string") : [],
  };
}

function noDeRun(item: RunSummary, tipo: TipoNo, origemId: string | null): NoMapa {
  const snapshot = (item.run.config_snapshot ?? {}) as Record<string, unknown>;
  const proposta = propostaDoSnapshot(snapshot);
  return {
    id: item.run.id,
    tipo,
    runId: item.run.id,
    // No derivado, o gancho da proposta é o nome curto; a ideia vai para o painel.
    tema: proposta?.gancho ?? (item.video?.tema || "Sem tema"),
    situacao: situacaoDe(item.run.status),
    status: item.run.status,
    etapa: item.current_stage ?? null,
    progresso: item.progress ?? 0,
    criadoEm: dataIso(item.run.created_at),
    publicacao: item.publicacao ?? null,
    origemId,
    trecho: proposta?.trecho ?? null,
    ideia: proposta?.ideia ?? (proposta?.gancho && item.video?.tema !== proposta.gancho ? item.video?.tema ?? null : null),
    fontes: proposta?.fontes ?? [],
    x: 0, y: 0, ...TAMANHO[tipo],
  };
}

/** Propostas pendentes de lotes atuais; a aprovada já virou execução. */
export function propostasPendentes(propostas: PropostaShortView[] | undefined): PropostaShortView[] {
  return (propostas ?? []).filter((p) => p.status === "proposta" && !p.short_run_id);
}

interface Familia {
  longo: NoMapa;
  filhos: NoMapa[];
}

/**
 * Constrói e posiciona o mapa. `propostasPorLongo` vem de `/api/runs/{id}/shorts`,
 * só com lotes não desatualizados.
 */
export function construirMapa(
  runs: RunSummary[],
  propostasPorLongo: Record<string, PropostaShortView[]> = {},
): Mapa {
  const porId = new Map(runs.filter((r) => r.run?.id).map((r) => [r.run.id, r]));
  const familias = new Map<string, Familia>();
  const independentes: NoMapa[] = [];

  const recentes = [...porId.values()].sort((a, b) => dataIso(b.run.created_at).localeCompare(dataIso(a.run.created_at)));
  for (const item of recentes) {
    if (item.run.config_snapshot?.formato !== "short") {
      familias.set(item.run.id, { longo: noDeRun(item, "longo", null), filhos: [] });
    }
  }
  for (const item of recentes) {
    if (item.run.config_snapshot?.formato !== "short") continue;
    const origem = texto(item.run.config_snapshot?.origem_run_id);
    const familia = origem ? familias.get(origem) : undefined;
    if (familia) {
      familia.filhos.push(noDeRun(item, "short", origem));
    } else {
      const no = noDeRun(item, "short", null);
      if (origem) no.origemAusente = texto(item.run.config_snapshot?.origem_tema) ?? origem;
      independentes.push(no);
    }
  }
  for (const [longoId, propostas] of Object.entries(propostasPorLongo)) {
    const familia = familias.get(longoId);
    if (!familia) continue;
    for (const p of propostasPendentes(propostas)) {
      familia.filhos.push({
        id: "proposta:" + p.id,
        tipo: "proposta",
        runId: longoId,
        tema: p.proposta.gancho,
        situacao: "proposta",
        status: "proposta",
        etapa: null,
        progresso: 0,
        criadoEm: "",
        origemId: longoId,
        trecho: p.proposta.trecho_base?.trecho
          ? { secao: p.proposta.trecho_base.secao, trecho: p.proposta.trecho_base.trecho } : null,
        ideia: p.proposta.ideia || null,
        fontes: p.proposta.fontes ?? [],
        x: 0, y: 0, ...TAMANHO.proposta,
      });
    }
  }

  return posicionar([...familias.values()], independentes);
}

function alturaFilhos(filhos: NoMapa[]): number {
  return filhos.reduce((soma, f, i) => soma + f.h + (i > 0 ? GAP_FILHO : 0), 0);
}

function posicionar(familias: Familia[], independentes: NoMapa[]): Mapa {
  const blocos: { altura: number; colocar: (x: number, y: number) => void }[] = [];
  const nos: NoMapa[] = [];
  const ordemFamilias = familias.map((f) => ({ longo: f.longo.id, filhos: f.filhos.map((filho) => filho.id) }));
  const arestas: ArestaMapa[] = [];
  const rotulos: RotuloMapa[] = [];

  for (const familia of familias) {
    const altura = Math.max(familia.longo.h, alturaFilhos(familia.filhos));
    blocos.push({
      altura,
      colocar: (x, y) => {
        familia.longo.x = x;
        familia.longo.y = y + (altura - familia.longo.h) / 2;
        nos.push(familia.longo);
        let cursor = y + (altura - alturaFilhos(familia.filhos)) / 2;
        for (const filho of familia.filhos) {
          filho.x = x + familia.longo.w + RAMO_X;
          filho.y = cursor;
          cursor += filho.h + GAP_FILHO;
          nos.push(filho);
          arestas.push({ id: familia.longo.id + "->" + filho.id, de: familia.longo.id, para: filho.id, proposta: filho.tipo === "proposta" });
        }
      },
    });
  }

  if (independentes.length > 0) {
    // Duas colunas de Shorts ocupam a mesma largura de uma família.
    const porLinha = 2;
    const passoX = (LARGURA_FAMILIA - TAMANHO.short.w) / (porLinha - 1);
    const linhas = Math.ceil(independentes.length / porLinha);
    const altura = ROTULO_H + linhas * TAMANHO.short.h + (linhas - 1) * GAP_FILHO;
    blocos.push({
      altura,
      colocar: (x, y) => {
        rotulos.push({ id: "independentes", texto: "Shorts independentes", x, y });
        independentes.forEach((no, i) => {
          no.x = x + (i % porLinha) * passoX;
          no.y = y + ROTULO_H + Math.floor(i / porLinha) * (TAMANHO.short.h + GAP_FILHO);
          nos.push(no);
        });
      },
    });
  }

  // Colunas em alvenaria: cada bloco vai para a coluna mais baixa.
  const total = blocos.length;
  const colunas = total <= 3 ? 1 : total <= 10 ? 2 : 3;
  const alturas = new Array(colunas).fill(MARGEM);
  for (const bloco of blocos) {
    const coluna = alturas.indexOf(Math.min(...alturas));
    bloco.colocar(MARGEM + coluna * (LARGURA_FAMILIA + GAP_COLUNA), alturas[coluna]);
    alturas[coluna] += bloco.altura + GAP_FAMILIA;
  }

  const largura = MARGEM * 2 + colunas * LARGURA_FAMILIA + (colunas - 1) * GAP_COLUNA;
  const altura = Math.max(...alturas) - GAP_FAMILIA + MARGEM;
  return {
    nos, arestas, rotulos, familias: ordemFamilias, independentes: independentes.map((n) => n.id),
    largura, altura: Math.max(altura, MARGEM * 2),
  };
}

/** Busca sem acento nem caixa. */
export function normalizar(texto: string): string {
  return texto.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase().trim();
}

export function casaBusca(no: NoMapa, consulta: string): boolean {
  const alvo = normalizar(consulta);
  if (!alvo) return true;
  return [no.tema, no.ideia ?? "", no.trecho?.trecho ?? ""].some((campo) => normalizar(campo).includes(alvo));
}

export type FiltroSituacao = "todas" | Situacao;

export function casaFiltro(no: NoMapa, filtro: FiltroSituacao): boolean {
  return filtro === "todas" || no.situacao === filtro;
}

/** Curva da aresta: sai da borda direita do longo, entra na borda esquerda do Short. */
export function caminhoAresta(de: NoMapa, para: NoMapa): string {
  const x1 = de.x + de.w;
  const y1 = de.y + de.h / 2;
  const x2 = para.x;
  const y2 = para.y + para.h / 2;
  const meio = (x2 - x1) / 2;
  return `M ${x1} ${y1} C ${x1 + meio} ${y1}, ${x2 - meio} ${y2}, ${x2} ${y2}`;
}

export type Direcao = "esquerda" | "direita" | "cima" | "baixo";

/**
 * Navegação entre vídeos pelo teclado. Direita entra nos Shorts do longo,
 * esquerda volta à origem; cima e baixo passam ao irmão (ou à família vizinha,
 * quando o escolhido é um longo). Sem escolhido, começa pelo primeiro cartão.
 */
export function vizinho(mapa: Mapa, atual: string | null, direcao: Direcao): string | null {
  const primeiro = mapa.familias[0]?.longo ?? mapa.independentes[0] ?? null;
  if (!atual) return primeiro;
  const iFamilia = mapa.familias.findIndex((f) => f.longo === atual);
  if (iFamilia >= 0) {
    const familia = mapa.familias[iFamilia];
    if (direcao === "direita") return familia.filhos[0] ?? atual;
    if (direcao === "cima") return mapa.familias[iFamilia - 1]?.longo ?? atual;
    if (direcao === "baixo") return mapa.familias[iFamilia + 1]?.longo ?? mapa.independentes[0] ?? atual;
    return atual;
  }
  const familia = mapa.familias.find((f) => f.filhos.includes(atual));
  if (familia) {
    const i = familia.filhos.indexOf(atual);
    if (direcao === "esquerda") return familia.longo;
    if (direcao === "cima") return familia.filhos[i - 1] ?? atual;
    if (direcao === "baixo") return familia.filhos[i + 1] ?? atual;
    return atual;
  }
  const i = mapa.independentes.indexOf(atual);
  if (i < 0) return primeiro;
  // Independentes em duas colunas, como no layout.
  const passo = direcao === "esquerda" ? -1 : direcao === "direita" ? 1 : direcao === "cima" ? -2 : 2;
  if (direcao === "cima" && i < 2) return mapa.familias.at(-1)?.longo ?? atual;
  return mapa.independentes[i + passo] ?? atual;
}

/** Sequência plana para os botões anterior/próximo do painel. */
export function sequencia(mapa: Mapa): string[] {
  return [...mapa.familias.flatMap((f) => [f.longo, ...f.filhos]), ...mapa.independentes];
}
