"use client";

import Link from "next/link";
import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  formatarDataHora, formatarUsd, rotuloAmostra, rotuloConfianca,
  fontesMente, type Achado, type Confianca, type EstadoMente, type FontesMente, type SessaoResumo,
} from "../lib/mente";
import { textoPendencia } from "../lib/mente-agenda";
import { rotuloSessao } from "../lib/mente-agentes";
import {
  fontesExperimentos, ROTULO_FORMATO, type VersaoFluxo,
} from "../lib/mente-experimentos";
import {
  fontesPlano, mensagemPlano, rotuloEstadoFluxo, urlRunPlano,
  type AcaoDecisao, type Agendado, type Decisao,
} from "../lib/mente-plano";
import { hrefReferencia, ROTULO_SITUACAO } from "../lib/mente-porque";
import { GraficoBarrasOrdenadas } from "./graficos";
import { useAcoesMente } from "./mente-acoes";
import { MenteAgentes } from "./mente-agentes";
import { CartaoDecisao } from "./mente-decisao-cartao";
import { TextoMente } from "./texto-mente";
import { useReferencias } from "./use-referencias";

/** Erros de sessão que só se resolvem vinculando o canal de novo. */
const ERRO_CONEXAO: Record<string, { texto: string }> = {
  reconectar: {
    texto: "A conexão do YouTube expirou e a Mente não conseguiu ler o canal na última rodada. Reconecte o canal pelo aviso no topo da página para as próximas rodadas funcionarem.",
  },
  sem_autorizacao: {
    texto: "O canal não autorizou a leitura do YouTube Analytics, e a Mente depende dela para ler o desempenho. Reconecte o canal pelo aviso no topo da página para as próximas rodadas funcionarem.",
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
const ORDEM_CONFIANCA: Record<Confianca, number> = { alta: 0, media: 1, baixa: 2 };
const SETE_DIAS_MS = 7 * 24 * 60 * 60 * 1000;
const ACHADOS_VISIVEIS = 3;
const CARTOES_VISIVEIS = 3;
const RESUMO_LONGO = 220;

const mesmoDiaLocal = (iso: string) => new Date(iso).toDateString() === new Date().toDateString();
const razao = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1, minimumFractionDigits: 1 });

/** Alta, média, baixa; empate mantém a ordem do modelo (sort é estável). */
export function ordenarAchados(achados: Achado[]): Achado[] {
  return [...achados].sort((a, b) => ORDEM_CONFIANCA[a.confianca] - ORDEM_CONFIANCA[b.confianca]);
}

export function MenteHoje({ canal, estado, ultimaSessao = null, onAbrirSessao, onAbrirDecisoes, onAbrirExperimentos, onMudou, fontes = fontesMente }: {
  canal: string;
  estado: EstadoMente;
  /** Sessão mais recente; dela sai o aviso de conexão e a última falha. */
  ultimaSessao?: SessaoResumo | null;
  onAbrirSessao: (id: string) => void;
  onAbrirDecisoes: () => void;
  onAbrirExperimentos?: () => void;
  onMudou?: () => void;
  fontes?: FontesMente;
}) {
  const { onPorque, onPerguntar } = useAcoesMente();
  const andamento = estado.sessao_em_andamento;
  const erroConexao = ultimaSessao?.erro_codigo ? ERRO_CONEXAO[ultimaSessao.erro_codigo] : undefined;
  // Falha de conexão já resolvida (canal reconectado depois do ciclo) não vira aviso.
  const conexao = erroConexao && estado.conexao_dono !== "ok" ? erroConexao : undefined;
  // Na fila e expirada não são falha: a primeira ainda vai rodar, a segunda perdeu o dia sem erro.
  const falha = !erroConexao && ultimaSessao && !andamento ? ROTULO_FALHA[ultimaSessao.estado] : undefined;
  const pendentes = estado.decisoes_pendentes ?? 0;
  const pendenciasAgenda = estado.agenda?.pendencias ?? [];
  // Suspensa (pausada, inativa, sem agendador), a Agenda não tenta: nada de "próxima tentativa".
  const agendaSuspensa = estado.agenda?.suspensa ?? null;
  const relatorio = estado.ultimo_relatorio;
  const achados = relatorio?.relatorio.achados ?? [];
  const recomendacoes = relatorio?.relatorio.recomendacoes ?? [];
  const resumo = relatorio?.relatorio.resumo ?? "";

  const [decisoes, setDecisoes] = useState<Decisao[] | null>(null);
  const [agendados, setAgendados] = useState<Agendado[] | null>(null);
  const [versoes, setVersoes] = useState<VersaoFluxo[] | null>(null);
  const [erroDecisoes, setErroDecisoes] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  const [erroItem, setErroItem] = useState<{ id: string; texto: string } | null>(null);
  const [resumoAberto, setResumoAberto] = useState(false);
  const [todosAchados, setTodosAchados] = useState(false);

  const carregarDecisoes = useCallback(() => {
    if (pendentes === 0) { setDecisoes(null); setErroDecisoes(false); return Promise.resolve(); }
    return fontesPlano.decisoes(canal, "pendente").then(
      (l) => { setDecisoes(l.decisoes); setErroDecisoes(false); },
      () => { setDecisoes(null); setErroDecisoes(true); },
    );
  }, [canal, pendentes]);

  useEffect(() => { void carregarDecisoes(); }, [carregarDecisoes]);

  useEffect(() => {
    let montado = true;
    fontesPlano.calendario(canal).then((c) => {
      if (!montado) return;
      const agora = Date.now();
      setAgendados(c.agendados.filter((a) => {
        const quando = new Date(a.publicar_em).getTime();
        return quando >= agora && quando <= agora + SETE_DIAS_MS;
      }));
    }, () => { /* seção opcional */ });
    fontesExperimentos.listar(canal).then((e) => { if (montado) setVersoes(e.versoes); }, () => { /* seção opcional */ });
    return () => { montado = false; };
  }, [canal]);

  async function resolver(d: Decisao, acao: AcaoDecisao, motivo?: string): Promise<boolean> {
    setOcupado(true);
    setErroItem(null);
    try {
      await fontesPlano.resolver(canal, d.id, acao, motivo);
      await carregarDecisoes();
      onMudou?.();
      return true;
    } catch (e) {
      setErroItem({ id: d.id, texto: mensagemPlano(e, "Falha ao resolver a decisão") });
      await carregarDecisoes();
      return false;
    } finally {
      setOcupado(false);
    }
  }

  const textosRef = useMemo(
    () => [resumo, ...recomendacoes, ...achados.flatMap((a) => [a.evidencia, ...(a.videos ?? [])])],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [relatorio],
  );
  const referencias = useReferencias(canal, textosRef);

  const ordenados = ordenarAchados(achados);
  const visiveis = todosAchados ? ordenados : ordenados.slice(0, ACHADOS_VISIVEIS);
  const recente = estado.video_recente ?? null;
  const resumoLongo = resumo.length > RESUMO_LONGO || resumo.includes("\n");

  const placarPorFormato = (["longo", "short"] as const).map((formato) => ({
    formato,
    itens: (versoes ?? []).filter((v) => v.atual).flatMap((v) => {
      const p = v.placar.find((x) => x.formato === formato);
      return p && p.d7.razao != null ? [{
        id: `${v.fluxo_id}/${v.versao}`, rotulo: v.nome, valor: p.d7.razao,
        detalhe: `n=${p.d7.amostra ?? 0} · ${rotuloConfianca(p.confianca_maxima)}`,
      }] : [];
    }),
  })).filter((g) => g.itens.length > 0);

  const cartoes = decisoes ? decisoes.slice(0, CARTOES_VISIVEIS) : [];
  const totalPendentes = pendentes || decisoes?.length || 0;

  return <div className="mente-hoje">
    {(conexao || pendenciasAgenda.length > 0 || (pendentes > 0 && (cartoes.length > 0 || erroDecisoes))) && <section className="panel mente-precisa" aria-label="Precisa de você">
      <h2>Precisa de você</h2>
      {conexao && <section className="mente-aviso" aria-label="Conexão do canal">
        <p>{conexao.texto}</p>
      </section>}
      {pendenciasAgenda.length > 0 && <section className="mente-aviso" aria-label="Agenda de publicação">
        <ul className="mente-dec-lista">{pendenciasAgenda.map((p) => <li key={p.run_id} className="mente-dec-item">
          <Link className="mente-link" href={urlRunPlano(canal, p.run_id)}>{p.titulo ?? "Vídeo sem título"}</Link>
          <p>{textoPendencia(p, agendaSuspensa)}</p>
          {!agendaSuspensa && p.proxima_em && <small>próxima tentativa {new Date(p.proxima_em).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}</small>}
        </li>)}</ul>
      </section>}
      {erroDecisoes && cartoes.length === 0 && <p>
        Não foi possível carregar as decisões.{" "}
        <button type="button" className="btn btn-sm" onClick={onAbrirDecisoes}>Abrir Decisões e agenda</button>
      </p>}
      {cartoes.length > 0 && <>
        <ul className="mente-dec-lista">
          {cartoes.map((d) => <CartaoDecisao key={d.id} canal={canal} d={d} ocupado={ocupado} onPorque={onPorque}
            erro={erroItem?.id === d.id ? erroItem.texto : ""} onResolver={resolver}/>)}
        </ul>
        {totalPendentes > CARTOES_VISIVEIS && <button type="button" className="btn btn-sm" onClick={onAbrirDecisoes}>Ver todas ({totalPendentes})</button>}
      </>}
    </section>}

    {(andamento || falha) && <section className="mente-andamento-linha" aria-label="Sessão da Mente">
      {andamento && <span className="mente-andamento" role="status">
        <span className="badge badge-live"><span className="badge-dot" aria-hidden="true"/>
          {ROTULO_ANDAMENTO[andamento.tipo] ?? `${rotuloSessao(andamento.tipo)} em andamento`}</span>
        <button type="button" className="btn btn-sm" onClick={() => onAbrirSessao(andamento.id)}>Ver no Histórico</button>
      </span>}
      {falha && ultimaSessao && <p className="mente-falha">
        Última rodada {falha} em {formatarDataHora(ultimaSessao.terminada_em ?? ultimaSessao.iniciada_em)}
        {ultimaSessao.erro ? `: ${ultimaSessao.erro}` : "."}{" "}
        <button type="button" className="mente-link" onClick={() => onAbrirSessao(ultimaSessao.id)}>Ver no Histórico</button>
      </p>}
    </section>}

    {estado.agentes && estado.agentes.length > 0 && <MenteAgentes canal={canal} estado={estado} fontes={fontes}
      onAbrirSessao={onAbrirSessao} onMudou={onMudou ?? (() => {})}/>}

    {recente && <section className="panel mente-video-hoje" aria-label={mesmoDiaLocal(recente.criado_em) ? "Vídeo de hoje" : "Vídeo mais recente"}>
      <div className="insight-section-header">
        <h2>{mesmoDiaLocal(recente.criado_em) ? "Vídeo de hoje" : "Vídeo mais recente"}</h2>
        {!mesmoDiaLocal(recente.criado_em) && <span><time dateTime={recente.criado_em}>{formatarDataHora(recente.criado_em)}</time></span>}
      </div>
      <p className="mente-video-titulo"><strong>{recente.titulo ?? "Sem título"}</strong></p>
      <p className="mente-video-meta">
        <span className="badge" data-situacao={recente.situacao}>{ROTULO_SITUACAO[recente.situacao]}</span>
        {recente.fluxo.nome && <small>Fluxo {recente.fluxo.nome}{recente.fluxo.estado ? ` (${rotuloEstadoFluxo(recente.fluxo.estado)})` : ""}</small>}
      </p>
      <div className="mente-dec-links">
        <Link className="mente-link" href={urlRunPlano(canal, recente.run_id)}>Abrir execução</Link>
        <button type="button" className="mente-link" onClick={(e) => onPorque(recente.run_id, e.currentTarget)}>Por que este vídeo</button>
      </div>
    </section>}

    {!estado.ativa && !relatorio ? <section className="panel mente-relatorio mente-desligada" aria-label="Sobre a Mente">
      <h2>A Mente está desligada</h2>
      <p className="mente-resumo">
        Ligada, ela roda os agentes uma vez por dia e o Analista escreve um relatório: como o canal está, o que funcionou e o que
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
        <TextoMente texto={resumo} canal={canal} referencias={referencias}
          className={"mente-texto mente-resumo" + (resumoLongo && !resumoAberto ? " mente-resumo-corte" : "")}/>
        {resumoLongo && <button type="button" className="mente-link" aria-expanded={resumoAberto}
          onClick={() => setResumoAberto((a) => !a)}>{resumoAberto ? "Mostrar menos" : "Ler tudo"}</button>}
        {achados.length > 0 && <>
          <h3>Achados</h3>
          <ul className="mente-achados">
            {visiveis.map((achado, i) => <li key={`${achado.titulo}-${i}`} className="mente-achado" data-confianca={achado.confianca}>
              <div className="mente-achado-cabeca">
                <h4>{achado.titulo}</h4>
                <span className="mente-achado-selos">
                  <span className={"badge " + TOM_CONFIANCA[achado.confianca]}>{rotuloConfianca(achado.confianca)}</span>
                  <small>{rotuloAmostra(achado.amostra)}</small>
                </span>
              </div>
              {(achado.videos ?? []).length > 0 && <p className="mente-achado-videos"><small>Vídeos: {(achado.videos ?? []).map((id, k) => {
                const r = referencias.get(id);
                return <React.Fragment key={id}>{k > 0 && ", "}{r ? <a href={hrefReferencia(canal, r)} title={id}>{r.titulo}</a> : id}</React.Fragment>;
              })}</small></p>}
              <details><summary>Ver evidência</summary><TextoMente texto={achado.evidencia} canal={canal} referencias={referencias}/></details>
              {estado.ativa && <button type="button" className="mente-link"
                onClick={(e) => onPerguntar(achado.titulo, e.currentTarget)}>Perguntar sobre isto</button>}
            </li>)}
          </ul>
          {ordenados.length > ACHADOS_VISIVEIS && <button type="button" className="mente-link" onClick={() => setTodosAchados((t) => !t)}>
            {todosAchados ? `Mostrar só os ${ACHADOS_VISIVEIS} primeiros` : `Ver os ${ordenados.length} achados`}</button>}
        </>}
        {recomendacoes.length > 0 && <>
          <h3>Próximos passos</h3>
          <ol className="mente-recomendacoes">
            {recomendacoes.map((texto, i) => <li key={i}><TextoMente texto={texto} canal={canal} referencias={referencias}/></li>)}
          </ol>
        </>}
        {relatorio.sessao_id && <button type="button" className="mente-link" onClick={() => onAbrirSessao(relatorio.sessao_id!)}>
          Como a Mente chegou a isto
        </button>}
      </> : <p className="empty-state">A Mente ainda não emitiu relatório.</p>}
    </section>}

    {agendados && <section className="panel" aria-label="Próximos 7 dias">
      <h2>Próximos 7 dias</h2>
      {agendados.length ? <ul className="mente-dec-lista">{agendados.map((a) => <li key={a.run_id}>
        <Link className="mente-link" href={urlRunPlano(canal, a.run_id)}>{a.titulo ?? "Vídeo sem título"}</Link>{" "}
        <small><time dateTime={a.publicar_em}>{formatarDataHora(a.publicar_em)}</time></small></li>)}</ul>
        : <p className="empty-state">Nenhuma publicação agendada.</p>}
    </section>}

    {versoes && <section className="panel mente-placar" aria-label="Placar dos fluxos">
      <div className="insight-section-header">
        <h2>Placar dos fluxos</h2>
        {onAbrirExperimentos && <button type="button" className="mente-link" onClick={onAbrirExperimentos}>Ver em Experimentos</button>}
      </div>
      {placarPorFormato.length ? placarPorFormato.map((g) => <div key={g.formato}>
        <h3>{ROTULO_FORMATO[g.formato]}</h3>
        <GraficoBarrasOrdenadas itens={g.itens} rotulo={`Views D+7 por fluxo, ${ROTULO_FORMATO[g.formato]}`}
          unidade="a mediana" formatar={(v) => `${razao.format(v)}×`} limite={g.itens.length}/>
      </div>) : <p className="empty-state">Ainda sem vídeos com D+7 lido.</p>}
    </section>}
  </div>;
}
