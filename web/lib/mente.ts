import type { PendenciaAgenda } from "./mente-agenda";
import { ApiError, studioRequest } from "./api";

/**
 * Mente do canal: tipos que espelham `/api/canais/{canal}/mente` e as fontes
 * que a página usa. Os componentes recebem `FontesMente` por injeção, para os
 * testes trocarem a rede por funções falsas.
 */

export type Agente = "produtor" | "shorts" | "estudos" | "experimentos" | "analista";
/** Os `ciclo_*` só existem em sessões antigas; nada novo os cria. */
export type TipoSessao = Agente | "ciclo_diario" | "ciclo_manual" | "ciclo_semanal" | "pedido_video" | "conversa";
export type EstadoSessao =
  | "em_andamento" | "concluida" | "falhou" | "pausada" | "orcamento_esgotado" | "na_fila" | "expirada";
export type Confianca = "baixa" | "media" | "alta";
export type AcaoMente =
  | "ativar" | "pausar" | "retomar" | "agente_ligado" | "agente_desligado"
  | "agenda_ligada" | "agenda_desligada"
  | "referencia_adicionada" | "referencia_aceita" | "referencia_descartada" | "referencia_removida" | "indicacao_descartada";

export interface Achado {
  titulo: string;
  evidencia: string;
  confianca: Confianca;
  amostra: number;
  videos: string[];
}

export interface Relatorio {
  resumo: string;
  achados: Achado[];
  recomendacoes: string[];
}

export interface RelatorioGravado {
  sessao_id: string | null;
  criado_em: string;
  relatorio: Relatorio;
}

export interface UsoSemana {
  /** Vídeos longos da Mente nos últimos 7 dias. */
  geracoes: number;
  max_geracoes: number;
  /** Vídeos longos da Mente desde a meia-noite local; a meta é `meta_dia` (0 = sem meta). */
  geracoes_hoje: number;
  meta_dia: number;
  /** Shorts derivados aprovados pela Mente em 7 dias, com teto próprio. */
  shorts: number;
  max_shorts: number;
  publicacoes_7_dias: number;
  max_publicacoes: number;
}

/** A rodada de hoje de um agente (ou a que ainda está na fila ou rodando). */
export interface RodadaAgente {
  sessao_id: string;
  estado: EstadoSessao;
  iniciada_em: string;
  terminada_em: string | null;
  resultado: string | null;
  erro_codigo: string | null;
  /** Lugar na fila; só com `estado: "na_fila"`. */
  posicao: number | null;
}

export interface ItemAgente {
  agente: Agente;
  ligado: boolean;
  /** Próxima rodada agendada; nulo sem agendador, desligado ou Mente parada. */
  proximo: string | null;
  rodada: RodadaAgente | null;
}

export interface FilaMente {
  rodando: { id: string; tipo: TipoSessao } | null;
  na_fila: { id: string; tipo: TipoSessao; posicao: number }[];
}

export interface EstadoMente {
  ativa: boolean;
  pausada: boolean;
  dono: string | null;
  /** Modelo configurado; null quando a configuração da Mente está incompleta. */
  modelo: string | null;
  proximo_ciclo: string | null;
  custo_hoje_usd: number;
  limite_dia_usd: number;
  sessao_em_andamento: { id: string; tipo: TipoSessao } | null;
  ultimo_relatorio: RelatorioGravado | null;
  uso_semana?: UsoSemana | null;
  decisoes_pendentes?: number;
  agenda?: { ligada: boolean; suspensa: string | null; pendencias: PendenciaAgenda[] } | null;
  /** Vínculo do dono (o que os ciclos usam) agora: "ok" esconde aviso de conexão antigo. */
  conexao_dono?: "ok" | "reconectar" | "sem_vinculo" | null;
  /** Vídeo longo mais recente da Mente nos últimos 7 dias; espelha `video_recente` do backend. */
  video_recente?: import("./mente-porque").VideoRecente | null;
  /** Quem roda e quem espera; a Mente tem uma sessão por vez por canal. */
  fila?: FilaMente;
  /** Um item por agente, na ordem produtor, shorts, estudos, experimentos, analista. */
  agentes?: ItemAgente[];
}

export interface SessaoResumo {
  id: string;
  canal_id: string;
  tipo: TipoSessao;
  estado: EstadoSessao;
  conta_id: string | null;
  modelo: string;
  tokens_entrada: number;
  tokens_saida: number;
  custo_usd: number | null;
  ferramentas: number;
  /** `reconectar`, `sem_autorizacao`, `sem_acesso`, `configuracao`, `custo_dia`, `interrompida`... */
  erro_codigo: string | null;
  erro: string | null;
  iniciada_em: string;
  terminada_em: string | null;
  /** Vídeos que a sessão gerou, com título. */
  videos?: { run_id: string; titulo: string }[];
  /** Resumo curto da última mensagem da Mente na sessão. */
  resultado?: string | null;
}

export interface MensagemMente {
  ordem: number;
  papel: "criador" | "mente";
  texto: string;
  criada_em: string;
}

export interface PassoMente {
  ordem: number;
  ferramenta: string;
  entrada: unknown;
  saida: unknown;
  estado: "ok" | "erro" | "recusado";
  duracao_ms: number;
  criado_em: string;
}

export interface SessaoDetalhe extends SessaoResumo {
  mensagens: MensagemMente[];
  passos: PassoMente[];
  /** Só sessão `na_fila`: o lugar e quem roda agora. */
  fila?: { posicao: number | null; rodando: { id: string; tipo: TipoSessao } | null } | null;
}

/** Ativar, pausar e retomar ficam registrados por conta (`GET .../eventos`). */
export interface EventoMente {
  conta_id: string;
  acao: AcaoMente;
  /** Ações de referência trazem o id do canal de referência. */
  detalhe?: string | null;
  criado_em: string;
}

export interface PaginaSessoes {
  sessoes: SessaoResumo[];
  /** `iniciada_em` da última linha, para pedir a página seguinte em `antes`. */
  proximo: string | null;
}

export interface RodadaEnfileirada {
  sessao_id: string;
  estado: EstadoSessao;
  posicao: number | null;
  /** A sessão que está rodando no canal (id e tipo), como `fila.rodando` de `GET /mente`. */
  rodando: { id: string; tipo: TipoSessao } | null;
  /** Já havia uma rodada deste agente na fila ou rodando. */
  existente: boolean;
}

export interface FontesMente {
  estado(canal: string): Promise<EstadoMente>;
  acao(canal: string, acao: AcaoMente): Promise<EstadoMente>;
  /** "Rodar agora": põe o agente na fila, ligado ou não. */
  rodarAgente(canal: string, agente: Agente): Promise<RodadaEnfileirada>;
  ligarAgente(canal: string, agente: Agente, ligado: boolean): Promise<ItemAgente>;
  /** Pede à Mente um vídeo longo agora; `tema` nulo deixa a escolha com ela. */
  pedirVideo(canal: string, tema: string | null): Promise<{ sessao_id: string }>;
  sessoes(canal: string, tipo?: TipoSessao, antes?: string): Promise<PaginaSessoes>;
  /** Sessão mais recente de qualquer tipo; a Visão geral lê dela o erro de conexão. */
  ultimaSessao(canal: string): Promise<SessaoResumo | null>;
  sessao(canal: string, id: string): Promise<SessaoDetalhe>;
  perguntar(canal: string, pergunta: string, sessaoId?: string): Promise<{ sessao_id: string }>;
  eventos(canal: string): Promise<{ eventos: EventoMente[] }>;
}

export function urlMente(canal: string, caminho = ""): string {
  return "/api/canais/" + encodeURIComponent(canal) + "/mente" + caminho;
}

function consulta(params: Record<string, string | undefined>): string {
  const busca = new URLSearchParams();
  for (const [chave, valor] of Object.entries(params)) if (valor) busca.set(chave, valor);
  const texto = busca.toString();
  return texto ? "?" + texto : "";
}

const post = { method: "POST" } as const;

export const fontesMente: FontesMente = {
  estado: (canal) => studioRequest(urlMente(canal)),
  acao: (canal, acao) => studioRequest(urlMente(canal, "/" + acao), post),
  rodarAgente: (canal, agente) => studioRequest(urlMente(canal, "/agentes/" + encodeURIComponent(agente) + "/rodar"), post),
  ligarAgente: (canal, agente, ligado) => studioRequest(urlMente(canal, "/agentes/" + encodeURIComponent(agente)), {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ligado }),
  }),
  pedirVideo: (canal, tema) => studioRequest(urlMente(canal, "/pedidos-video"), {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tema }),
  }),
  sessoes: (canal, tipo, antes) => studioRequest(urlMente(canal, "/sessoes" + consulta({ tipo, antes }))),
  async ultimaSessao(canal) {
    const pagina = await studioRequest<PaginaSessoes>(urlMente(canal, "/sessoes?limite=1"));
    return pagina.sessoes[0] ?? null;
  },
  sessao: (canal, id) => studioRequest(urlMente(canal, "/sessoes/" + encodeURIComponent(id))),
  perguntar: (canal, pergunta, sessaoId) => studioRequest(
    urlMente(canal, "/conversas" + (sessaoId ? "/" + encodeURIComponent(sessaoId) : "")),
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pergunta }) },
  ),
  eventos: (canal) => studioRequest(urlMente(canal, "/eventos")),
};

const CONFIANCA: Record<Confianca, string> = {
  baixa: "Confiança baixa",
  media: "Confiança média",
  alta: "Confiança alta",
};

export function rotuloConfianca(confianca: Confianca): string {
  return CONFIANCA[confianca] ?? confianca;
}

export function rotuloAmostra(amostra: number): string {
  return `amostra: ${amostra} ${amostra === 1 ? "vídeo" : "vídeos"}`;
}

const dinheiro = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "USD" });
export const formatarUsd = (valor: number) => dinheiro.format(valor);

export function formatarDataHora(iso: string | null): string {
  if (!iso) return "";
  const data = new Date(iso);
  if (Number.isNaN(data.getTime())) return iso;
  return data.toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" });
}

/** Códigos de recusa da API em frases para o criador; o resto passa a mensagem do servidor. */
export function mensagemDeErro(erro: unknown, padrao: string): string {
  if (!(erro instanceof ApiError)) return padrao;
  switch (erro.failure.code) {
    case "mente_ocupada": return "Essa conversa ainda está respondendo; espere terminar.";
    case "mente_inativa": return "A Mente está desligada. Ative-a primeiro.";
    case "mente_pausada": return "A Mente está pausada. Retome-a para rodar um agente ou pedir um vídeo.";
    case "configuracao": return "Configuração da Mente incompleta: " + erro.failure.message;
    default: return erro.failure.message || padrao;
  }
}
