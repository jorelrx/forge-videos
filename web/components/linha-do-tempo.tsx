"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  agruparPorDia, agruparVizinhos, destinoDoMarco, diaLocal, fontesAtividades, fundirGemeos, horaLocal, juntarMarcos, maisAntigoQue,
  resumoDoDia, ROTULO_ATOR, ROTULO_CATEGORIA, ROTULO_ESTADO, tituloDoDia,
  type Ator, type Categoria, type FiltroMarcos, type FontesAtividades, type LinhaMarco, type Marco, type ResumoAtividades,
} from "../lib/atividades";
import { mensagemDeErro } from "../lib/mente";
import { FiltrosPainel, GraficoColunas, PainelGrafico, TabelaDados, type Coluna, type ColunaTabela, type Filtro } from "./graficos";
import { IconHistory } from "./icons";

const FUSO_PADRAO = "America/Sao_Paulo";
const LIMITE = 50;
const INTERVALO_MS = 15_000;
/** A cada quantas consultas periódicas o resumo é relido junto. */
const RELER_RESUMO_A_CADA = 4;

type Periodo = "7" | "14" | "30" | "90";
type Tipo = "tudo" | "producao" | "publicacao" | "mente" | "decisao" | "estudos";
type Autor = "todos" | "criador" | "mente";
interface Filtros { periodo: Periodo; tipo: Tipo; autor: Autor }

const FILTROS_INICIAIS: Filtros = { periodo: "14", tipo: "tudo", autor: "todos" };

const OPCOES_PERIODO = [
  { valor: "7", rotulo: "Últimos 7 dias" }, { valor: "14", rotulo: "Últimos 14 dias" },
  { valor: "30", rotulo: "Últimos 30 dias" }, { valor: "90", rotulo: "Últimos 90 dias" },
];
const OPCOES_TIPO = [
  { valor: "tudo", rotulo: "Tudo" },
  { valor: "producao", rotulo: "Produção", cor: "var(--cat-producao)" },
  { valor: "publicacao", rotulo: "Publicação", cor: "var(--cat-publicacao)" },
  { valor: "mente", rotulo: "Mente", cor: "var(--cat-mente)" },
  { valor: "decisao", rotulo: "Decisões", cor: "var(--cat-decisao)" },
  { valor: "estudos", rotulo: "Estudos e fluxos", cor: "var(--cat-estudo)" },
];
const OPCOES_AUTOR = [{ valor: "todos", rotulo: "Todos" }, { valor: "criador", rotulo: "Você" }, { valor: "mente", rotulo: "Mente" }];

const CATEGORIAS_DO_TIPO: Record<Tipo, Categoria[] | undefined> = {
  tudo: undefined, producao: ["producao"], publicacao: ["publicacao"], mente: ["mente"], decisao: ["decisao"],
  estudos: ["fluxo", "estudo"],
};

const SERIES = [
  { id: "concluidos", rotulo: "Concluído", cor: "var(--mark)" },
  { id: "falhas", rotulo: "Falhou", cor: "var(--mark-crit)" },
];

// ---------------------------------------------------------------- datas e filtros

function somarDias(dia: string, n: number): string {
  return new Date(Date.parse(dia + "T12:00:00Z") + n * 86_400_000).toISOString().slice(0, 10);
}

/** `de` e `ate` são dias locais no fuso do canal; o período inclui o dia de hoje. */
function intervalo(periodo: Periodo, fuso: string, agora: Date): { de: string; ate: string } {
  const ate = diaLocal(agora.toISOString(), fuso);
  return { de: somarDias(ate, -(Number(periodo) - 1)), ate };
}

function filtroDaConsulta(filtros: Filtros, de: string, ate: string): FiltroMarcos {
  const categorias = CATEGORIAS_DO_TIPO[filtros.tipo];
  return {
    ...(categorias ? { categorias } : {}),
    ...(filtros.autor !== "todos" ? { ator: filtros.autor as Ator } : {}),
    de, ate,
  };
}

function rotuloDoDia(dia: string): string {
  return `${dia.slice(8, 10)}/${dia.slice(5, 7)}`;
}

const plural = (n: number, um: string, varios: string) => `${n} ${n === 1 ? um : varios}`;

// ---------------------------------------------------------------- estado

// `cursor`: maior id já devolvido por qualquer leitura (incluindo o que a lista descartou); é ele que a sondagem envia.
interface Leitura { chave: string; marcos: Marco[]; proximo: number | null; erro: string | null; cursor: number | null }
const maiorId = (itens: Marco[], base: number | null = null) => itens.reduce<number | null>((a, m) => (a === null || m.id > a ? m.id : a), base);
interface LeituraResumo { chave: string; resumo: ResumoAtividades | null; de: string; ate: string }
type Atualizacao = { ok: true } | { ok: false; mensagem: string };

export function LinhaDoTempo({ canal, fontes = fontesAtividades, agora = () => new Date() }: {
  canal: string; fontes?: FontesAtividades; agora?: () => Date;
}) {
  const [filtros, setFiltros] = useState<Filtros>(FILTROS_INICIAIS);
  const [tentativa, setTentativa] = useState(0);
  const [leitura, setLeitura] = useState<Leitura | null>(null);
  const [lidoResumo, setLidoResumo] = useState<LeituraResumo | null>(null);
  const [atualizacao, setAtualizacao] = useState<Atualizacao | null>(null);
  const [carregandoMais, setCarregandoMais] = useState(false);

  /** Cada leitura toma um número; só a mais recente grava estado (como em `mente.tsx`). */
  const geracao = useRef(0);
  const leituraRef = useRef<Leitura | null>(null);
  const fusoRef = useRef(FUSO_PADRAO);
  const agoraRef = useRef(agora);
  useEffect(() => { agoraRef.current = agora; }, [agora]);

  // A chave amarra o resultado ao filtro que o pediu: resultado de outra chave nunca aparece.
  const chave = JSON.stringify([canal, filtros, tentativa]);
  const lido = leitura && leitura.chave === chave ? leitura : null;
  const resumoLido = lidoResumo && lidoResumo.chave === chave ? lidoResumo : null;

  const gravarLeitura = useCallback((nova: Leitura) => { leituraRef.current = nova; setLeitura(nova); }, []);

  useEffect(() => {
    const minha = ++geracao.current;
    const vigente = () => minha === geracao.current;
    let consultas = 0;
    const { de, ate } = intervalo(filtros.periodo, fusoRef.current, agoraRef.current());
    const base = filtroDaConsulta(filtros, de, ate);

    async function lerResumo(daPagina: { de: string; ate: string }) {
      try {
        const resumo = await fontes.resumo(canal, daPagina.de, daPagina.ate);
        if (!vigente()) return;
        fusoRef.current = resumo.fuso || FUSO_PADRAO;
        setLidoResumo({ chave, resumo, ...daPagina });
      } catch {
        // Sem o resumo o gráfico fica vazio com aviso; a lista segue.
        if (vigente()) setLidoResumo((atual) => (atual && atual.chave === chave ? atual : { chave, resumo: null, ...daPagina }));
      }
    }

    (async () => {
      const [pagina] = await Promise.allSettled([
        fontes.lista(canal, { limite: LIMITE, ...base }),
        lerResumo({ de, ate }),
      ]);
      if (!vigente()) return;
      if (pagina.status === "fulfilled") {
        gravarLeitura({ chave, marcos: juntarMarcos([], pagina.value.itens), proximo: pagina.value.proximo, erro: null, cursor: maiorId(pagina.value.itens) });
        setAtualizacao({ ok: true });
      } else {
        gravarLeitura({ chave, marcos: [], proximo: null, erro: mensagemDeErro(pagina.reason, "Não foi possível ler a linha do tempo."), cursor: null });
        setAtualizacao({ ok: false, mensagem: "a leitura falhou." });
      }
    })();

    const timer = setInterval(async () => {
      const atual = leituraRef.current;
      // Sem leitura inicial concluída com sucesso, quem tenta de novo é o botão da tela.
      if (!atual || atual.chave !== chave || atual.erro) return;
      consultas += 1;
      const janela = intervalo(filtros.periodo, fusoRef.current, agoraRef.current());
      const filtro = filtroDaConsulta(filtros, janela.de, janela.ate);
      const maior = atual.cursor;
      try {
        const pagina = await fontes.lista(canal, maior === null ? { limite: LIMITE, ...filtro } : { depois: maior, ...filtro });
        if (!vigente()) return;
        const corrente = leituraRef.current;
        if (corrente && corrente.chave === chave) {
          // Com mais páginas a caminho, o que é mais antigo que a lista (retroativo de id alto) não entra
          // aqui: "Carregar mais" o traz em ordem, sem buracos nos dias de baixo.
          const ultimo = corrente.marcos[corrente.marcos.length - 1];
          const itens = maior !== null && corrente.proximo !== null && ultimo
            ? pagina.itens.filter((m) => !maisAntigoQue(m, ultimo)) : pagina.itens;
          gravarLeitura({
            ...corrente,
            marcos: juntarMarcos(corrente.marcos, itens),
            // Só a leitura sem âncora traz o cursor do passado; a de `depois` não mexe nele.
            proximo: maior === null ? pagina.proximo : corrente.proximo,
            cursor: maiorId(pagina.itens, corrente.cursor),
          });
        }
        setAtualizacao({ ok: true });
        if (consultas % RELER_RESUMO_A_CADA === 0) await lerResumo(janela);
      } catch (erro) {
        if (vigente()) setAtualizacao({ ok: false, mensagem: mensagemDeErro(erro, "a consulta falhou.") });
      }
    }, INTERVALO_MS);

    return () => { clearInterval(timer); geracao.current += 1; };
  }, [canal, filtros, tentativa, chave, fontes, gravarLeitura]);

  async function carregarMais() {
    if (!lido || lido.proximo === null || carregandoMais) return;
    const minha = geracao.current;
    const { de, ate } = intervalo(filtros.periodo, fusoRef.current, agora());
    setCarregandoMais(true);
    try {
      const pagina = await fontes.lista(canal, { antes: lido.proximo, limite: LIMITE, ...filtroDaConsulta(filtros, de, ate) });
      const corrente = leituraRef.current;
      if (minha !== geracao.current || !corrente || corrente.chave !== chave) return;
      gravarLeitura({ ...corrente, marcos: juntarMarcos(corrente.marcos, pagina.itens), proximo: pagina.proximo, cursor: maiorId(pagina.itens, corrente.cursor) });
    } catch (erro) {
      if (minha === geracao.current) setAtualizacao({ ok: false, mensagem: mensagemDeErro(erro, "não foi possível carregar mais.") });
    } finally {
      setCarregandoMais(false);
    }
  }

  function mudarFiltro(id: string, valor: string) {
    setFiltros((atual) => ({ ...atual, [id]: valor }));
  }

  const filtrosTela: Filtro[] = [
    { id: "periodo", rotulo: "Período", tipo: "selecao", opcoes: OPCOES_PERIODO, valor: filtros.periodo },
    { id: "tipo", rotulo: "Tipo", tipo: "segmentado", opcoes: OPCOES_TIPO, valor: filtros.tipo },
    { id: "autor", rotulo: "Autor", tipo: "segmentado", opcoes: OPCOES_AUTOR, valor: filtros.autor },
  ];
  const filtroAtivo = filtros.tipo !== "tudo" || filtros.autor !== "todos";

  const fuso = resumoLido?.resumo?.fuso ?? lidoResumo?.resumo?.fuso ?? FUSO_PADRAO;
  const hoje = diaLocal(agora().toISOString(), fuso);
  const resumoPorDia = new Map((lidoResumo?.resumo?.dias ?? []).map((d) => [d.dia, d]));

  return <main className="channel-page linha-tempo-page">
    <header className="insight-heading linha-tempo-cabecalho">
      <div className="linha-tempo-titulo">
        <span className="linha-tempo-marca" aria-hidden="true"><IconHistory size={22}/></span>
        <div><h1>Linha do tempo</h1><p>O que o Forge Studio fez neste canal, em ordem.</p></div>
      </div>
      <div className="linha-tempo-atualizacao" role="status" aria-live="polite">
        {atualizacao === null ? <span className="badge badge-neutral">Lendo…</span>
          : atualizacao.ok ? <span className="badge badge-live"><span className="badge-dot" aria-hidden="true"/>Ao vivo</span>
            : <><span className="badge badge-warn"><span className="badge-dot" aria-hidden="true"/>Sem atualização</span>
              <span className="linha-tempo-atualizacao-motivo">{atualizacao.mensagem}</span></>}
      </div>
    </header>

    <FiltrosPainel filtros={filtrosTela} aoMudar={mudarFiltro}/>

    <GraficoDias leitura={lidoResumo} carregando={!resumoLido}/>

    {lido === null ? <p className="empty-state" role="status">Carregando a linha do tempo…</p>
      : lido.erro ? <div className="insight-alert" role="alert">{lido.erro}
        <button type="button" className="btn" onClick={() => setTentativa((t) => t + 1)}>Tentar de novo</button></div>
        : <Dias marcos={lido.marcos} canal={canal} fuso={fuso} hoje={hoje} resumoPorDia={resumoPorDia} filtroAtivo={filtroAtivo}
          mais={lido.proximo !== null ? { carregando: carregandoMais, aoClicar: () => void carregarMais() } : null}/>}
  </main>;
}

// ---------------------------------------------------------------- gráfico

function GraficoDias({ leitura, carregando }: { leitura: LeituraResumo | null; carregando: boolean }) {
  const titulo = "Vídeos gerados por dia";
  const fonte = "execuções do canal (data de criação, estado final)";
  if (!leitura) return <PainelGrafico titulo={titulo} fonte={fonte} carregando><p className="empty-state">Carregando…</p></PainelGrafico>;
  if (!leitura.resumo) {
    return <PainelGrafico titulo={titulo} fonte={fonte} vazio="Não foi possível ler o resumo do período."><span/></PainelGrafico>;
  }
  const porDia = new Map(leitura.resumo.dias.map((d) => [d.dia, d.videos]));
  const dias: string[] = [];
  for (let dia = leitura.de; dia <= leitura.ate; dia = somarDias(dia, 1)) dias.push(dia);
  const linhas = dias.map((dia) => ({ dia, concluidos: porDia.get(dia)?.concluidos ?? 0, falhas: porDia.get(dia)?.falhas ?? 0 }));
  const concluidos = linhas.reduce((s, l) => s + l.concluidos, 0);
  const falhas = linhas.reduce((s, l) => s + l.falhas, 0);
  const total = concluidos + falhas;
  const colunas: Coluna[] = linhas.map((l) => ({ id: l.dia, rotulo: rotuloDoDia(l.dia), valores: { concluidos: l.concluidos, falhas: l.falhas } }));
  const colunasTabela: ColunaTabela<typeof linhas[number]>[] = [
    { id: "dia", titulo: "Dia", valor: (l) => rotuloDoDia(l.dia) },
    { id: "concluidos", titulo: "Concluídos", numerica: true, valor: (l) => l.concluidos },
    { id: "falhas", titulo: "Falhas", numerica: true, valor: (l) => l.falhas },
  ];

  return <PainelGrafico
    titulo={titulo}
    legenda={SERIES.map((s) => ({ rotulo: s.rotulo, cor: s.cor }))}
    fonte={fonte}
    nota={`${plural(total, "vídeo", "vídeos")} em ${plural(dias.length, "dia", "dias")} · ${plural(falhas, "falha", "falhas")}`}
    carregando={carregando}
    vazio={total === 0 ? "Nenhum vídeo gerado no período" : null}
    tabela={<TabelaDados colunas={colunasTabela} linhas={linhas} chave={(l) => l.dia} legenda={titulo}/>}
  >
    <GraficoColunas series={SERIES} colunas={colunas} rotulo={`${titulo}, ${plural(dias.length, "dia", "dias")}`} unidade="vídeos" unidadeSingular="vídeo"/>
  </PainelGrafico>;
}

// ---------------------------------------------------------------- lista

function Dias({ marcos, canal, fuso, hoje, resumoPorDia, filtroAtivo, mais }: {
  marcos: Marco[]; canal: string; fuso: string; hoje: string;
  resumoPorDia: Map<string, ResumoAtividades["dias"][number]>; filtroAtivo: boolean;
  mais: { carregando: boolean; aoClicar: () => void } | null;
}) {
  const dias = agruparPorDia(agruparVizinhos(fundirGemeos(marcos), fuso), fuso);
  if (dias.length === 0) {
    return <p className="empty-state linha-tempo-vazio">{filtroAtivo ? "Nenhum marco com estes filtros." : "Nada aconteceu neste período."}</p>;
  }
  return <div className="linha-tempo-dias">
    {dias.map(({ dia, linhas }) => <section key={dia} className="linha-tempo-dia" aria-labelledby={`linha-tempo-dia-${dia}`}>
      <header className="linha-tempo-dia-cabecalho">
        <h2 id={`linha-tempo-dia-${dia}`}>{tituloDoDia(dia, hoje)}</h2>
        <p>{resumoDoDia(resumoPorDia.get(dia))}</p>
      </header>
      <ol className="linha-tempo-lista">
        {linhas.map((linha) => <li key={linha.chave}><Linha linha={linha} canal={canal} fuso={fuso}/></li>)}
      </ol>
    </section>)}
    {mais && <div className="linha-tempo-mais">
      <button type="button" className="btn" disabled={mais.carregando} onClick={mais.aoClicar}>Carregar mais</button>
    </div>}
  </div>;
}

function Linha({ linha, canal, fuso }: { linha: LinhaMarco; canal: string; fuso: string }) {
  const recente = linha.marcos[0];
  const antigo = linha.marcos[linha.marcos.length - 1];
  const destino = destinoDoMarco(canal, recente);
  const notas = linha.notas.join(" · ");
  const intervaloDoGrupo = linha.marcos.length > 1 ? `entre ${horaLocal(antigo.ocorrido_em, fuso)} e ${horaLocal(recente.ocorrido_em, fuso)}` : null;
  const complemento = [notas, intervaloDoGrupo].filter(Boolean).join(" · ");

  const conteudo = <>
    <time className="linha-tempo-hora" dateTime={recente.ocorrido_em}>{horaLocal(recente.ocorrido_em, fuso)}</time>
    <span className="linha-tempo-trilho" aria-hidden="true">
      <i style={{ "--cat": `var(--cat-${recente.categoria})` } as React.CSSProperties}/>
    </span>
    <span className="linha-tempo-corpo">
      <span className="linha-tempo-titulo-linha">
        <span className="linha-tempo-categoria">{ROTULO_CATEGORIA[recente.categoria]}</span>
        <span className="linha-tempo-nome">{linha.titulo}</span>
      </span>
      {(linha.texto || complemento) && <span className="linha-tempo-texto">
        {linha.texto}
        {complemento && <em>{linha.texto ? " · " : ""}{complemento}</em>}
      </span>}
    </span>
    {(recente.estado || recente.ator) && <span className="linha-tempo-lado">
      {recente.estado && <span className={`badge badge-${recente.estado === "ok" ? "ok" : recente.estado === "falha" ? "fail" : "warn"} linha-tempo-estado linha-tempo-estado-${recente.estado}`}>
        <span className="badge-dot" aria-hidden="true"/>{ROTULO_ESTADO[recente.estado]}</span>}
      {recente.ator && <span className="linha-tempo-autor" data-ator={recente.ator}>{ROTULO_ATOR[recente.ator]}</span>}
    </span>}
  </>;

  return destino
    ? <Link href={destino} className="linha-tempo-linha linha-tempo-link">{conteudo}</Link>
    : <div className="linha-tempo-linha">{conteudo}</div>;
}
