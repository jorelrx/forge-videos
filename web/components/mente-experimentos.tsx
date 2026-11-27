"use client";

import React, { useCallback, useEffect, useState } from "react";
import { formatarDataHora, mensagemDeErro, rotuloConfianca } from "../lib/mente";
import {
  agruparPorFluxo, fontesExperimentos, ROTULO_ESTADO, ROTULO_FORMATO, ROTULO_ORIGEM, rotuloPct, rotuloRazao,
  urlRun, urlVideo, type BlocoPlacar, type Experimentos, type PlacarFormato, type ResultadoAtualizacao, type VersaoFluxo,
} from "../lib/mente-experimentos";

const SEM_BASE = "sem base de comparação (menos de 3 vídeos no formato)";

function Janela({ rotulo, bloco }: { rotulo: string; bloco: BlocoPlacar }) {
  const razao = rotuloRazao(bloco.razao);
  return <div className="mente-exp-janela">
    <dt>{rotulo}</dt>
    <dd>{razao ? <>
      <strong>{razao}</strong>
      <small>amostra: {bloco.amostra ?? 0}</small>
      <small>% assistido: {rotuloPct(bloco.pct_mediana)}</small>
    </> : <small>{SEM_BASE}</small>}</dd>
  </div>;
}

function Placar({ placar }: { placar: PlacarFormato }) {
  return <div className="mente-exp-placar">
    <div className="mente-exp-placar-cabeca">
      <h4>{ROTULO_FORMATO[placar.formato]}</h4>
      <span className="badge" data-confianca={placar.confianca_maxima}>{rotuloConfianca(placar.confianca_maxima)}</span>
    </div>
    <dl className="mente-exp-janelas">
      <Janela rotulo="D+7" bloco={placar.d7}/>
      <Janela rotulo="D+28" bloco={placar.d28}/>
    </dl>
  </div>;
}

function CartaoVersao({ canal, v, anterior, ocupado, onAprovar, onRebaixar }: {
  canal: string; v: VersaoFluxo; anterior: boolean; ocupado: boolean;
  onAprovar: (v: VersaoFluxo) => void; onRebaixar: (v: VersaoFluxo, motivo: string) => Promise<boolean>;
}) {
  const [rebaixando, setRebaixando] = useState(false);
  const [motivo, setMotivo] = useState("");
  const [faltaMotivo, setFaltaMotivo] = useState(false);
  const podeAprovar = v.estado === "experimental" || v.estado === "rebaixado";
  const podeRebaixar = v.estado === "experimental" || v.estado === "aprovado";

  async function confirmar(evento: React.FormEvent) {
    evento.preventDefault();
    if (!motivo.trim()) { setFaltaMotivo(true); return; }
    if (await onRebaixar(v, motivo.trim())) { setRebaixando(false); setMotivo(""); setFaltaMotivo(false); }
  }

  return <li className="mente-exp-versao" data-anterior={anterior ? "" : undefined}>
    <div className="mente-exp-cabeca">
      <div>
        <h3>{v.nome}</h3>
        <code className="mente-exp-hash">{v.versao}</code>
      </div>
      <div className="mente-achado-selos">
        <span className="badge" data-estado={v.estado}>{ROTULO_ESTADO[v.estado]}</span>
        <span className="badge">{ROTULO_ORIGEM[v.origem]}</span>
        {anterior && <small>versão anterior</small>}
      </div>
    </div>
    {v.descricao && <p className="mente-exp-descricao">{v.descricao}</p>}
    {v.origem === "mente" && <div className="mente-exp-mente">
      {v.raciocinio && <p>{v.raciocinio}</p>}
      {v.licoes.length > 0 && <small>Lições citadas: {v.licoes.join(", ")}</small>}
      {v.base_fluxo_id && <small>Fluxo base: {v.base_fluxo_id}</small>}
    </div>}
    {v.decidido_em && <small className="mente-exp-decisao">
      {v.estado === "rebaixado" ? "Rebaixado" : "Decidido"} em <time dateTime={v.decidido_em}>{formatarDataHora(v.decidido_em)}</time>
      {v.motivo ? ` — ${v.motivo}` : ""}</small>}

    {v.placar.length > 0 && <div className="mente-exp-placares">{v.placar.map((p) => <Placar key={p.formato} placar={p}/>)}</div>}

    {v.runs.length > 0 && <ul className="mente-exp-runs" aria-label="Execuções">
      {v.runs.map((r) => <li key={r.run_id}>
        <a href={urlRun(canal, r.run_id)}>{r.run_id}</a>
        <small>{ROTULO_FORMATO[r.formato]} · {r.status}</small>
        {r.video_id && <a href={urlVideo(r.video_id)} target="_blank" rel="noreferrer noopener">Vídeo</a>}
      </li>)}
    </ul>}

    {(podeAprovar || podeRebaixar) && !rebaixando && <div className="mente-exp-acoes">
      {podeAprovar && <button type="button" className="btn btn-primary btn-sm" disabled={ocupado} onClick={() => onAprovar(v)}>Aprovar</button>}
      {podeRebaixar && <button type="button" className="btn btn-sm" disabled={ocupado} onClick={() => setRebaixando(true)}>Rebaixar</button>}
    </div>}
    {rebaixando && <form className="mente-exp-rebaixar" onSubmit={(e) => void confirmar(e)}>
      <label className="field">Motivo do rebaixamento
        <input value={motivo} onChange={(e) => { setMotivo(e.target.value); setFaltaMotivo(false); }}/></label>
      {faltaMotivo && <small className="mente-exp-erro" role="status">Explique o motivo do rebaixamento.</small>}
      <div className="mente-exp-acoes">
        <button type="submit" className="btn btn-primary btn-sm" disabled={ocupado}>Confirmar rebaixamento</button>
        <button type="button" className="btn btn-sm" onClick={() => { setRebaixando(false); setMotivo(""); setFaltaMotivo(false); }}>Cancelar</button>
      </div>
    </form>}
  </li>;
}

export function MenteExperimentos({ canal }: { canal: string }) {
  const [dados, setDados] = useState<Experimentos | null>(null);
  const [erroCarga, setErroCarga] = useState("");
  const [erro, setErro] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const [resultado, setResultado] = useState<ResultadoAtualizacao | null>(null);

  const carregar = useCallback(async () => {
    try {
      setDados(await fontesExperimentos.listar(canal));
      setErroCarga("");
    } catch (e) {
      setErroCarga(mensagemDeErro(e, "Não foi possível carregar os experimentos."));
    }
  }, [canal]);

  useEffect(() => { void carregar(); }, [carregar]);

  async function agir(tarefa: () => Promise<unknown>, padrao: string): Promise<boolean> {
    setOcupado(true);
    setErro("");
    try {
      await tarefa();
      await carregar();
      return true;
    } catch (e) {
      setErro(mensagemDeErro(e, padrao));
      return false;
    } finally {
      setOcupado(false);
    }
  }

  const atualizar = () => agir(async () => setResultado(await fontesExperimentos.atualizar(canal)),
    "Não foi possível atualizar os números.");
  const aprovar = (v: VersaoFluxo) => agir(() => fontesExperimentos.aprovar(canal, v.fluxo_id, v.versao),
    "Não foi possível aprovar a versão.");
  const rebaixar = (v: VersaoFluxo, motivo: string) => agir(() => fontesExperimentos.rebaixar(canal, v.fluxo_id, v.versao, motivo),
    "Não foi possível rebaixar a versão.");

  if (!dados) {
    return erroCarga ? <div className="insight-alert" role="alert">{erroCarga}
      <button type="button" className="btn" onClick={() => void carregar()}>Tentar novamente</button></div>
      : <p className="empty-state" role="status">Carregando os experimentos…</p>;
  }

  return <div className="mente-exp">
    <div className="mente-exp-topo">
      <div>
        <button type="button" className="btn" disabled={ocupado} onClick={() => void atualizar()}>Atualizar números</button>
        {dados.atualizado_em && <small className="mente-exp-atualizado">Atualizado em{" "}
          <time dateTime={dados.atualizado_em}>{formatarDataHora(dados.atualizado_em)}</time></small>}
      </div>
      {resultado && <small role="status">{resultado.gravadas} gravadas, {resultado.pendentes} pendentes</small>}
    </div>
    {erro && <div className="insight-alert" role="alert">{erro}</div>}
    {agruparPorFluxo(dados.versoes).map((g) => <section key={g.fluxo_id} className="panel mente-exp-grupo" aria-label={`Fluxo ${g.fluxo_id}`}>
      <ul>{g.versoes.map((v, i) => <CartaoVersao key={v.versao} canal={canal} v={v} anterior={i > 0 && !v.atual}
        ocupado={ocupado} onAprovar={(x) => void aprovar(x)} onRebaixar={rebaixar}/>)}</ul>
    </section>)}
  </div>;
}
