"use client";

import Link from "next/link";
import React, { useState } from "react";
import { formatarDataHora, rotuloConfianca } from "../lib/mente";
import { ROTULO_FORMATO, rotuloPct, rotuloRazao } from "../lib/mente-experimentos";
import {
  ROTULO_ESTADO_DECISAO, ROTULO_TIPO, rotuloEstadoFluxo, urlRunPlano,
  type AcaoDecisao, type BlocoCompacto, type Decisao, type PlacarCompacto,
} from "../lib/mente-plano";

function Janela({ rotulo, bloco }: { rotulo: string; bloco: BlocoCompacto }) {
  // Decisão nova guarda o placar compacto (sem `pct_mediana` no D+28); a antiga tem o dicionário cheio.
  const razao = bloco.razao != null ? rotuloRazao(bloco.razao) : null;
  const amostra = bloco.amostra ?? 0;
  return <div className="mente-exp-janela">
    <dt>{rotulo}</dt>
    <dd>
      {razao ? <strong>{razao}</strong> : <small>{amostra > 0 ? "sem base de comparação" : "ainda sem medição"}</small>}
      {amostra > 0 && <small>amostra: {amostra}</small>}
      {bloco.pct_mediana != null && <small>% assistido: {rotuloPct(bloco.pct_mediana)}</small>}
    </dd>
  </div>;
}

function Placar({ placar }: { placar: PlacarCompacto }) {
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

export function CartaoDecisao({ canal, d, ocupado, erro, onResolver, onPorque }: {
  canal: string; d: Decisao; ocupado: boolean; erro: string;
  onResolver: (d: Decisao, acao: AcaoDecisao, motivo?: string) => Promise<boolean>;
  onPorque?: (runId: string, origem: HTMLElement | null) => void;
}) {
  const [recusando, setRecusando] = useState(false);
  const [motivo, setMotivo] = useState("");
  const [faltaMotivo, setFaltaMotivo] = useState(false);
  const pendente = d.estado === "pendente";
  const estadoFluxo = d.detalhe.estado_fluxo;

  async function confirmar(evento: React.FormEvent) {
    evento.preventDefault();
    if (!motivo.trim()) { setFaltaMotivo(true); return; }
    if (await onResolver(d, "recusar", motivo.trim())) { setRecusando(false); setMotivo(""); }
  }

  return <li className="mente-dec-item" data-tipo={d.tipo} data-estado={d.estado}>
    <div className="mente-exp-cabeca">
      <div>
        <h3>{d.titulo}</h3>
        <small>{ROTULO_TIPO[d.tipo]} · <time dateTime={d.criada_em}>{formatarDataHora(d.criada_em)}</time></small>
      </div>
      <div className="mente-achado-selos">
        {!pendente && <span className="badge" data-estado-decisao={d.estado}>{ROTULO_ESTADO_DECISAO[d.estado]}</span>}
        {estadoFluxo && <span className="badge" data-estado={estadoFluxo}>{rotuloEstadoFluxo(estadoFluxo)}</span>}
      </div>
    </div>
    {d.fluxo_id && <p className="mente-dec-fluxo">
      <span>Fluxo {d.fluxo_id}</span>{d.versao && <> · versão <code className="mente-exp-hash">{d.versao}</code></>}
    </p>}
    {d.detalhe.argumento && <p className="mente-exp-descricao">{d.detalhe.argumento}</p>}
    {d.tipo === "promocao" && d.detalhe.placar && d.detalhe.placar.length > 0 && <div className="mente-exp-placares">
      {d.detalhe.placar.map((p) => <Placar key={p.formato} placar={p}/>)}
    </div>}
    {d.tipo === "run_reprovada" && <p className="mente-dec-aviso">A execução não passou nos gates e não será publicada.</p>}
    {d.run_id && <div className="mente-dec-links">
      <Link className="mente-link" href={urlRunPlano(canal, d.run_id)}>Ver a execução</Link>
      {onPorque && d.tipo !== "promocao" && <button type="button" className="mente-link"
        onClick={(e) => onPorque(d.run_id!, e.currentTarget)}>Por que este vídeo</button>}
    </div>}
    {!pendente && <small className="mente-exp-decisao">
      {d.decidido_por ? `Por ${d.decidido_por_nome ?? d.decidido_por}` : "Sem registro de quem decidiu"}
      {d.decidido_em && <> em <time dateTime={d.decidido_em}>{formatarDataHora(d.decidido_em)}</time></>}
      {d.motivo ? ` — ${d.motivo}` : ""}</small>}

    {pendente && !recusando && <div className="mente-exp-acoes">
      {d.tipo === "run_reprovada"
        ? <button type="button" className="btn btn-sm" disabled={ocupado} aria-label={`Dispensar ${d.titulo}`}
          onClick={() => void onResolver(d, "dispensar")}>Dispensar</button>
        : <>
          <button type="button" className="btn btn-primary btn-sm" disabled={ocupado} aria-label={`Aprovar ${d.titulo}`}
            onClick={() => void onResolver(d, "aprovar")}>Aprovar</button>
          <button type="button" className="btn btn-sm" disabled={ocupado} aria-label={`Recusar ${d.titulo}`}
            onClick={() => setRecusando(true)}>Recusar</button>
        </>}
    </div>}
    {pendente && recusando && <form className="mente-exp-rebaixar" onSubmit={(e) => void confirmar(e)}>
      <label className="field">Motivo da recusa
        <input value={motivo} aria-invalid={faltaMotivo || undefined} aria-describedby={faltaMotivo ? `motivo-erro-${d.id}` : undefined}
          onChange={(e) => { setMotivo(e.target.value); setFaltaMotivo(false); }}/></label>
      {faltaMotivo && <small id={`motivo-erro-${d.id}`} className="mente-exp-erro" role="alert">Explique o motivo da recusa.</small>}
      <div className="mente-exp-acoes">
        <button type="submit" className="btn btn-primary btn-sm" disabled={ocupado} aria-label={`Confirmar recusa de ${d.titulo}`}>Confirmar recusa</button>
        <button type="button" className="btn btn-sm" onClick={() => { setRecusando(false); setMotivo(""); setFaltaMotivo(false); }}>Cancelar</button>
      </div>
    </form>}
    {erro && <div className="insight-alert" role="alert">{erro}</div>}
  </li>;
}
