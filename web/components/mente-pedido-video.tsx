"use client";

import React, { useEffect, useRef, useState } from "react";
import { TextoMente } from "./texto-mente";
import Link from "next/link";
import { mensagemDeErro, type FontesMente, type SessaoDetalhe } from "../lib/mente";
import { urlRunPlano } from "../lib/mente-plano";
import { IconClose } from "./icons";
import { textoDaFila } from "./mente-conversa";
import { textoDoErro } from "../lib/mente-erros";

/** Sessão em andamento é relida neste intervalo. */
const INTERVALO_MS = 2000;
export const LIMITE_TEMA = 500;

interface Props {
  canal: string;
  fontes: FontesMente;
  onFechar: () => void;
  onVerNoLog: (sessaoId: string) => void;
  /** A sessão foi aberta ou terminou: a página relê o estado da Mente. */
  onMudou: () => void;
}

/** O passo `gerar_video` que deu certo, com o tema pedido e a run criada. */
function videoGerado(sessao: SessaoDetalhe): { tema: string; runId: string } | null {
  const passo = sessao.passos.find((p) => p.ferramenta === "gerar_video" && p.estado === "ok");
  const saida = passo?.saida as { run_id?: unknown } | null | undefined;
  if (!passo || typeof saida?.run_id !== "string") return null;
  const entrada = passo.entrada as { tema?: unknown } | null | undefined;
  return { tema: typeof entrada?.tema === "string" ? entrada.tema : "", runId: saida.run_id };
}

function ultimaMensagemDaMente(sessao: SessaoDetalhe): string {
  const mensagens = sessao.mensagens.filter((m) => m.papel === "mente");
  return mensagens.length ? mensagens[mensagens.length - 1].texto : "";
}

export function MentePedidoVideo({ canal, fontes, onFechar, onVerNoLog, onMudou }: Props) {
  const [tema, setTema] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState("");
  const [sessaoId, setSessaoId] = useState<string | null>(null);
  const [sessao, setSessao] = useState<SessaoDetalhe | null>(null);
  const [avisoLeitura, setAvisoLeitura] = useState("");
  const [releitura, setReleitura] = useState(0);
  const campo = useRef<HTMLTextAreaElement>(null);
  /** `onMudou` muda de identidade a cada render da página; a leitura depende só da sessão. */
  const aoMudar = useRef(onMudou);
  aoMudar.current = onMudou;

  useEffect(() => { campo.current?.focus(); }, []);

  useEffect(() => {
    if (!sessaoId) return;
    let montado = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const reler = () => { timer = setTimeout(() => setReleitura((n) => n + 1), INTERVALO_MS); };
    (async () => {
      try {
        const lido = await fontes.sessao(canal, sessaoId);
        if (!montado) return;
        setSessao(lido);
        setAvisoLeitura("");
        if (lido.estado === "em_andamento" || lido.estado === "na_fila") reler(); else aoMudar.current();
      } catch {
        if (!montado) return;
        setAvisoLeitura("Não foi possível atualizar o pedido; tentando de novo.");
        reler();
      }
    })();
    return () => { montado = false; if (timer) clearTimeout(timer); };
  }, [fontes, canal, sessaoId, releitura]);

  async function enviar() {
    if (enviando || sessaoId) return;
    setEnviando(true);
    setErro("");
    try {
      const { sessao_id } = await fontes.pedirVideo(canal, tema.trim() || null);
      setSessao(null);
      setSessaoId(sessao_id);
      aoMudar.current();
    } catch (e) {
      setErro(mensagemDeErro(e, "Não foi possível enviar o pedido."));
    } finally {
      setEnviando(false);
    }
  }

  function novoPedido() {
    setSessaoId(null);
    setSessao(null);
    setTema("");
    setErro("");
    setAvisoLeitura("");
  }

  const naFila = sessao?.estado === "na_fila";
  const emAndamento = !!sessaoId && (!sessao || sessao.estado === "em_andamento" || naFila);
  const gerado = sessao && !emAndamento ? videoGerado(sessao) : null;
  const mensagem = sessao ? ultimaMensagemDaMente(sessao) : "";

  return <section className="panel mente-pedido" aria-labelledby="mente-pedido-titulo">
    <div className="insight-section-header">
      <h2 id="mente-pedido-titulo">Pedido de vídeo</h2>
      <button type="button" className="btn btn-sm btn-icon" aria-label="Fechar pedido" onClick={onFechar}>
        <IconClose size={14}/></button>
    </div>

    {!sessaoId && <>
      <p className="mente-pedido-ajuda">
        A Mente confere no acervo se o tema se sustenta antes de gerar. Sem tema, ela escolhe pelo Board, pelas lições e pelo que funcionou no canal.
      </p>
      <label className="mente-pedido-campo">
        <span>Tema ou ideia (opcional)</span>
        <textarea ref={campo} rows={3} maxLength={LIMITE_TEMA} value={tema} onChange={(e) => setTema(e.target.value)}/>
      </label>
      <small className="mente-pedido-contagem">{tema.length}/{LIMITE_TEMA}</small>
      {erro && <div className="insight-alert" role="alert">{erro}</div>}
      <div className="mente-pedido-acoes">
        <button type="button" className="btn btn-sm" onClick={onFechar}>Cancelar</button>
        <button type="button" className="btn btn-primary btn-sm" disabled={enviando} onClick={() => void enviar()}>Enviar pedido</button>
      </div>
    </>}

    {naFila && <p className="mente-conversa-estado" role="status">{textoDaFila(sessao?.fila)}</p>}
    {emAndamento && !naFila && <p className="mente-conversa-estado" role="status">Pedido em andamento…</p>}
    {avisoLeitura && <p className="mente-falha">{avisoLeitura}</p>}

    {sessao && !emAndamento && <div className="mente-pedido-resultado" aria-live="polite">
      {gerado ? <>
        <h3>Vídeo gerado</h3>
        {gerado.tema && <p>{gerado.tema}</p>}
        <Link className="mente-link" href={urlRunPlano(canal, gerado.runId)}>Ver a run</Link>
      </> : <>
        <h3>Nenhum vídeo gerado</h3>
        {mensagem && <TextoMente texto={mensagem}/>}
        {sessao.estado === "expirada" && <p className="mente-falha">{sessao.erro_codigo ? textoDoErro(sessao.erro_codigo) : "O pedido expirou na fila."}</p>}
        {sessao.estado === "falhou" && sessao.erro_codigo && <p className="mente-falha">{textoDoErro(sessao.erro_codigo)}</p>}
        {sessao.estado === "orcamento_esgotado" && <p className="mente-falha">O limite de custo foi atingido antes do fim do pedido.</p>}
      </>}
    </div>}

    {sessaoId && <div className="mente-pedido-acoes">
      <button type="button" className="mente-link" onClick={() => onVerNoLog(sessaoId)}>Ver no Histórico</button>
      {!emAndamento && <button type="button" className="btn btn-sm" onClick={novoPedido}>Novo pedido</button>}
    </div>}
  </section>;
}
