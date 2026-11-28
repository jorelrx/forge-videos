"use client";

import React from "react";
import {
  formatarDataHora, formatarUsd, rotuloAmostra, rotuloConfianca,
  type Confianca, type EstadoMente, type SessaoResumo,
} from "../lib/mente";
import { MenteVisaoPlano } from "./mente-visao-plano";
import { VinculoCanal } from "./vinculo-canal";

/** Erros de sessão que só se resolvem vinculando o canal de novo. */
const ERRO_CONEXAO: Record<string, { texto: string; analytics: boolean }> = {
  reconectar: {
    texto: "A conexão do YouTube expirou e a Mente não conseguiu ler o canal no último ciclo. Reconecte o canal para os próximos ciclos funcionarem.",
    analytics: false,
  },
  sem_autorizacao: {
    texto: "O canal não autorizou a leitura do YouTube Analytics, e a Mente depende dela para ler o desempenho. Habilite os indicadores para os próximos ciclos funcionarem.",
    analytics: true,
  },
};

const ROTULO_ANDAMENTO: Record<string, string> = {
  conversa: "Conversa em andamento",
  pedido_video: "Pedido em andamento",
};

const ROTULO_FALHA: Record<string, string> = {
  falhou: "falhou",
  orcamento_esgotado: "parou no limite de gasto",
  pausada: "foi pausada",
};

const TOM_CONFIANCA: Record<Confianca, string> = { baixa: "badge-warn", media: "badge-neutral", alta: "badge-ok" };

function situacao(estado: EstadoMente): { rotulo: string; tom: string } {
  if (!estado.ativa) return { rotulo: "Desligada", tom: "badge-neutral" };
  if (estado.pausada) return { rotulo: "Pausada", tom: "badge-warn" };
  return { rotulo: "Ativa", tom: "badge-ok" };
}

export function MenteVisaoGeral({ estado, onAbrirSessao, ultimaSessao = null, canal, onReconectado, onAbrirDecisoes }: {
  estado: EstadoMente;
  onAbrirSessao: (id: string) => void;
  /** Sessão mais recente; dela sai o aviso de conexão e a última falha. */
  ultimaSessao?: SessaoResumo | null;
  canal?: string;
  onReconectado?: () => void;
  onAbrirDecisoes?: () => void;
}) {
  const { rotulo, tom } = situacao(estado);
  const andamento = estado.sessao_em_andamento;
  const conexao = ultimaSessao?.erro_codigo ? ERRO_CONEXAO[ultimaSessao.erro_codigo] : undefined;
  const falha = !conexao && ultimaSessao && !andamento ? ROTULO_FALHA[ultimaSessao.estado] : undefined;
  const fracao = estado.limite_dia_usd > 0 ? Math.min(1, estado.custo_hoje_usd / estado.limite_dia_usd) : 0;
  const relatorio = estado.ultimo_relatorio;

  return <div className="mente-visao">
    {conexao && <section className="mente-aviso" aria-label="Conexão do canal">
      <p>{conexao.texto}</p>
      <VinculoCanal canalId={canal} analytics={conexao.analytics} onComplete={onReconectado}/>
    </section>}

    <section className="panel mente-estado" aria-label="Estado da Mente">
      <div className="mente-estado-linha">
        <span className={"badge " + tom}><span className="badge-dot" aria-hidden="true"/>{rotulo}</span>
        {andamento && <span className="mente-andamento" role="status">
          <span className="badge badge-live"><span className="badge-dot" aria-hidden="true"/>
            {ROTULO_ANDAMENTO[andamento.tipo] ?? "Ciclo em andamento"}</span>
          <button type="button" className="btn btn-sm" onClick={() => onAbrirSessao(andamento.id)}>Ver no Log</button>
        </span>}
      </div>
      <dl className="mente-fatos">
        <div><dt>Próximo ciclo</dt><dd>{!estado.ativa ? "Nenhum, a Mente está desligada"
          : estado.pausada ? "Nenhum enquanto pausada"
          : estado.proximo_ciclo ? <time dateTime={estado.proximo_ciclo}>{formatarDataHora(estado.proximo_ciclo)}</time> : "A definir"}</dd></div>
        <div><dt>Custo de hoje</dt><dd>
          <span className="mente-custo"><strong>{formatarUsd(estado.custo_hoje_usd)}</strong> de {formatarUsd(estado.limite_dia_usd)}</span>
          <span className="mente-medidor" role="meter" aria-label="Custo de hoje sobre o limite diário"
            aria-valuemin={0} aria-valuemax={estado.limite_dia_usd} aria-valuenow={estado.custo_hoje_usd}
            data-cheio={fracao >= 0.9 ? "" : undefined}>
            <span style={{ inlineSize: `${fracao * 100}%` }}/>
          </span>
        </dd></div>
        <div><dt>Modelo</dt><dd>{estado.modelo ?? "Configuração incompleta"}</dd></div>
      </dl>
      {falha && ultimaSessao && <p className="mente-falha">
        Última sessão {falha} em {formatarDataHora(ultimaSessao.terminada_em ?? ultimaSessao.iniciada_em)}
        {ultimaSessao.erro ? `: ${ultimaSessao.erro}` : "."}{" "}
        <button type="button" className="mente-link" onClick={() => onAbrirSessao(ultimaSessao.id)}>Ver no Log</button>
      </p>}
    </section>

    {canal && onAbrirDecisoes && <MenteVisaoPlano canal={canal} pendentes={estado.decisoes_pendentes ?? 0}
      uso={estado.uso_semana ?? null} onAbrirDecisoes={onAbrirDecisoes}/>}

    {!estado.ativa && !relatorio ? <section className="panel mente-relatorio mente-desligada" aria-label="Sobre a Mente">
      <h2>A Mente está desligada</h2>
      <p className="mente-resumo">
        Ligada, ela lê o canal uma vez por dia e escreve um relatório: como o canal está, o que funcionou e o que
        falhou, sempre com a evidência e o grau de confiança de cada achado.
      </p>
      <p className="mente-explica">
        Enquanto estiver desligada, ela não chama nenhum modelo e não gasta nada até ser ativada.
        Depois de ativa, o gasto fica abaixo do limite diário de {formatarUsd(estado.limite_dia_usd)}, e você pode pausá-la quando quiser.
      </p>
    </section> : <section className="panel mente-relatorio" aria-label="Último relatório">
      <div className="insight-section-header">
        <h2>Último relatório</h2>
        {relatorio && <span><time dateTime={relatorio.criado_em}>{formatarDataHora(relatorio.criado_em)}</time></span>}
      </div>
      {relatorio ? <>
        <p className="mente-resumo">{relatorio.relatorio.resumo}</p>
        {relatorio.relatorio.achados.length > 0 && <>
          <h3>Achados</h3>
          <ul className="mente-achados">
            {relatorio.relatorio.achados.map((achado, i) => <li key={i} className="mente-achado" data-confianca={achado.confianca}>
              <div className="mente-achado-cabeca">
                <h4>{achado.titulo}</h4>
                <span className="mente-achado-selos">
                  <span className={"badge " + TOM_CONFIANCA[achado.confianca]}>{rotuloConfianca(achado.confianca)}</span>
                  <small>{rotuloAmostra(achado.amostra)}</small>
                </span>
              </div>
              <p>{achado.evidencia}</p>
            </li>)}
          </ul>
        </>}
        {relatorio.relatorio.recomendacoes.length > 0 && <>
          <h3>Recomendações</h3>
          <ol className="mente-recomendacoes">
            {relatorio.relatorio.recomendacoes.map((texto, i) => <li key={i}>{texto}</li>)}
          </ol>
        </>}
        {relatorio.sessao_id && <button type="button" className="mente-link" onClick={() => onAbrirSessao(relatorio.sessao_id!)}>
          Ver como a Mente chegou a isto
        </button>}
      </> : <p className="empty-state">
        {estado.ativa && !estado.pausada ? "Nenhum relatório ainda. O primeiro sai no próximo ciclo, ou rode um ciclo agora."
          : "Nenhum relatório ainda. Retome a Mente para ela ler o canal."}
      </p>}
    </section>}
  </div>;
}
