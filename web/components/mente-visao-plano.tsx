"use client";

import Link from "next/link";
import React, { useEffect, useState } from "react";
import { formatarDataHora, rotuloConfianca, type UsoSemana } from "../lib/mente";
import {
  fontesExperimentos, ROTULO_FORMATO, rotuloRazao, type PlacarFormato, type VersaoFluxo,
} from "../lib/mente-experimentos";
import { fontesPlano, rotuloEstadoFluxo, urlRunPlano, type Agendado } from "../lib/mente-plano";

const SETE_DIAS_MS = 7 * 24 * 60 * 60 * 1000;
const MAXIMO_VERSOES = 3;

function Uso({ uso }: { uso: UsoSemana }) {
  return <section className="panel mente-uso" aria-label="Uso da semana">
    <h2>Uso da semana</h2>
    <dl className="mente-fatos">
      {uso.meta_dia > 0 && <div><dt>Vídeo do dia</dt><dd>{uso.geracoes_hoje} de {uso.meta_dia}</dd></div>}
      <div><dt>Vídeos longos (7 dias)</dt><dd>{uso.geracoes} de {uso.max_geracoes}</dd></div>
      <div><dt>Shorts derivados (7 dias)</dt><dd>{uso.shorts} de {uso.max_shorts}</dd></div>
      <div><dt>Publicações nos próximos 7 dias</dt><dd>{uso.publicacoes_7_dias} de {uso.max_publicacoes}</dd></div>
    </dl>
  </section>;
}

/** Só leitura: falha de rede apenas esconde a seção, nunca derruba a Visão geral. */
export function MenteVisaoPlano({ canal, pendentes, uso, onAbrirDecisoes }: {
  canal: string; pendentes: number; uso: UsoSemana | null; onAbrirDecisoes: () => void;
}) {
  const [proximos, setProximos] = useState<Agendado[] | null>(null);
  const [versoes, setVersoes] = useState<VersaoFluxo[] | null>(null);

  useEffect(() => {
    let montado = true;
    fontesPlano.calendario(canal).then((c) => {
      if (!montado) return;
      const agora = Date.now();
      setProximos(c.agendados.filter((a) => {
        const quando = new Date(a.publicar_em).getTime();
        return quando >= agora && quando <= agora + SETE_DIAS_MS;
      }));
    }).catch(() => { /* seção opcional */ });
    fontesExperimentos.listar(canal).then((e) => { if (montado) setVersoes(e.versoes); }).catch(() => { /* seção opcional */ });
    return () => { montado = false; };
  }, [canal]);

  const comPlacar = (versoes ?? []).filter((v) => v.placar.length > 0).slice(0, MAXIMO_VERSOES);

  return <>
    <section className="panel mente-precisa" aria-label="Precisa de você">
      <h2>Precisa de você</h2>
      {pendentes > 0 ? <p>
        <strong>{pendentes} {pendentes === 1 ? "decisão pendente" : "decisões pendentes"}</strong>{" "}
        <button type="button" className="btn btn-sm" onClick={onAbrirDecisoes}>Abrir Decisões</button>
      </p> : <p className="empty-state">Nada espera por você.</p>}
    </section>

    {uso && <Uso uso={uso}/>}

    <section className="panel" aria-label="Próximos 7 dias">
      <h2>Próximos 7 dias</h2>
      {proximos === null ? <p className="empty-state" role="status">Carregando…</p>
        : proximos.length ? <ul className="mente-dec-lista">{proximos.map((a) => <li key={a.run_id}>
          <Link className="mente-link" href={urlRunPlano(canal, a.run_id)}>{a.titulo ?? a.run_id}</Link>{" "}
          <small><time dateTime={a.publicar_em}>{formatarDataHora(a.publicar_em)}</time></small></li>)}</ul>
          : <p className="empty-state">Nenhuma publicação agendada.</p>}
    </section>

    {comPlacar.length > 0 && <section className="panel" aria-label="Placar dos experimentos">
      <h2>Placar dos experimentos</h2>
      <ul className="mente-dec-lista">{comPlacar.map((v) => <li key={`${v.fluxo_id}/${v.versao}`}>
        <strong>{v.nome}</strong> <code className="mente-exp-hash">{v.versao}</code>{" "}
        <span className="badge" data-estado={v.estado}>{rotuloEstadoFluxo(v.estado)}</span>
        {v.placar.map((p: PlacarFormato) => <p key={p.formato}>
          <small>{ROTULO_FORMATO[p.formato]} D+7: </small>
          {rotuloRazao(p.d7.razao) ? <strong>{rotuloRazao(p.d7.razao)}</strong> : <small>sem base</small>}{" "}
          <span className="badge" data-confianca={p.confianca_maxima}>{rotuloConfianca(p.confianca_maxima)}</span>
        </p>)}
      </li>)}</ul>
    </section>}
  </>;
}
