"use client";

import React, { useEffect, useRef, useState } from "react";
import { TextoMente } from "./texto-mente";
import { mensagemDeErro, type FontesMente, type SessaoDetalhe } from "../lib/mente";
import { IconClose } from "./icons";
import { textoDoErro } from "../lib/mente-erros";
import { rotuloSessao } from "../lib/mente-agentes";

/** Sessão em andamento é relida neste intervalo. */
const INTERVALO_MS = 2000;
const LIMITE = 4000;

interface Props {
  canal: string;
  fontes: FontesMente;
  aberto: boolean;
  onFechar: () => void;
  onVerNoLog: (sessaoId: string) => void;
  /** Texto sugerido por outra parte da página; cada `n` novo preenche a caixa e põe o foco nela, sem enviar. */
  rascunho?: { texto: string; n: number } | null;
}

/** "Na fila, atrás de Produtor": o lugar da sessão enquanto ela espera; sem `rodando`, ainda sem posição. */
export function textoDaFila(fila: SessaoDetalhe["fila"]): string {
  return fila?.rodando ? `Na fila, atrás de ${rotuloSessao(fila.rodando.tipo)}` : "Na fila, começando…";
}

export function MenteConversa({ canal, fontes, aberto, onFechar, onVerNoLog, rascunho = null }: Props) {
  const [sessaoId, setSessaoId] = useState<string | null>(null);
  const [sessao, setSessao] = useState<SessaoDetalhe | null>(null);
  const [texto, setTexto] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState("");
  const [avisoLeitura, setAvisoLeitura] = useState("");
  const [releitura, setReleitura] = useState(0);
  const campo = useRef<HTMLTextAreaElement>(null);
  /** Cada leitura toma um número; resposta atrasada de outra sessão ou de antes de "Nova conversa" é descartada. */
  const pedido = useRef(0);
  /** A sessão já foi lida como terminada: uma falha de leitura não precisa mais de nova tentativa. */
  const terminada = useRef(false);

  useEffect(() => { if (aberto) campo.current?.focus(); }, [aberto]);

  const rascunhoAplicado = useRef(0);
  useEffect(() => {
    if (!aberto || !rascunho || rascunho.n === rascunhoAplicado.current) return;
    rascunhoAplicado.current = rascunho.n;
    setTexto(rascunho.texto);
    campo.current?.focus();
  }, [aberto, rascunho]);

  useEffect(() => {
    if (!aberto || !sessaoId) return;
    const meu = ++pedido.current;
    let montado = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const reler = () => { timer = setTimeout(() => setReleitura((n) => n + 1), INTERVALO_MS); };
    (async () => {
      try {
        const lido = await fontes.sessao(canal, sessaoId);
        if (!montado || meu !== pedido.current) return;
        setSessao(lido);
        setAvisoLeitura("");
        terminada.current = lido.estado !== "em_andamento" && lido.estado !== "na_fila";
        if (!terminada.current) reler();
      } catch {
        if (!montado || meu !== pedido.current) return;
        setAvisoLeitura("Não foi possível atualizar a conversa; tentando de novo.");
        reler();
      }
    })();
    return () => { montado = false; if (timer) clearTimeout(timer); };
  }, [fontes, canal, aberto, sessaoId, releitura]);

  useEffect(() => {
    if (!aberto) return;
    const aoTeclar = (evento: KeyboardEvent) => { if (evento.key === "Escape") onFechar(); };
    document.addEventListener("keydown", aoTeclar);
    return () => document.removeEventListener("keydown", aoTeclar);
  }, [aberto, onFechar]);

  if (!aberto) return null;

  const naFila = sessao?.estado === "na_fila";
  const emAndamento = !!sessaoId && (!sessao || sessao.estado === "em_andamento" || naFila);
  const vazio = texto.trim().length === 0;
  const longo = texto.length > LIMITE;
  const bloqueado = enviando || emAndamento || vazio || longo;

  async function enviar() {
    if (bloqueado) return;
    const pergunta = texto.trim();
    setEnviando(true);
    setErro("");
    try {
      const { sessao_id } = await fontes.perguntar(canal, pergunta, sessaoId ?? undefined);
      terminada.current = false;
      setTexto("");
      if (sessao_id === sessaoId) {
        setSessao((atual) => atual && { ...atual, estado: "em_andamento" });
        setReleitura((n) => n + 1);
      } else {
        setSessao(null);
        setSessaoId(sessao_id);
      }
    } catch (e) {
      setErro(mensagemDeErro(e, "Não foi possível enviar a pergunta."));
    } finally {
      setEnviando(false);
    }
  }

  function novaConversa() {
    pedido.current++;
    setSessaoId(null);
    setSessao(null);
    setErro("");
    setAvisoLeitura("");
    campo.current?.focus();
  }

  return <aside id="mente-conversa" className="panel mente-conversa" aria-labelledby="mente-conversa-titulo">
    <div className="insight-section-header">
      <h2 id="mente-conversa-titulo">Perguntar à Mente</h2>
      <button type="button" className="btn btn-sm btn-icon" aria-label="Fechar conversa" onClick={onFechar}>
        <IconClose size={14}/></button>
    </div>

    <div className="mente-conversa-mensagens" aria-live="polite">
      {sessao && sessao.mensagens.length > 0 ? <ol className="mente-log-mensagens">
        {sessao.mensagens.map((m) => <li key={m.ordem} data-papel={m.papel}>
          <strong>{m.papel === "criador" ? "Você" : "Mente"}</strong>
          {m.papel === "mente" ? <TextoMente texto={m.texto}/> : <p>{m.texto}</p>}
        </li>)}
      </ol> : !sessaoId && <p className="empty-state">Pergunte algo sobre o canal. Cada conversa vira uma sessão no Log.</p>}
      {naFila && <p className="mente-conversa-estado" role="status">{textoDaFila(sessao?.fila)}</p>}
      {emAndamento && !naFila && <p className="mente-conversa-estado" role="status">A Mente está pensando…</p>}
      {sessao?.estado === "expirada" && <p className="mente-falha">{sessao.erro_codigo ? textoDoErro(sessao.erro_codigo) : "A pergunta expirou na fila."}</p>}
      {sessao?.estado === "falhou" && sessao.erro_codigo && <p className="mente-falha">{textoDoErro(sessao.erro_codigo)}</p>}
      {sessao?.estado === "orcamento_esgotado" && <p className="mente-falha">O limite de custo foi atingido antes da resposta.</p>}
    </div>

    {avisoLeitura && <p className="mente-falha">{avisoLeitura}</p>}
    {erro && <div className="insight-alert" role="alert">{erro}</div>}

    {sessao && sessaoId && <div className="mente-conversa-meta">
      <span>{sessao.passos.length} {sessao.passos.length === 1 ? "passo" : "passos"}</span>
      <button type="button" className="mente-link" onClick={() => onVerNoLog(sessaoId)}>Ver no Histórico</button>
    </div>}

    <div className="mente-conversa-campo">
      <textarea ref={campo} rows={3} value={texto} aria-label="Sua pergunta" placeholder="Sua pergunta"
        onChange={(e) => setTexto(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); void enviar(); } }}/>
    </div>
    <div className="mente-conversa-acoes">
      <small data-excedido={longo ? "" : undefined}>{texto.length}/{LIMITE}</small>
      <button type="button" className="btn btn-sm" disabled={!sessaoId} onClick={novaConversa}>Nova conversa</button>
      <button type="button" className="btn btn-primary btn-sm" disabled={bloqueado} onClick={() => void enviar()}>Enviar</button>
    </div>
  </aside>;
}
