"use client";

import React, { useCallback, useEffect, useState } from "react";
import { mensagemDeErro } from "../lib/mente";
import { fontesPlano, mensagemPlano, type AcaoDecisao, type Decisao, type ListaDecisoes } from "../lib/mente-plano";
import { useAcoesMente } from "./mente-acoes";
import { MenteAgenda } from "./mente-agenda";
import { MenteCalendario } from "./mente-calendario";
import { CartaoDecisao } from "./mente-decisao-cartao";

export function MenteDecisoes({ canal, onMudou }: { canal: string; onMudou?: () => void }) {
  const { onPorque } = useAcoesMente();
  const [dados, setDados] = useState<ListaDecisoes | null>(null);
  const [erroCarga, setErroCarga] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const [erroItem, setErroItem] = useState<{ id: string; texto: string } | null>(null);

  const carregar = useCallback(async () => {
    try {
      setDados(await fontesPlano.decisoes(canal));
      setErroCarga("");
    } catch (e) {
      setErroCarga(mensagemDeErro(e, "Não foi possível carregar as decisões."));
    }
  }, [canal]);

  useEffect(() => { void carregar(); }, [carregar]);

  async function resolver(d: Decisao, acao: AcaoDecisao, motivo?: string): Promise<boolean> {
    setOcupado(true);
    setErroItem(null);
    try {
      await fontesPlano.resolver(canal, d.id, acao, motivo);
      await carregar();
      onMudou?.();
      return true;
    } catch (e) {
      setErroItem({ id: d.id, texto: mensagemPlano(e, "Falha ao resolver a decisão") });
      await carregar();
      return false;
    } finally {
      setOcupado(false);
    }
  }

  const pendentes = dados?.decisoes.filter((d) => d.estado === "pendente") ?? [];
  const resolvidas = dados?.decisoes.filter((d) => d.estado !== "pendente") ?? [];
  const item = (d: Decisao) => <CartaoDecisao key={d.id} canal={canal} d={d} ocupado={ocupado}
    erro={erroItem?.id === d.id ? erroItem.texto : ""} onResolver={resolver} onPorque={onPorque}/>;

  return <div className="mente-dec">
    {!dados ? (erroCarga ? <div className="insight-alert" role="alert">{erroCarga}
      <button type="button" className="btn" onClick={() => void carregar()}>Tentar novamente</button></div>
      : <p className="empty-state" role="status">Carregando as decisões…</p>)
      : <section className="panel" aria-label="Pendentes">
        <div className="insight-section-header"><h2>Pendentes</h2><span>{pendentes.length}</span></div>
        {pendentes.length ? <ul className="mente-dec-lista">{pendentes.map(item)}</ul>
          : <p className="empty-state">Nenhuma decisão pendente.</p>}
      </section>}
    <section id="mente-agenda" className="mente-agenda" aria-label="Agenda">
      <div className="insight-section-header"><h2>Agenda</h2></div>
      <MenteAgenda canal={canal}/>
      <MenteCalendario canal={canal}/>
    </section>
    {resolvidas.length > 0 && <section className="panel" aria-label="Resolvidas">
      <details className="mente-resolvidas">
        <summary>Resolvidas ({resolvidas.length})</summary>
        <ul className="mente-dec-lista">{resolvidas.map(item)}</ul>
      </details>
    </section>}
  </div>;
}
