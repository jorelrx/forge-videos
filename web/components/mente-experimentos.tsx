"use client";

import Link from "next/link";
import React, { useCallback, useEffect, useState } from "react";
import { useAcoesMente } from "./mente-acoes";
import { ApiError } from "../lib/api";
import { formatarDataHora, mensagemDeErro, rotuloConfianca } from "../lib/mente";
import {
  agruparPorFluxo, fontesExperimentos, ROTULO_ESTADO, ROTULO_FORMATO, ROTULO_ORIGEM, rotuloPct, rotuloRazao,
  urlRun, urlVideo, type BlocoPlacar, type Experimentos, type PlacarFormato, type ResultadoAtualizacao, type VersaoFluxo,
} from "../lib/mente-experimentos";

const STATUS_RUN: Record<string, string> = {
  completed: "Concluída", failed: "Falhou", running: "Em andamento", queued: "Na fila", cancelled: "Cancelada",
  preparing: "Preparando", pausing: "Pausando", paused: "Pausada", validating: "Validando", interrupted: "Interrompida",
};

/** Corpo que não é JSON (proxy, timeout) ou rede fora: mensagem legível com o código HTTP quando há. */
function mensagemFalha(erro: unknown, padrao: string): string {
  if (erro instanceof ApiError && erro.failure.code === "http_error" && /^Falha HTTP \d+$/.test(erro.failure.message)) {
    return `${padrao} (HTTP ${erro.failure.status}). Tente de novo.`;
  }
  if (!(erro instanceof ApiError)) return `${padrao}. Tente de novo.`;
  return mensagemDeErro(erro, padrao);
}

const SEM_BASE = "sem base de comparação (menos de 3 vídeos no formato)";

function Janela({ rotulo, bloco, barra }: { rotulo: string; bloco: BlocoPlacar; barra?: boolean }) {
  const razao = rotuloRazao(bloco.razao);
  const largura = bloco.razao != null ? Math.round((Math.min(Math.max(bloco.razao, 0), 3) / 3) * 100) : null;
  const amostra = bloco.amostra ?? 0;
  return <div className="mente-exp-janela">
    <dt>{rotulo}</dt>
    <dd>
      {razao ? <strong>{razao}</strong>
        : <small>{amostra > 0 ? SEM_BASE : "ainda sem medição"}</small>}
      {barra && largura != null && <span className="mente-exp-barra" aria-hidden="true"><span style={{ width: `${largura}%` }}/></span>}
      {amostra > 0 && <small>amostra: {amostra}</small>}
      {bloco.pct_mediana !== null && <small>% assistido: {rotuloPct(bloco.pct_mediana)}</small>}
    </dd>
  </div>;
}

function Placar({ placar }: { placar: PlacarFormato }) {
  return <div className="mente-exp-placar">
    <div className="mente-exp-placar-cabeca">
      <h4>{ROTULO_FORMATO[placar.formato]}</h4>
      <span className="badge" data-confianca={placar.confianca_maxima}>{rotuloConfianca(placar.confianca_maxima)}</span>
    </div>
    <dl className="mente-exp-janelas">
      <Janela rotulo="D+7" bloco={placar.d7} barra/>
      <Janela rotulo="D+28" bloco={placar.d28}/>
    </dl>
  </div>;
}

function CartaoVersao({ canal, v, anterior, ocupado, erro, onAprovar, onRebaixar }: {
  canal: string; v: VersaoFluxo; anterior: boolean; ocupado: boolean; erro: string;
  onAprovar: (v: VersaoFluxo) => void; onRebaixar: (v: VersaoFluxo, motivo: string) => Promise<boolean>;
}) {
  const { onPorque } = useAcoesMente();
  const [rebaixando, setRebaixando] = useState(false);
  const [motivo, setMotivo] = useState("");
  const [faltaMotivo, setFaltaMotivo] = useState(false);
  const alvo = `${v.nome} versão ${v.versao}`;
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

    {v.runs.length > 0 && <details className="mente-exp-execucoes">
      <summary>Ver {v.runs.length} {v.runs.length === 1 ? "execução" : "execuções"}</summary>
      <ul className="mente-exp-runs" aria-label="Execuções">
        {v.runs.map((r) => <li key={r.run_id}>
          <strong>{r.titulo ?? "Execução sem título"}</strong>
          <small>{ROTULO_FORMATO[r.formato]} · {STATUS_RUN[r.status] ?? r.status}
            {r.criado_em && <> · <time dateTime={r.criado_em}>{formatarDataHora(r.criado_em)}</time></>}</small>
          <Link href={urlRun(canal, r.run_id)}>Execução</Link>
          {r.video_id && <a href={urlVideo(r.video_id)} target="_blank" rel="noreferrer noopener">Vídeo</a>}
          {r.da_mente && <button type="button" className="mente-link" onClick={(e) => onPorque(r.run_id, e.currentTarget)}>Por que este vídeo</button>}
        </li>)}
      </ul>
    </details>}

    {(podeAprovar || podeRebaixar) && !rebaixando && <div className="mente-exp-acoes">
      {podeAprovar && <button type="button" className="btn btn-primary btn-sm" disabled={ocupado} aria-label={`Aprovar ${alvo}`} onClick={() => onAprovar(v)}>Aprovar</button>}
      {podeRebaixar && <button type="button" className="btn btn-sm" disabled={ocupado} aria-label={`Rebaixar ${alvo}`} onClick={() => setRebaixando(true)}>Rebaixar</button>}
    </div>}
    {rebaixando && <form className="mente-exp-rebaixar" onSubmit={(e) => void confirmar(e)}>
      <label className="field">Motivo do rebaixamento
        <input value={motivo} aria-invalid={faltaMotivo || undefined}
          aria-describedby={faltaMotivo ? `motivo-erro-${v.versao}` : undefined} onChange={(e) => { setMotivo(e.target.value); setFaltaMotivo(false); }}/></label>
      {faltaMotivo && <small id={`motivo-erro-${v.versao}`} className="mente-exp-erro" role="alert">Explique o motivo do rebaixamento.</small>}
      <div className="mente-exp-acoes">
        <button type="submit" className="btn btn-primary btn-sm" disabled={ocupado} aria-label={`Confirmar rebaixamento de ${alvo}`}>Confirmar rebaixamento</button>
        <button type="button" className="btn btn-sm" onClick={() => { setRebaixando(false); setMotivo(""); setFaltaMotivo(false); }}>Cancelar</button>
      </div>
    </form>}
    {erro && <div className="insight-alert" role="alert">{erro}</div>}
  </li>;
}

export function MenteExperimentos({ canal }: { canal: string }) {
  const [dados, setDados] = useState<Experimentos | null>(null);
  const [erroCarga, setErroCarga] = useState("");
  const [erro, setErro] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const [erroVersao, setErroVersao] = useState<{ chave: string; texto: string } | null>(null);
  const [atualizando, setAtualizando] = useState(false);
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

  async function agir(tarefa: () => Promise<unknown>, padrao: string, chave?: string): Promise<boolean> {
    setOcupado(true);
    setErro("");
    setErroVersao(null);
    try {
      await tarefa();
      await carregar();
      return true;
    } catch (e) {
      const texto = mensagemFalha(e, padrao);
      if (chave) { setErroVersao({ chave, texto }); await carregar(); } else setErro(texto);
      return false;
    } finally {
      setOcupado(false);
    }
  }

  const atualizar = async () => {
    setResultado(null);
    setAtualizando(true);
    try {
      await agir(async () => setResultado(await fontesExperimentos.atualizar(canal)), "Falha ao atualizar os números");
    } finally { setAtualizando(false); }
  };
  const chaveDe = (v: VersaoFluxo) => `${v.fluxo_id}/${v.versao}`;
  const aprovar = (v: VersaoFluxo) => agir(() => fontesExperimentos.aprovar(canal, v.fluxo_id, v.versao),
    "Falha ao aprovar a versão", chaveDe(v));
  const rebaixar = (v: VersaoFluxo, motivo: string) => agir(() => fontesExperimentos.rebaixar(canal, v.fluxo_id, v.versao, motivo),
    "Falha ao rebaixar a versão", chaveDe(v));

  if (!dados) {
    return erroCarga ? <div className="insight-alert" role="alert">{erroCarga}
      <button type="button" className="btn" onClick={() => void carregar()}>Tentar novamente</button></div>
      : <p className="empty-state" role="status">Carregando os experimentos…</p>;
  }

  return <div className="mente-exp">
    <div className="mente-exp-topo">
      <div>
        <button type="button" className="btn" disabled={ocupado} aria-busy={ocupado || undefined} onClick={() => void atualizar()}>{atualizando ? "Atualizando…" : "Atualizar números"}</button>
        {dados.atualizado_em && <small className="mente-exp-atualizado">Atualizado em{" "}
          <time dateTime={dados.atualizado_em}>{formatarDataHora(dados.atualizado_em)}</time></small>}
      </div>
      {resultado && <small role="status">{resultado.gravadas} gravadas, {resultado.pendentes} pendentes</small>}
      <Link href={`/canais/${encodeURIComponent(canal)}/fluxos`}>Ver análise completa</Link>
    </div>
    {erro && <div className="insight-alert" role="alert">{erro}</div>}
    {agruparPorFluxo(dados.versoes).map((g) => <section key={g.fluxo_id} className="panel mente-exp-grupo" aria-label={`Fluxo ${g.fluxo_id}`}>
      <ul>{g.versoes.map((v) => <CartaoVersao key={v.versao} canal={canal} v={v} anterior={!v.atual}
        ocupado={ocupado} erro={erroVersao?.chave === chaveDe(v) ? erroVersao.texto : ""} onAprovar={(x) => void aprovar(x)} onRebaixar={rebaixar}/>)}</ul>
    </section>)}
  </div>;
}
