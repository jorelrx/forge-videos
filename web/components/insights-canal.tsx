"use client";
import { useCallback, useState } from "react";
import { Atualizacao, Observacoes, SerieDiaria, useLeitura } from "./leitura-insights";
import {
  SENTIDO_DA_ORDEM, comConsulta, comOrdem, consultaDaLista, dataCivil, dataPublicacao, fluxosUnicos, inscritosLiquidosDoDia,
  numero, ordemValida, somentePeriodo, variacaoEntre, type Dia, type ListaVideos, type Resumo, type VideoCatalogo,
} from "../lib/insights";
import { percentual } from "../lib/graficos";
import { IconArrowRight, IconProduction } from "./icons";
import { GraficoBarrasOrdenadas, Indicador, Indicadores, PainelGrafico, TabelaDados, type ColunaTabela } from "./graficos";
import Link from "next/link";
import Form from "next/form";
import { useRouter } from "next/navigation";

const traco = (v: number | null | undefined) => v == null ? "—" : numero(v);
const pct1 = (v: number | null | undefined) => v == null ? "—" : v.toLocaleString("pt-BR", {maximumFractionDigits: 1}) + "%";

/** Série do minigráfico: ausente em todo o relatório = sem minigráfico. */
function serieDe(serie: Dia[], valor: (d: Dia) => number | null | undefined) {
  const valores = serie.map(valor);
  return valores.some(v => v !== undefined) ? valores.map(v => v ?? null) : undefined;
}

function IndicadoresCanal({dados}: {dados: Resumo}) {
  const anterior = dados.comparacao;
  const temSaldo = dados.serie.some(d => d.inscritos_ganhos !== undefined && d.inscritos_perdidos !== undefined);
  return <section className="insight-resumo" aria-label="Resumo do período">
    <div className="insight-section-header"><h2>Resumo do período</h2>
      <span>{dataCivil(dados.inicio)} – {dataCivil(dados.fim)}</span></div>
    <Indicadores>
      <Indicador rotulo="Visualizações" valor={traco(dados.views)} variacao={variacaoEntre(dados.views, anterior?.views)}
        serie={serieDe(dados.serie, d => d.views)}/>
      <Indicador rotulo="Minutos assistidos" valor={traco(dados.minutos)} variacao={variacaoEntre(dados.minutos, anterior?.minutos)}
        serie={serieDe(dados.serie, d => d.minutos)}/>
      <Indicador rotulo="Inscritos líquidos" valor={traco(dados.inscritos_liquidos)}
        detalhe={dados.inscritos_ganhos != null && dados.inscritos_perdidos != null ? `${numero(dados.inscritos_ganhos)} ganhos · ${numero(dados.inscritos_perdidos)} perdidos` : undefined}
        variacao={variacaoEntre(dados.inscritos_liquidos, anterior?.inscritos_liquidos)}
        serie={temSaldo ? serieDe(dados.serie, inscritosLiquidosDoDia) : undefined}/>
      <Indicador rotulo="Comentários" valor={traco(dados.comentarios)} variacao={variacaoEntre(dados.comentarios, anterior?.comentarios)}
        serie={serieDe(dados.serie, d => d.comentarios)}/>
    </Indicadores>
  </section>;
}

export function InsightsCanal({canal, consulta}:{canal:string;consulta:string}) {
  const router = useRouter();
  const [versao,setVersao] = useState(0);
  const atualizar = useCallback(()=>setVersao(n=>n+1),[]);
  const base = "/canais/"+encodeURIComponent(canal);
  const api = "/api"+base;
  const limpa = consultaDaLista(consulta);
  const parametros = new URLSearchParams(limpa);
  const resumo = useLeitura<Resumo>(comConsulta(api+"/resumo",somentePeriodo(consulta)),versao);
  const lista = useLeitura<ListaVideos>(comConsulta(api+"/videos",limpa),versao);
  const cursorDesatualizado = lista.codigoErro === "cursor_desatualizado";
  const erroLeitura = resumo.erro || (cursorDesatualizado ? "" : lista.erro);
  const dados = resumo.dados;
  const inicio = parametros.get("inicio") || dados?.inicio || "";
  const fim = parametros.get("fim") || dados?.fim || "";
  const persistidos = new URLSearchParams(limpa);
  if(inicio) persistidos.set("inicio",inicio);
  if(fim) persistidos.set("fim",fim);
  const query = persistidos.toString();
  const seguinte = new URLSearchParams(persistidos);
  if(lista.dados?.proximo_cursor) seguinte.set("cursor",lista.dados.proximo_cursor);

  const primeira = new URLSearchParams(persistidos);
  primeira.delete("cursor");
  const linkPrimeira = comConsulta(base, primeira.toString());
  const top = dados?.contribuicoes.filter(video => video.views != null)
    .sort((a,b) => b.views! - a.views!).slice(0,5) ?? [];
  const rankingIndisponivel = dados?.estado_ranking === "falha_temporaria";
  const linkDoVideo = (id: string) => comConsulta(base+"/videos/"+encodeURIComponent(id),query);

  const ordem = ordemValida(parametros.get("ordem"));
  const formato = parametros.get("formato") ?? "";
  const fluxoAtual = parametros.get("fluxo") ?? "";
  const fluxos = fluxosUnicos(lista.dados?.fluxos);
  if (fluxoAtual && !fluxos.some(f => f.id === fluxoAtual)) fluxos.push({id: fluxoAtual, nome: fluxoAtual});
  const misturaFormatos = (ordem === "percentual_assistido" || ordem === "retencao_abertura") && !formato;

  const colunas: ColunaTabela<VideoCatalogo>[] = [
    {id: "titulo", titulo: "Vídeo", ordenavel: true, valor: v => v.titulo, celula: v => <div className="catalogo-video">
      {v.thumbnail ? <img alt="" loading="lazy" src={v.thumbnail}/> : <span className="catalog-placeholder" aria-hidden="true"><IconProduction size={18}/></span>}
      <div>
        <Link href={linkDoVideo(v.video_id)}>{v.titulo}</Link>
        <small>{numero(v.views_total)} visualizações totais · {numero(v.curtidas_total)} curtidas · {v.run_id ? "Publicado pelo Forge" : "YouTube"}</small>
      </div></div>},
    {id: "data", titulo: "Publicação", ordenavel: true, valor: v => v.publicado_em, celula: v => dataPublicacao(v.publicado_em)},
    {id: "formato", titulo: "Formato", valor: v => v.formato ?? null, celula: v => v.formato === "longo" ? "Longo" : v.formato === "short" ? "Short" : "—"},
    {id: "fluxo", titulo: "Fluxo", valor: v => v.fluxo_nome ?? v.fluxo_id ?? null, celula: v => v.fluxo_nome ?? v.fluxo_id ?? "—"},
    {id: "resultado", titulo: "Views no período", numerica: true, ordenavel: true, valor: v => v.views, celula: v => traco(v.views)},
    {id: "views_d7", titulo: "Views D+7", numerica: true, ordenavel: true, valor: v => v.views_d7 ?? null, celula: v => traco(v.views_d7)},
    {id: "percentual_assistido", titulo: "% assistido", numerica: true, ordenavel: true, valor: v => v.percentual_assistido ?? null, celula: v => pct1(v.percentual_assistido)},
    {id: "retencao_abertura", titulo: "Retenção na abertura", numerica: true, ordenavel: true, valor: v => v.retencao_abertura ?? null, celula: v => percentual(v.retencao_abertura)},
    {id: "comentarios", titulo: "Comentários", numerica: true, ordenavel: true, valor: v => v.comentarios_total ?? null, celula: v => traco(v.comentarios_total)},
  ];

  return <main className="channel-page">
    <header className="insight-heading">
      <div><h1>Vídeos e insights</h1><p>Desempenho do canal e vídeos publicados.</p></div>
      <Link className="btn" href={base + "/producao"}>Abrir produção <IconArrowRight size={15}/></Link>
    </header>
    <div className="insight-toolbar">
    <Form className="catalog-filters period-filters" action={base}>
      {["busca","ordem","publicado_de","publicado_ate","formato","fluxo"].map(k=>parametros.get(k) && <input key={k} type="hidden" name={k} value={parametros.get(k)!}/>)}
      <label>Início do período<input key={inicio} type="date" name="inicio" defaultValue={inicio} required/></label>
      <label>Fim do período<input key={fim} type="date" name="fim" defaultValue={fim} required/></label>
      <button className="btn" type="submit">Aplicar período</button>
    </Form>
    <Atualizacao canal={canal} consulta={query} estado={dados?.estado} estadoCatalogo={dados?.estado_catalogo} ultima={dados?.ultima_atualizacao} atualizar={atualizar}/>
    </div>
    {erroLeitura && <div className="insight-alert" role="alert">{erroLeitura} <button className="btn" onClick={atualizar}>Tentar novamente</button></div>}
    {dados && <>
      <IndicadoresCanal dados={dados}/>
      <div className={top.length || rankingIndisponivel ? "insight-analysis with-ranking" : "insight-analysis"}>
        <SerieDiaria serie={dados.serie} inicio={dados.inicio} fim={dados.fim}/>
        {(top.length > 0 || rankingIndisponivel) && <div className="insight-ranking">
          <PainelGrafico titulo="Mais vistos no período" subtitulo="os cinco vídeos com mais visualizações"
            fonte="YouTube Analytics, ranking por vídeo" nota={dados.amostra != null ? `Amostra de ${dados.amostra} vídeos` : undefined}
            vazio={rankingIndisponivel ? "Ranking temporariamente indisponível. Use Atualizar histórico para tentar novamente." : null}
            tabela={<TabelaDados legenda="Mais vistos no período" chave={v => v.video_id} linhas={top} colunas={[
              {id: "video", titulo: "Vídeo", valor: v => v.titulo || "Vídeo " + v.video_id,
                celula: v => <Link href={linkDoVideo(v.video_id)}>{v.titulo || "Vídeo " + v.video_id}</Link>},
              {id: "views", titulo: "Visualizações", numerica: true, valor: v => v.views},
            ]}/>}>
            <GraficoBarrasOrdenadas rotulo="Mais vistos do período" unidade="views" unidadeSingular="view"
              itens={top.map(v => ({id: v.video_id, rotulo: v.titulo || "Vídeo " + v.video_id, valor: v.views!}))}/>
          </PainelGrafico>
        </div>}
      </div>
    </>}
    <section className="panel channel-catalog">
      <div className="insight-section-header"><h2>Catálogo de vídeos</h2>
        {dados?.ultima_atualizacao_catalogo && <span>Catálogo atualizado em {new Date(dados.ultima_atualizacao_catalogo).toLocaleString("pt-BR")}</span>}
      </div>
      <p className="catalog-definition">As visualizações do período dependem do Analytics. Os totais públicos de visualizações, comentários e curtidas são acumulados até a última atualização do catálogo. Views D+7 e % assistido vêm da janela dos 7 primeiros dias; a retenção na abertura mede os 30 primeiros segundos no longo e os 3 primeiros no Short.</p>
      <Form action={base} className="catalog-filters">
        {inicio && <input type="hidden" name="inicio" value={inicio}/>}
        {fim && <input type="hidden" name="fim" value={fim}/>}
        {parametros.get("ordem") && <input type="hidden" name="ordem" value={parametros.get("ordem")!}/>}
        <label>Buscar título<input type="search" name="busca" defaultValue={parametros.get("busca") ?? ""}/></label>
        <label>Publicado de<input type="date" name="publicado_de" defaultValue={parametros.get("publicado_de") ?? ""}/></label>
        <label>Publicado até<input type="date" name="publicado_ate" defaultValue={parametros.get("publicado_ate") ?? ""}/></label>
        <div className="catalog-campo"><label htmlFor="catalogo-formato">Formato</label>
          <select id="catalogo-formato" name="formato" defaultValue={formato}>
            <option value="">Todos</option><option value="longo">Longo</option><option value="short">Short</option>
          </select></div>
        <div className="catalog-campo"><label htmlFor="catalogo-fluxo">Fluxo</label>
          <select id="catalogo-fluxo" name="fluxo" key={fluxos.length} defaultValue={fluxoAtual}>
            <option value="">Todos os fluxos</option>
            {fluxos.map(f => <option key={f.id} value={f.id}>{f.nome}</option>)}
          </select></div>
        <button className="btn btn-primary" type="submit">Filtrar vídeos</button>
      </Form>
      {cursorDesatualizado && <div className="insight-alert" role="alert">
        {lista.erro} <Link className="btn" href={linkPrimeira} replace>Primeira página</Link>
      </div>}
      {misturaFormatos && <p className="catalog-nota" role="note">Longos e Shorts juntos: filtre por formato para comparar.</p>}
      {lista.dados ? <div className="catalog-results">
        <TabelaDados colunas={colunas} linhas={lista.dados.videos} chave={v => v.video_id} legenda="Catálogo de vídeos"
          vazio="Nenhum vídeo encontrado."
          ordem={{coluna: ordem, sentido: SENTIDO_DA_ORDEM[ordem]}}
          aoOrdenar={coluna => router.push(comConsulta(base, comOrdem(query, coluna)))}
          aoClicarLinha={v => router.push(linkDoVideo(v.video_id))}/>
      </div> : !lista.erro && <p className="insight-empty" role="status">Carregando catálogo…</p>}
      <div className="catalog-pagination">
        {parametros.has("cursor") && !cursorDesatualizado && <Link className="btn" href={linkPrimeira}>Primeira página</Link>}
        {lista.dados?.proximo_cursor && <Link className="btn" href={comConsulta(base,seguinte.toString())}>Próxima página</Link>}
      </div>
    </section>
    {dados && <section className="panel evidence-list"><h2>Fontes e cobertura</h2>
      <Observacoes itens={[...dados.observacoes, ...(dados.observacoes_metricas ?? [])]} base={base} consulta={query}/>
    </section>}
  </main>;
}
