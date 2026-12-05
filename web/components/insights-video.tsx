"use client";
import { useCallback, useState } from "react";
import { Atualizacao, DIA_DA_MUDANCA, MEDIDAS_DIA, Observacoes, useLeitura } from "./leitura-insights";
import {
  PERIODOS_VIDEO, comConsulta, comPeriodo, dataCivil, dataPublicacao, intervaloCurto, numero, periodoDaConsulta,
  somentePeriodo, type Detalhe, type HistoricoVideo, type PeriodoVideo,
} from "../lib/insights";
import { numeroCompacto, percentual, tempoDeVideo } from "../lib/graficos";
import {
  FiltrosPainel, GraficoBarrasOrdenadas, GraficoColunas, GraficoLinha, Indicador, Indicadores, PainelGrafico, TabelaDados,
  type ColunaTabela,
} from "./graficos";
import Link from "next/link";
import { useRouter } from "next/navigation";

const traco = (v: number | null | undefined) => v == null ? "—" : numero(v);
const MEDIDA_VIEWS = MEDIDAS_DIA.find(m => m.id === "views")!;
const LIMITE_DIAS_DESENHADOS = 93;

type Ponto = NonNullable<HistoricoVideo["retencao"]>["pontos"][number];
type Dia = HistoricoVideo["dias"][number];
type Origem = HistoricoVideo["trafego"][number];

function Indicadores_({h}: {h: HistoricoVideo}) {
  const t = h.totais;
  const formato = h.formato === "short" ? "dos Shorts" : h.formato === "longo" ? "dos longos" : "do formato";
  const segundos = h.retencao?.abertura_segundos ?? (h.formato === "short" ? 3 : 30);
  const abertura = h.retencao?.abertura ?? null;
  const pctVideo = h.duracao_s && h.duracao_s > 0
    ? (t.percentual_assistido ?? (t.duracao_media_s != null ? (t.duracao_media_s / h.duracao_s) * 100 : null)) : null;
  return <Indicadores>
    <Indicador rotulo="Views" valor={traco(t.views)}
      detalhe={h.razao != null && h.mediana_formato.valor != null
        ? `${h.razao.toLocaleString("pt-BR", {maximumFractionDigits: 1})}× a mediana ${formato} (${numero(h.mediana_formato.valor)})` : undefined}/>
    <Indicador rotulo={`Ainda assistindo aos ${segundos} s`} valor={abertura == null ? "—" : percentual(abertura)}
      detalhe={abertura == null ? undefined : "lido da curva de retenção"}/>
    <Indicador rotulo="Duração média" valor={t.duracao_media_s == null ? "—" : tempoDeVideo(t.duracao_media_s)}
      detalhe={pctVideo == null ? undefined : `${pctVideo.toLocaleString("pt-BR", {maximumFractionDigits: 1})}% do vídeo`}/>
    <Indicador rotulo="Minutos assistidos" valor={traco(t.minutos)} detalhe="no período"/>
    <Indicador rotulo="Comentários" valor={traco(t.comentarios)}
      detalhe={t.curtidas == null ? undefined : `${numero(t.curtidas)} ${t.curtidas === 1 ? "curtida" : "curtidas"}`}/>
  </Indicadores>;
}

function fonteDosTotais(h: HistoricoVideo) {
  const dias = h.periodo === "d7" ? 7 : h.periodo === "d28" ? 28 : null;
  const o = h.totais.origem;
  const manual = h.totais.janela_origem === "manual";
  const janela = `janela ${h.fechado ? "fechada " : ""}${dias ? `de ${dias} dias` : "da publicação"}`;
  const base = o === "janela"
    ? (manual ? `Fonte: Medição manual, ${janela}` : `Fonte: YouTube Analytics, ${janela}`)
    : o === "dias" ? "Fonte: YouTube Analytics, soma dos dias lidos"
      : manual ? "Fonte: Medição manual e soma dos dias do YouTube Analytics" : "Fonte: YouTube Analytics, janela e soma dos dias";
  const quando = h.coleta.coletado_em ? new Date(h.coleta.coletado_em) : null;
  const lido = quando && !Number.isNaN(quando.getTime())
    ? ` · lido em ${quando.toLocaleString("pt-BR", {dateStyle: "short", timeStyle: "short"})}` : "";
  return base + lido;
}

function Retencao({h}: {h: HistoricoVideo}) {
  const r = h.retencao;
  const duracao = h.duracao_s && h.duracao_s > 0 ? h.duracao_s : null;
  const views = h.totais.views;
  const x = (ponto: number) => duracao ? (ponto / 100) * duracao : ponto;
  const posicao = (ponto: number) => duracao ? tempoDeVideo(x(ponto)) : `${ponto}% do vídeo`;
  const pct = (v: number | null) => v == null ? null : v * 100;
  const nota = views != null && views < 100
    ? `Com ${numero(views)} ${views === 1 ? "view" : "views"}, cada degrau da curva é uma ou duas pessoas.`
    : views != null ? `Base: ${numero(views)} views` : undefined;
  const colunas: ColunaTabela<Ponto>[] = [
    {id: "ponto", titulo: duracao ? "Posição no vídeo" : "Ponto do vídeo", numerica: true, valor: p => p.ponto, celula: p => posicao(p.ponto)},
    {id: "proporcao", titulo: "Ainda assistindo", numerica: true, valor: p => p.proporcao, celula: p => percentual(p.proporcao)},
    ...(r?.pontos.some(p => p.relativa != null) ? [{
      id: "relativa", titulo: "Retenção relativa (0 a 1)", numerica: true, valor: (p: Ponto) => p.relativa,
      celula: (p: Ponto) => p.relativa == null ? "—" : p.relativa.toLocaleString("pt-BR", {maximumFractionDigits: 2}),
    }] : []),
  ];
  const abertura = r?.abertura ?? null;
  return <PainelGrafico titulo="Retenção: quem continua assistindo" subtitulo="parcela do público em cada ponto do vídeo"
    fonte="YouTube Analytics, audienceWatchRatio em 100 pontos do vídeo" lidoEm={r?.lida_em} nota={nota}
    vazio={r ? null : "Curva ainda não coletada"}
    tabela={r ? <TabelaDados colunas={colunas} linhas={r.pontos} chave={p => String(p.ponto)} legenda="Retenção por ponto do vídeo" alturaMaxima={320}/> : undefined}>
    {r && <GraficoLinha rotulo="Curva de retenção do vídeo" dominioX={[0, duracao ?? 100]} maxY={100}
      series={[{id: "retencao", rotulo: "Ainda assistindo", cor: "var(--mark)", area: true,
        pontos: r.pontos.map(p => ({x: x(p.ponto), y: pct(p.proporcao)}))}]}
      formatarX={v => duracao ? tempoDeVideo(v) : `${Math.round(v)}%`}
      formatarY={v => `${numeroCompacto(v)}%`}
      marcadores={duracao ? [{x: r.abertura_segundos, rotulo: `${r.abertura_segundos} s`,
        detalhe: abertura == null ? undefined : `${percentual(abertura)} ainda assistindo`}] : []}
      faixas={duracao ? h.secoes.map(s => ({de: s.inicio_s, ate: s.fim_s, rotulo: nomeDaSecao(s.secao), detalhe: s.titulo})) : []}/>}
  </PainelGrafico>;
}

const SECAO_ACENTUADA: Record<string, string> = { Tensao: "Tensão", Filosofo: "Filósofo", Aplicacao: "Aplicação" };
export function nomeDaSecao(secao: string): string { return SECAO_ACENTUADA[secao] ?? secao; }

/** Dias do intervalo, em ordem; dia sem registro fica sem valor (não vira zero). */
function diasDoIntervalo(h: HistoricoVideo) {
  if (h.dias.length === 0) return [];
  const primeiro = Date.parse(h.inicio.slice(0, 10));
  const ultimo = Date.parse((h.fim ?? h.dias[h.dias.length - 1].dia).slice(0, 10));
  const total = Math.round((ultimo - primeiro) / 86400000) + 1;
  if (!(total >= 1)) return [];
  return Array.from({length: total}, (_, i) => new Date(primeiro + i * 86400000).toISOString().slice(0, 10));
}

function ViewsPorDia({h}: {h: HistoricoVideo}) {
  const dias = diasDoIntervalo(h);
  const desenhar = dias.length > 0 && dias.length <= LIMITE_DIAS_DESENHADOS;
  const valores = new Map(h.dias.map(d => [d.dia, d.views]));
  const colunas: ColunaTabela<Dia>[] = [
    {id: "dia", titulo: "Dia", valor: d => d.dia, celula: d => dataCivil(d.dia)},
    {id: "views", titulo: "Views", numerica: true, valor: d => d.views},
    {id: "minutos", titulo: "Minutos", numerica: true, valor: d => d.minutos},
  ];
  const tabela = <TabelaDados colunas={colunas} linhas={h.dias} chave={d => d.dia} legenda="Views por dia" alturaMaxima={320}/>;
  const marca = MEDIDA_VIEWS.afetadaPelaMudanca && dias.includes(DIA_DA_MUDANCA);
  return <PainelGrafico titulo="Views por dia" subtitulo={PERIODOS_VIDEO.find(p => p.valor === h.periodo)?.rotulo}
    fonte="YouTube Analytics, views por dia do fuso do Analytics"
    nota={`${h.dias_gravados} ${h.dias_gravados === 1 ? "dia" : "dias"} com registro`}
    lidoEm={h.coleta.coletado_em}
    vazio={h.dias.length === 0 ? "Dias ainda não coletados" : null}
    tabela={desenhar ? tabela : undefined}>
    {desenhar ? <GraficoColunas rotulo="Views por dia" unidade="views" unidadeSingular="view"
      series={[{id: "views", rotulo: "Views", cor: "var(--mark)"}]}
      colunas={dias.map(dia => ({id: dia, rotulo: dia.slice(8, 10) + "/" + dia.slice(5, 7), valores: {views: valores.get(dia) ?? null}}))}
      destaque={marca ? {id: DIA_DA_MUDANCA, texto: "Contagem de views mudou"} : undefined}/> : tabela}
  </PainelGrafico>;
}

function Trafego({h}: {h: HistoricoVideo}) {
  const total = h.trafego.reduce((s, o) => s + o.views, 0);
  const colunas: ColunaTabela<Origem>[] = [
    {id: "origem", titulo: "Origem", valor: o => o.rotulo},
    {id: "views", titulo: "Views", numerica: true, valor: o => o.views},
    {id: "minutos", titulo: "Minutos", numerica: true, valor: o => o.minutos},
    {id: "parcela", titulo: "Parcela", numerica: true, valor: o => total > 0 ? o.views / total : null,
      celula: o => total > 0 ? percentual(o.views / total) : "—"},
  ];
  const periodo = h.trafego_periodo;
  return <PainelGrafico titulo="De onde vieram as views"
    subtitulo={periodo ? `período lido: ${intervaloCurto(periodo.inicio, periodo.fim)}` : undefined}
    fonte="YouTube Analytics, origem do tráfego" lidoEm={h.coleta.coletado_em}
    nota={`${numero(total)} views em ${h.trafego.length} ${h.trafego.length === 1 ? "origem" : "origens"}`}
    vazio={h.trafego.length === 0 ? "Origem do tráfego ainda não coletada" : null}
    tabela={h.trafego.length > 0 ? <TabelaDados colunas={colunas} linhas={h.trafego} chave={o => o.origem} legenda="Origem do tráfego"/> : undefined}>
    <GraficoBarrasOrdenadas rotulo="Origem do tráfego" unidade="views"
      itens={h.trafego.map(o => ({id: o.origem, rotulo: o.rotulo, valor: o.views,
        detalhe: o.minutos == null ? undefined : `${numero(o.minutos)} min`}))}/>
  </PainelGrafico>;
}

export function InsightsVideo({canal,videoId,consulta}:{canal:string;videoId:string;consulta:string}) {
  const [versao,setVersao] = useState(0);
  const router = useRouter();
  const atualizar = useCallback(()=>setVersao(n=>n+1),[]);
  const base = "/canais/"+encodeURIComponent(canal);
  const caminho = base+"/videos/"+encodeURIComponent(videoId);
  const periodo = periodoDaConsulta(consulta);
  const {dados,erro} = useLeitura<Detalhe>(comConsulta("/api"+caminho,somentePeriodo(consulta)),versao);
  const hist = useLeitura<HistoricoVideo>("/api"+caminho+"/historico?periodo="+periodo,versao);
  const h = hist.dados;
  const manuais = dados ? [...dados.janelas.d7, ...dados.janelas.d28].filter(o => o.origem === "Medição manual") : [];
  const formatoRotulo = h?.formato === "short" ? "Short" : h?.formato === "longo" ? "Longo" : null;
  return <main className="channel-page">
    <Link className="insight-back" href={comConsulta(base,consulta)}>Voltar ao catálogo</Link>
    {erro && <div className="insight-alert" role="alert">{erro} <button className="btn" onClick={atualizar}>Tentar novamente</button></div>}
    {hist.erro && <div className="insight-alert" role="alert">{hist.erro} <button className="btn" onClick={atualizar}>Tentar novamente</button></div>}
    {dados ? <>
      <header className="episode-header">
        {dados.video.thumbnail && <img alt="" src={dados.video.thumbnail}/>}
        <div><h1>{dados.video.titulo}</h1>
          <div className="video-badges">
            {formatoRotulo && <span className="badge badge-neutral">{formatoRotulo}{h?.duracao_s ? ` · ${tempoDeVideo(h.duracao_s)}` : ""}</span>}
            <span className="badge badge-neutral">Publicado em {dataPublicacao(dados.video.publicado_em)}</span>
            {h?.fluxo_nome && <span className="badge badge-neutral">Fluxo {h.fluxo_nome}</span>}
          </div>
          <p>Totais no YouTube, desde a publicação: {numero(dados.video.views_total)} visualizações · {numero(dados.video.comentarios_total)} comentários · {numero(dados.video.curtidas_total)} curtidas</p>
          <a className="btn" href={"https://www.youtube.com/watch?v=" + encodeURIComponent(videoId)} target="_blank" rel="noreferrer">Ver no YouTube</a>
        </div>
      </header>
      <div className="insight-toolbar">
        <Atualizacao canal={canal} consulta={consulta} videoId={videoId} estado={dados.estado} ultima={dados.ultima_atualizacao} atualizar={atualizar}/>
      </div>
    </> : !erro && <p role="status">Carregando episódio…</p>}
    <div className="video-periodo">
      <FiltrosPainel filtros={[{id: "periodo", rotulo: "Período", tipo: "segmentado", valor: periodo,
        opcoes: PERIODOS_VIDEO.map(p => ({valor: p.valor, rotulo: p.rotulo}))}]}
        aoMudar={(_, v) => router.push(comConsulta(caminho, comPeriodo(consulta, v as PeriodoVideo)))}/>
      {h && <>
        <span className="video-intervalo">{intervaloCurto(h.inicio, h.fim)}</span>
        {h.periodo !== "tudo" && (h.fechado ? <span className="badge badge-ok">{h.periodo === "d7" ? "7" : "28"} dias fechados</span>
          : <span className="badge badge-warn">Janela ainda aberta</span>)}
        {h.totais.origem !== "janela" && <span className="video-nota">Soma dos dias lidos</span>}
      </>}
    </div>
    {h ? <>
      <section className="insight-resumo" aria-label="Indicadores do vídeo"><Indicadores_ h={h}/>
        <p className="video-nota video-fonte">{fonteDosTotais(h)}</p></section>
      <div className="video-bloco"><Retencao h={h}/></div>
      <div className="video-grade"><ViewsPorDia h={h}/><Trafego h={h}/></div>
    </> : !hist.erro && <p role="status">Carregando histórico…</p>}
    {dados?.episodio_board && <section className="panel board-origin" aria-labelledby="board-origin-title">
      <div className="insight-section-header"><h2 id="board-origin-title">Pauta de origem</h2>
        <span>Revisão {dados.episodio_board.revisao} do Board</span></div>
      <dl className="board-angle">
        <div><dt>Promessa</dt><dd>{dados.episodio_board.promessa || "Sem promessa"}</dd></div>
        <div><dt>Recorte</dt><dd>{dados.episodio_board.recorte || "Sem recorte"}</dd></div>
        <div><dt>Abertura aprovada</dt><dd>{dados.episodio_board.abertura || "Sem abertura registrada"}</dd></div>
        {dados.episodio_board.decisao && <div><dt>Decisão após a pesquisa</dt><dd>{
          dados.episodio_board.decisao === "aceitar" ? "Recorte proposto pelas fontes aceito" :
            dados.episodio_board.decisao === "editar" ? "Pauta editada à luz das fontes" : "Encaminhamento cancelado"}</dd></div>}
        {dados.episodio_board.abertura_sha256 && <div><dt>Versão da abertura</dt>
          <dd><code>{dados.episodio_board.abertura_sha256.slice(0, 12)}</code></dd></div>}
      </dl>
    </section>}
    {manuais.length > 0 && <section className="panel evidence-list"><h2>Medições manuais</h2>
      <Observacoes itens={manuais} base={base} consulta={consulta}/>
    </section>}
  </main>;
}
