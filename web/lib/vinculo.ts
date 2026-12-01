/** Login único: o canal do YouTube é vinculado ou reconectado só por este link. */

export interface AvisoVinculo { texto: string; ok: boolean }

const MENSAGENS: Record<string, AvisoVinculo> = {
  ok: { texto: "Canal do YouTube conectado.", ok: true },
  recusado: {
    texto: "A autorização do YouTube foi cancelada no Google. A conexão anterior, se havia, continua como estava.",
    ok: false,
  },
  escopo: {
    texto: "O Google não concedeu todas as permissões do canal. Reconecte e mantenha todas as caixas marcadas.",
    ok: false,
  },
  canal_diferente: {
    texto: "O canal escolhido no Google é outro. Reconecte escolhendo o mesmo canal.",
    ok: false,
  },
  sessao: {
    texto: "A sessão do Studio mudou durante a autorização do YouTube. Nada foi alterado; reconecte de novo.",
    ok: false,
  },
  falhou: { texto: "Não foi possível conectar o canal do YouTube. Tente de novo.", ok: false },
};

export function mensagemVinculo(codigo: string | null): AvisoVinculo | null {
  if (!codigo) return null;
  return MENSAGENS[codigo] ?? MENSAGENS.falhou;
}

export function hrefVinculo(retorno: string, canal?: string): string {
  const params = new URLSearchParams({ retorno });
  if (canal) params.set("canal", canal);
  return "/api/youtube/google?" + params.toString();
}

/** Caminho + consulta + fragmento sem o parâmetro `vinculo`, lido uma vez só. */
export function semVinculo(pathname: string, search: string, hash: string): string {
  const params = new URLSearchParams(search);
  params.delete("vinculo");
  const consulta = params.toString();
  return pathname + (consulta ? "?" + consulta : "") + hash;
}
