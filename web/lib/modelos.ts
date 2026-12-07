import { studioRequest } from "./api";

export type EscopoModelo = "producao" | "mente";

export interface EscopoProducao {
  provider: string;
  modelo: string | null;
  modelo_salvo: string | null;
  origem: "env" | "tela";
  atualizado_por_nome: string | null;
  atualizado_em: string | null;
}

export interface EscopoMente extends EscopoProducao {
  preco_entrada_usd_mtok: number | null;
  preco_saida_usd_mtok: number | null;
  preco_da_tabela: boolean;
}

export interface OpcoesEscopo {
  providers: string[];
  sugestoes: Record<string, string[]>;
  chave_presente: Record<string, boolean>;
}

export interface ModelosConfiguracao {
  producao: EscopoProducao;
  mente: EscopoMente;
  opcoes: { producao: OpcoesEscopo; mente: OpcoesEscopo };
}

export interface CorpoModelo {
  provider: string;
  modelo: string | null;
  preco_entrada_usd_mtok?: number;
  preco_saida_usd_mtok?: number;
}

export interface FontesModelos {
  ler(): Promise<ModelosConfiguracao>;
  salvar(escopo: EscopoModelo, corpo: CorpoModelo): Promise<EscopoProducao | EscopoMente>;
  restaurar(escopo: EscopoModelo): Promise<void>;
}

const BASE = "/api/configuracao/modelos";

export const fontesModelos: FontesModelos = {
  ler() {
    return studioRequest<ModelosConfiguracao>(BASE);
  },
  salvar(escopo, corpo) {
    return studioRequest(`${BASE}/${escopo}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(corpo),
    });
  },
  async restaurar(escopo) {
    await studioRequest(`${BASE}/${escopo}`, { method: "DELETE" });
  },
};
