"use client";

import Link from "next/link";
import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  caminhoAresta, casaBusca, casaFiltro, construirMapa, sequencia, vizinho,
  type Direcao, type FiltroSituacao, type Mapa, type NoMapa, type Situacao,
} from "../lib/mapa-conteudo";
import { imagemDoNo, type MidiaRun, type VideoPublicado } from "../lib/midia-mapa";
import { fontesPadrao, useMapaConteudo, type DetalheRun, type FontesMapa, type PassagemAcervo } from "../hooks/use-mapa-conteudo";
import { stageStatus } from "../lib/stage-map";
import type { StageName } from "../lib/contracts";
import { IconArrowRight, IconClose, IconMinus, IconPlus, IconProduction, IconRefresh } from "./icons";
import { DatasVideo, TagFormato } from "./formato-video";
import { publicacaoDaRun } from "../lib/publicacao-run";

const SITUACOES: { id: FiltroSituacao; rotulo: string }[] = [
  { id: "todas", rotulo: "Todos" },
  { id: "producao", rotulo: "Em produção" },
  { id: "atencao", rotulo: "Pausados" },
  { id: "falha", rotulo: "Com falha" },
  { id: "concluido", rotulo: "Concluídos" },
  { id: "proposta", rotulo: "Propostas" },
];

const ROTULO_SITUACAO: Record<Situacao, string> = {
  producao: "Em produção",
  atencao: "Pausado",
  falha: "Falhou",
  concluido: "Concluído",
  proposta: "Aguardando aprovação",
};

const ETAPAS: StageName[] = ["pesquisa", "roteiro", "plano_midia", "audio", "imagens", "montagem", "validacao"];

const ROTULO_ETAPA: Record<string, string> = {
  succeeded: "concluída",
  running: "em andamento",
  pausing: "pausando",
  paused: "pausada",
  failed: "falhou",
  interrupted: "interrompida",
  pending: "aguardando",
  invalidated: "refazer",
};

const TECLAS_DIRECAO: Record<string, Direcao> = {
  ArrowLeft: "esquerda", ArrowRight: "direita", ArrowUp: "cima", ArrowDown: "baixo",
};

const ZOOM_MIN = 0.2;
const ZOOM_MAX = 1.6;
const MINI_W = 168;
const MINI_H = 112;
/** Abaixo disto o texto dos cartões não se lê: a abertura começa no canto, legível. */
const ZOOM_LEITURA = 0.72;

interface Vista { x: number; y: number; k: number }

const limitar = (k: number) => Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, k));
const compacto = new Intl.NumberFormat("pt-BR", { notation: "compact", maximumFractionDigits: 1 });

function ajustar(mapa: Mapa, w: number, h: number): Vista {
  const k = limitar(Math.min(w / mapa.largura, h / mapa.altura, 1));
  return { k, x: (w - mapa.largura * k) / 2, y: Math.max(0, (h - mapa.altura * k) / 2) };
}

function vistaInicial(mapa: Mapa, w: number, h: number): Vista {
  const inteira = ajustar(mapa, w, h);
  if (inteira.k >= ZOOM_LEITURA) return inteira;
  return { k: ZOOM_LEITURA, x: 0, y: 0 };
}

function rotuloEtapa(no: NoMapa): string {
  if (no.tipo === "proposta") return "Ainda não aprovada";
  if (no.situacao === "concluido") return "Concluído";
  const etapa = no.etapa ? stageStatus(no.etapa) : ROTULO_SITUACAO[no.situacao];
  return `${etapa} · ${Math.round(no.progresso * 100)}%`;
}


function parametro(nome: string): string | null {
  if (typeof window === "undefined") return null;
  return new URLSearchParams(window.location.search).get(nome);
}

function linkYouTube(no: NoMapa, video: VideoPublicado): string {
  return no.tipo === "short"
    ? "https://www.youtube.com/shorts/" + encodeURIComponent(video.video_id)
    : "https://www.youtube.com/watch?v=" + encodeURIComponent(video.video_id);
}

export function MapaConteudo({ canal, fontes }: { canal: string; fontes?: FontesMapa }) {
  const fontesMapa = useMemo(() => fontes ?? fontesPadrao(), [fontes]);
  const { runs, propostas, midia, publicados, erro, recarregar, detalhe } = useMapaConteudo(fontesMapa, canal);
  const base = "/canais/" + encodeURIComponent(canal);
  const mapa = useMemo(() => construirMapa(runs ?? [], propostas), [runs, propostas]);
  const porId = useMemo(() => new Map(mapa.nos.map((n) => [n.id, n])), [mapa]);
  // A proposta guarda o runId do longo de origem: o vídeo publicado é dele, não dela.
  const publicadoDo = useCallback((no: NoMapa | null) => no && no.tipo !== "proposta" ? publicados[no.runId] : undefined,
    [publicados]);
  const midiaDo = useCallback((no: NoMapa | null) => no && no.tipo !== "proposta" ? midia[no.runId] : undefined, [midia]);
  const imagens = useMemo(() => Object.fromEntries(mapa.nos.map((no) => [
    no.id, imagemDoNo(no, midiaDo(no), publicadoDo(no)),
  ])), [mapa, midiaDo, publicadoDo]);

  const [selecionado, setSelecionado] = useState<string | null>(null);
  const [busca, setBusca] = useState("");
  const [filtro, setFiltro] = useState<FiltroSituacao>("todas");
  const [vista, setVista] = useState<Vista>({ x: 0, y: 0, k: 1 });
  const [suave, setSuave] = useState(false);
  const [tamanho, setTamanho] = useState({ w: 0, h: 0 });
  const viewport = useRef<HTMLDivElement>(null);
  const ajustado = useRef(false);
  const arrasto = useRef<{ x: number; y: number; vx: number; vy: number; moveu: boolean } | null>(null);
  const indiceBusca = useRef(0);
  const pronto = runs !== null;

  useEffect(() => {
    setSelecionado(parametro("no"));
  }, []);

  // O endereço guarda o cartão aberto: recarregar ou compartilhar volta nele.
  useEffect(() => {
    const url = new URL(window.location.href);
    if (selecionado) url.searchParams.set("no", selecionado);
    else url.searchParams.delete("no");
    window.history.replaceState(window.history.state, "", url);
  }, [selecionado]);

  useLayoutEffect(() => {
    const el = viewport.current;
    if (!el) return;
    const medir = () => setTamanho({ w: el.clientWidth, h: el.clientHeight });
    medir();
    if (typeof ResizeObserver === "undefined") return;
    const observador = new ResizeObserver(medir);
    observador.observe(el);
    return () => observador.disconnect();
  }, [pronto]);

  const centrar = useCallback((no: NoMapa, k?: number) => {
    setSuave(true);
    setVista((atual) => {
      const escala = k ?? atual.k;
      return { k: escala, x: tamanho.w / 2 - (no.x + no.w / 2) * escala, y: tamanho.h / 2 - (no.y + no.h / 2) * escala };
    });
  }, [tamanho]);

  // Primeira leitura: abertura legível, ou o cartão do endereço no centro.
  useEffect(() => {
    if (ajustado.current || !runs || tamanho.w === 0 || mapa.nos.length === 0) return;
    ajustado.current = true;
    const inicial = selecionado ? porId.get(selecionado) : undefined;
    if (inicial) centrar(inicial, Math.max(ajustar(mapa, tamanho.w, tamanho.h).k, 0.8));
    else setVista(vistaInicial(mapa, tamanho.w, tamanho.h));
  }, [runs, tamanho, mapa, porId, selecionado, centrar]);

  const zoomEm = useCallback((fator: number, cx = tamanho.w / 2, cy = tamanho.h / 2, animar = true) => {
    setSuave(animar);
    setVista((v) => {
      const k = limitar(v.k * fator);
      return { k, x: cx - (cx - v.x) * (k / v.k), y: cy - (cy - v.y) * (k / v.k) };
    });
  }, [tamanho]);

  const enquadrar = useCallback(() => {
    setSuave(true);
    setVista(ajustar(mapa, tamanho.w, tamanho.h));
  }, [mapa, tamanho]);

  // Roda: desloca; Ctrl/⌘ + roda (e pinça do trackpad): zoom no ponteiro.
  useEffect(() => {
    const el = viewport.current;
    if (!el) return;
    function roda(event: WheelEvent) {
      event.preventDefault();
      const caixa = el!.getBoundingClientRect();
      if (event.ctrlKey || event.metaKey) {
        zoomEm(Math.exp(-event.deltaY * 0.0025), event.clientX - caixa.left, event.clientY - caixa.top, false);
      } else {
        setSuave(false);
        setVista((v) => ({ ...v, x: v.x - event.deltaX, y: v.y - event.deltaY }));
      }
    }
    el.addEventListener("wheel", roda, { passive: false });
    return () => el.removeEventListener("wheel", roda);
  }, [zoomEm, pronto]);

  function inicioArrasto(event: React.PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || (event.target as HTMLElement).closest(".mapa-card, .mapa-mini, .mapa-zoom")) return;
    arrasto.current = { x: event.clientX, y: event.clientY, vx: vista.x, vy: vista.y, moveu: false };
    event.currentTarget.setPointerCapture?.(event.pointerId);
  }

  function moverArrasto(event: React.PointerEvent<HTMLDivElement>) {
    const a = arrasto.current;
    if (!a) return;
    const dx = event.clientX - a.x;
    const dy = event.clientY - a.y;
    if (!a.moveu && Math.hypot(dx, dy) < 3) return;
    a.moveu = true;
    setSuave(false);
    setVista((v) => ({ ...v, x: a.vx + dx, y: a.vy + dy }));
  }

  function fimArrasto() {
    const a = arrasto.current;
    arrasto.current = null;
    if (a && !a.moveu) setSelecionado(null);
  }

  const visivel = useCallback((no: NoMapa) => casaBusca(no, busca) && casaFiltro(no, filtro), [busca, filtro]);
  const encontrados = useMemo(() => mapa.nos.filter(visivel), [mapa, visivel]);
  const filtrando = busca.trim() !== "" || filtro !== "todas";
  const contagem = useMemo(() => {
    const porBusca = mapa.nos.filter((n) => casaBusca(n, busca));
    return Object.fromEntries(SITUACOES.map((s) => [s.id, porBusca.filter((n) => casaFiltro(n, s.id)).length]));
  }, [mapa, busca]);
  const ordem = useMemo(() => sequencia(mapa), [mapa]);

  function selecionar(no: NoMapa, centralizar = false) {
    setSelecionado(no.id);
    const sx = no.x * vista.k + vista.x;
    const sy = no.y * vista.k + vista.y;
    const fora = sx < 0 || sy < 0 || sx + no.w * vista.k > tamanho.w || sy + no.h * vista.k > tamanho.h;
    if (centralizar || fora) centrar(no, Math.max(vista.k, 0.6));
  }

  function selecionarId(id: string | null, centralizar = true) {
    const no = id ? porId.get(id) : undefined;
    if (no) selecionar(no, centralizar);
    else setSelecionado(null);
  }

  function irParaProximo() {
    if (encontrados.length === 0) return;
    const no = encontrados[indiceBusca.current % encontrados.length];
    indiceBusca.current += 1;
    selecionar(no, true);
  }

  // Setas passam de um vídeo a outro; Shift + setas desloca o plano.
  function teclado(event: React.KeyboardEvent<HTMLDivElement>) {
    if (event.target !== event.currentTarget && !(event.target as HTMLElement).classList.contains("mapa-card")) return;
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const direcao = TECLAS_DIRECAO[event.key];
    if (direcao && event.shiftKey) {
      event.preventDefault();
      const passo = 80;
      const dx = direcao === "esquerda" ? passo : direcao === "direita" ? -passo : 0;
      const dy = direcao === "cima" ? passo : direcao === "baixo" ? -passo : 0;
      setSuave(true);
      setVista((v) => ({ ...v, x: v.x + dx, y: v.y + dy }));
      return;
    }
    if (direcao) {
      event.preventDefault();
      const proximo = vizinho(mapa, selecionado, direcao);
      if (proximo) selecionarId(proximo);
      return;
    }
    const acoes: Record<string, () => void> = {
      "+": () => zoomEm(1.2), "=": () => zoomEm(1.2), "-": () => zoomEm(1 / 1.2), "0": enquadrar,
      Escape: () => setSelecionado(null),
    };
    const acao = acoes[event.key];
    if (acao) {
      event.preventDefault();
      acao();
    }
  }

  const atual = selecionado ? porId.get(selecionado) ?? null : null;
  const origemAtiva = atual?.tipo === "longo" ? atual.id : atual?.origemId ?? null;

  if (runs === null) {
    return <main className="mapa-pagina">
      <CabecalhoMapa recarregar={recarregar} />
      {erro ? <div className="insight-alert" role="alert">{erro}
        <button className="btn" type="button" onClick={recarregar}>Tentar novamente</button></div>
        : <p className="mapa-carregando" role="status">Carregando mapa…</p>}
    </main>;
  }

  const vazio = mapa.nos.length === 0;

  return (
    <main className="mapa-pagina">
      <CabecalhoMapa recarregar={recarregar} />
      {erro && <div className="insight-alert" role="alert">{erro}</div>}
      <div className="mapa-ferramentas">
        <form className="mapa-busca" role="search" onSubmit={(event) => { event.preventDefault(); irParaProximo(); }}>
          <label htmlFor="mapa-busca-campo" className="sr-only">Buscar no mapa</label>
          <input id="mapa-busca-campo" type="search" placeholder="Buscar tema, gancho ou trecho"
            value={busca} onChange={(event) => { setBusca(event.target.value); indiceBusca.current = 0; }} />
          {busca.trim() && <span className="mapa-busca-total" aria-live="polite">
            {encontrados.length} {encontrados.length === 1 ? "cartão" : "cartões"}
          </span>}
          {busca.trim() && encontrados.length > 0 && <button className="btn btn-sm" type="submit">
            Ir ao próximo <IconArrowRight size={13} />
          </button>}
        </form>
        <div className="segmented" role="group" aria-label="Filtrar por situação">
          {SITUACOES.map((s) => <button key={s.id} type="button" aria-pressed={filtro === s.id}
            data-situacao={s.id} onClick={() => setFiltro(s.id)}>
            {s.id !== "todas" && <span className="mapa-ponto" aria-hidden="true" />}
            {s.rotulo}<span className="seg-count">{contagem[s.id]}</span>
          </button>)}
        </div>
      </div>

      <div className="mapa-area">
        <div className="mapa-palco">
          {vazio ? (
            <div className="mapa-viewport mapa-vazio">
              <h2>Nenhum vídeo produzido ainda</h2>
              <p>Os vídeos longos e seus Shorts aparecem aqui depois da primeira execução.</p>
              <Link className="btn btn-primary" href={base + "/proximo-video"}>Planejar o próximo vídeo</Link>
            </div>
          ) : (
            <>
              {/* Plano de arrastar e aproximar: widget próprio, com teclado. */}
              {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions */}
              <div ref={viewport} className="mapa-viewport"
                style={{ backgroundPosition: `${vista.x}px ${vista.y}px`, backgroundSize: `${28 * vista.k}px ${28 * vista.k}px` }}
                role="application" aria-roledescription="mapa"
                aria-label="Mapa de conteúdo. Setas passam de um vídeo a outro, Shift e setas deslocam, mais e menos aproximam, zero enquadra."
                // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
                tabIndex={0}
                onKeyDown={teclado} onPointerDown={inicioArrasto} onPointerMove={moverArrasto}
                onPointerUp={fimArrasto} onPointerCancel={() => { arrasto.current = null; }}>
                <div className={`mapa-mundo${suave ? " suave" : ""}`}
                  style={{ width: mapa.largura, height: mapa.altura, transform: `translate(${vista.x}px, ${vista.y}px) scale(${vista.k})` }}>
                  <svg className="mapa-arestas" width={mapa.largura} height={mapa.altura} aria-hidden="true">
                    {/* A aresta ativa vem por último para passar por cima das outras. */}
                    {[...mapa.arestas].sort((a, b) => Number(atual != null && (atual.id === a.para || atual.id === a.de))
                      - Number(atual != null && (atual.id === b.para || atual.id === b.de))).map((a) => {
                      const de = porId.get(a.de)!;
                      const para = porId.get(a.para)!;
                      const ativa = atual != null && (atual.id === a.para || atual.id === a.de);
                      const apagada = filtrando && !(visivel(de) || visivel(para));
                      return <path key={a.id + (ativa ? ":ativa" : "")} d={caminhoAresta(de, para)} pathLength={1}
                        className={`mapa-aresta${a.proposta ? " proposta" : ""}${ativa ? " ativa" : ""}${apagada ? " apagada" : ""}`} />;
                    })}
                  </svg>
                  {mapa.rotulos.map((r) => <h2 key={r.id} className="mapa-rotulo" style={{ left: r.x, top: r.y }}>{r.texto}</h2>)}
                  {mapa.nos.map((no) => <CartaoNo key={no.id} no={no} imagem={imagens[no.id]}
                    publicado={publicadoDo(no)} ativo={no.id === selecionado}
                    origem={no.id === origemAtiva && no.id !== selecionado}
                    apagado={filtrando && !visivel(no)}
                    filhos={no.tipo === "longo" ? mapa.arestas.filter((a) => a.de === no.id) : []}
                    aoEscolher={() => selecionar(no)} />)}
                </div>
              </div>
              <Minimapa mapa={mapa} vista={vista} tamanho={tamanho} selecionado={selecionado}
                apagado={(no) => filtrando && !visivel(no)}
                irPara={(wx, wy) => { setSuave(false); setVista((v) => ({ ...v, x: tamanho.w / 2 - wx * v.k, y: tamanho.h / 2 - wy * v.k })); }} />
            </>
          )}
          {!vazio && <div className="mapa-zoom" role="group" aria-label="Zoom">
            <button type="button" className="btn btn-icon" onClick={() => zoomEm(1 / 1.25)} aria-label="Afastar"><IconMinus size={15} /></button>
            <output className="mapa-zoom-valor" aria-label="Zoom atual">{Math.round(vista.k * 100)}%</output>
            <button type="button" className="btn btn-icon" onClick={() => zoomEm(1.25)} aria-label="Aproximar"><IconPlus size={15} /></button>
            <button type="button" className="btn btn-sm" onClick={enquadrar}>Ajustar</button>
          </div>}
          {!vazio && <p className="mapa-atalhos" aria-hidden="true">
            Setas: vídeo vizinho · Shift + setas: mover · Ctrl + roda: zoom
          </p>}
        </div>

        <PainelNo no={atual} mapa={mapa} porId={porId} base={base} detalhe={detalhe}
          midia={midiaDo(atual)} publicado={publicadoDo(atual)}
          imagem={atual ? imagens[atual.id] : null}
          ordem={ordem} selecionar={(no) => selecionar(no, true)} fechar={() => setSelecionado(null)} />
      </div>
    </main>
  );
}

function CabecalhoMapa({ recarregar }: { recarregar: () => void }) {
  return (
    <header className="insight-heading mapa-cabecalho">
      <div>
        <h1>Mapa de conteúdo</h1>
        <p>Cada vídeo longo e os Shorts que nasceram dele. Escolha um cartão para ver trecho, fonte, etapa e números.</p>
      </div>
      <button className="btn" type="button" onClick={recarregar}><IconRefresh size={14} /> Atualizar</button>
    </header>
  );
}

function CartaoNo({ no, imagem, publicado, ativo, origem, apagado, filhos, aoEscolher }: {
  no: NoMapa; imagem: string | null; publicado?: VideoPublicado; ativo: boolean; origem: boolean; apagado: boolean;
  filhos: { proposta: boolean }[]; aoEscolher: () => void;
}) {
  const shorts = filhos.filter((f) => !f.proposta).length;
  const propostas = filhos.length - shorts;
  const tipo = no.tipo === "longo" ? "Vídeo longo" : no.tipo === "short" ? "Short" : "Proposta de Short";
  const titulo = publicado?.titulo || no.tema;
  return (
    <button type="button" className="mapa-card" data-tipo={no.tipo} data-situacao={no.situacao}
      data-ativo={ativo || undefined} data-origem={origem || undefined} data-apagado={apagado || undefined}
      aria-pressed={ativo} tabIndex={apagado ? -1 : 0}
      style={{ left: no.x, top: no.y, width: no.w, height: no.h }}
      onClick={aoEscolher}>
      {no.tipo !== "proposta" && <span className="mapa-card-imagem" aria-hidden="true">
        {imagem ? <img src={imagem} alt="" loading="lazy" decoding="async" draggable={false} />
          : <span className="mapa-card-sem-imagem"><IconProduction size={no.tipo === "longo" ? 28 : 18} /></span>}
        {publicado && <span className="mapa-card-selo">YouTube</span>}
      </span>}
      <span className="mapa-card-corpo">
        <span className="mapa-card-tema" title={titulo}>{titulo}</span>
        <span className="mapa-card-meta">
          <TagFormato formato={no.tipo === "longo" ? "longo" : "short"} proposta={no.tipo === "proposta"} />
          <span className="mapa-ponto" aria-hidden="true" />
          <span className="sr-only">{tipo}, </span>
          <span>{rotuloEtapa(no)}</span>
          {publicado?.views_total != null && <span className="mapa-card-views">{compacto.format(publicado.views_total)} views</span>}
          {no.tipo === "longo" && (shorts > 0 || propostas > 0) && <span className="mapa-card-ramos">
            {shorts > 0 && `${shorts} ${shorts === 1 ? "Short" : "Shorts"}`}
            {shorts > 0 && propostas > 0 && " · "}
            {propostas > 0 && `${propostas} ${propostas === 1 ? "proposta" : "propostas"}`}
          </span>}
          {no.tipo === "short" && !no.origemId && <span className="mapa-card-ramos">{no.origemAusente ? "origem fora do mapa" : "do zero"}</span>}
        </span>
      </span>
      {no.situacao === "producao" && <span className="mapa-card-progresso" aria-hidden="true">
        <span style={{ width: `${Math.round(no.progresso * 100)}%` }} />
      </span>}
    </button>
  );
}

function Minimapa({ mapa, vista, tamanho, selecionado, apagado, irPara }: {
  mapa: Mapa; vista: Vista; tamanho: { w: number; h: number }; selecionado: string | null;
  apagado: (no: NoMapa) => boolean; irPara: (wx: number, wy: number) => void;
}) {
  const escala = Math.min(MINI_W / mapa.largura, MINI_H / mapa.altura);
  const w = mapa.largura * escala;
  const h = mapa.altura * escala;
  const arrastando = useRef(false);

  function mover(event: React.PointerEvent<SVGSVGElement>) {
    const caixa = event.currentTarget.getBoundingClientRect();
    irPara((event.clientX - caixa.left) / escala, (event.clientY - caixa.top) / escala);
  }

  const janela = {
    x: (-vista.x / vista.k) * escala, y: (-vista.y / vista.k) * escala,
    w: (tamanho.w / vista.k) * escala, h: (tamanho.h / vista.k) * escala,
  };

  return (
    <div className="mapa-mini" title="Minimapa: clique ou arraste para mover a vista">
      <svg width={w} height={h} aria-hidden="true"
        onPointerDown={(event) => { arrastando.current = true; event.currentTarget.setPointerCapture?.(event.pointerId); mover(event); }}
        onPointerMove={(event) => { if (arrastando.current) mover(event); }}
        onPointerUp={() => { arrastando.current = false; }}>
        {mapa.nos.map((no) => <rect key={no.id} x={no.x * escala} y={no.y * escala}
          width={Math.max(2, no.w * escala)} height={Math.max(2, no.h * escala)} rx={1.5}
          className="mapa-mini-no" data-situacao={no.situacao} data-tipo={no.tipo}
          data-ativo={no.id === selecionado || undefined} data-apagado={apagado(no) || undefined} />)}
        <rect className="mapa-mini-janela" x={janela.x} y={janela.y} width={janela.w} height={janela.h} rx={2} />
      </svg>
    </div>
  );
}

function Numeros({ no, midia, publicado }: { no: NoMapa; midia?: MidiaRun; publicado?: VideoPublicado }) {
  const itens: [string, string][] = [];
  if (publicado) {
    if (publicado.views_total != null) itens.push(["Visualizações", publicado.views_total.toLocaleString("pt-BR")]);
    if (publicado.curtidas_total != null) itens.push(["Curtidas", publicado.curtidas_total.toLocaleString("pt-BR")]);
    if (publicado.comentarios_total != null) itens.push(["Comentários", publicado.comentarios_total.toLocaleString("pt-BR")]);
  }
  if (midia?.citacoes != null) itens.push(["Citações", String(midia.citacoes)]);
  if (midia?.passagens != null) itens.push(["Passagens", String(midia.passagens)]);
  if (midia && midia.cenas.length > 0) itens.push(["Cenas", String(midia.cenas.length)]);
  if (midia?.legendas != null) itens.push(["Legendas", String(midia.legendas)]);
  if (midia?.resolucao) itens.push(["Resolução", midia.resolucao]);
  if (itens.length === 0 || no.tipo === "proposta") return null;
  return (
    <dl className="mapa-numeros">
      {itens.map(([rotulo, valor]) => <div key={rotulo}><dt>{rotulo}</dt><dd>{valor}</dd></div>)}
    </dl>
  );
}

function PainelNo({ no, mapa, porId, base, detalhe, midia, publicado, imagem, ordem, selecionar, fechar }: {
  no: NoMapa | null; mapa: Mapa; porId: Map<string, NoMapa>; base: string;
  detalhe: (runId: string) => Promise<DetalheRun>;
  midia?: MidiaRun; publicado?: VideoPublicado; imagem: string | null; ordem: string[];
  selecionar: (no: NoMapa) => void; fechar: () => void;
}) {
  const [estado, setEstado] = useState<{ chave: string; proprio: DetalheRun | null; origem: DetalheRun | null; falhou: boolean } | null>(null);
  const [cena, setCena] = useState<{ chave: string; url: string } | null>(null);
  const [assistir, setAssistir] = useState<string | null>(null);
  const chave = no ? no.id : "";

  useEffect(() => {
    if (!no) return;
    let ativo = true;
    const origemRun = no.tipo === "longo" ? null : no.origemId;
    const proprio = no.tipo === "proposta" ? Promise.resolve(null) : detalhe(no.runId);
    const origem = origemRun ? detalhe(origemRun) : Promise.resolve(null);
    Promise.allSettled([proprio, origem]).then(([p, o]) => {
      if (!ativo) return;
      setEstado({
        chave: no.id,
        proprio: p.status === "fulfilled" ? p.value : null,
        origem: o.status === "fulfilled" ? o.value : null,
        falhou: p.status === "rejected",
      });
    });
    return () => { ativo = false; };
  }, [no, detalhe]);

  if (!no) {
    return (
      <aside className="panel mapa-painel" aria-label="Detalhes do cartão">
        <h2>Nenhum cartão escolhido</h2>
        <p className="mapa-painel-dica">Escolha um vídeo longo, um Short ou uma proposta no mapa, ou use as setas.</p>
        <dl className="mapa-legenda">
          <div><dt><span className="mapa-legenda-linha ativa" aria-hidden="true" /></dt><dd>Origem do Short escolhido</dd></div>
          <div><dt><span className="mapa-legenda-linha" aria-hidden="true" /></dt><dd>Short criado a partir do longo</dd></div>
          <div><dt><span className="mapa-legenda-linha proposta" aria-hidden="true" /></dt><dd>Proposta de Short ainda não aprovada</dd></div>
        </dl>
        <p className="mapa-painel-dica">No plano, arraste o fundo para mover e use Ctrl + roda para aproximar. Setas passam de um vídeo a outro.</p>
      </aside>
    );
  }

  const carregando = !estado || estado.chave !== chave;
  const proprio = carregando ? null : estado!.proprio;
  const origemDetalhe = carregando ? null : estado!.origem;
  const origem = no.origemId ? porId.get(no.origemId) ?? null : null;
  const filhos = no.tipo === "longo"
    ? mapa.arestas.filter((a) => a.de === no.id).map((a) => porId.get(a.para)!).filter(Boolean) : [];
  const abertura = proprio?.secoes[0];
  const trecho = no.trecho ?? (abertura ? { secao: abertura.nome, trecho: abertura.conteudo } : null);
  const passagens = new Map<string, PassagemAcervo>([...(origemDetalhe?.passagens ?? []), ...(proprio?.passagens ?? [])]);
  const fontes: { path: string; passagem?: PassagemAcervo }[] = no.fontes.length
    ? no.fontes.map((path) => ({ path, passagem: passagens.get(path) }))
    : [...(proprio?.passagens.values() ?? [])].slice(0, 4).map((p) => ({ path: p.path, passagem: p }));
  const tituloTipo = no.tipo === "longo" ? "Vídeo longo" : no.tipo === "short" ? (no.origemId ? "Short derivado" : "Short independente") : "Proposta de Short";
  const execucao = base + "/producao#/producao?run=" + encodeURIComponent(no.runId);
  const posicao = ordem.indexOf(no.id);
  const anterior = posicao > 0 ? porId.get(ordem[posicao - 1]) : undefined;
  const proximo = posicao >= 0 ? porId.get(ordem[posicao + 1]) : undefined;
  const cenaAtiva = cena?.chave === chave ? cena.url : null;
  const vertical = no.tipo !== "longo";
  const titulo = publicado?.titulo || no.tema;

  return (
    <aside className="panel mapa-painel" aria-label="Detalhes do cartão" data-situacao={no.situacao}>
      <nav className="mapa-painel-nav" aria-label="Percorrer vídeos">
        <button type="button" className="btn btn-sm" disabled={!anterior} onClick={() => anterior && selecionar(anterior)}>
          <IconArrowRight size={13} className="icone-espelhado" /> Anterior
        </button>
        <span className="mapa-painel-posicao">{posicao + 1} de {ordem.length}</span>
        <button type="button" className="btn btn-sm" disabled={!proximo} onClick={() => proximo && selecionar(proximo)}>
          Próximo <IconArrowRight size={13} />
        </button>
        <button type="button" className="btn btn-icon btn-sm" onClick={fechar} aria-label="Fechar detalhes"><IconClose size={14} /></button>
      </nav>

      {no.tipo !== "proposta" && (imagem || midia?.video) && (
        <div className={`mapa-midia${vertical ? " vertical" : ""}`}>
          {assistir === chave && midia?.video ? (
            // Vídeo final servido pelo Studio local; a legenda está em outro artefato.
            // eslint-disable-next-line jsx-a11y/media-has-caption
            <video key={midia.video} src={midia.video} poster={imagem ?? undefined} controls autoPlay preload="metadata" />
          ) : (
            <>
              {(cenaAtiva ?? imagem) && <img src={cenaAtiva ?? imagem!} alt={cenaAtiva ? "Cena do vídeo" : "Capa do vídeo"} />}
              {midia?.video && <button type="button" className="mapa-assistir" onClick={() => setAssistir(chave)}>
                Assistir ao vídeo final
              </button>}
            </>
          )}
        </div>
      )}

      <div className="mapa-painel-cabeca">
        <span className="mapa-painel-tipo"><TagFormato formato={no.tipo === "longo" ? "longo" : "short"} proposta={no.tipo === "proposta"} /><span className="mapa-ponto" aria-hidden="true" />{tituloTipo} · {ROTULO_SITUACAO[no.situacao]}</span>
        <h2 className="mapa-painel-titulo">{titulo}</h2>
        {no.tipo !== "proposta" && <p className="mapa-publicado">
          <DatasVideo criadoEm={no.criadoEm} publicacao={publicacaoDaRun(no.publicacao, publicado)} />
          {publicado && <a href={linkYouTube(no, publicado)} target="_blank" rel="noopener noreferrer">Ver no YouTube</a>}
        </p>}
      </div>

      {origem && (
        <button type="button" className="mapa-origem" onClick={() => selecionar(origem)}>
          <span className="mapa-legenda-linha ativa" aria-hidden="true" />
          <span><small>Nasceu de</small><b>{origem.tema}</b></span>
          <IconArrowRight size={14} />
        </button>
      )}
      {no.origemAusente && <p className="mapa-painel-dica">Origem: “{no.origemAusente}”, execução fora do catálogo.</p>}
      {no.ideia && no.ideia !== titulo && <p className="mapa-ideia">{no.ideia}</p>}

      <Numeros no={no} midia={midia} publicado={publicado} />

      {midia && midia.cenas.length > 1 && (
        <section className="mapa-secao" aria-labelledby="mapa-cenas">
          <h3 id="mapa-cenas">Cenas <small>· {midia.cenas.length}</small></h3>
          <ul className={`mapa-cenas${vertical ? " vertical" : ""}`}>
            {midia.cenas.map((url, i) => <li key={url}>
              <button type="button" aria-pressed={cenaAtiva === url} onClick={() => { setAssistir(null); setCena({ chave, url }); }}>
                <img src={url} alt={`Cena ${i + 1}`} loading="lazy" decoding="async" />
              </button>
            </li>)}
          </ul>
        </section>
      )}

      <section className="mapa-secao" aria-labelledby="mapa-trecho">
        <h3 id="mapa-trecho">Trecho do roteiro{trecho ? <small> · {trecho.secao}</small> : null}</h3>
        {trecho ? <blockquote className="mapa-trecho">{trecho.trecho}</blockquote>
          : <p className="mapa-painel-dica">{carregando ? "Carregando roteiro…" : "O roteiro aparece depois da etapa Roteiro."}</p>}
      </section>

      <section className="mapa-secao" aria-labelledby="mapa-fontes">
        <h3 id="mapa-fontes">Fonte no acervo</h3>
        {fontes.length === 0 ? (
          <p className="mapa-painel-dica">{carregando ? "Carregando pesquisa…" : "Sem passagens registradas ainda."}</p>
        ) : (
          <ul className="mapa-fontes">
            {fontes.map(({ path, passagem }) => (
              <li key={path}>
                {passagem ? <>
                  <b>{passagem.title || "Obra sem título"}</b>
                  {passagem.authors.length > 0 && <small>{passagem.authors.join(", ")}</small>}
                  <p>{passagem.text}</p>
                </> : <small>{carregando ? "Resolvendo passagem…" : "Passagem não encontrada na pesquisa guardada."}</small>}
                <span className="mapa-fonte-rodape">
                  <code>{path}</code>
                  {passagem?.url && <a href={passagem.url} target="_blank" rel="noopener noreferrer">Ver obra</a>}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      {no.tipo !== "proposta" && (
        <section className="mapa-secao" aria-labelledby="mapa-etapas">
          <h3 id="mapa-etapas">Etapa de produção</h3>
          <p className="mapa-etapa-atual">{rotuloEtapa(no)}</p>
          {proprio && <ol className="mapa-etapas">
            {ETAPAS.map((etapa) => {
              const status = proprio.run.stages?.[etapa]?.stage_run?.status ?? "pending";
              return <li key={etapa} data-status={status}>
                <span className="mapa-ponto" aria-hidden="true" />
                {stageStatus(etapa)}<small>{ROTULO_ETAPA[status] ?? status}</small>
              </li>;
            })}
          </ol>}
          {!carregando && estado?.falhou && <p className="mapa-painel-dica">Não foi possível ler as etapas desta execução.</p>}
        </section>
      )}

      {filhos.length > 0 && (
        <section className="mapa-secao" aria-labelledby="mapa-filhos">
          <h3 id="mapa-filhos">Shorts deste vídeo</h3>
          <ul className="mapa-filhos">
            {filhos.map((filho) => <li key={filho.id}>
              <button type="button" onClick={() => selecionar(filho)} data-situacao={filho.situacao}>
                <span className="mapa-ponto" aria-hidden="true" />
                <span>{filho.tema}</span>
                <small>{filho.tipo === "proposta" ? "Proposta" : ROTULO_SITUACAO[filho.situacao]}</small>
              </button>
            </li>)}
          </ul>
        </section>
      )}

      <div className="mapa-acoes">
        {no.tipo === "proposta" ? (
          <Link className="btn btn-primary" href={execucao}>Revisar propostas na Produção</Link>
        ) : (
          <>
            <Link className="btn" href={execucao}>Abrir na Produção</Link>
            {no.status === "completed" && !publicado && <Link className="btn btn-primary"
              href={base + "/producao#/publicacao?run=" + encodeURIComponent(no.runId)}>Publicar</Link>}
            {publicado && <a className="btn btn-primary" href={linkYouTube(no, publicado)} target="_blank" rel="noopener noreferrer">
              Abrir no YouTube</a>}
          </>
        )}
      </div>
    </aside>
  );
}
