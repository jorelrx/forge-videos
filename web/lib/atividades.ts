import { studioRequest } from "./api";

/**
 * Linha do tempo do canal: tipos que espelham `/api/canais/{canal}/atividades`, a fonte que a
 * página usa (injetável nos testes) e as funções puras de agrupamento e rótulo.
 */

export type Categoria = "producao" | "publicacao" | "mente" | "decisao" | "fluxo" | "estudo";
export type Ator = "criador" | "mente" | "sistema";

export interface Marco {
  id: number;
  chave: string;
  tipo: string;
  categoria: Categoria;
  ator: Ator | null;
  conta_id: string | null;
  run_id: string | null;
  sessao_id: string | null;
  fluxo_id: string | null;
  versao: string | null;
  titulo: string;
  detalhe: { texto?: string | null; notas?: string[]; [k: string]: unknown };
  estado: "ok" | "falha" | "atencao" | null;
  ocorrido_em: string;
  origem: "ao_vivo" | "retroativo";
}

export interface PaginaMarcos { itens: Marco[]; proximo: number | null }
export interface DiaResumo { dia: string; tipos: Record<string, number>; videos: { concluidos: number; falhas: number } }
export interface ResumoAtividades { fuso: string; dias: DiaResumo[] }

export interface FiltroMarcos {
  antes?: number;
  depois?: number;
  limite?: number;
  categorias?: Categoria[];
  ator?: Ator;
  de?: string;
  ate?: string;
}

export interface FontesAtividades {
  lista(canal: string, filtro: FiltroMarcos): Promise<PaginaMarcos>;
  resumo(canal: string, de: string, ate: string): Promise<ResumoAtividades>;
}

function urlAtividades(canal: string, caminho = "", busca: URLSearchParams = new URLSearchParams()): string {
  const texto = busca.toString();
  return "/api/canais/" + encodeURIComponent(canal) + "/atividades" + caminho + (texto ? "?" + texto : "");
}

export const fontesAtividades: FontesAtividades = {
  lista(canal, filtro) {
    const busca = new URLSearchParams();
    // `depois: 0` é um valor válido; por isso a checagem é contra undefined, não contra falso.
    if (filtro.antes !== undefined) busca.set("antes", String(filtro.antes));
    if (filtro.depois !== undefined) busca.set("depois", String(filtro.depois));
    if (filtro.limite !== undefined) busca.set("limite", String(filtro.limite));
    for (const categoria of filtro.categorias ?? []) busca.append("categoria", categoria);
    if (filtro.ator) busca.set("ator", filtro.ator);
    if (filtro.de) busca.set("de", filtro.de);
    if (filtro.ate) busca.set("ate", filtro.ate);
    return studioRequest(urlAtividades(canal, "", busca));
  },
  resumo(canal, de, ate) {
    return studioRequest(urlAtividades(canal, "/resumo", new URLSearchParams({ de, ate })));
  },
};

export const ROTULO_CATEGORIA: Record<Categoria, string> = {
  producao: "Produção", publicacao: "Publicação", mente: "Mente", decisao: "Decisão", fluxo: "Fluxo", estudo: "Estudos",
};
export const ROTULO_ATOR: Record<Ator, string> = { criador: "Você", mente: "Mente", sistema: "Sistema" };
export const ROTULO_ESTADO: Record<"ok" | "falha" | "atencao", string> = { ok: "Concluído", falha: "Falhou", atencao: "Atenção" };

// ---------------------------------------------------------------- agrupamento

export interface LinhaMarco { chave: string; marcos: Marco[]; titulo: string; texto: string | null; notas: string[] }

const PLURAL: Record<string, string> = {
  "video.criado": "vídeos entraram na fila",
  "video.concluido": "vídeos concluídos",
  "video.falhou": "vídeos falharam",
  "referencia.adicionada": "canais de referência adicionados",
  "decisao.aprovada": "decisões aprovadas",
  "decisao.dispensada": "avisos dispensados",
  "licao.registrada": "lições registradas",
  "shorts.proposta_aprovada": "propostas de Short aprovadas",
  "shorts.proposta_descartada": "propostas de Short descartadas",
};

const JANELA_MS = 5 * 60 * 1000;
const GEMEOS = new Set(["pauta.aprovada", "shorts.proposta_aprovada"]);

/** Esconde a pauta/proposta cujo `video.criado` da mesma execução já está na lista. */
export function fundirGemeos(marcos: Marco[]): Marco[] {
  const criados = new Set(marcos.filter((m) => m.tipo === "video.criado" && m.run_id !== null).map((m) => m.run_id));
  return marcos.filter((m) => !(GEMEOS.has(m.tipo) && m.run_id !== null && criados.has(m.run_id)));
}

function textoDe(m: Marco): string | null {
  const t = m.detalhe.texto;
  return typeof t === "string" && t.trim() !== "" ? t : null;
}

function linhaDe(grupo: Marco[]): LinhaMarco {
  if (grupo.length === 1) {
    const m = grupo[0];
    return { chave: m.chave, marcos: grupo, titulo: m.titulo, texto: textoDe(m), notas: m.detalhe.notas ?? [] };
  }
  const n = grupo.length;
  const plural = PLURAL[grupo[0].tipo];
  const textos = [...new Set(grupo.map(textoDe).filter((t): t is string => t !== null))];
  return {
    chave: grupo[0].chave,
    marcos: grupo,
    titulo: plural ? `${n} ${plural}` : `${n} × ${grupo[0].titulo}`,
    texto: textos.length ? textos.join(" · ") : null,
    notas: [],
  };
}

/**
 * Recebe a lista mais recente primeiro; o encadeamento mede cada marco contra o anterior do grupo.
 * Com `fuso`, o grupo também se parte na virada do dia local: uma linha nunca atravessa a meia-noite.
 */
export function agruparVizinhos(marcos: Marco[], fuso?: string): LinhaMarco[] {
  const grupos: Marco[][] = [];
  for (const m of marcos) {
    const atual = grupos[grupos.length - 1];
    const anterior = atual?.[atual.length - 1];
    if (anterior && anterior.tipo === m.tipo && anterior.ator === m.ator
      && Math.abs(Date.parse(anterior.ocorrido_em) - Date.parse(m.ocorrido_em)) <= JANELA_MS
      && (!fuso || diaLocal(anterior.ocorrido_em, fuso) === diaLocal(m.ocorrido_em, fuso))) atual.push(m);
    else grupos.push([m]);
  }
  return grupos.map(linhaDe);
}

export function agruparPorDia(linhas: LinhaMarco[], fuso: string): { dia: string; linhas: LinhaMarco[] }[] {
  const saida: { dia: string; linhas: LinhaMarco[] }[] = [];
  for (const linha of linhas) {
    const dia = diaLocal(linha.marcos[0].ocorrido_em, fuso);
    const ultimo = saida[saida.length - 1];
    if (ultimo && ultimo.dia === dia) ultimo.linhas.push(linha);
    else saida.push({ dia, linhas: [linha] });
  }
  return saida;
}

/** Marco estritamente mais antigo que `limite` pelo par `(ocorrido_em, id)`, a ordem da lista. */
export function maisAntigoQue(marco: Marco, limite: Marco): boolean {
  const a = Date.parse(marco.ocorrido_em);
  const b = Date.parse(limite.ocorrido_em);
  return a < b || (a === b && marco.id < limite.id);
}

export function juntarMarcos(atuais: Marco[], novos: Marco[]): Marco[] {
  const porId = new Map<number, Marco>();
  for (const m of [...atuais, ...novos]) porId.set(m.id, m);
  return [...porId.values()].sort((a, b) => Date.parse(b.ocorrido_em) - Date.parse(a.ocorrido_em) || b.id - a.id);
}

// ---------------------------------------------------------------- datas

function partes(iso: string, fuso: string, opcoes: Intl.DateTimeFormatOptions): Record<string, string> {
  const saida: Record<string, string> = {};
  for (const p of new Intl.DateTimeFormat("pt-BR", { timeZone: fuso, ...opcoes }).formatToParts(new Date(iso))) saida[p.type] = p.value;
  return saida;
}

export function diaLocal(iso: string, fuso: string): string {
  const p = partes(iso, fuso, { year: "numeric", month: "2-digit", day: "2-digit" });
  return `${p.year}-${p.month}-${p.day}`;
}

export function horaLocal(iso: string, fuso: string): string {
  const p = partes(iso, fuso, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  return `${p.hour}:${p.minute}`;
}

function nomeDoDia(dia: string): string {
  // O dia já é uma data de calendário local: ao meio-dia UTC nenhum fuso o desloca.
  const texto = new Intl.DateTimeFormat("pt-BR", { timeZone: "UTC", weekday: "long", day: "numeric", month: "long" })
    .format(new Date(dia + "T12:00:00Z"));
  return texto.replace("-feira", "");
}

export function tituloDoDia(dia: string, hoje: string): string {
  const nome = nomeDoDia(dia);
  if (dia === hoje) return "Hoje · " + nome;
  const ontem = new Date(Date.parse(hoje + "T12:00:00Z") - 86_400_000).toISOString().slice(0, 10);
  return dia === ontem ? "Ontem · " + nome : nome;
}

export function resumoDoDia(resumo: DiaResumo | undefined): string {
  if (!resumo) return "";
  const t = resumo.tipos;
  const soma = (...tipos: string[]) => tipos.reduce((acc, tipo) => acc + (t[tipo] ?? 0), 0);
  const parte = (n: number, um: string, varios: string) => (n > 0 ? `${n} ${n === 1 ? um : varios}` : null);
  return [
    parte(soma("video.criado"), "vídeo criado", "vídeos criados"),
    parte(soma("video.concluido"), "concluído", "concluídos"),
    parte(soma("video.falhou"), "falha", "falhas"),
    parte(soma("publicacao.enviada", "publicacao.agendada"), "envio ao YouTube", "envios ao YouTube"),
    parte(soma("decisao.aprovada", "decisao.recusada", "decisao.dispensada"), "decisão", "decisões"),
  ].filter((p): p is string => p !== null).join(" · ");
}

// ---------------------------------------------------------------- destino

/**
 * A página da Mente lê a aba de `?aba=` (e a sessão do Log de `?sessao=`). A execução abre pelo hash do
 * painel de produção.
 */
export function destinoDoMarco(canal: string, marco: Marco): string | null {
  const base = "/canais/" + encodeURIComponent(canal);
  if (marco.categoria === "decisao") return base + "/mente?aba=decisoes";
  if (marco.categoria === "fluxo") return base + "/mente?aba=experimentos";
  if (marco.categoria === "estudo") return base + "/mente?aba=estudos";
  if (marco.categoria === "mente" && marco.sessao_id) return `${base}/mente?aba=log&sessao=${encodeURIComponent(marco.sessao_id)}`;
  if (marco.run_id) return `${base}/producao#/producao?run=${encodeURIComponent(marco.run_id)}`;
  return null;
}
