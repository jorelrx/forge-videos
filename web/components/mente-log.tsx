"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { TextoMente } from "./texto-mente";
import {
  formatarDataHora, formatarUsd, type AcaoMente, type EstadoSessao, type EventoMente, type FontesMente,
  type SessaoDetalhe, type SessaoResumo, type TipoSessao,
} from "../lib/mente";

/** Sessão aberta e ainda em andamento é relida neste intervalo. */
const INTERVALO_SESSAO_MS = 2000;

type Filtro = "todos" | TipoSessao | "acoes";

const FILTROS: { id: Filtro; rotulo: string }[] = [
  { id: "todos", rotulo: "Todos os tipos" },
  { id: "ciclo_diario", rotulo: "Só ciclos diários" },
  { id: "ciclo_manual", rotulo: "Só ciclos manuais" },
  { id: "ciclo_semanal", rotulo: "Só ciclos semanais" },
  { id: "pedido_video", rotulo: "Só pedidos de vídeo" },
  { id: "conversa", rotulo: "Só conversas" },
  { id: "acoes", rotulo: "Suas ações" },
];

const TIPOS: Record<TipoSessao, string> = {
  produtor: "Produtor", shorts: "Shorts", estudos: "Estudos", experimentos: "Experimentos", analista: "Analista",
  ciclo_diario: "Ciclo diário", ciclo_manual: "Ciclo manual", ciclo_semanal: "Ciclo semanal", pedido_video: "Pedido de vídeo", conversa: "Conversa",
};

const ESTADOS: Record<EstadoSessao, string> = {
  em_andamento: "Em andamento", concluida: "Concluída", falhou: "Falhou", pausada: "Pausada",
  orcamento_esgotado: "Orçamento esgotado", na_fila: "Na fila", expirada: "Expirada",
};

const ACOES: Record<AcaoMente, string> = {
  ativar: "ativou a Mente", pausar: "pausou a Mente", retomar: "retomou a Mente",
  referencia_adicionada: "adicionou a referência", referencia_aceita: "aceitou a referência",
  referencia_descartada: "descartou a referência", referencia_removida: "removeu a referência",
  agente_ligado: "ligou o agente", agente_desligado: "desligou o agente",
};

const ERROS: Record<string, string> = {
  reconectar: "A conexão com o YouTube expirou. Reconecte a conta para a Mente voltar a ler o canal.",
  sem_autorizacao: "A conta conectada não autorizou a leitura das métricas (YouTube Analytics).",
  sem_acesso: "A conta conectada não tem acesso a este canal.",
  configuracao: "Configuração da Mente incompleta (modelo ou chave ausente).",
  custo_dia: "O limite de custo do dia foi atingido.",
  custo_ciclo: "A sessão parou ao atingir o limite de custo por ciclo.",
  tokens: "A sessão parou ao atingir o limite de tokens por ciclo.",
  ferramentas: "A sessão parou ao atingir o limite de ferramentas por ciclo.",
  interrompida: "A API foi reiniciada no meio da sessão e ela foi encerrada.",
  recusa_modelo: "O modelo recusou a resposta.",
  resposta_truncada: "A resposta do modelo veio cortada antes do fim.",
  erro_modelo: "O modelo devolveu um erro.",
  sem_relatorio: "A sessão terminou sem emitir o relatório.",
  sem_short: "O agente terminou sem aprovar um Short nem abrir um lote.",
  sem_estudo: "O agente terminou sem estudar nada: as ferramentas de estudo foram recusadas.",
  sem_placar: "O agente terminou sem ler o placar dos experimentos.",
  dia_vencido: "A rodada esperou na fila até o dia virar e expirou.",
  mente_pausada: "A Mente foi pausada antes da rodada começar.",
  agente_desligado: "O agente foi desligado antes de a rodada começar.",
  relatorio_ja_emitido: "O relatório do dia já tinha sido emitido nesta sessão.",
  sem_video_do_dia: "O ciclo terminou sem gerar o vídeo longo do dia.",
  erro_interno: "Erro interno ao executar a sessão.",
  inativa: "A Mente foi desativada durante a sessão.",
  limite_passos: "A sessão parou ao atingir o limite de passos.",
};

export function textoDoErro(codigo: string): string {
  return ERROS[codigo] ?? `Falha não reconhecida (${codigo}).`;
}

function formatarMs(ms: number): string {
  if (ms < 1000) return `${Math.round(ms)} ms`;
  const s = Math.round(ms / 1000);
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s`;
}

function formatarDuracao(inicio: string, fim: string | null): string {
  if (!fim) return "—";
  const ms = new Date(fim).getTime() - new Date(inicio).getTime();
  return Number.isFinite(ms) && ms >= 0 ? formatarMs(ms) : "—";
}

const inteiro = new Intl.NumberFormat("pt-BR");
const totalTokens = (s: SessaoResumo) => s.tokens_entrada + s.tokens_saida;
const custo = (s: SessaoResumo) => (s.custo_usd == null ? "—" : formatarUsd(s.custo_usd));

function json(valor: unknown): string {
  try { return JSON.stringify(valor, null, 2) ?? "null"; } catch { return String(valor); }
}

export function MenteLog({ canal, fontes, sessaoInicial }: { canal: string; fontes: FontesMente; sessaoInicial?: string }) {
  const [filtro, setFiltro] = useState<Filtro>("todos");
  const [sessoes, setSessoes] = useState<SessaoResumo[]>([]);
  const [proximo, setProximo] = useState<string | null>(null);
  const [eventos, setEventos] = useState<EventoMente[]>([]);
  const [carregando, setCarregando] = useState(true);
  const [erro, setErro] = useState("");
  const [aberta, setAberta] = useState<string | null>(sessaoInicial ?? null);
  const [detalhe, setDetalhe] = useState<SessaoDetalhe | null>(null);
  const [erroDetalhe, setErroDetalhe] = useState("");
  const [avisoDetalhe, setAvisoDetalhe] = useState("");
  /** Sessão aberta já foi lida e estava em andamento: uma falha de leitura não a esconde nem para a releitura. */
  const andamentoLido = useRef<string | null>(null);
  const [releitura, setReleitura] = useState(0);
  /** Cada leitura de lista toma um número; resposta atrasada de outro filtro é descartada. */
  const pedidoLista = useRef(0);
  const pedidoDetalhe = useRef(0);

  const abrir = useCallback((id: string) => {
    setDetalhe((atual) => (atual?.id === id ? atual : null));
    setErroDetalhe("");
    setAvisoDetalhe("");
    setAberta(id);
  }, []);

  useEffect(() => { if (sessaoInicial) abrir(sessaoInicial); }, [sessaoInicial, abrir]);

  useEffect(() => {
    const meu = ++pedidoLista.current;
    let ativo = true;
    const vigente = () => ativo && meu === pedidoLista.current;
    setCarregando(true);
    setErro("");
    setSessoes([]);
    setProximo(null);
    (async () => {
      try {
        if (filtro === "acoes") {
          const { eventos: lista } = await fontes.eventos(canal);
          if (vigente()) setEventos(lista);
        } else {
          const pagina = await fontes.sessoes(canal, filtro === "todos" ? undefined : filtro, undefined);
          if (!vigente()) return;
          setSessoes(pagina.sessoes);
          setProximo(pagina.proximo);
        }
      } catch {
        if (vigente()) setErro("Não foi possível carregar o registro da Mente.");
      } finally {
        if (vigente()) setCarregando(false);
      }
    })();
    return () => { ativo = false; };
  }, [fontes, canal, filtro]);

  const carregarMais = useCallback(async () => {
    if (!proximo || filtro === "acoes") return;
    const meu = ++pedidoLista.current;
    try {
      const pagina = await fontes.sessoes(canal, filtro === "todos" ? undefined : filtro, proximo);
      if (meu !== pedidoLista.current) return;
      setSessoes((atuais) => [...atuais, ...pagina.sessoes]);
      setProximo(pagina.proximo);
    } catch {
      if (meu === pedidoLista.current) setErro("Não foi possível carregar mais sessões.");
    }
  }, [fontes, canal, filtro, proximo]);

  useEffect(() => {
    if (!aberta) return;
    const meu = ++pedidoDetalhe.current;
    let montado = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const reler = () => { timer = setTimeout(() => setReleitura((n) => n + 1), INTERVALO_SESSAO_MS); };
    (async () => {
      try {
        const lido = await fontes.sessao(canal, aberta);
        if (!montado || meu !== pedidoDetalhe.current) return;
        setDetalhe(lido);
        setErroDetalhe("");
        setAvisoDetalhe("");
        // A linha da lista não pode ficar com o estado, os tokens e o custo de antes da sessão terminar.
        setSessoes((atuais) => atuais.map((r) => (r.id === lido.id ? {
          ...r, estado: lido.estado, terminada_em: lido.terminada_em, tokens_entrada: lido.tokens_entrada,
          tokens_saida: lido.tokens_saida, custo_usd: lido.custo_usd, ferramentas: lido.passos.length,
          erro_codigo: lido.erro_codigo, erro: lido.erro,
        } : r)));
        andamentoLido.current = lido.estado === "em_andamento" ? lido.id : null;
        if (andamentoLido.current) reler();
      } catch {
        if (!montado || meu !== pedidoDetalhe.current) return;
        if (andamentoLido.current === aberta) {
          setAvisoDetalhe("Não foi possível atualizar a sessão; tentando de novo.");
          reler();
        } else {
          setErroDetalhe("Não foi possível carregar esta sessão.");
        }
      }
    })();
    return () => { montado = false; if (timer) clearTimeout(timer); };
  }, [fontes, canal, aberta, releitura]);

  return <div className="mente-log">
    <div className="mente-log-barra">
      <label className="mente-log-filtro">
        <span>Tipo</span>
        <select value={filtro} onChange={(e) => setFiltro(e.target.value as Filtro)}>
          {FILTROS.map((f) => <option key={f.id} value={f.id}>{f.rotulo}</option>)}
        </select>
      </label>
    </div>

    {erro && <div className="insight-alert" role="alert">{erro}</div>}

    {filtro === "acoes" ? <section className="panel mente-log-lista" aria-label="Suas ações">
      {carregando ? <p className="empty-state" role="status">Carregando…</p>
        : eventos.length === 0 ? <p className="empty-state">Nenhuma ação registrada ainda.</p>
          : <ul>{eventos.map((e, i) => <li key={i} className="mente-log-evento">
            <span><strong>{e.conta_id}</strong> {ACOES[e.acao] ?? e.acao}{e.detalhe ? <> <code>{e.detalhe}</code></> : null}</span>
            <time dateTime={e.criado_em}>{formatarDataHora(e.criado_em)}</time>
          </li>)}</ul>}
    </section> : <>
      <section className="panel mente-log-lista" aria-label="Sessões">
        {carregando ? <p className="empty-state" role="status">Carregando…</p>
          : sessoes.length === 0 ? <p className="empty-state">Nenhuma sessão registrada ainda.</p>
            : <ul>{sessoes.map((s) => <li key={s.id}>
              <button type="button" className="mente-log-linha" aria-current={aberta === s.id ? "true" : undefined}
                onClick={() => abrir(s.id)}>
                <span className="mente-log-tipo badge">{TIPOS[s.tipo] ?? s.tipo}</span>
                <time dateTime={s.iniciada_em}>{formatarDataHora(s.iniciada_em)}</time>
                <span>{formatarDuracao(s.iniciada_em, s.terminada_em)}</span>
                <span className="mente-log-estado" data-estado={s.estado}>{ESTADOS[s.estado] ?? s.estado}</span>
                <span>{s.ferramentas} {s.ferramentas === 1 ? "passo" : "passos"}</span>
                <span>{inteiro.format(totalTokens(s))} tokens</span>
                <span className="mente-custo">{custo(s)}</span>
                {s.videos && s.videos.length > 0 && <span className="mente-log-videos">{s.videos[0].titulo}
                  {s.videos.length > 1 && <small> +{s.videos.length - 1}</small>}</span>}
              </button>
            </li>)}</ul>}
        {proximo && !carregando && <button type="button" className="btn" onClick={() => void carregarMais()}>Carregar mais</button>}
      </section>

      {aberta && <section className="panel mente-log-detalhe" aria-label="Detalhe da sessão">
        {erroDetalhe ? <p className="empty-state" role="alert">{erroDetalhe}</p>
          : !detalhe ? <p className="empty-state" role="status">Carregando sessão…</p>
            : <>
              {avisoDetalhe && <p className="empty-state" role="status">{avisoDetalhe}</p>}
              <DetalheSessao sessao={detalhe}/>
            </>}
      </section>}
    </>}
  </div>;
}

function DetalheSessao({ sessao }: { sessao: SessaoDetalhe }) {
  return <div className="mente-log-conteudo">
    <header>
      <h3>{TIPOS[sessao.tipo] ?? sessao.tipo}</h3>
      <p className="mente-explica">
        <time dateTime={sessao.iniciada_em}>{formatarDataHora(sessao.iniciada_em)}</time>
        {" · "}{ESTADOS[sessao.estado] ?? sessao.estado}
        {" · "}{formatarDuracao(sessao.iniciada_em, sessao.terminada_em)}
      </p>
    </header>

    {sessao.erro_codigo && <div className="insight-alert" role="alert">
      <p>{textoDoErro(sessao.erro_codigo)}</p>
      {sessao.erro && <small>{sessao.erro}</small>}
    </div>}

    <dl className="mente-fatos">
      <div><dt>Modelo</dt><dd>{sessao.modelo}</dd></div>
      <div><dt>Tokens</dt><dd>{inteiro.format(sessao.tokens_entrada)} entrada · {inteiro.format(sessao.tokens_saida)} saída</dd></div>
      <div><dt>Custo total</dt><dd className="mente-custo">{custo(sessao)}</dd></div>
    </dl>

    {sessao.mensagens.length > 0 && <div>
      <h4>Mensagens</h4>
      <ol className="mente-log-mensagens">
        {[...sessao.mensagens].sort((a, b) => a.ordem - b.ordem).map((m) => <li key={m.ordem} data-papel={m.papel}>
          <strong>{m.papel === "criador" ? "Criador" : "Mente"}</strong>
          {m.papel === "mente" ? <TextoMente texto={m.texto}/> : <p>{m.texto}</p>}
        </li>)}
      </ol>
    </div>}

    <div>
      <h4>Passos</h4>
      {sessao.passos.length === 0 ? <p className="empty-state">Nenhum passo registrado.</p>
        : <ol className="mente-log-passos">
          {[...sessao.passos].sort((a, b) => a.ordem - b.ordem).map((p) => <li key={p.ordem}>
            <div className="mente-log-passo-cabeca">
              <span className="mente-log-ordem">{p.ordem}.</span>
              <code>{p.ferramenta}</code>
              <span className="mente-log-estado" data-estado={p.estado}>{p.estado}</span>
              <span>{formatarMs(p.duracao_ms)}</span>
            </div>
            <DetalheJson rotulo="Entrada" valor={p.entrada}/>
            <DetalheJson rotulo="Saída" valor={p.saida}/>
          </li>)}
        </ol>}
    </div>
  </div>;
}

/** O JSON só é montado com o bloco aberto: a saída das ferramentas não é truncada no servidor. */
function DetalheJson({ rotulo, valor }: { rotulo: string; valor: unknown }) {
  const [aberto, setAberto] = useState(false);
  return <details onToggle={(e) => setAberto(e.currentTarget.open)}>
    <summary>{rotulo}</summary>
    {aberto && <pre>{json(valor)}</pre>}
  </details>;
}
