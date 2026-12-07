"use client";

import Link from "next/link";
import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import { ApiError } from "../lib/api";
import { numeroCompacto } from "../lib/graficos";
import { ROTULO_CURTO_METRICA } from "../lib/fluxos";
import { rotuloEstadoFluxo, urlRunPlano } from "../lib/mente-plano";
import { fontesPorque, fraseTravas, ROTULO_ORIGEM_TEMA, type FontesPorque, type PorqueIndicacao, type PorqueVideo, type ResumoDemanda } from "../lib/mente-porque";
import { rotuloSessao } from "../lib/mente-agentes";
import type { TipoSessao } from "../lib/mente";
import { useReferencias } from "./use-referencias";
import { TextoMente } from "./texto-mente";
import { IconClose } from "./icons";

const ROTULO_DEMANDA = "sinais relativos, sem volume de busca";
const SEM_RACIOCINIO = "O raciocínio desta escolha não foi gravado.";

type Carga = { tipo: "carregando" } | { tipo: "erro"; naoEhDaMente: boolean } | { tipo: "ok"; dados: PorqueVideo };

const texto = (v: unknown): string => (typeof v === "string" ? v : "");
const lista = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string" && !!x.trim()) : []);

export function MentePorque({ canal, runId, fontes = fontesPorque, onFechar, onAbrirSessao }: {
  canal: string;
  runId: string;
  fontes?: FontesPorque;
  onFechar: () => void;
  onAbrirSessao: (id: string) => void;
}) {
  const [carga, setCarga] = useState<Carga>({ tipo: "carregando" });
  const [tentativa, setTentativa] = useState(0);
  const titulo = useRef<HTMLHeadingElement>(null);
  const idTitulo = useId();

  useEffect(() => { titulo.current?.focus(); }, []);
  useEffect(() => {
    const aoTeclar = (e: KeyboardEvent) => { if (e.key === "Escape") onFechar(); };
    document.addEventListener("keydown", aoTeclar);
    return () => document.removeEventListener("keydown", aoTeclar);
  }, [onFechar]);

  useEffect(() => {
    let vivo = true;
    setCarga({ tipo: "carregando" });
    Promise.resolve().then(() => fontes.porque(canal, runId)).then(
      (dados) => {
        if (!vivo) return;
        // Resposta fora do contrato (sem as listas) é falha de leitura, não tela quebrada.
        if (!dados || !Array.isArray(dados.sinais) || !Array.isArray(dados.licoes)) setCarga({ tipo: "erro", naoEhDaMente: false });
        else setCarga({ tipo: "ok", dados });
      },
      (erro) => { if (vivo) setCarga({ tipo: "erro", naoEhDaMente: erro instanceof ApiError && erro.failure.status === 404 }); },
    );
    return () => { vivo = false; };
  }, [canal, runId, fontes, tentativa]);

  const dados = carga.tipo === "ok" ? carga.dados : null;
  const textos = useMemo(() => {
    if (!dados) return [];
    const pauta = dados.pauta ?? {};
    return [dados.justificativa ?? "", ...dados.licoes.map((l) => l.texto), dados.tese?.texto ?? "",
      texto(pauta.pergunta), texto(pauta.recorte), texto(pauta.promessa)];
  }, [dados]);
  const referencias = useReferencias(canal, textos, fontes);
  const comRefs = (t: string) => <TextoMente texto={t} referencias={referencias} canal={canal}/>;

  return <aside className="panel mente-porque" role="dialog" aria-modal="false" aria-labelledby={idTitulo}>
    <div className="insight-section-header">
      <div>
        <h2 id={idTitulo} ref={titulo} tabIndex={-1}>Por que este vídeo</h2>
        {dados?.titulo && <p className="mente-porque-video">{dados.titulo}</p>}
      </div>
      <button type="button" className="btn btn-sm" onClick={onFechar}><IconClose size={14}/>Fechar</button>
    </div>

    {carga.tipo === "carregando" && <p className="empty-state" role="status">Carregando…</p>}
    {carga.tipo === "erro" && (carga.naoEhDaMente
      ? <p className="empty-state">Este vídeo não foi gerado pela Mente.</p>
      : <div className="insight-alert" role="alert">Não foi possível carregar o porquê deste vídeo.
        <button type="button" className="btn" onClick={() => setTentativa((n) => n + 1)}>Tentar novamente</button></div>)}

    {dados && <>
      <ol className="mente-porque-passos">
        <Passo titulo="1. O que a Mente leu">
          {dados.sessao?.pedido && <p className="mente-porque-pedido">Seu pedido: {dados.sessao.pedido}</p>}
          {dados.sinais.length > 0
            ? <ul className="mente-porque-etiquetas">{dados.sinais.map((s) => <li key={s}>{s}</li>)}</ul>
            : !dados.sessao?.pedido && <p className="mente-porque-vazio">Nenhum sinal gravado.</p>}
        </Passo>

        {dados.indicacao && <Passo titulo="Indicação">
          <BlocoIndicacao ind={dados.indicacao} canal={canal} comRefs={comRefs}/>
        </Passo>}

        {dados.formato === "short" && dados.short ? <Passo titulo="2. A proposta de Short">
          {dados.short.gancho && <p><strong>Gancho:</strong> {dados.short.gancho}</p>}
          {dados.short.ideia && <p><strong>Ideia:</strong> {dados.short.ideia}</p>}
          {dados.short.trecho && <blockquote>{dados.short.trecho}</blockquote>}
          {dados.short.origem_run_id && <p>Vídeo de origem: <Link href={urlRunPlano(canal, dados.short.origem_run_id)}>
            {dados.short.origem_titulo || dados.short.origem_run_id}</Link></p>}
        </Passo> : dados.justificativa == null && dados.acervo == null && dados.variedade == null
          ? <li className="mente-porque-passo"><p className="mente-porque-vazio">{SEM_RACIOCINIO}</p></li>
          : <>
            <Passo titulo="2. Por que este tema">
              {dados.justificativa ? comRefs(dados.justificativa) : <p className="mente-porque-vazio">Sem justificativa gravada.</p>}
              {dados.licoes.length > 0 && <><h4>Lições aplicadas</h4>
                <ul>{dados.licoes.map((l) => <li key={l.id}>{comRefs(l.texto)}</li>)}</ul></>}
              {dados.fluxo.nome && <p>Fluxo: {dados.fluxo.nome}{dados.fluxo.estado ? ` (${rotuloEstadoFluxo(dados.fluxo.estado)})` : ""}
                {dados.fluxo.metrica_alvo_efetiva ? ` · métrica-alvo: ${rotuloMetrica(dados.fluxo.metrica_alvo_efetiva)}` : ""}</p>}
              {dados.variedade && <div className="mente-porque-variedade">
                {dados.variedade.origem && <p>Origem: {ROTULO_ORIGEM_TEMA[dados.variedade.origem] ?? dados.variedade.origem}</p>}
                {dados.variedade.eixo && <p>Eixo: {dados.variedade.eixo}</p>}
                {dados.variedade.familia && <p>Família de assunto: {dados.variedade.familia}</p>}
                {dados.variedade.autores_principais.length > 0
                  && <p>Autores principais: {dados.variedade.autores_principais.join(", ")}</p>}
                {dados.variedade.novidade === "julgada" && <p>Novidade: julgada</p>}
                {dados.variedade.novidade === "nao_julgada" && <p>Novidade não julgada (o juiz falhou)</p>}
                {dados.variedade.novidade === "julgada" && dados.variedade.motivo
                  && <p>Motivo do juiz: {dados.variedade.motivo}</p>}
                {dados.variedade.travas && <p>Travas no momento: {fraseTravas(dados.variedade.travas)}</p>}
              </div>}
            </Passo>
            <Passo titulo="3. O acervo sustenta?">
              {dados.acervo ? <>
                {dados.acervo.aprovadas != null && dados.acervo.recebidas != null
                  && <p>{dados.acervo.aprovadas} de {dados.acervo.recebidas} passagens aprovadas, {dados.acervo.livros.length} livros</p>}
                {dados.acervo.livros.length > 0 && <ul className="mente-porque-etiquetas">{dados.acervo.livros.map((l) => <li key={l}>{l}</li>)}</ul>}
                {dados.acervo.passagens.length > 0 && <details><summary>Ver passagens</summary>
                  <ul>{dados.acervo.passagens.map((p, i) => <li key={i}>{p.path && <code>{p.path}</code>} {p.trecho}</li>)}</ul></details>}
              </> : <p className="mente-porque-vazio">Sem verificação do acervo gravada.</p>}
              {dados.demanda && <div className="mente-porque-demanda">
                <h4>Demanda ({ROTULO_DEMANDA})</h4>
                {[dados.demanda.verificacao, ...dados.demanda.pesquisas].filter((r): r is ResumoDemanda => !!r)
                  .map((r, i) => <p key={i}>{frase(r)}</p>)}
              </div>}
            </Passo>
          </>}

        {dados.formato !== "short" && <Passo titulo="4. A pauta">
          {dados.pauta ? <>
            {texto(dados.pauta.pergunta) && <div><h4>Pergunta</h4>{comRefs(texto(dados.pauta.pergunta))}</div>}
            {texto(dados.pauta.recorte) && <div><h4>Recorte</h4>{comRefs(texto(dados.pauta.recorte))}</div>}
            {texto(dados.pauta.promessa) && <div><h4>Promessa</h4>{comRefs(texto(dados.pauta.promessa))}
              <small className="mente-porque-legenda">a tese que a Mente propôs</small></div>}
            {lista(dados.pauta.blocos).length > 0 && <ol>{lista(dados.pauta.blocos).map((b, i) => <li key={i}>{b}</li>)}</ol>}
          </> : <p className="mente-porque-vazio">Pauta não gravada.</p>}
        </Passo>}

        <Passo titulo={dados.formato === "short" ? "3. A tese do roteiro" : "5. A tese do roteiro"}>
          {dados.tese ? <>
            {comRefs(dados.tese.texto)}
            <small className="mente-porque-legenda">a tese que o roteirista escreveu a partir da pauta e da pesquisa</small>
          </> : <p className="mente-porque-vazio">O plano ainda não rodou.</p>}
        </Passo>
      </ol>

      <div className="mente-porque-rodape">
        <Link className="btn" href={urlRunPlano(canal, dados.run_id)}>Abrir execução</Link>
        {dados.sessao && <button type="button" className="btn" onClick={() => onAbrirSessao(dados.sessao!.id)}>
          Ver a sessão no Histórico</button>}
      </div>
    </>}
  </aside>;
}

const dia = (iso: string | null): string => {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString("pt-BR");
};

function BlocoIndicacao({ ind, canal, comRefs }: { ind: PorqueIndicacao; canal: string; comRefs: (t: string) => React.ReactNode }) {
  // O agente gravado é o tipo da sessão que indicou: também `pedido_video` e `conversa`.
  const agente = ind.agente ? rotuloSessao(ind.agente as TipoSessao) : "a Mente";
  const origem = ROTULO_ORIGEM_TEMA[ind.origem] ?? ind.origem;
  const quem = origem === agente ? agente : `${agente} (${origem})`;
  const e = ind.evidencia;
  const d = e.dado_canal;
  const medida = d ? `${d.medida} · ${d.periodo} · n=${d.amostra}` : "";
  const n = ind.novidade;
  const semEvidencia = e.licoes.length === 0 && e.videos.length === 0 && !d && !e.ideia_board && !e.demanda && !e.pedido;
  return <>
    <p>Indicada por {quem} em {dia(ind.criada_em)}</p>
    <h4>Evidência</h4>
    {semEvidencia ? <p className="mente-porque-vazio">Sem evidência gravada.</p> : <ul>
      {e.licoes.map((l) => <li key={`l${l.id}`}>Lição: {comRefs(l.texto)}</li>)}
      {e.videos.map((v) => <li key={`v${v.video_id}`}>Vídeo estudado:{" "}
        <a href={`https://www.youtube.com/watch?v=${encodeURIComponent(v.video_id)}`} target="_blank" rel="noreferrer">{v.titulo}</a></li>)}
      {d && <li>Dado do canal:{" "}
        {d.video_id ? <Link href={`/canais/${encodeURIComponent(canal)}/videos/${encodeURIComponent(d.video_id)}`}>{d.video_titulo || d.video_id}</Link> : null}
        {d.video_id ? " " : ""}({medida})</li>}
      {e.ideia_board && <li>Ideia do Board: {e.ideia_board}</li>}
      {e.pedido && <li>Pedido: {comRefs(e.pedido)}</li>}
      {e.demanda && <li>Demanda hoje: {e.demanda.total_sugestoes == null ? "sem total gravado"
        : `${e.demanda.total_sugestoes} ${e.demanda.total_sugestoes === 1 ? "sugestão" : "sugestões"} do YouTube`}</li>}
    </ul>}
    {ind.verificada_em && <p>Verificada em {dia(ind.verificada_em)}
      {ind.livros.length > 0 ? `: ${ind.livros.join(", ")}` : ""}
      {ind.autores_principais.length > 0 ? ` · autores principais: ${ind.autores_principais.join(", ")}` : ""}</p>}
    {n.julgada ? <p>Juiz: julgada{ind.familia ? ` · família ${ind.familia}` : ""}{n.julgada_em ? ` · ${dia(n.julgada_em)}` : ""}
      {n.motivo ? ` · ${n.motivo}` : ""}</p> : <p>Indicação não julgada: o juiz falhou</p>}
  </>;
}

const rotuloMetrica = (m: string): string => (ROTULO_CURTO_METRICA as Record<string, string>)[m] ?? m;

/** Uma frase por termo; parte sem valor fica de fora. */
function frase(r: ResumoDemanda): string {
  const partes: string[] = [];
  if (r.total_sugestoes != null) {
    partes.push(r.total_sugestoes === 0 ? "nenhuma sugestão do YouTube"
      : `${r.total_sugestoes} ${r.total_sugestoes === 1 ? "sugestão" : "sugestões"} do YouTube`);
  }
  if (r.interrogativas.length > 0) partes.push(`perguntas: ${r.interrogativas.map((q) => `"${q}"`).join(", ")}`);
  if (r.mediana_views != null) {
    const n = r.videos_concorrentes;
    partes.push(`concorrência: mediana de ${numeroCompacto(r.mediana_views)} views${n != null ? ` em ${n} vídeos` : ""}`);
  }
  return `"${r.termo}": ${partes.join("; ") || "sem sinais gravados"}`;
}

function Passo({ titulo, children }: { titulo: string; children: React.ReactNode }) {
  return <li className="mente-porque-passo"><h3>{titulo}</h3>{children}</li>;
}
