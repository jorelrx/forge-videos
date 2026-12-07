"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { formatarDataHora, mensagemDeErro, rotuloAmostra, rotuloConfianca } from "../lib/mente";
import { MenteDemanda } from "./mente-demanda";
import { MenteIndicacoes } from "./mente-indicacoes";
import { MenteHeatmap } from "./mente-heatmap";
import {
  CAMPOS_ANALISE, formatarSegundos, type EstadoColetaAberta, fontesEstudos, formatarNumero, rotuloFrequencia, rotuloOrigem, rotuloOutlier, urlCanal,
  urlThumbnail, type AnaliseVideo, type CanalEstudado, type DetalheVideo, type FiltroVideos, type FormatoVideo,
  type LicaoEstudo, type Referencia, type Retrato, type VideoEstudado,
} from "../lib/mente-estudos";

type Vista = "canais" | "videos" | "licoes" | "demanda" | "pautas";

const VISTAS: { id: Vista; rotulo: string }[] = [
  { id: "canais", rotulo: "Canais" },
  { id: "videos", rotulo: "Vídeos" },
  { id: "licoes", rotulo: "Lições" },
  { id: "demanda", rotulo: "Demanda" },
  { id: "pautas", rotulo: "Pautas indicadas" },
];

type SituacaoColeta = "ativa" | "bloqueada" | "inativa";

function situacaoColeta(e: EstadoColetaAberta): SituacaoColeta {
  if (e.bloqueado_ate) return "bloqueada";
  return e.ligada && e.yt_dlp ? "ativa" : "inativa";
}

const TOM_COLETA: Record<SituacaoColeta, string> = {
  ativa: "badge-ok", bloqueada: "badge-warn", inativa: "badge-neutral",
};

function rotuloColeta(e: EstadoColetaAberta): string {
  if (!e.ligada) return "Coleta aberta desligada";
  if (!e.yt_dlp) return "Coleta aberta indisponível (yt-dlp ausente)";
  if (e.bloqueado_ate) return `Coleta aberta bloqueada até ${formatarDataHora(e.bloqueado_ate)}`;
  return "Coleta aberta ativa";
}

const nomeRef = (r: Referencia) => r.titulo ?? (r.handle ? "@" + r.handle : r.ref_canal_id);
const dataCurta = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString("pt-BR") : "—");

function LinkCanal({ id, children }: { id: string; children: React.ReactNode }) {
  return <a href={urlCanal(id)} target="_blank" rel="noreferrer noopener">{children}</a>;
}

/** Thumbnail baixada pela Mente; sem o arquivo, cai para a do CDN do YouTube; sem nenhuma, some. */
function Thumbnail({ canal, video, alt, ...resto }: {
  canal: string; video: Pick<VideoEstudado, "video_id" | "thumbnail_url">; alt: string; loading?: "lazy"; className?: string;
}) {
  const [src, setSrc] = useState(() => urlThumbnail(canal, video.video_id));
  const [oculta, setOculta] = useState(false);
  useEffect(() => { setSrc(urlThumbnail(canal, video.video_id)); setOculta(false); }, [canal, video.video_id]);
  function falhou() {
    if (video.thumbnail_url && src !== video.thumbnail_url) setSrc(video.thumbnail_url);
    else setOculta(true);
  }
  return <img src={src} alt={alt} {...resto} style={oculta ? { visibility: "hidden" } : undefined} onError={falhou}/>;
}

export function MenteEstudos({ canal }: { canal: string }) {
  const [referencias, setReferencias] = useState<Referencia[]>([]);
  const [canais, setCanais] = useState<CanalEstudado[] | null>(null);
  const [videos, setVideos] = useState<VideoEstudado[] | null>(null);
  const [licoes, setLicoes] = useState<LicaoEstudo[]>([]);
  const [vista, setVista] = useState<Vista>("canais");
  const [filtroCanal, setFiltroCanal] = useState("");
  const [formato, setFormato] = useState<"" | FormatoVideo>("");
  const [soOutliers, setSoOutliers] = useState(false);
  const [comLicao, setComLicao] = useState(false);
  const [desde, setDesde] = useState("");
  const [aberto, setAberto] = useState<string | null>(null);
  const [entrada, setEntrada] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const [erro, setErro] = useState("");
  const [coleta, setColeta] = useState<EstadoColetaAberta | null>(null);
  const pedidoVideos = useRef(0);

  const carregarReferencias = useCallback(async () => {
    try { setReferencias(await fontesEstudos.referencias(canal)); }
    catch (e) { setErro(mensagemDeErro(e, "Não foi possível carregar as referências.")); }
  }, [canal]);

  useEffect(() => {
    let vivo = true;
    fontesEstudos.coletaAberta(canal).then((e) => { if (vivo) setColeta(e); }, () => { /* selo é só informativo */ });
    return () => { vivo = false; };
  }, [canal]);

  useEffect(() => {
    void carregarReferencias();
    let vivo = true;
    (async () => {
      try {
        const [c, l] = await Promise.all([fontesEstudos.canais(canal), fontesEstudos.licoes(canal)]);
        if (!vivo) return;
        setCanais(c);
        setLicoes(l);
      } catch (e) {
        if (vivo) { setCanais([]); setErro(mensagemDeErro(e, "Não foi possível carregar os estudos.")); }
      }
    })();
    return () => { vivo = false; };
  }, [canal, carregarReferencias]);

  useEffect(() => {
    const meu = ++pedidoVideos.current;
    const filtro: FiltroVideos = {
      ref: filtroCanal || undefined, formato: formato || undefined,
      outlier_min: soOutliers ? 2 : undefined, com_licao: comLicao || undefined, desde: desde || undefined,
    };
    fontesEstudos.videos(canal, filtro).then(
      (lista) => { if (meu === pedidoVideos.current) setVideos(lista); },
      (e) => {
        if (meu !== pedidoVideos.current) return;
        setVideos((atual) => atual ?? []);
        setErro(mensagemDeErro(e, "Não foi possível carregar os vídeos."));
      },
    );
  }, [canal, filtroCanal, formato, soOutliers, comLicao, desde]);

  async function agir(tarefa: () => Promise<unknown>, padrao: string): Promise<boolean> {
    setOcupado(true);
    setErro("");
    try {
      await tarefa();
      await carregarReferencias();
      return true;
    } catch (e) {
      setErro(mensagemDeErro(e, padrao));
      return false;
    } finally {
      setOcupado(false);
    }
  }

  async function adicionar(evento: React.FormEvent) {
    evento.preventDefault();
    if (!entrada.trim()) return;
    if (await agir(() => fontesEstudos.adicionar(canal, entrada.trim()), "Não foi possível adicionar a referência.")) setEntrada("");
  }

  const lista = referencias.filter((r) => r.estado === "lista");
  const sugeridas = referencias.filter((r) => r.estado === "sugerido");
  const tituloDe = (id: string) => videos?.find((v) => v.video_id === id)?.titulo ?? id;
  const nomeDoCanal = (id: string) => {
    const r = referencias.find((x) => x.ref_canal_id === id);
    return canais?.find((c) => c.ref_canal_id === id)?.titulo ?? (r ? nomeRef(r) : id);
  };
  const filtrando = Boolean(filtroCanal || formato || soOutliers || comLicao || desde);
  // O estado vazio é só quando não há nada estudado: vídeos e lições existem sem canal estudado
  // (`estudar_video` avulso), e somem da tela se o vazio olhar só os canais.
  const vazio = canais !== null && videos !== null && canais.length === 0 && videos.length === 0
    && licoes.length === 0 && !filtrando;

  function abrirVideo(id: string) {
    setAberto(id);
    setVista("videos");
  }

  return <div className="mente-estudos">
    {erro && <div className="insight-alert mente-alerta" role="alert">{erro}</div>}
    {coleta && <p><span className={`badge ${TOM_COLETA[situacaoColeta(coleta)]}`} data-coleta-aberta={situacaoColeta(coleta)}>{rotuloColeta(coleta)}</span></p>}

    <section className="panel mente-refs" aria-labelledby="mente-refs-titulo">
      <h2 id="mente-refs-titulo">Referências</h2>
      <form className="mente-refs-form" onSubmit={(e) => void adicionar(e)}>
        <label className="field">
          <span className="field-label">Canal do YouTube (link, @handle ou ID)</span>
          <input type="text" className="input" value={entrada} maxLength={200} onChange={(e) => setEntrada(e.target.value)}/>
        </label>
        <button type="submit" className="btn btn-primary" disabled={ocupado || !entrada.trim()}>Adicionar</button>
      </form>

      <section className="mente-refs-bloco" aria-label="Sua lista">
        {lista.length === 0 ? <p className="empty-state">Nenhuma referência na lista ainda.</p>
          : <ul>{lista.map((r) => <li key={r.ref_canal_id}>
            <span><LinkCanal id={r.ref_canal_id}><strong>{nomeRef(r)}</strong></LinkCanal>{r.handle && r.titulo && <small> @{r.handle}</small>}</span>
            <button type="button" className="btn btn-sm" disabled={ocupado} aria-label={`Remover ${nomeRef(r)}`}
              onClick={() => void agir(() => fontesEstudos.remover(canal, r.ref_canal_id), "Não foi possível remover a referência.")}>Remover</button>
          </li>)}</ul>}
      </section>

      {sugeridas.length > 0 && <section className="mente-refs-bloco" aria-label="Sugeridos pela Mente">
        <h3>Sugeridos pela Mente</h3>
        <ul>{sugeridas.map((r) => <li key={r.ref_canal_id}>
          <span><LinkCanal id={r.ref_canal_id}><strong>{nomeRef(r)}</strong></LinkCanal> <small>{rotuloOrigem(r, nomeDoCanal)}</small></span>
          <span className="mente-refs-acoes">
            <button type="button" className="btn btn-sm btn-primary" disabled={ocupado}
              onClick={() => void agir(() => fontesEstudos.aceitar(canal, r.ref_canal_id), "Não foi possível aceitar a sugestão.")}>Aceitar</button>
            <button type="button" className="btn btn-sm" disabled={ocupado}
              onClick={() => void agir(() => fontesEstudos.descartar(canal, r.ref_canal_id), "Não foi possível descartar a sugestão.")}>Descartar</button>
          </span>
        </li>)}</ul>
      </section>}
    </section>

    <div className="segmented mente-estudos-vistas" role="group" aria-label="Vista dos estudos">
      {VISTAS.map((v) => <button key={v.id} type="button" aria-pressed={vista === v.id}
        onClick={() => { setVista(v.id); setAberto(null); }}>{v.rotulo}</button>)}
    </div>

    {vista === "demanda" ? <MenteDemanda canal={canal}/>
      : vista === "pautas" ? <MenteIndicacoes canal={canal}/>
      : canais === null || videos === null ? <p className="empty-state" role="status">Carregando…</p>
      : vazio ? <p className="empty-state">
        A Mente ainda não estudou nenhum canal. Adicione referências acima; o ciclo semanal estuda a lista.</p>
        : vista === "canais" ? <section className="panel mente-estudos-canais" aria-label="Canais estudados">
          {canais.length === 0 ? <p className="empty-state">Nenhum canal estudado ainda; há vídeos e lições nas outras vistas.</p>
            : <ul>{canais.map((c) => <li key={c.ref_canal_id}>
            <div className="mente-estudos-canal-cabeca">
              <a href={c.link ?? urlCanal(c.ref_canal_id)} target="_blank" rel="noreferrer noopener">{c.titulo ?? c.ref_canal_id}</a>
              <button type="button" className="btn btn-sm" aria-label={`Ver vídeos de ${c.titulo ?? c.ref_canal_id}`}
                onClick={() => { setFiltroCanal(c.ref_canal_id); setAberto(null); setVista("videos"); }}>Ver vídeos</button>
            </div>
            <dl className="mente-fatos">
              <div><dt>Inscritos</dt><dd>{formatarNumero(c.inscritos)}</dd></div>
              <div><dt>Vídeos</dt><dd>{formatarNumero(c.total_videos)}</dd></div>
              <div><dt>Frequência</dt><dd>{rotuloFrequencia(c.frequencia_dias)}</dd></div>
              <div><dt>Mediana de views</dt><dd>{formatarNumero(c.mediana_views === null ? null : Math.round(c.mediana_views))}</dd></div>
              <div><dt>Estudado em</dt><dd><time dateTime={c.estudado_em}>{formatarDataHora(c.estudado_em)}</time></dd></div>
            </dl>
          </li>)}</ul>}
        </section>
          : vista === "licoes" ? <section className="panel mente-estudos-licoes" aria-label="Lições">
            {licoes.length === 0 ? <p className="empty-state">Nenhuma lição registrada ainda.</p>
              : <ul>{licoes.map((l) => <li key={l.id}>
                <p>{l.regra}</p>
                <div className="mente-achado-selos">
                  <span className="badge" data-confianca={l.confianca}>{rotuloConfianca(l.confianca)}</span>
                  <small>{rotuloAmostra(l.amostra)}</small>
                  <time dateTime={l.criada_em}>{formatarDataHora(l.criada_em)}</time>
                </div>
                {(l.aplicacoes ?? []).map((a) => <p key={`${a.fluxo_id}-${a.versao}-${a.sessao_id}`} className="mente-estudos-aplicada">
                  Aplicada em: {a.fluxo_id} (versão {a.versao})</p>)}
                <div className="mente-estudos-origem">{l.videos.map((id) =>
                  <button key={id} type="button" className="mente-link" onClick={() => abrirVideo(id)}>{tituloDe(id)}</button>)}</div>
              </li>)}</ul>}
          </section>
            : aberto ? <DetalheDoVideo canal={canal} id={aberto} nomeDoCanal={nomeDoCanal} onVoltar={() => setAberto(null)} onAbrir={abrirVideo}/>
              : <section aria-label="Vídeos estudados" className="mente-estudos-videos">
                <div className="mente-estudos-filtros">
                  <label className="mente-log-filtro">Canal
                    <select value={filtroCanal} onChange={(e) => setFiltroCanal(e.target.value)}>
                      <option value="">Todos os canais</option>
                      {canais.map((c) => <option key={c.ref_canal_id} value={c.ref_canal_id}>{c.titulo ?? c.ref_canal_id}</option>)}
                    </select></label>
                  <label className="mente-log-filtro">Formato
                    <select value={formato} onChange={(e) => setFormato(e.target.value as "" | FormatoVideo)}>
                      <option value="">Todos</option><option value="longo">Longos</option><option value="short">Shorts</option>
                    </select></label>
                  <label className="mente-log-filtro"><input type="checkbox" checked={soOutliers} onChange={(e) => setSoOutliers(e.target.checked)}/>Só outliers (≥ 2×)</label>
                  <label className="mente-log-filtro"><input type="checkbox" checked={comLicao} onChange={(e) => setComLicao(e.target.checked)}/>Com lição</label>
                  <label className="mente-log-filtro">Publicado desde
                    <input type="date" value={desde} onChange={(e) => setDesde(e.target.value)}/></label>
                </div>
                {videos.length === 0 ? <p className="empty-state">Nenhum vídeo com esses filtros.</p>
                  : <ul className="mente-estudos-cartoes">{videos.map((v) => <li key={v.video_id}>
                    <button type="button" className="mente-estudos-cartao" onClick={() => setAberto(v.video_id)}>
                      <Thumbnail canal={canal} video={v} alt={v.titulo ?? v.video_id} loading="lazy"/>
                      <strong>{v.titulo ?? v.video_id}</strong>
                      <small>{nomeDoCanal(v.ref_canal_id)} · {dataCurta(v.publicado_em)} · {formatarNumero(v.views)} views</small>
                      {v.outlier !== null && <span className="mente-estudos-pontuacao" data-alto={v.outlier >= 2 ? "" : undefined}>{rotuloOutlier(v.outlier)}</span>}
                    </button>
                  </li>)}</ul>}
              </section>}
  </div>;
}

function DetalheDoVideo({ canal, id, nomeDoCanal, onVoltar, onAbrir }: {
  canal: string; id: string; nomeDoCanal: (id: string) => string; onVoltar: () => void; onAbrir: (id: string) => void;
}) {
  const [detalhe, setDetalhe] = useState<DetalheVideo | null>(null);
  const [erro, setErro] = useState("");

  useEffect(() => {
    let vivo = true;
    setDetalhe(null);
    setErro("");
    fontesEstudos.detalhe(canal, id).then(
      (d) => { if (vivo) setDetalhe(d); },
      (e) => { if (vivo) setErro(mensagemDeErro(e, "Não foi possível abrir o vídeo.")); },
    );
    return () => { vivo = false; };
  }, [canal, id]);

  const voltar = <button type="button" className="btn btn-sm" onClick={onVoltar}>Voltar aos vídeos</button>;
  if (erro) return <section className="panel mente-estudos-detalhe">{voltar}<div className="insight-alert" role="alert">{erro}</div></section>;
  if (!detalhe) return <section className="panel mente-estudos-detalhe">{voltar}<p className="empty-state" role="status">Carregando…</p></section>;

  const { video: v, analise, licoes, transcricao, heatmap, comentarios } = detalhe;
  // Retrato com estatística oculta não tem ponto na curva.
  const retratos = detalhe.retratos.filter((r) => r.views !== null);
  return <section className="panel mente-estudos-detalhe" aria-label="Detalhe do vídeo">
    {voltar}
    <h3>{v.titulo ?? v.video_id}</h3>
    <Thumbnail canal={canal} video={v} alt={`Thumbnail de ${v.titulo ?? v.video_id}`} className="mente-estudos-thumb"/>
    {v.link && <a className="mente-link" href={v.link} target="_blank" rel="noreferrer noopener">Abrir no YouTube</a>}
    <dl className="mente-fatos">
      <div><dt>Canal</dt><dd>{nomeDoCanal(v.ref_canal_id)}</dd></div>
      <div><dt>Publicado em</dt><dd>{dataCurta(v.publicado_em)}</dd></div>
      <div><dt>Formato</dt><dd>{v.formato === "short" ? "Short" : "Longo"}</dd></div>
      <div><dt>Duração</dt><dd>{v.duracao_s === null ? "—" : `${Math.floor(v.duracao_s / 60)}min ${v.duracao_s % 60}s`}</dd></div>
      <div><dt>Views</dt><dd>{formatarNumero(v.views)}</dd></div>
      <div><dt>Curtidas</dt><dd>{formatarNumero(v.likes)}</dd></div>
      <div><dt>Comentários</dt><dd>{formatarNumero(v.comentarios)}</dd></div>
      <div><dt>Categoria</dt><dd>{v.categoria ?? "—"}</dd></div>
      <div><dt>Pontuação</dt><dd>{rotuloOutlier(v.outlier) || "—"}</dd></div>
      <div><dt>Tags</dt><dd>{v.tags.length ? v.tags.join(", ") : "—"}</dd></div>
    </dl>
    {v.descricao && <details><summary>Descrição</summary><p className="mente-estudos-texto">{v.descricao}</p></details>}

    <h4>Views ao longo do tempo</h4>
    {retratos.length < 2 ? <p className="empty-state">Sem histórico ainda</p> : <CurvaDeViews retratos={retratos}/>}

    <section aria-labelledby="mente-estudos-heatmap-titulo">
      <h4 id="mente-estudos-heatmap-titulo">Heatmap de replays</h4>
      {heatmap ? <MenteHeatmap heatmap={heatmap}/> : <p className="empty-state">Heatmap ainda não coletado.</p>}
      {heatmap && heatmap.capitulos.length > 0 && <>
        <h5>Capítulos</h5>
        <ul className="mente-estudos-capitulos">{heatmap.capitulos.map((c) => <li key={`${c.start_time}-${c.title}`}>
          {formatarSegundos(c.start_time)} {c.title}</li>)}</ul></>}
    </section>

    <section aria-labelledby="mente-estudos-comentarios-titulo">
      <h4 id="mente-estudos-comentarios-titulo">Comentários</h4>
      {comentarios ? <>
        <h5>Perguntas</h5>
        {comentarios.perguntas.length === 0 ? <p className="empty-state">Nenhuma pergunta entre os comentários.</p>
          : <ul className="mente-estudos-comentarios">{comentarios.perguntas.map((c, i) => <li key={i}>
            {c.texto} <small>{formatarNumero(c.curtidas)} curtidas</small></li>)}</ul>}
        <h5>Mais curtidos</h5>
        {comentarios.mais_curtidos.length === 0 ? <p className="empty-state">Nenhum comentário coletado neste vídeo.</p>
          : <ul className="mente-estudos-comentarios">{comentarios.mais_curtidos.map((c, i) => <li key={i}>
            {c.texto} <small>{formatarNumero(c.curtidas)} curtidas{c.resposta ? " · resposta" : ""}</small></li>)}</ul>}
      </> : <p className="empty-state">Comentários ainda não coletados.</p>}
    </section>

    <section aria-labelledby="mente-estudos-analise-titulo">
      <h4 id="mente-estudos-analise-titulo">Análise da Mente</h4>
      {analise ? <AnaliseDoVideo analise={analise.analise}/>
        : <p className="empty-state">A Mente ainda não analisou este vídeo.</p>}
    </section>

    <h4>Lições que citam este vídeo</h4>
    {licoes.length === 0 ? <p className="empty-state">Nenhuma lição cita este vídeo.</p>
      : <ul className="mente-estudos-licoes-lista">{licoes.map((l) => <li key={l.id}>
        <p>{l.regra}</p>
        <small>{rotuloConfianca(l.confianca)} · {rotuloAmostra(l.amostra)}</small>
        {l.videos.filter((o) => o !== id).map((o) => <button key={o} type="button" className="mente-link" onClick={() => onAbrir(o)}>{o}</button>)}
      </li>)}</ul>}

    {transcricao.texto
      ? <details><summary>Transcrição{transcricao.idioma ? ` (${transcricao.idioma})` : ""}</summary>
        <p className="mente-estudos-texto">{transcricao.texto}</p></details>
      : transcricao.estado === "pendente" ? <p className="empty-state">Transcrição pendente.</p>
        : <p className="empty-state">{transcricao.motivo ? `Sem transcrição (${transcricao.motivo})` : "Sem transcrição"}</p>}
  </section>;
}

function AnaliseDoVideo({ analise }: { analise: AnaliseVideo | string }) {
  if (typeof analise === "string") return <p className="mente-estudos-texto">{analise}</p>;
  const campos = CAMPOS_ANALISE.filter(({ campo }) => analise[campo]);
  if (campos.length === 0) return <p className="empty-state">Análise sem campos reconhecidos.</p>;
  return <dl className="mente-fatos mente-estudos-analise">
    {campos.map(({ campo, rotulo }) => <div key={campo}><dt>{rotulo}</dt><dd>{analise[campo]}</dd></div>)}
  </dl>;
}

function CurvaDeViews({ retratos }: { retratos: Retrato[] }) {
  const L = 320, A = 90, M = 6;
  const tempos = retratos.map((r) => new Date(r.coletado_em).getTime());
  const valores = retratos.map((r) => r.views ?? 0);
  const t0 = tempos[0], dt = (tempos[tempos.length - 1] - t0) || 1;
  const max = Math.max(...valores, 1);
  const pontos = retratos.map((_, i) => [
    M + ((tempos[i] - t0) / dt) * (L - 2 * M),
    A - M - (valores[i] / max) * (A - 2 * M),
  ]);
  return <figure className="mente-estudos-curva">
    <svg viewBox={`0 0 ${L} ${A}`} role="img" aria-label="Views ao longo do tempo" preserveAspectRatio="none">
      <polyline points={pontos.map((p) => p.join(",")).join(" ")} fill="none" stroke="currentColor" strokeWidth="2"/>
      {pontos.map((p, i) => <circle key={i} cx={p[0]} cy={p[1]} r="2.5" fill="currentColor"/>)}
    </svg>
    <figcaption>{formatarNumero(valores[0])} → {formatarNumero(valores[valores.length - 1])} views ({dataCurta(retratos[0].coletado_em)} a {dataCurta(retratos[retratos.length - 1].coletado_em)})</figcaption>
  </figure>;
}
