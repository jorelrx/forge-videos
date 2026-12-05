"use client";

import Link from "next/link";
import React, { useEffect, useMemo, useRef, useState } from "react";
import { diaLocal } from "../lib/atividades";
import { duracaoCurta, numeroCompacto } from "../lib/graficos";
import {
  amostraPequena, canalDaMetrica, chaveDoFluxo, COR_GRUPO_ETAPA, fontesFluxos, itensNotas, linhasEtapas, linhasPublico, linhasRodadas,
  medianaPublico, METRICAS_ALVO, METRICAS_PUBLICO, nomeDoFluxo, paraExibicao, PASSOS_RETENCAO, ROTULO_CURTO_METRICA, ROTULO_DIMENSAO,
  ROTULO_GRUPO_ETAPA, ROTULOS_METRICA, rotuloFalha, seriesRetencao, valorDoPonto,
  type AlvoDefinido, type AnaliseFluxos, type FiltroFluxos, type FluxoAnalise, type FontesFluxos, type MedianaN, type MetricaAlvo,
  type MetricaPublico, type PontoProducao,
} from "../lib/fluxos";
import type { StageName } from "../lib/contracts";
import { stageStatus } from "../lib/stage-map";
import { mensagemDeErro, rotuloConfianca } from "../lib/mente";
import { ROTULO_ESTADO, ROTULO_ORIGEM, urlRun } from "../lib/mente-experimentos";
import {
  FiltrosPainel, GraficoBarrasEmpilhadas, GraficoBarrasOrdenadas, GraficoFaixa, GraficoLinha, Indicador, Indicadores, PainelGrafico,
  TabelaDados, type ColunaTabela, type Filtro,
} from "./graficos";
import { IconFluxos } from "./icons";

const FUSO_PADRAO = "America/Sao_Paulo";
const SEM_EXECUCAO = "Nenhum vídeo no filtro.";

const FILTROS_INICIAIS: FiltroFluxos = { formato: "longo", periodo: "tudo", autor: "todos" };
const OPCOES_FORMATO = [{ valor: "longo", rotulo: "Longo" }, { valor: "short", rotulo: "Short" }];
const OPCOES_PERIODO = [
  { valor: "tudo", rotulo: "Desde o início" }, { valor: "7", rotulo: "Últimos 7 dias" },
  { valor: "30", rotulo: "Últimos 30 dias" }, { valor: "90", rotulo: "Últimos 90 dias" },
];
const OPCOES_AUTOR = [{ valor: "todos", rotulo: "Todos" }, { valor: "criador", rotulo: "Você" }, { valor: "mente", rotulo: "Mente" }];

const SERIES_ETAPA = Object.entries(ROTULO_GRUPO_ETAPA).map(([id, rotulo]) => ({ id, rotulo, cor: COR_GRUPO_ETAPA[id] }));
const LEGENDA_RODADAS = [
  { rotulo: "Concluído", cor: "var(--mark)", forma: "ponto" as const },
  { rotulo: "Falhou", cor: "var(--mark-crit)", forma: "anel" as const },
  { rotulo: "Mediana", cor: "var(--mark-neutral)", forma: "traco" as const },
];

const numero = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });
const umaCasa = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1, minimumFractionDigits: 1 });
const plural = (n: number, um: string, varios: string) => `${n} ${n === 1 ? um : varios}`;
const chaveDe = chaveDoFluxo;
const somaFalhas = (f: FluxoAnalise) => Object.values(f.producao.falhas).reduce((s, n) => s + n, 0);

function horaLocal(iso: string, fuso: string): string {
  const data = new Date(iso);
  if (Number.isNaN(data.getTime())) return "";
  return new Intl.DateTimeFormat("pt-BR", { hour: "2-digit", minute: "2-digit", timeZone: fuso, hour12: false }).format(data);
}

interface Leitura { chave: string; dados: AnaliseFluxos | null; erro: string | null }

export function Fluxos({ canal, fontes = fontesFluxos, agora = () => new Date() }: {
  canal: string; fontes?: FontesFluxos; agora?: () => Date;
}) {
  const [filtros, setFiltros] = useState<FiltroFluxos>(FILTROS_INICIAIS);
  const [tentativa, setTentativa] = useState(0);
  const [leitura, setLeitura] = useState<Leitura | null>(null);
  // Chave `fluxo_id:versao` do fluxo escolhido na tabela; o detalhe (próxima etapa) lê daqui.
  const [selecionado, setSelecionado] = useState<string | null>(null);
  const [fluxoDasNotas, setFluxoDasNotas] = useState<string | null>(null);
  // Escolha manual de métrica do painel de público; nula = segue a métrica-alvo do fluxo escolhido.
  const [metrica, setMetrica] = useState<MetricaPublico | null>(null);
  // Alvos salvos nesta tela; valem sobre a leitura carregada.
  const [alvos, setAlvos] = useState<Record<string, AlvoDefinido>>({});
  // Quem abriu o detalhe (linha ou nome): o foco volta para lá ao fechar.
  const abridor = useRef<HTMLElement | null>(null);

  // O detalhe só leva o foco quando o usuário o abre; remontar (nova leitura) não rouba o foco.
  const focarDetalhe = useRef(false);

  function selecionar(chave: string) {
    abridor.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    focarDetalhe.current = true;
    setSelecionado(chave);
  }
  function soltarDetalhe() {
    abridor.current = null;
    focarDetalhe.current = false;
    setSelecionado(null);
  }
  function fechar() {
    const alvo = abridor.current;
    setSelecionado(null);
    if (alvo?.isConnected) alvo.focus();
  }

  // Cada leitura toma um número; só a mais recente grava estado.
  const geracao = useRef(0);
  const fusoRef = useRef(FUSO_PADRAO);
  const agoraRef = useRef(agora);
  useEffect(() => { agoraRef.current = agora; }, [agora]);

  // A chave amarra o resultado ao filtro que o pediu: resultado de outra chave nunca aparece.
  const chave = JSON.stringify([canal, filtros, tentativa]);
  const lido = leitura && leitura.chave === chave ? leitura : null;

  useEffect(() => {
    const minha = ++geracao.current;
    const vigente = () => minha === geracao.current;
    fontes.analise(canal, filtros, agoraRef.current(), fusoRef.current).then(
      (dados) => {
        if (!vigente()) return;
        fusoRef.current = dados.fuso || FUSO_PADRAO;
        setLeitura({ chave, dados, erro: null });
      },
      (erro: unknown) => {
        if (vigente()) setLeitura({ chave, dados: null, erro: mensagemDeErro(erro, "Não foi possível ler a análise dos fluxos.") });
      },
    );
    return () => { geracao.current += 1; };
  }, [canal, filtros, tentativa, chave, fontes]);

  function mudarFiltro(id: string, valor: string) {
    soltarDetalhe(); // o detalhe é de uma leitura; outro filtro o fecha sem tirar o foco do controle
    setFiltros((atual) => ({ ...atual, [id]: valor }));
  }

  const filtrosTela: Filtro[] = [
    { id: "formato", rotulo: "Formato", tipo: "segmentado", opcoes: OPCOES_FORMATO, valor: filtros.formato },
    { id: "periodo", rotulo: "Período", tipo: "selecao", opcoes: OPCOES_PERIODO, valor: filtros.periodo },
    { id: "autor", rotulo: "Autor", tipo: "segmentado", opcoes: OPCOES_AUTOR, valor: filtros.autor },
  ];
  const dados = lido?.dados ?? null;
  const fuso = dados?.fuso ?? FUSO_PADRAO;

  return <main className="channel-page fluxos-page">
    <header className="insight-heading fluxos-cabecalho">
      <div className="fluxos-titulo">
        <span className="fluxos-marca" aria-hidden="true"><IconFluxos size={22}/></span>
        <div>
          <h1>Fluxos de geração</h1>
          <p>Como cada fluxo se comporta na produção e com o público. Cada ponto é um vídeo, nunca uma média escondida.</p>
        </div>
      </div>
      <div className="fluxos-lido" role="status" aria-live="polite">
        {dados ? <span className="badge badge-neutral">Lido às {horaLocal(dados.lido_em, fuso)}</span>
          : lido?.erro ? <span className="badge badge-warn"><span className="badge-dot" aria-hidden="true"/>Sem leitura</span>
            : <span className="badge badge-neutral">Lendo…</span>}
      </div>
    </header>

    <FiltrosPainel filtros={filtrosTela} aoMudar={mudarFiltro}/>

    {lido === null ? <p className="empty-state" role="status">Carregando os fluxos…</p>
      : lido.erro ? <div className="insight-alert" role="alert">{lido.erro}
        <button type="button" className="btn" onClick={() => { soltarDetalhe(); setTentativa((t) => t + 1); }}>Tentar de novo</button></div>
        : dados && <Corpo canal={canal} dados={dados} filtros={filtros} selecionado={selecionado} aoSelecionar={selecionar} aoFechar={fechar} focarDetalhe={focarDetalhe}
          fluxoDasNotas={fluxoDasNotas} aoEscolherNotas={(c) => { setFluxoDasNotas(c); setMetrica(null); }}
          metrica={metrica} aoEscolherMetrica={setMetrica} alvos={alvos}
          fontes={fontes} aoSalvarAlvo={(a) => setAlvos((atual) => ({ ...atual, [`${a.fluxo_id}:${a.versao}`]: a }))}/>}
  </main>;
}

// ---------------------------------------------------------------- corpo

function Corpo({ canal, dados, filtros, selecionado, aoSelecionar, aoFechar, focarDetalhe, fluxoDasNotas, aoEscolherNotas, metrica, aoEscolherMetrica, alvos, fontes, aoSalvarAlvo }: {
  focarDetalhe: React.MutableRefObject<boolean>; canal: string; aoFechar: () => void; dados: AnaliseFluxos; filtros: FiltroFluxos; selecionado: string | null; aoSelecionar: (chave: string) => void;
  fluxoDasNotas: string | null; aoEscolherNotas: (chave: string) => void;
  metrica: MetricaPublico | null; aoEscolherMetrica: (m: MetricaPublico) => void; alvos: Record<string, AlvoDefinido>;
  fontes: FontesFluxos; aoSalvarAlvo: (a: AlvoDefinido) => void;
}) {
  const { resumo, fuso } = dados;
  const fluxos = useMemo(() => dados.fluxos.map((f) => {
    const a = alvos[chaveDe(f)];
    return a ? { ...f, metrica_alvo: a.metrica_alvo, metrica_alvo_efetiva: a.metrica_alvo_efetiva } : f;
  }), [dados.fluxos, alvos]);
  const escolhido = fluxoEscolhido(fluxos, fluxoDasNotas);
  const longo = dados.formato === "longo";
  const vazio = resumo.gerados === 0 ? SEM_EXECUCAO : null;
  const vazioResumo = resumo.gerados === 0 && fluxos.length === 0 ? SEM_EXECUCAO : null;
  const vazioPublico = resumo.gerados === 0 && fluxos.every((f) => f.publico.pontos.length === 0) ? SEM_EXECUCAO : null;
  const emFoco = fluxos.find((f) => chaveDe(f) === selecionado) ?? null;

  return <>
    <Indicadores>
      <Indicador rotulo={longo ? "Vídeos longos gerados" : "Shorts gerados"} valor={String(resumo.gerados)}
        detalhe={`${plural(resumo.fluxos_em_uso, "fluxo", "fluxos")} em uso`}/>
      <Indicador rotulo="Concluídos" valor={`${resumo.concluidos} de ${resumo.gerados}`}
        detalhe={resumo.falhas === 1 ? "1 falhou antes do vídeo" : `${resumo.falhas} falharam antes do vídeo`}/>
      <Indicador rotulo="Rodadas de revisão" valor={resumo.rodadas.mediana === null ? "—" : numero.format(resumo.rodadas.mediana)}
        detalhe={`mediana de ${plural(resumo.rodadas.n, "roteiro aprovado", "roteiros aprovados")}`}/>
      <Indicador rotulo="Tempo de máquina" valor={duracaoCurta(resumo.minutos_maquina.mediana)}
        detalhe={`mediana de ${plural(resumo.minutos_maquina.n, "vídeo concluído", "vídeos concluídos")}`}/>
    </Indicadores>

    <section className="fluxos-secao" aria-labelledby="fluxos-h-producao">
      <h2 id="fluxos-h-producao" className="sr-only">Produção</h2>
      <div className="fluxos-grade">
        <PainelRodadas fluxos={fluxos} fuso={fuso} vazio={vazio}/>
        <PainelEtapas fluxos={fluxos} vazio={vazio}/>
      </div>
      <PainelNotas fluxos={fluxos} vazio={vazio} escolhido={fluxoDasNotas} aoEscolher={aoEscolherNotas}/>
    </section>

    <section className="fluxos-secao" aria-labelledby="fluxos-h-publico">
      <h2 id="fluxos-h-publico" className="sr-only">Público</h2>
      <PainelPublico dados={{ ...dados, fluxos }} vazio={vazioPublico} escolhido={escolhido} metrica={metrica} aoEscolherMetrica={aoEscolherMetrica}/>
      {longo && dados.retencao && <PainelRetencao dados={{ ...dados, fluxos }} escolhido={escolhido} aoEscolher={aoEscolherNotas}/>}
    </section>

    <section className="fluxos-secao" aria-labelledby="fluxos-h-resumo">
      <h2 id="fluxos-h-resumo" className="sr-only">Resumo</h2>
      <PainelResumo fluxos={fluxos} filtros={filtros} longo={longo} vazio={vazioResumo} aoSelecionar={aoSelecionar}/>
    </section>

    {emFoco && <Detalhe canal={canal} fluxo={emFoco} versoes={fluxos.filter((f) => f.fluxo_id === emFoco.fluxo_id)}
      fuso={fuso} aoFechar={aoFechar} focar={focarDetalhe} fontes={fontes} aoSalvarAlvo={aoSalvarAlvo}/>}
  </>;
}

// ---------------------------------------------------------------- painéis

function PainelRodadas({ fluxos, fuso, vazio }: { fluxos: FluxoAnalise[]; fuso: string; vazio: string | null }) {
  const titulo = "Rodadas de revisão até o roteiro passar";
  type Linha = { chave: string; fluxo: string; tema: string; rodadas: number; desfecho: string };
  const linhas: Linha[] = fluxos.flatMap((f) => f.pontos.filter((p) => p.rodadas !== null).map((p) => ({
    chave: p.run_id, fluxo: nomeDoFluxo(f), tema: p.tema ?? "Sem tema", rodadas: p.rodadas as number,
    desfecho: p.status === "failed" ? `Falhou: ${rotuloFalha(p.falha_codigo)}` : "Concluído",
  })));
  const colunas: ColunaTabela<Linha>[] = [
    { id: "fluxo", titulo: "Fluxo", valor: (l) => l.fluxo }, { id: "tema", titulo: "Vídeo", valor: (l) => l.tema },
    { id: "rodadas", titulo: "Rodadas", numerica: true, valor: (l) => l.rodadas }, { id: "desfecho", titulo: "Desfecho", valor: (l) => l.desfecho },
  ];
  return <PainelGrafico titulo={titulo} subtitulo="a mediana vale para os roteiros aprovados" legenda={LEGENDA_RODADAS}
    fonte="arquivos de revisão de cada vídeo (04-review-rN) e estado da execução" vazio={vazio}
    tabela={<TabelaDados colunas={colunas} linhas={linhas} chave={(l) => l.chave} legenda={titulo} vazio={SEM_EXECUCAO}/>}>
    <GraficoFaixa linhas={linhasRodadas(fluxos, fuso)} rotulo="Rodadas de revisão por vídeo, uma linha por fluxo"
      unidade="rodadas de revisão" unidadeEixo="rodadas" max={5}/>
  </PainelGrafico>;
}

function PainelEtapas({ fluxos, vazio }: { fluxos: FluxoAnalise[]; vazio: string | null }) {
  const titulo = "Tempo de máquina por etapa";
  const linhas = linhasEtapas(fluxos);
  const colunas: ColunaTabela<(typeof linhas)[number]>[] = [
    { id: "fluxo", titulo: "Fluxo", valor: (l) => l.nome },
    ...SERIES_ETAPA.map((s) => ({ id: s.id, titulo: `${s.rotulo} (min)`, numerica: true, valor: (l: (typeof linhas)[number]) => l.tabela[s.id]?.mediana ?? null,
      celula: (l: (typeof linhas)[number]) => <CelulaMediana m={l.tabela[s.id] ?? { mediana: null, n: 0 }}/> })),
  ];
  return <PainelGrafico titulo={titulo} subtitulo="mediana de cada etapa, em minutos; os trechos não somam o total"
    legenda={SERIES_ETAPA.map((s) => ({ rotulo: s.rotulo, cor: s.cor }))}
    fonte="eventos de início e fim de cada etapa, todas as retomadas somadas" vazio={vazio}
    tabela={<TabelaDados colunas={colunas} linhas={linhas} chave={(l) => l.id} legenda={titulo} vazio={SEM_EXECUCAO}/>}>
    <GraficoBarrasEmpilhadas series={SERIES_ETAPA} linhas={linhas} rotulo="Tempo mediano por etapa, uma barra por fluxo" unidade="min"/>
  </PainelGrafico>;
}

/** Padrão: o fluxo com mais vídeos; escolha que saiu da leitura atual volta ao padrão. */
function fluxoEscolhido(fluxos: FluxoAnalise[], escolhido: string | null): FluxoAnalise | null {
  const maisVideos = [...fluxos].sort((a, b) => b.producao.gerados - a.producao.gerados)[0] ?? null;
  return fluxos.find((f) => chaveDe(f) === escolhido) ?? maisVideos;
}

function SeletorFluxo({ fluxos, fluxo, aoEscolher, rotulo }: { fluxos: FluxoAnalise[]; fluxo: FluxoAnalise | null; aoEscolher: (chave: string) => void; rotulo: string }) {
  return <label className="filtro-painel fluxos-notas-seletor">
    <span className="filtro-rotulo">Fluxo</span>
    <select aria-label={rotulo} value={fluxo ? chaveDe(fluxo) : ""} onChange={(e) => aoEscolher(e.target.value)}>
      {fluxos.map((f) => <option key={chaveDe(f)} value={chaveDe(f)}>{nomeDoFluxo(f)}</option>)}
    </select>
  </label>;
}

function PainelNotas({ fluxos, vazio, escolhido, aoEscolher }: {
  fluxos: FluxoAnalise[]; vazio: string | null; escolhido: string | null; aoEscolher: (chave: string) => void;
}) {
  const titulo = "Notas do revisor por dimensão";
  const fluxo = fluxoEscolhido(fluxos, escolhido);
  const itens = fluxo ? itensNotas(fluxo) : [];
  const colunas: ColunaTabela<(typeof itens)[number]>[] = [
    { id: "dimensao", titulo: "Dimensão", valor: (i) => i.rotulo },
    { id: "total", titulo: "Notas", numerica: true, valor: (i) => i.valor },
    { id: "por_video", titulo: "Por vídeo", valor: (i) => i.detalhe ?? null },
  ];
  return <PainelGrafico titulo={titulo} fonte="arquivos de revisão de cada vídeo" vazio={vazio}
    nota={fluxo ? `${plural(fluxo.producao.gerados, "vídeo", "vídeos")} no fluxo` : undefined}
    tabela={<TabelaDados colunas={colunas} linhas={itens} chave={(i) => i.id} legenda={titulo} vazio="Nenhuma nota registrada neste fluxo."/>}>
    <div className="fluxos-notas">
      <SeletorFluxo fluxos={fluxos} fluxo={fluxo} aoEscolher={aoEscolher} rotulo="Fluxo das notas do revisor"/>
      {itens.length === 0 ? <p className="empty-state">Nenhuma nota registrada neste fluxo.</p>
        : <GraficoBarrasOrdenadas itens={itens} rotulo={`Notas do revisor por dimensão, ${fluxo ? nomeDoFluxo(fluxo) : ""}`} unidade="notas"/>}
    </div>
  </PainelGrafico>;
}

function PainelPublico({ dados, vazio, escolhido, metrica, aoEscolherMetrica }: {
  dados: AnaliseFluxos; vazio: string | null; escolhido: FluxoAnalise | null;
  metrica: MetricaPublico | null; aoEscolherMetrica: (m: MetricaPublico) => void;
}) {
  const { fluxos, fuso, canal } = dados;
  const ativa: MetricaPublico = metrica ?? escolhido?.metrica_alvo_efetiva ?? "views_d7";
  const { nome, unidade, formatar } = ROTULOS_METRICA[ativa];
  const titulo = `Público: ${nome}`;
  const rotuloCanal = dados.formato === "longo" ? "Mediana dos longos do canal" : "Mediana dos Shorts do canal";
  const exibir = (v: number) => formatar(v);
  type Linha = { chave: string; fluxo: string; video: string; valor: number; publicado: string | null };
  const linhas: Linha[] = fluxos.flatMap((f) => {
    const temas = new Map(f.pontos.map((p) => [p.run_id, p.tema]));
    return f.publico.pontos.flatMap((p) => {
      const v = valorDoPonto(p, ativa);
      if (v === null) return [];
      return [{
        chave: p.video_id, fluxo: nomeDoFluxo(f), video: temas.get(p.run_id) ?? p.video_id, valor: paraExibicao(ativa, v),
        publicado: p.publicado_em ? new Intl.DateTimeFormat("pt-BR", { day: "2-digit", month: "2-digit", timeZone: fuso }).format(new Date(p.publicado_em)) : null,
      }];
    });
  });
  const colunas: ColunaTabela<Linha>[] = [
    { id: "fluxo", titulo: "Fluxo", valor: (l) => l.fluxo }, { id: "video", titulo: "Vídeo", valor: (l) => l.video },
    { id: "valor", titulo: unidade, numerica: true, valor: (l) => l.valor, celula: (l) => formatar(l.valor) },
    { id: "publicado", titulo: "Publicado", valor: (l) => l.publicado },
  ];
  const doCanal = canalDaMetrica(canal, ativa);
  const partes = [
    doCanal ? `${rotuloCanal.toLowerCase()} calculada com ${plural(doCanal.n, "vídeo", "vídeos")}, sem filtro de período nem de autor` : null,
    amostraPequena(fluxos) ? "Amostra pequena: nenhum fluxo passa de confiança baixa ainda" : null,
  ].filter((p): p is string => p !== null);
  const aberturaMetrica = ativa === "retencao_abertura";
  const filtro: Filtro = {
    id: "metrica", rotulo: "Métrica", tipo: "selecao", valor: ativa,
    opcoes: METRICAS_PUBLICO.map((m) => ({ valor: m, rotulo: ROTULO_CURTO_METRICA[m] })),
  };
  return <PainelGrafico titulo={titulo} subtitulo={aberturaMetrica ? "uma medida por vídeo, 30 s no longo e 3 s no Short" : "com 7 dias fechados"}
    legenda={[{ rotulo: "Vídeo do fluxo", cor: "var(--mark)", forma: "ponto" }, ...(doCanal ? [{ rotulo: rotuloCanal, cor: "var(--warn)", forma: "traco" as const }] : [])]}
    fonte={aberturaMetrica ? "YouTube Analytics, curva de retenção guardada de cada vídeo" : "YouTube Analytics, janela D+7 fechada há 3 dias ou mais"}
    vazio={vazio} nota={partes.length ? partes.join(" · ") : undefined}
    tabela={<TabelaDados colunas={colunas} linhas={linhas} chave={(l) => l.chave} legenda={titulo} vazio="Nenhum vídeo com a métrica lida."/>}>
    <FiltrosPainel filtros={[filtro]} aoMudar={(_, v) => aoEscolherMetrica(v as MetricaPublico)}/>
    <GraficoFaixa linhas={linhasPublico(fluxos, fuso, ativa)} rotulo={`${nome} por vídeo, uma linha por fluxo, contra a mediana do canal`}
      unidade={unidade} unidadeEixo={ativa === "views_d7" ? "views" : undefined} formatar={exibir}
      referencia={doCanal && doCanal.mediana !== null ? { valor: paraExibicao(ativa, doCanal.mediana), rotulo: rotuloCanal } : undefined}/>
  </PainelGrafico>;
}

function PainelRetencao({ dados, escolhido, aoEscolher }: { dados: AnaliseFluxos; escolhido: FluxoAnalise | null; aoEscolher: (chave: string) => void }) {
  const titulo = "Retenção por fluxo";
  const retencao = dados.retencao;
  if (!retencao || !escolhido) return null;
  const { series, nFluxo, nCanal, comMediana } = seriesRetencao(retencao, escolhido);
  const pct = (y: number) => `${Math.round(y * 100)}%`;
  type Linha = { x: number; valores: Record<string, number | null> };
  const linhas: Linha[] = PASSOS_RETENCAO.map((x) => ({
    x, valores: Object.fromEntries(series.map((s) => [s.id, s.pontos.find((p) => p.x === x)?.y ?? null])),
  }));
  const colunas: ColunaTabela<Linha>[] = [
    { id: "x", titulo: "% do vídeo", valor: (l) => `${l.x}%` },
    ...series.map((s) => ({ id: s.id, titulo: s.rotulo, numerica: true, valor: (l: Linha) => l.valores[s.id],
      celula: (l: Linha) => l.valores[s.id] === null ? "—" : pct(l.valores[s.id] as number) })),
  ];
  const nota = [
    `${plural(nFluxo, "vídeo", "vídeos")} no fluxo`, `${plural(nCanal, "vídeo", "vídeos")} no canal`,
    nFluxo > 0 && !comMediana ? "sem mediana: menos de 3 vídeos, cada curva é um vídeo" : null,
  ].filter(Boolean).join(" · ");
  return <PainelGrafico titulo={titulo} subtitulo="quanto do público segue assistindo; eixo horizontal em % do vídeo"
    legenda={series.map((s) => ({ rotulo: s.rotulo, cor: s.cor, forma: "traco" as const }))}
    fonte="YouTube Analytics, curva de retenção guardada de cada vídeo longo (audienceWatchRatio)" nota={nota}
    vazio={series.length === 0 ? "Nenhum vídeo com curva de retenção lida." : null}
    tabela={<TabelaDados colunas={colunas} linhas={linhas} chave={(l) => String(l.x)} legenda={titulo}/>}>
    <SeletorFluxo fluxos={dados.fluxos} fluxo={escolhido} aoEscolher={aoEscolher} rotulo="Fluxo da retenção"/>
    <GraficoLinha series={series} rotulo={`Retenção ao longo do vídeo, ${nomeDoFluxo(escolhido)} contra o canal`}
      dominioX={[1, 100]} maxY={1} marcasX={[1, 25, 50, 75, 100]} formatarX={(x) => `${x}%`} formatarY={pct}/>
  </PainelGrafico>;
}

function CelulaMediana({ m, formatar = (v: number) => numero.format(v) }: { m: MedianaN; formatar?: (v: number) => string }) {
  return <span className="fluxos-celula-n">{m.mediana === null ? "—" : formatar(m.mediana)} <small>n={m.n}</small></span>;
}

function PainelResumo({ fluxos, filtros, longo, vazio, aoSelecionar }: {
  fluxos: FluxoAnalise[]; filtros: FiltroFluxos; longo: boolean; vazio: string | null; aoSelecionar: (chave: string) => void;
}) {
  const titulo = "Resumo por fluxo";
  const periodo = OPCOES_PERIODO.find((o) => o.valor === filtros.periodo)?.rotulo.toLowerCase() ?? "";
  const tom = { experimental: "neutral", aprovado: "ok", rebaixado: "fail" } as const;
  const colunas: ColunaTabela<FluxoAnalise>[] = [
    { id: "fluxo", titulo: "Fluxo", valor: (f) => f.nome, celula: (f) => <span className="fluxos-nome">
      <button type="button" className="fluxos-nome-botao" onClick={() => aoSelecionar(chaveDe(f))}>{f.nome}</button>
      <small>{[f.versoes_do_fluxo > 1 && f.versao ? `versão ${f.versao.slice(0, 8)}` : null, ROTULO_ORIGEM[f.origem].toLowerCase()].filter(Boolean).join(" · ")}</small>
    </span> },
    { id: "estado", titulo: "Estado", valor: (f) => ROTULO_ESTADO[f.estado], celula: (f) =>
      <span className={`badge badge-${tom[f.estado]}`}><span className="badge-dot" aria-hidden="true"/>{ROTULO_ESTADO[f.estado]}</span> },
    { id: "gerados", titulo: "Gerados", numerica: true, valor: (f) => f.producao.gerados },
    { id: "concluidos", titulo: "Concluídos", numerica: true, valor: (f) => f.producao.concluidos },
    { id: "falhas", titulo: "Falhas", numerica: true, valor: somaFalhas },
    { id: "rodadas", titulo: "Rodadas", numerica: true, valor: (f) => f.producao.rodadas.mediana, celula: (f) => <CelulaMediana m={f.producao.rodadas}/> },
    { id: "tempo", titulo: "Tempo", numerica: true, valor: (f) => f.producao.minutos_maquina.mediana,
      celula: (f) => <CelulaMediana m={f.producao.minutos_maquina} formatar={duracaoCurta}/> },
    { id: "tokens", titulo: "Tokens", numerica: true, valor: (f) => f.producao.tokens.mediana,
      celula: (f) => <CelulaMediana m={f.producao.tokens} formatar={numeroCompacto}/> },
    { id: "views", titulo: "Views D+7", numerica: true, valor: (f) => f.publico.d7.mediana,
      celula: (f) => <CelulaMediana m={{ mediana: f.publico.d7.mediana, n: f.publico.d7.amostra ?? 0 }}/> },
    { id: "confianca", titulo: "Confiança", valor: (f) => (f.publico.d7.amostra ?? 0) === 0 ? "Sem dado" : rotuloConfianca(f.publico.confianca_maxima) },
  ];
  return <PainelGrafico titulo={titulo} subtitulo={`${longo ? "longos" : "Shorts"} · ${periodo}`}
    fonte="execuções do canal, arquivos de cada vídeo e registro de chamadas" vazio={vazio}
    nota="Tokens só existem para vídeos gerados desde 28/11, quando o registro de chamadas entrou.">
    <TabelaDados colunas={colunas} linhas={fluxos} chave={chaveDe} legenda={titulo} aoClicarLinha={(f) => aoSelecionar(chaveDe(f))} vazio={SEM_EXECUCAO}/>
  </PainelGrafico>;
}

// ---------------------------------------------------------------- detalhe

function Detalhe({ canal, fluxo, versoes, fuso, aoFechar, focar, fontes, aoSalvarAlvo }: {
  focar: React.MutableRefObject<boolean>; canal: string; fluxo: FluxoAnalise; versoes: FluxoAnalise[]; fuso: string; aoFechar: () => void;
  fontes: FontesFluxos; aoSalvarAlvo: (a: AlvoDefinido) => void;
}) {
  const guardado = fluxo.metrica_alvo ?? "";
  const [valorAlvo, setValorAlvo] = useState<string>(guardado);
  const [salvando, setSalvando] = useState(false);
  const [erroAlvo, setErroAlvo] = useState<string | null>(null);
  const [alvoSalvo, setAlvoSalvo] = useState(false);
  const seletorAlvo = useRef<HTMLSelectElement>(null);
  const devolverFoco = useRef(false);
  useEffect(() => { setValorAlvo(guardado); setErroAlvo(null); }, [guardado, fluxo.fluxo_id, fluxo.versao]);
  useEffect(() => { setAlvoSalvo(false); }, [fluxo.fluxo_id, fluxo.versao]);
  // O botão some do alcance enquanto salva: o foco volta ao seletor quando ele reabilita.
  useEffect(() => {
    if (!salvando && devolverFoco.current) { devolverFoco.current = false; seletorAlvo.current?.focus(); }
  }, [salvando]);
  async function salvarAlvo() {
    if (!fluxo.versao) return;
    setSalvando(true);
    setErroAlvo(null);
    setAlvoSalvo(false);
    devolverFoco.current = true;
    try {
      const resposta = await fontes.definirAlvo(canal, fluxo.fluxo_id, fluxo.versao, valorAlvo === "" ? null : (valorAlvo as MetricaAlvo));
      aoSalvarAlvo(resposta);
      setAlvoSalvo(true);
    } catch (erro) {
      setValorAlvo(guardado);
      setErroAlvo(mensagemDeErro(erro, "Não foi possível salvar a métrica-alvo."));
    } finally {
      setSalvando(false);
    }
  }
  const metricaAlvo: MetricaPublico = fluxo.metrica_alvo_efetiva ?? "views_d7";
  const { nome: nomeAlvo, unidade: unidadeAlvo, formatar: formatarAlvo } = ROTULOS_METRICA[metricaAlvo];
  const medianaAlvo = medianaPublico(fluxo, metricaAlvo);
  type LinhaPublico = { chave: string; video: string; valor: number };
  const temasAlvo = new Map(fluxo.pontos.map((p) => [p.run_id, p.tema]));
  const linhasAlvo: LinhaPublico[] = fluxo.publico.pontos.flatMap((p) => {
    const v = valorDoPonto(p, metricaAlvo);
    return v === null ? [] : [{ chave: p.video_id, video: temasAlvo.get(p.run_id) ?? p.video_id, valor: paraExibicao(metricaAlvo, v) }];
  });
  const colunasAlvo: ColunaTabela<LinhaPublico>[] = [
    { id: "video", titulo: "Vídeo", valor: (l) => l.video },
    { id: "valor", titulo: unidadeAlvo, numerica: true, valor: (l) => l.valor, celula: (l) => formatarAlvo(l.valor) },
  ];
  const titulo = useRef<HTMLHeadingElement>(null);
  const chave = chaveDe(fluxo);
  useEffect(() => {
    if (!focar.current) return;
    focar.current = false;
    titulo.current?.focus();
  }, [chave, focar]);
  // Esc com o foco dentro do detalhe fecha; listener nativo porque a seção não é um controle.
  const raiz = useRef<HTMLElement>(null);
  const fecharRef = useRef(aoFechar);
  useEffect(() => { fecharRef.current = aoFechar; });
  useEffect(() => {
    const el = raiz.current;
    if (!el) return;
    const aoTeclar = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); fecharRef.current(); } };
    el.addEventListener("keydown", aoTeclar);
    return () => el.removeEventListener("keydown", aoTeclar);
  }, []);

  const tom = { experimental: "neutral", aprovado: "ok", rebaixado: "fail" } as const;
  const falhas = Object.entries(fluxo.producao.falhas).sort((a, b) => b[1] - a[1]);
  const notas = Object.entries(fluxo.producao.notas).filter(([, n]) => n.total > 0)
    .map(([dimensao, n]) => ({ id: dimensao, rotulo: ROTULO_DIMENSAO[dimensao] ?? dimensao, total: n.total, porVideo: n.por_video }));
  const dia = (iso: string) => { const [, m, d] = diaLocal(iso, fuso).split("-"); return `${d}/${m}`; };
  const tituloExecucoes = `Execuções de ${nomeDoFluxo(fluxo)}`;
  const tituloNotas = `Notas do revisor em ${nomeDoFluxo(fluxo)}`;

  const colunasExec: ColunaTabela<PontoProducao>[] = [
    { id: "data", titulo: "Data", valor: (p) => dia(p.criado_em) },
    { id: "tema", titulo: "Tema", valor: (p) => p.tema ?? "Sem tema" },
    { id: "estado", titulo: "Estado", valor: (p) => p.status === "failed" ? "Falhou" : "Concluído" },
    { id: "falha", titulo: "Falha", valor: (p) => p.status === "failed"
      ? `${rotuloFalha(p.falha_codigo)}${p.falha_etapa ? ` (${stageStatus(p.falha_etapa as StageName)})` : ""}` : "—" },
    { id: "rodadas", titulo: "Rodadas", numerica: true, valor: (p) => p.rodadas },
    { id: "tempo", titulo: "Tempo", numerica: true, valor: (p) => p.minutos_maquina, celula: (p) => duracaoCurta(p.minutos_maquina) },
    { id: "tokens", titulo: "Tokens", numerica: true, valor: (p) => p.tokens, celula: (p) => p.tokens === null ? "—" : numeroCompacto(p.tokens) },
    { id: "abrir", titulo: "Execução", valor: () => null, celula: (p) => <Link href={urlRun(canal, p.run_id)}>Abrir</Link> },
  ];
  const colunasNotas: ColunaTabela<(typeof notas)[number]>[] = [
    { id: "dimensao", titulo: "Dimensão", valor: (n) => n.rotulo },
    { id: "total", titulo: "Total", numerica: true, valor: (n) => n.total },
    { id: "por_video", titulo: "Por vídeo", numerica: true, valor: (n) => n.porVideo, celula: (n) => umaCasa.format(n.porVideo) },
  ];

  return <section className="panel fluxos-detalhe" data-testid="fluxos-selecionado" data-chave={chave}
    aria-labelledby="fluxos-detalhe-titulo" ref={raiz}>
    <header className="fluxos-detalhe-topo">
      <div className="fluxos-detalhe-nome">
        <h2 id="fluxos-detalhe-titulo" ref={titulo} tabIndex={-1}>{nomeDoFluxo(fluxo)}</h2>
        <span className={`badge badge-${tom[fluxo.estado]}`}><span className="badge-dot" aria-hidden="true"/>{ROTULO_ESTADO[fluxo.estado]}</span>
      </div>
      <div className="fluxos-detalhe-acoes">
        <Link href={`/canais/${encodeURIComponent(canal)}/mente?aba=experimentos`}>Decidir na aba Experimentos</Link>
        <button type="button" className="btn btn-sm" onClick={aoFechar}>Fechar</button>
      </div>
    </header>

    {fluxo.descricao && <p className="fluxos-detalhe-descricao">{fluxo.descricao}</p>}
    {fluxo.instrucoes === null ? <p className="fluxos-detalhe-vazio">Sem instruções próprias</p>
      : <details className="fluxos-detalhe-instrucoes"><summary>Instruções do fluxo</summary><pre>{fluxo.instrucoes}</pre></details>}

    <div className="fluxos-detalhe-bloco">
      <h3>Versões deste fluxo</h3>
      <ul className="fluxos-detalhe-versoes">
        {versoes.map((v) => <li key={chaveDe(v)}>
          <span>{v.versao ? v.versao.slice(0, 8) : "sem versão"}{v.atual ? " · atual" : ""}</span>
          <span className={`badge badge-${tom[v.estado]}`}><span className="badge-dot" aria-hidden="true"/>{ROTULO_ESTADO[v.estado]}</span>
          <span>{ROTULO_ORIGEM[v.origem]}</span>
        </li>)}
      </ul>
    </div>

    <div className="fluxos-detalhe-bloco">
      <h3>Métrica-alvo</h3>
      <div className="fluxos-detalhe-alvo">
        <label className="filtro-painel">
          <span className="filtro-rotulo">Métrica-alvo</span>
          <select ref={seletorAlvo} value={valorAlvo} onChange={(e) => { setValorAlvo(e.target.value); setAlvoSalvo(false); }} disabled={salvando || !fluxo.versao}>
            <option value="">Do código</option>
            {METRICAS_ALVO.map((m) => <option key={m} value={m}>{ROTULO_CURTO_METRICA[m]}</option>)}
          </select>
        </label>
        <button type="button" className="btn btn-sm" disabled={salvando || !fluxo.versao || valorAlvo === guardado} onClick={() => void salvarAlvo()}>
          Salvar métrica-alvo</button>
      </div>
      {erroAlvo && <p className="insight-alert" role="alert">{erroAlvo}</p>}
      <p className="fluxos-detalhe-vazio" role="status">{alvoSalvo ? "Métrica-alvo salva." : ""}</p>
      <p className="fluxos-detalhe-vazio">{`Público em ${nomeAlvo} · ${medianaAlvo.mediana === null ? "sem mediana" : `mediana ${formatarAlvo(paraExibicao(metricaAlvo, medianaAlvo.mediana))}`} · n=${medianaAlvo.amostra}`}</p>
      <TabelaDados colunas={colunasAlvo} linhas={linhasAlvo} chave={(l) => l.chave} legenda={`Público de ${nomeDoFluxo(fluxo)} na métrica-alvo`} vazio="Nenhum vídeo com a métrica lida."/>
    </div>

    <div className="fluxos-detalhe-bloco">
      <h3>Execuções</h3>
      <TabelaDados colunas={colunasExec} linhas={fluxo.pontos} chave={(p) => p.run_id} legenda={tituloExecucoes} vazio={SEM_EXECUCAO}/>
    </div>

    <div className="fluxos-detalhe-bloco">
      <h3>Falhas</h3>
      {falhas.length === 0 ? <p className="fluxos-detalhe-vazio">Nenhuma falha</p>
        : <ul className="fluxos-detalhe-falhas">{falhas.map(([codigo, n]) =>
          <li key={codigo}>{`${n} ${n === 1 ? "falha" : "falhas"}: ${rotuloFalha(codigo)}`}</li>)}</ul>}
    </div>

    <div className="fluxos-detalhe-bloco">
      <h3>Notas do revisor</h3>
      <TabelaDados colunas={colunasNotas} linhas={notas} chave={(n) => n.id} legenda={tituloNotas} vazio="Nenhuma nota registrada neste fluxo."/>
    </div>
  </section>;
}
