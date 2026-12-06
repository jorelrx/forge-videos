"use client";

import Link from "next/link";
import React, { useCallback, useEffect, useState } from "react";
import { formatarDataHora, mensagemDeErro } from "../lib/mente";
import { ROTULO_FORMATO } from "../lib/mente-experimentos";
import {
  fontesPlano, mensagemPlano, rotuloEstadoFluxo, urlRunPlano, type Calendario, type FluxoDaRun,
} from "../lib/mente-plano";
import type { FormatoVideo } from "../lib/mente-estudos";
import { useAcoesMente } from "./mente-acoes";

const SEM_TITULO = "Vídeo sem título";

const STATUS_RUN: Record<string, string> = {
  running: "Em andamento", queued: "Na fila", preparing: "Preparando", pausing: "Pausando", paused: "Pausada", validating: "Validando",
};

function Fluxo({ fluxo }: { fluxo: FluxoDaRun }) {
  if (!fluxo.id) return <span>Fluxo desconhecido</span>;
  return <span>Fluxo {fluxo.nome ?? fluxo.id}
    {fluxo.estado && <> <span className="badge" data-estado={fluxo.estado}>{rotuloEstadoFluxo(fluxo.estado)}</span></>}</span>;
}

const Formato = ({ formato }: { formato: FormatoVideo | null }) => (formato ? <span className="badge">{ROTULO_FORMATO[formato]}</span> : null);

function Porque({ runId }: { runId: string }) {
  const { onPorque } = useAcoesMente();
  return <button type="button" className="mente-link" onClick={(e) => onPorque(runId, e.currentTarget)}>Por que este vídeo</button>;
}

export function MenteCalendario({ canal }: { canal: string }) {
  const [dados, setDados] = useState<Calendario | null>(null);
  const [erroCarga, setErroCarga] = useState("");
  const [confirmando, setConfirmando] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [erroItem, setErroItem] = useState<{ id: string; texto: string } | null>(null);

  const carregar = useCallback(async () => {
    try {
      setDados(await fontesPlano.calendario(canal));
      setErroCarga("");
    } catch (e) {
      setErroCarga(mensagemDeErro(e, "Não foi possível carregar o calendário."));
    }
  }, [canal]);

  useEffect(() => { void carregar(); }, [carregar]);

  async function cancelar(runId: string) {
    setOcupado(true);
    setErroItem(null);
    try {
      await fontesPlano.cancelar(canal, runId);
      setConfirmando(null);
      await carregar();
    } catch (e) {
      setErroItem({ id: runId, texto: mensagemPlano(e, "Falha ao cancelar o agendamento") });
    } finally {
      setOcupado(false);
    }
  }

  if (!dados) {
    return erroCarga ? <div className="insight-alert" role="alert">{erroCarga}
      <button type="button" className="btn" onClick={() => void carregar()}>Tentar novamente</button></div>
      : <p className="empty-state" role="status">Carregando o calendário…</p>;
  }

  return <div className="mente-cal">
    <section className="panel" aria-label="Agendados">
      <div className="insight-section-header"><h2>Agendados</h2><span>{dados.agendados.length}</span></div>
      {dados.agendados.length ? <ul className="mente-dec-lista">{dados.agendados.map((a) => <li key={a.run_id} className="mente-dec-item">
        <div className="mente-exp-cabeca">
          <div>
            <h3>{a.titulo ?? SEM_TITULO}</h3>
            <small><time dateTime={a.publicar_em}>{formatarDataHora(a.publicar_em)}</time></small>
          </div>
          <div className="mente-achado-selos">
            <Formato formato={a.formato}/>
            <span className="badge badge-neutral">{a.origem === "mente" ? "pela Mente" : "pelo criador"}</span>
          </div>
        </div>
        <p className="mente-dec-fluxo"><Fluxo fluxo={a.fluxo}/></p>
        <div className="mente-dec-links"><Link className="mente-link" href={urlRunPlano(canal, a.run_id)}>Ver a execução</Link>
          {a.origem === "mente" && <Porque runId={a.run_id}/>}</div>
        {a.pode_cancelar && (confirmando === a.run_id
          ? <div className="mente-exp-acoes" role="group" aria-label={`Confirmar cancelamento de ${a.titulo ?? SEM_TITULO}`}>
            <small>O vídeo volta a privado e perde a data de publicação. A Mente não o reagenda.</small>
            <button type="button" className="btn btn-primary btn-sm" disabled={ocupado} onClick={() => void cancelar(a.run_id)}>
              Confirmar cancelamento</button>
            <button type="button" className="btn btn-sm" disabled={ocupado} onClick={() => setConfirmando(null)}>Voltar</button>
          </div>
          : <div className="mente-exp-acoes">
            <button type="button" className="btn btn-sm" disabled={ocupado} aria-label={`Cancelar agendamento de ${a.titulo ?? SEM_TITULO}`}
              onClick={() => { setConfirmando(a.run_id); setErroItem(null); }}>Cancelar agendamento</button>
          </div>)}
        {erroItem?.id === a.run_id && <div className="insight-alert" role="alert">{erroItem.texto}</div>}
      </li>)}</ul> : <p className="empty-state">Nenhum vídeo agendado.</p>}
    </section>

    <section className="panel" aria-label="Em produção">
      <div className="insight-section-header"><h2>Em produção</h2><span>{dados.em_producao.length}</span></div>
      {dados.em_producao.length ? <ul className="mente-dec-lista">{dados.em_producao.map((p) => <li key={p.run_id} className="mente-dec-item">
        <div className="mente-exp-cabeca">
          <h3>{p.titulo}</h3>
          <div className="mente-achado-selos"><Formato formato={p.formato}/><span className="badge">{STATUS_RUN[p.status] ?? p.status}</span></div>
        </div>
        <p className="mente-dec-fluxo"><Fluxo fluxo={p.fluxo}/></p>
        <div className="mente-dec-links"><Link className="mente-link" href={urlRunPlano(canal, p.run_id)}>Ver a execução</Link>
          <Porque runId={p.run_id}/></div>
      </li>)}</ul> : <p className="empty-state">Nada em produção pela Mente.</p>}
    </section>

    <section className="panel" aria-label="Prontos">
      <div className="insight-section-header"><h2>Prontos</h2><span>{dados.prontos.length}</span></div>
      {dados.prontos.length ? <ul className="mente-dec-lista">{dados.prontos.map((p) => <li key={p.run_id} className="mente-dec-item">
        <div className="mente-exp-cabeca">
          <h3>{p.titulo}</h3>
          <div className="mente-achado-selos"><Formato formato={p.formato}/></div>
        </div>
        <p className="mente-dec-fluxo"><Fluxo fluxo={p.fluxo}/></p>
        {p.decisao && <small>Decisão: {p.decisao.estado === "pendente" ? "aguardando você" : p.decisao.estado === "aprovada" ? "aprovada" : p.decisao.estado === "recusada" ? "recusada" : "dispensada"}</small>}
        <div className="mente-dec-links"><Link className="mente-link" href={urlRunPlano(canal, p.run_id)}>Ver a execução</Link>
          <Porque runId={p.run_id}/></div>
      </li>)}</ul> : <p className="empty-state">Nenhum vídeo pronto aguardando publicação.</p>}
    </section>
  </div>;
}
