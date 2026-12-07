const ERROS: Record<string, string> = {
  reconectar: "A conexão com o YouTube expirou. Reconecte a conta para a Mente voltar a ler o canal.",
  sem_autorizacao: "A conta conectada não autorizou a leitura das métricas (YouTube Analytics).",
  sem_acesso: "A conta conectada não tem acesso a este canal.",
  configuracao: "Configuração da Mente incompleta (modelo ou chave ausente).",
  custo_dia: "O limite de custo do dia foi atingido.",
  custo_ciclo: "A sessão parou ao atingir o limite de custo por rodada.",
  tokens: "A sessão parou ao atingir o limite de tokens por rodada.",
  ferramentas: "A sessão parou ao atingir o limite de ferramentas por rodada.",
  interrompida: "A API foi reiniciada no meio da sessão e ela foi encerrada.",
  recusa_modelo: "O modelo recusou a resposta.",
  resposta_truncada: "A resposta do modelo veio cortada antes do fim.",
  erro_modelo: "O modelo devolveu um erro.",
  sem_relatorio: "A sessão terminou sem emitir o relatório.",
  sem_short: "O agente terminou sem aprovar um Short nem abrir um lote.",
  sem_estudo: "O agente terminou sem estudar nada: as ferramentas de estudo foram recusadas.",
  sem_placar: "O agente terminou sem ler o placar dos experimentos.",
  dia_vencido: "A rodada esperou na fila até o dia virar e expirou.",
  mente_pausada: "A Mente foi pausada antes da rodada começar.",
  agente_desligado: "O agente foi desligado antes de a rodada começar.",
  relatorio_ja_emitido: "O relatório do dia já tinha sido emitido nesta sessão.",
  sem_video_do_dia: "A rodada do Produtor terminou sem gerar o vídeo longo do dia.",
  tipo_legado: "Sessão de um ciclo antigo; não roda mais.",
  erro_interno: "Erro interno ao executar a sessão.",
  inativa: "A Mente foi desativada durante a sessão.",
  limite_passos: "A sessão parou ao atingir o limite de passos.",
};

export function textoDoErro(codigo: string): string {
  return ERROS[codigo] ?? `Falha não reconhecida (${codigo}).`;
}
