"use client";
import { useEffect, useState } from "react";
import { ApiError, studioRequest } from "../lib/api";
import { comConsulta, dataCivil, inscritosLiquidosDoDia, numero, somentePeriodo, type Dia, type Observacao } from "../lib/insights";
import { IconRefresh } from "./icons";
import { FiltrosPainel, GraficoColunas, PainelGrafico, TabelaDados, type ColunaTabela, type Filtro } from "./graficos";

export function useLeitura<T>(url: string, versao: number) {
  const [resposta,setResposta] = useState<{url:string;dados:T} | null>(null);
  const [falha,setFalha] = useState<{url:string;mensagem:string;codigo?:string} | null>(null);
  useEffect(()=>{
    const controller=new AbortController();
    studioRequest<T>(url,{signal:controller.signal}).then(dados=>{
      if(!controller.signal.aborted) {setResposta({url,dados});setFalha(null);}
    }).catch(e=>{
      if(controller.signal.aborted) return;
      const erroApi = e instanceof ApiError ? e.failure : undefined;
      if (erroApi && ([401,403,404].includes(erroApi.status) || erroApi.code === "cursor_desatualizado")) setResposta(null);
      setFalha({url,mensagem:e instanceof Error ? e.message : "Falha temporária de leitura.",codigo:erroApi?.code});
    });
    return ()=>controller.abort();
  },[url,versao]);
  const falhaAtual = falha?.url === url ? falha : null;
  return {dados:resposta?.url === url ? resposta.dados : null, erro:falhaAtual?.mensagem ?? "", codigoErro:falhaAtual?.codigo};
}

const estados: Record<string,string> = {
  sincronizando:"Sincronização em andamento.",sem_autorizacao:"Autorize o acesso aos indicadores do YouTube.",
  sem_dados:"Sem dados no período.",canal_vazio:"Nenhum vídeo público neste canal.",atrasado:"A fonte ainda não cobriu todo o período.",
  falha_temporaria:"Falha temporária ao atualizar o histórico.",reconectar:"A conexão com o YouTube precisa ser renovada.",
  api_desativada:"Ative a YouTube Analytics API no projeto Google Cloud para carregar os indicadores do período.",
};

export function Atualizacao({canal,consulta,estado,estadoCatalogo,ultima,atualizar,videoId}:{
  canal:string;consulta:string;videoId?:string;estado?:string;estadoCatalogo?:string;ultima?:string|null;atualizar:()=>void;
}) {
  const [erro,setErro] = useState("");
  const [enviando,setEnviando] = useState(false);
  const pendente = estado === "sincronizando" || estadoCatalogo === "sincronizando";
  useEffect(()=>{
    if(!pendente) return;
    const timer=window.setInterval(atualizar,3500);
    return ()=>window.clearInterval(timer);
  },[pendente,atualizar]);
  async function sincronizar(){
    setEnviando(true);setErro("");
    try {
      const params = new URLSearchParams(somentePeriodo(consulta));
      if (videoId) params.set("video_id",videoId);
      await studioRequest(comConsulta("/api/canais/"+encodeURIComponent(canal)+"/sincronizacoes",params.toString()),{method:"POST"});
      atualizar();
    } catch(e){setErro(e instanceof Error ? e.message : "Falha ao iniciar sincronização.");}
    finally {setEnviando(false);}
  }
  return <div className="reading-status">
    <span>{ultima ? "Última atualização válida · "+new Date(ultima).toLocaleString("pt-BR") : "Ainda sem leitura confirmada"}</span>
    <button className="btn" onClick={sincronizar} disabled={enviando || pendente}><IconRefresh size={15}/>{enviando || pendente ? "Atualizando…" : "Atualizar histórico"}</button>
    {[...new Set([estado,estadoCatalogo])].map(s=>s && estados[s] && <span key={s} role="status">{estados[s]}</span>)}
    {estado === "api_desativada" && <a href="https://console.cloud.google.com/apis/library/youtubeanalytics.googleapis.com" target="_blank" rel="noreferrer">Abrir configuração no Google Cloud</a>}
    {(estado === "reconectar" || estado === "sem_autorizacao" || estadoCatalogo === "reconectar")
      && <span>Reconecte o canal pelo aviso no topo da página.</span>}
    {erro && <span role="alert">{erro}</span>}
  </div>;
}

type MedidaDia = "views" | "views_engajadas" | "minutos" | "inscritos_liquidos" | "comentarios" | "curtidas";
export const MEDIDAS_DIA: {id: MedidaDia; nome: string; unidade: string; singular?: string; afetadaPelaMudanca?: boolean; valor: (d: Dia) => number | null | undefined}[] = [
  {id: "views", nome: "Visualizações", unidade: "views", afetadaPelaMudanca: true, valor: (d) => d.views},
  {id: "views_engajadas", nome: "Visualizações engajadas", unidade: "views engajadas", singular: "view engajada", valor: (d) => d.views_engajadas},
  {id: "minutos", nome: "Minutos assistidos", unidade: "min", afetadaPelaMudanca: true, valor: (d) => d.minutos},
  {id: "inscritos_liquidos", nome: "Inscritos líquidos", unidade: "inscritos", singular: "inscrito",
    valor: (d) => d.inscritos_ganhos === undefined || d.inscritos_perdidos === undefined ? undefined : inscritosLiquidosDoDia(d)},
  {id: "comentarios", nome: "Comentários", unidade: "comentários", singular: "comentário", valor: (d) => d.comentarios},
  {id: "curtidas", nome: "Curtidas", unidade: "curtidas", singular: "curtida", valor: (d) => d.curtidas},
];
export const DIA_DA_MUDANCA = "2026-11-16";

export function SerieDiaria({serie, inicio, fim}:{serie:Dia[];inicio:string;fim:string}) {
  const [escolhida, setEscolhida] = useState<MedidaDia>("views");
  // Métrica ausente em todo o relatório (relatório antigo) não aparece no seletor.
  const disponiveis = MEDIDAS_DIA.filter(m => m.id === "views" || m.id === "minutos" || serie.some(d => m.valor(d) !== undefined));
  const medida = disponiveis.find(m => m.id === escolhida) ?? disponiveis[0];
  const valorDe = (d: Dia) => medida.valor(d) ?? null;
  const pontos = serie.filter(dia => valorDe(dia) !== null);
  const primeiro = Date.parse(inicio);
  const ultimo = Date.parse(fim);
  const totalDias = (ultimo - primeiro) / 86400000 + 1;
  // Intervalos longos seguem legíveis na tabela, sem comprimir centenas de barras.
  const desenhar = pontos.length > 0 && totalDias >= 1 && totalDias <= 93;
  const valores = new Map(serie.map(dia => [dia.dia, valorDe(dia)]));
  const dias = desenhar ? Array.from({length: totalDias}, (_, i) => new Date(primeiro + i * 86400000).toISOString().slice(0,10)) : [];
  const contemMudanca = dias.includes(DIA_DA_MUDANCA);

  const colunasTabela: ColunaTabela<Dia>[] = [
    {id: "dia", titulo: "Dia", valor: d => dataCivil(d.dia)},
    {id: medida.id, titulo: medida.nome, numerica: true, valor: valorDe},
  ];
  const tabela = <TabelaDados colunas={colunasTabela} linhas={serie} chave={d => d.dia} legenda={`${medida.nome} por dia`}/>;
  const filtro: Filtro = {id: "medida", rotulo: "Medida", tipo: "segmentado", valor: medida.id,
    opcoes: disponiveis.map(m => ({valor: m.id, rotulo: m.nome}))};
  const nota = `${serie.length} ${serie.length === 1 ? "dia" : "dias"} com registro`;

  return <div className="insight-trend">
    {serie.length > 0 && <FiltrosPainel filtros={[filtro]} aoMudar={(_, v) => setEscolhida(v as MedidaDia)}/>}
    <PainelGrafico titulo="Evolução diária" subtitulo={medida.nome} fonte="YouTube Analytics, por dia do fuso do Analytics" nota={nota}
      vazio={serie.length === 0 ? "A fonte ainda não retornou dados diários para este período." : null}
      tabela={desenhar ? tabela : undefined}>
      {desenhar ? <GraficoColunas
        series={[{id: medida.id, rotulo: medida.nome, cor: "var(--mark)"}]}
        colunas={dias.map(dia => ({id: dia, rotulo: dia.slice(8, 10) + "/" + dia.slice(5, 7), valores: {[medida.id]: valores.get(dia) ?? null}}))}
        rotulo="Evolução diária"
        unidade={medida.unidade}
        unidadeSingular={medida.singular}
        destaque={contemMudanca && medida.afetadaPelaMudanca ? {id: DIA_DA_MUDANCA, texto: "Contagem de views mudou"} : undefined}
      /> : tabela}
    </PainelGrafico>
  </div>;
}

export const nomes: Record<string,string> = {visualizacoes:"Visualizações",views:"Visualizações",minutos:"Tempo de exibição",minutos_assistidos:"Tempo de exibição",duracao_media:"Duração média",percentual_assistido:"Percentual assistido",views_engajadas:"Visualizações engajadas",curtidas:"Curtidas",comentarios:"Comentários",inscritos_ganhos:"Inscritos ganhos",inscritos_perdidos:"Inscritos perdidos"};

export function Observacoes({itens,base,consulta,grupo}:{grupo?:string;itens:Observacao[];base:string;consulta:string}) {
  return <div className="observations">{itens.length === 0 && <p>Nenhuma observação disponível.</p>}
    {itens.map((o,i)=><details id={[grupo,o.medida,itens.findIndex(item=>item.medida===o.medida)===i ? "" : i].filter(Boolean).join("-")} key={i} className="evidence-panel"><summary>{nomes[o.medida] ?? o.medida.replaceAll("_"," ")} · {numero(o.valor)}</summary>
      <dl>{Object.entries({"Unidade":o.unidade,"Fonte":o.origem,"Janela":dataCivil(o.inicio)+" – "+dataCivil(o.fim),
        "Intervalo observado":o.inicio_efetivo && o.fim_efetivo ? dataCivil(o.inicio_efetivo)+" – "+dataCivil(o.fim_efetivo) : "Indisponível",
        "Cobertura":o.cobertura == null ? "Indisponível" : o.cobertura+" dias","Denominador":o.denominador,"Leitura":o.lido_em && new Date(o.lido_em).toLocaleString("pt-BR")})
        .filter(([,v])=>v!=null).map(([k,v])=><div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      {o.video_id && <a href={comConsulta(base+"/videos/"+encodeURIComponent(o.video_id),consulta)}>Episódio {o.video_id}</a>}
      {o.evidencia?.startsWith(base+"?") || o.evidencia?.startsWith(base+"/videos/") ? <a href={o.evidencia}>Abrir evidência</a> : null}
    </details>)}
  </div>;
}
