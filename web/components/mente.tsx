"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { fontesMente, mensagemDeErro, type AcaoMente, type EstadoMente, type FontesMente, type SessaoResumo } from "../lib/mente";
import { IconClose, IconMente, IconPause, IconPlay, IconRefresh } from "./icons";
import { MenteCalendario } from "./mente-calendario";
import { MenteConversa } from "./mente-conversa";
import { MenteDecisoes } from "./mente-decisoes";
import { MenteEstudos } from "./mente-estudos";
import { MenteExperimentos } from "./mente-experimentos";
import { MenteLog } from "./mente-log";
import { MentePedidoVideo } from "./mente-pedido-video";
import { MenteVisaoGeral } from "./mente-visao-geral";

export type AbaMente = "visao" | "decisoes" | "calendario" | "experimentos" | "estudos" | "log";

const ABAS: { id: AbaMente; rotulo: string }[] = [
  { id: "visao", rotulo: "Visão geral" },
  { id: "decisoes", rotulo: "Decisões" },
  { id: "calendario", rotulo: "Calendário" },
  { id: "experimentos", rotulo: "Experimentos" },
  { id: "estudos", rotulo: "Estudos" },
  { id: "log", rotulo: "Log" },
];

/** Enquanto há sessão em andamento, o estado é relido neste intervalo. */
const INTERVALO_ANDAMENTO_MS = 5000;

export function Mente({ canal, fontes = fontesMente }: { canal: string; fontes?: FontesMente }) {
  const [estado, setEstado] = useState<EstadoMente | null>(null);
  const [ultimaSessao, setUltimaSessao] = useState<SessaoResumo | null>(null);
  const [erroCarga, setErroCarga] = useState("");
  const [aviso, setAviso] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const [aba, setAba] = useState<AbaMente>("visao");
  /** Sessão que o Log abre ao ser selecionada ("Ver no Log"). */
  const [sessaoAberta, setSessaoAberta] = useState<string | null>(null);
  // A URL só é lida depois da montagem: lida no render, a página estática e o cliente discordariam.
  useEffect(() => {
    const busca = new URLSearchParams(window.location.search);
    const pedida = ABAS.find((a) => a.id === busca.get("aba"))?.id;
    if (!pedida) return;
    const sessao = busca.get("sessao");
    if (pedida === "log" && sessao) setSessaoAberta(sessao);
    setAba(pedida);
  }, []);
  const [conversaAberta, setConversaAberta] = useState(false);
  const [pedidoAberto, setPedidoAberto] = useState(false);
  const [versao, setVersao] = useState(0);
  /**
   * Cada leitura e cada ação tomam um número; só a mais recente grava estado.
   * Sem isso, a releitura periódica que saiu antes de um Pausar pode chegar
   * depois dele e devolver a tela ao estado anterior à ação.
   */
  const pedido = useRef(0);

  const recarregar = useCallback(() => setVersao((v) => v + 1), []);

  useEffect(() => {
    const meu = ++pedido.current;
    let montado = true;
    const vigente = () => montado && meu === pedido.current;
    (async () => {
      try {
        const novo = await fontes.estado(canal);
        if (!vigente()) return;
        setEstado(novo);
        setErroCarga("");
      } catch {
        if (vigente()) setErroCarga("Não foi possível carregar a Mente deste canal.");
        return;
      }
      // O aviso de conexão é acessório: falhar aqui não derruba a página.
      try {
        const sessao = await fontes.ultimaSessao(canal);
        if (vigente()) setUltimaSessao(sessao);
      } catch { /* Sem a última sessão a Visão geral só não mostra o aviso. */ }
    })();
    // Desmontar ou trocar de canal invalida o que ainda estiver no caminho.
    return () => { montado = false; };
  }, [fontes, canal, versao]);

  const andamento = estado?.sessao_em_andamento?.id;
  useEffect(() => {
    if (!andamento) return;
    const timer = setInterval(recarregar, INTERVALO_ANDAMENTO_MS);
    return () => clearInterval(timer);
  }, [andamento, recarregar]);

  /**
   * A ação invalida as leituras em voo e, ao terminar (bem ou mal), pede uma
   * releitura que sai depois do POST: ela é a palavra final sobre o estado.
   */
  async function executar(tarefa: (vigente: () => boolean) => Promise<void>, padrao: string) {
    const meu = ++pedido.current;
    setOcupado(true);
    setAviso("");
    try {
      await tarefa(() => meu === pedido.current);
    } catch (erro) {
      setAviso(mensagemDeErro(erro, padrao));
    } finally {
      setOcupado(false);
      recarregar();
    }
  }

  const mudar = (acao: AcaoMente) => executar(async (vigente) => {
    const novo = await fontes.acao(canal, acao);
    if (vigente()) setEstado(novo);
  }, "Não foi possível mudar o estado da Mente.");

  const rodarCiclo = () => executar(async (vigente) => {
    const { sessao_id } = await fontes.iniciarCiclo(canal);
    if (vigente()) {
      setEstado((atual) => atual && { ...atual, sessao_em_andamento: { id: sessao_id, tipo: "ciclo_manual" } });
    }
  }, "Não foi possível iniciar o ciclo.");

  const botaoConversa = useRef<HTMLButtonElement>(null);
  const fecharConversa = useCallback(() => {
    setConversaAberta(false);
    botaoConversa.current?.focus();
  }, []);

  const abrirSessao = useCallback((id: string) => {
    setSessaoAberta(id);
    setAba("log");
  }, []);

  if (!estado) {
    return <main className="channel-page mente-page">
      <CabecalhoMente/>
      {erroCarga ? <div className="insight-alert" role="alert">{erroCarga}
        <button type="button" className="btn" onClick={recarregar}>Tentar novamente</button></div>
        : <p className="empty-state" role="status">Carregando a Mente…</p>}
    </main>;
  }

  return <main className="channel-page mente-page" data-conversa={conversaAberta ? "" : undefined}>
    <CabecalhoMente>
      {!estado.ativa ? <button type="button" className="btn btn-primary" disabled={ocupado} onClick={() => void mudar("ativar")}>
        <IconPlay size={15}/>Ativar</button>
        : estado.pausada ? <>
          <button type="button" className="btn btn-primary" disabled={ocupado} onClick={() => void mudar("retomar")}>
            <IconPlay size={15}/>Retomar</button>
          <button type="button" className="btn" disabled>Pedir vídeo</button>
        </>
          : <>
            <button type="button" className="btn btn-primary" disabled={ocupado || !!estado.sessao_em_andamento}
              onClick={() => void rodarCiclo()}><IconRefresh size={15}/>Rodar ciclo agora</button>
            <button type="button" className="btn" disabled={ocupado || !!estado.sessao_em_andamento}
              aria-expanded={pedidoAberto} onClick={() => setPedidoAberto((aberto) => !aberto)}>Pedir vídeo</button>
            <button type="button" className="btn" disabled={ocupado} onClick={() => void mudar("pausar")}>
              <IconPause size={15}/>Pausar mente</button>
          </>}
      {estado.ativa && <button ref={botaoConversa} type="button" className="btn" aria-expanded={conversaAberta} aria-controls="mente-conversa"
        onClick={() => setConversaAberta((aberta) => !aberta)}>Perguntar à Mente</button>}
    </CabecalhoMente>

    {aviso && <div className="insight-alert mente-alerta" role="alert">{aviso}
      <button type="button" className="btn btn-sm btn-icon" aria-label="Dispensar aviso" onClick={() => setAviso("")}>
        <IconClose size={14}/></button></div>}

    {pedidoAberto && estado.ativa && !estado.pausada && <MentePedidoVideo key={canal} canal={canal} fontes={fontes}
      onFechar={() => setPedidoAberto(false)} onVerNoLog={abrirSessao} onMudou={recarregar}/>}

    <div className="mente-corpo">
      <div className="mente-principal">
        <div className="mente-abas" role="tablist" aria-label="Seções da Mente">
          {ABAS.map((item) => <button key={item.id} type="button" role="tab" id={`mente-aba-${item.id}`}
            aria-selected={aba === item.id} aria-controls={`mente-painel-${item.id}`} tabIndex={aba === item.id ? 0 : -1}
            onClick={() => setAba(item.id)} onKeyDown={(evento) => {
              if (evento.key !== "ArrowLeft" && evento.key !== "ArrowRight") return;
              const passo = evento.key === "ArrowRight" ? 1 : -1;
              const proxima = ABAS[(ABAS.findIndex((a) => a.id === item.id) + passo + ABAS.length) % ABAS.length].id;
              setAba(proxima);
              document.getElementById(`mente-aba-${proxima}`)?.focus();
            }}>{item.rotulo}</button>)}
        </div>
        <section id={`mente-painel-${aba}`} role="tabpanel" aria-labelledby={`mente-aba-${aba}`} className="mente-painel">
          {aba === "visao" ? <MenteVisaoGeral estado={estado} ultimaSessao={ultimaSessao} canal={canal}
            onAbrirSessao={abrirSessao} onAbrirDecisoes={() => setAba("decisoes")}/>
            : aba === "decisoes" ? <MenteDecisoes key={canal} canal={canal} onMudou={recarregar}/>
            : aba === "calendario" ? <MenteCalendario key={canal} canal={canal}/>
            : aba === "experimentos" ? <MenteExperimentos key={canal} canal={canal}/>
            : aba === "estudos" ? <MenteEstudos key={canal} canal={canal}/>
            : <MenteLog canal={canal} fontes={fontes} sessaoInicial={sessaoAberta ?? undefined}/>}
        </section>
      </div>
      <MenteConversa key={canal} canal={canal} fontes={fontes} aberto={conversaAberta} onFechar={fecharConversa}
        onVerNoLog={(id) => { abrirSessao(id); }}/>
    </div>
  </main>;
}

function CabecalhoMente({ children }: { children?: React.ReactNode }) {
  return <header className="insight-heading mente-cabecalho">
    <div className="mente-titulo">
      <span className="mente-marca" aria-hidden="true"><IconMente size={22}/></span>
      <div><h1>Mente</h1><p>Lê o canal, aponta o que funcionou e o que falhou, com evidência.</p></div>
    </div>
    {children && <div className="mente-acoes">{children}</div>}
  </header>;
}
