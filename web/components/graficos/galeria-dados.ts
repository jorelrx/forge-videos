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
