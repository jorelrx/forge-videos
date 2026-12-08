"use client";

import Link from "next/link";
import React, { useCallback, useEffect, useState } from "react";
import { formatarDataHora, mensagemDeErro } from "../lib/mente";
import {
  fontesAgenda, rotuloLigar, TEXTO_SUSPENSA, textoItem, textoPendencia, type Suspensa, type VisaoAgenda,
} from "../lib/mente-agenda";
import { mensagemPlano, urlRunPlano } from "../lib/mente-plano";

const SEM_TITULO = "Vídeo sem título";

const normalizar = (v: VisaoAgenda): VisaoAgenda => ({ ...v, itens: v.itens ?? [], pendencias: v.pendencias ?? [] });

export function MenteAgenda({ canal, fontes = fontesAgenda }: { canal: string; fontes?: typeof fontesAgenda }) {
  const [dados, setDados] = useState<VisaoAgenda | null>(null);
  const [erroCarga, setErroCarga] = useState("");
  const [previa, setPrevia] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  const [erro, setErro] = useState("");

  const carregar = useCallback(async () => {
    try {
      setDados(normalizar(await fontes.ler(canal)));
      setErroCarga("");
    } catch (e) {
      setErroCarga(mensagemDeErro(e, "Não foi possível carregar a Agenda de publicação."));
    }
  }, [canal, fontes]);

  useEffect(() => { void carregar(); }, [carregar]);

  async function mudar(ligada: boolean) {
    setOcupado(true);
    setErro("");
    try {
      setDados(normalizar(await fontes.ligar(canal, ligada)));
      setPrevia(false);
      // Ligada, a thread da Agenda já foi acordada: uma releitura mostra o que ela fez.
      if (ligada) void carregar();
    } catch (e) {
      setErro(mensagemPlano(e, "Não foi possível mudar a Agenda"));
    } finally {
      setOcupado(false);
    }
  }

  if (!dados) {
    return erroCarga ? <div className="insight-alert" role="alert">{erroCarga}
      <button type="button" className="btn" onClick={() => void carregar()}>Tentar novamente</button></div>
      : <p className="empty-state" role="status">Carregando a Agenda de publicação…</p>;
  }

  const comData = dados.itens.filter((i) => i.publicar_em);
  const suspensa = dados.suspensa ? TEXTO_SUSPENSA[dados.suspensa as Suspensa] ?? dados.suspensa : "";

  return <section className="panel mente-agenda-bloco" aria-label="Agenda de publicação">
    <div className="insight-section-header">
      <h2>Agenda de publicação</h2>
      <span className="badge" data-estado={dados.ligada ? "ligada" : "desligada"}>{dados.ligada ? "Ligada" : "Desligada"}</span>
    </div>
    <p><small>Publica sozinha os vídeos prontos da Mente, às {dados.hora_publicacao}h ({dados.fuso}). Só muda quando você clica.</small></p>
    {suspensa && <p role="status"><small>{suspensa}</small></p>}

    {dados.ligada ? <>
      <div className="mente-exp-acoes">
        <button type="button" className="btn btn-sm" disabled={ocupado} onClick={() => void mudar(false)}>Desligar a Agenda</button>
      </div>
      <h3>Próximos da Agenda</h3>
      {dados.itens.length ? <ul className="mente-dec-lista">{dados.itens.map((i) => <li key={i.run_id} className="mente-dec-item">
        <strong>{i.titulo ?? SEM_TITULO}</strong> <small>{textoItem(i)}</small>
      </li>)}</ul> : <p className="empty-state">Nada na fila da Agenda.</p>}
    </> : previa ? <div role="group" aria-label="Prévia da Agenda">
      {dados.itens.length ? <ul className="mente-dec-lista">{dados.itens.map((i) => <li key={i.run_id} className="mente-dec-item">
        <strong>{i.titulo ?? SEM_TITULO}</strong> <small>{textoItem(i)}</small>
      </li>)}</ul> : <p className="empty-state">Nada liberado para agendar agora.</p>}
      <div className="mente-exp-acoes">
        <button type="button" className="btn btn-primary btn-sm" disabled={ocupado} onClick={() => void mudar(true)}>
          {rotuloLigar(comData.length, dados.suspensa)}</button>
        <button type="button" className="btn btn-sm" disabled={ocupado} onClick={() => setPrevia(false)}>Voltar</button>
      </div>
    </div> : <div className="mente-exp-acoes">
      {/* A confirmação relê a prévia: com a aba aberta há horas, N e as datas mudam. */}
      <button type="button" className="btn btn-sm" disabled={ocupado}
        onClick={() => { void carregar(); setPrevia(true); setErro(""); }}>Ligar a Agenda</button>
    </div>}
    {erro && <div className="insight-alert" role="alert">{erro}</div>}

    {dados.pendencias.length > 0 && <>
      <h3>Precisam de você</h3>
      <ul className="mente-dec-lista" aria-label="Pendências da Agenda">{dados.pendencias.map((p) => <li key={p.run_id} className="mente-dec-item">
        <Link className="mente-link" href={urlRunPlano(canal, p.run_id)}>{p.titulo ?? SEM_TITULO}</Link>
        <p>{textoPendencia(p, dados.suspensa)}</p>
        {!dados.suspensa && p.proxima_em && <small>Próxima tentativa {formatarDataHora(p.proxima_em)}</small>}
      </li>)}</ul>
    </>}
  </section>;
}
