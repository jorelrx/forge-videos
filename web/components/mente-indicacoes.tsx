"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { formatarDataHora, mensagemDeErro } from "../lib/mente";
import {
  fontesIndicacoes, ROTULO_ESTADO_INDICACAO, rotuloMotivo, rotuloTrava, urlVideoDoCanal,
  type EstadoIndicacao, type FontesIndicacoes, type Indicacao,
} from "../lib/mente-indicacoes";
import { ROTULO_ORIGEM_TEMA } from "../lib/mente-porque";
import { urlRunPlano } from "../lib/mente-plano";

type Filtro = EstadoIndicacao | "todas";
const FILTROS: Filtro[] = ["aberta", "todas", "usada", "reprovada", "descartada", "vencida"];
const rotuloFiltro = (f: Filtro) => (f === "aberta" ? "Abertas" : f === "todas" ? "Todas" : ROTULO_ESTADO_INDICACAO[f]);

function Evidencia({ canal, i }: { canal: string; i: Indicacao }) {
  const e = i.evidencia;
  const itens: React.ReactNode[] = [];
  e.licoes.forEach((l) => itens.push(<li key={"l" + l.id}>Lição: {l.texto}</li>));
  e.videos.forEach((v) => itens.push(<li key={"v" + v.video_id}>Vídeo estudado:{" "}
    <a href={`https://www.youtube.com/watch?v=${encodeURIComponent(v.video_id)}`}
      target="_blank" rel="noreferrer noopener">{v.titulo}</a></li>));
  if (e.dado_canal) {
    const d = e.dado_canal;
    const alvo = d.video_id ? <> <a href={urlVideoDoCanal(canal, d.video_id)}>{d.video_titulo ?? d.video_id}</a></> : null;
    itens.push(<li key="d">Dado do canal: {d.medida} ({d.periodo}, amostra {d.amostra}){d.valor ? ` ${d.valor}` : ""}{alvo}</li>);
  }
  if (e.ideia_board) itens.push(<li key="b">Ideia do Board: {e.ideia_board}</li>);
  if (e.demanda) itens.push(<li key="dm">Demanda: {e.demanda.total_sugestoes ?? 0} sugestões</li>);
  if (e.pedido) itens.push(<li key="p">Pedido: {e.pedido}</li>);
  if (itens.length === 0) return null;
  return <ul className="mente-indicacao-evidencia" aria-label="Evidência">{itens}</ul>;
}

function Item({ canal, i, ocupado, aoDescartar }: {
  canal: string; i: Indicacao; ocupado: boolean; aoDescartar: (id: string, motivo: string) => Promise<boolean>;
}) {
  const [confirmando, setConfirmando] = useState(false);
  const [motivo, setMotivo] = useState("");
  // O mesmo assunto vem antes de `julgada`: a reprovada por tema_parecido também foi julgada.
  const mesmoAssunto = i.novidade.mesmo_assunto || i.motivo_codigo === "tema_parecido";
  const juiz = mesmoAssunto
    ? (i.novidade.mesmo_assunto_de_titulo ? `Mesmo assunto de ${i.novidade.mesmo_assunto_de_titulo}`
      : "Mesmo assunto de um vídeo do canal")
    : i.novidade.julgada ? `Assunto novo${i.novidade.motivo ? `: ${i.novidade.motivo}` : ""}` : "Novidade não julgada";
  const nome = i.titulo || i.tema;
  return <li className="mente-indicacao">
    <div className="mente-estudos-canal-cabeca">
      <strong>{i.tema}</strong>
      <span className="badge">{ROTULO_ESTADO_INDICACAO[i.estado]}</span>
      <span className="badge badge-neutral">{ROTULO_ORIGEM_TEMA[i.origem] ?? i.origem}</span>
    </div>
    {i.titulo && i.titulo !== i.tema && <p>{i.titulo}</p>}
    <dl className="mente-fatos">
      {i.eixo && <div><dt>Eixo</dt><dd>{i.eixo}</dd></div>}
      {i.familia && <div><dt>Família</dt><dd>{i.familia}</dd></div>}
      {i.autores_principais.length > 0 && <div><dt>Autores</dt><dd>{i.autores_principais.join(", ")}</dd></div>}
      {i.livros.length > 0 && <div><dt>Livros</dt><dd>{i.livros.filter(Boolean).join(", ")}</dd></div>}
      <div><dt>Juiz</dt><dd>{juiz}</dd></div>
      <div><dt>Criada</dt><dd>{formatarDataHora(i.criada_em)}</dd></div>
    </dl>
    <Evidencia canal={canal} i={i}/>
    {i.estado === "aberta" && i.trava && <p className="badge badge-warn">{rotuloTrava(i.trava.codigo)}</p>}
    {i.estado === "aberta" && i.pedido_em_andamento && <p className="badge badge-neutral">Pedido em andamento</p>}
    {i.estado !== "aberta" && i.motivo_codigo && <p>{rotuloMotivo(i.motivo_codigo)}{i.motivo ? ` — ${i.motivo}` : ""}</p>}
    {i.estado === "descartada" && !i.motivo_codigo && i.motivo && <p>{i.motivo}</p>}
    {i.estado === "usada" && i.run && <a href={urlRunPlano(canal, i.run.id)}>Abrir execução{i.run.titulo ? `: ${i.run.titulo}` : ""}</a>}
    {i.estado === "aberta" && !i.pedido_em_andamento && (confirmando
      ? <div className="mente-indicacao-confirma">
        <label>Motivo (opcional)
          <input type="text" className="input" value={motivo} maxLength={500} onChange={(e) => setMotivo(e.target.value)}/></label>
        <button type="button" className="btn btn-sm" disabled={ocupado}
          onClick={() => void aoDescartar(i.id, motivo.trim()).then((ok) => { if (ok) setConfirmando(false); })}>Confirmar descarte</button>
        <button type="button" className="btn btn-sm" onClick={() => { setConfirmando(false); setMotivo(""); }}>Cancelar</button>
      </div>
      : <button type="button" className="btn btn-sm" aria-label={`Descartar ${nome}`}
        onClick={() => setConfirmando(true)}>Descartar</button>)}
  </li>;
}

export function MenteIndicacoes({ canal, fontes = fontesIndicacoes }: { canal: string; fontes?: FontesIndicacoes }) {
  const [filtro, setFiltro] = useState<Filtro>("aberta");
  const [lista, setLista] = useState<Indicacao[] | null>(null);
  const [erro, setErro] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const pedido = useRef(0);

  const carregar = useCallback(async (f: Filtro) => {
    const meu = ++pedido.current;
    try {
      const r = await fontes.listar(canal, f === "todas" ? undefined : f);
      if (meu !== pedido.current) return;
      setLista(r.indicacoes);
      setErro("");
    } catch (e) {
      if (meu !== pedido.current) return;
      setLista((atual) => atual ?? []);
      setErro(mensagemDeErro(e, "Não foi possível carregar as pautas indicadas."));
    }
  }, [canal, fontes]);

  useEffect(() => { setLista(null); void carregar(filtro); }, [carregar, filtro]);

  async function descartar(id: string, motivo: string): Promise<boolean> {
    setOcupado(true);
    try {
      await fontes.descartar(canal, id, motivo || undefined);
      setErro("");
      await carregar(filtro);
      return true;
    } catch (e) {
      setErro(mensagemDeErro(e, "Não foi possível descartar a pauta."));
      return false;
    } finally {
      setOcupado(false);
    }
  }

  return <section className="panel mente-indicacoes" aria-label="Pautas indicadas">
    <label>Estado
      <select value={filtro} onChange={(e) => setFiltro(e.target.value as Filtro)}>
        {FILTROS.map((f) => <option key={f} value={f}>{rotuloFiltro(f)}</option>)}
      </select></label>
    {erro && <div className="insight-alert" role="alert">{erro}</div>}
    {lista === null ? <p className="empty-state" role="status">Carregando…</p>
      : lista.length === 0 ? <p className="empty-state">Nenhuma pauta indicada neste estado.</p>
        : <ul>{lista.map((i) => <Item key={i.id} canal={canal} i={i} ocupado={ocupado} aoDescartar={descartar}/>)}</ul>}
  </section>;
}
