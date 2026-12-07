import { studioRequest } from "./api";
import { urlMente } from "./mente";

export type EstadoIndicacao = "aberta" | "usada" | "reprovada" | "descartada" | "vencida";

export const ROTULO_ESTADO_INDICACAO: Record<EstadoIndicacao, string> = {
  aberta: "Aberta", usada: "Usada", reprovada: "Reprovada", descartada: "Descartada", vencida: "Vencida",
};

export interface Indicacao {
  id: string;
  estado: EstadoIndicacao;
  origem: string;
  agente: string | null;
  tema: string;
  titulo: string;
  promessa: string;
  angulo: string;
  eixo: string | null;
  familia: string | null;
  autores_principais: string[];
  livros: (string | null)[];
  verificada_em: string | null;
  novidade: {
    julgada: boolean | null; motivo: string | null; julgada_em: string | null;
    /** O juiz disse que repete um vídeo do canal (com ou sem título resolvido). */
    mesmo_assunto: boolean; mesmo_assunto_de_titulo: string | null;
  };
  /** Indicação do pedido do criador cuja sessão ainda está na fila ou rodando: não se descarta. */
  pedido_em_andamento: boolean;
  evidencia: {
    licoes: { id: number; texto: string }[];
    videos: { video_id: string; titulo: string }[];
    dado_canal: { video_id?: string | null; video_titulo?: string | null; medida: string; periodo: string; amostra: number; valor?: string } | null;
    ideia_board: string | null;
    demanda: { total_sugestoes: number | null } | null;
    pedido: string | null;
  };
  trava: { codigo: string; mensagem: string } | null;
  run: { id: string; titulo: string | null } | null;
  motivo_codigo: string | null;
  motivo: string | null;
  decidida_por: string | null;
  criada_em: string;
  fechada_em: string | null;
}

const TRAVAS: Record<string, string> = {
  eixo_repetido: "Eixo travado agora",
  autor_repetido: "Autor travado agora",
  familia_repetida: "Família usada nos últimos longos",
};
export const rotuloTrava = (codigo: string): string => TRAVAS[codigo] ?? codigo;

const MOTIVOS: Record<string, string> = {
  tema_parecido: "Mesmo assunto de um vídeo do canal",
  nao_sustentado: "O acervo não sustentou",
  pedido_sem_video: "O pedido terminou sem gerar vídeo",
  pedido_encerrado: "O pedido foi encerrado antes de usar a pauta",
  vencida: "Venceu sem ser usada",
  indicacao_descartada: "O criador já descartou esta pauta",
};
export const rotuloMotivo = (codigo: string): string => MOTIVOS[codigo] ?? codigo;

export const urlVideoDoCanal = (canal: string, id: string) =>
  `/canais/${encodeURIComponent(canal)}/videos/${encodeURIComponent(id)}`;

export const fontesIndicacoes = {
  listar: (canal: string, estado?: EstadoIndicacao) =>
    studioRequest<{ indicacoes: Indicacao[]; abertas: number }>(
      urlMente(canal, "/indicacoes" + (estado ? `?estado=${estado}` : ""))),
  descartar: (canal: string, id: string, motivo?: string) =>
    studioRequest<Indicacao>(urlMente(canal, `/indicacoes/${encodeURIComponent(id)}/descartar`), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(motivo ? { motivo } : {}),
    }),
};
export type FontesIndicacoes = typeof fontesIndicacoes;
