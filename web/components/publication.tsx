"use client";

import { DesempenhoPublicacao } from "./desempenho";

import React from "react";
import {
  artifactContentUrl, artifactDownloadUrl, canalDaAba, getPublication, listRunArtifacts, publishRun, studioFetch, vincularLongo,
} from "../lib/api";
import type { Artifact, PublicacaoView, RunSummary, ShortDerivado } from "../lib/contracts";
import { serviceStatusLabel } from "../lib/stage-map";
import { VinculoCanal } from "./vinculo-canal";
import { PageHeader } from "./screens";
import { DatasVideo, TagFormato, formatoDaRun, publicacaoDe } from "./formato-video";
import type { VideoPublicado } from "../lib/midia-mapa";

/**
 * Aba Publicação: o que o dono do canal cola e sobe à mão no YouTube, terminada
 * a run. Lê só artefatos existentes (`embalagem`, `thumbnail.jpg`,
 * `legendas.srt`, `video/final.mp4`); qualquer um pode faltar e vira estado
 * vazio daquela parte, nunca erro.
 */

/** Limites do gate do backend (services/qualidade_embalagem.py). */
const TITULO_RECOMENDADO = 60;
const TITULO_MAXIMO = 70;
/** Short: o gate e o publicador aceitam até 100; não há corte de título no feed vertical. */
const TITULO_SHORT_MAXIMO = 100;
const DESCRICAO_MAXIMO = 5000;
const TAGS_MAXIMO = 500;

const CHECKLIST = [
  { id: "thumbnail", label: "Thumbnail enviada" },
  { id: "legenda", label: "Legenda em português enviada" },
  { id: "capitulos", label: "Capítulos na descrição" },
  { id: "comentario", label: "Comentário fixado" },
  { id: "sintetico", label: "Declaração de conteúdo alterado ou sintético do YouTube revisada" },
] as const;

/** O Short não tem thumbnail, legenda enviada, capítulos nem comentário fixado. */
const SO_DO_LONGO = new Set<string>(["thumbnail", "legenda", "capitulos", "comentario"]);

type Embalagem = {
  formato?: "longo" | "short";
  titulos?: { texto: string; angulo?: string }[];
  thumbnail?: { texto?: string; prompt?: string };
  descricao?: string;
  capitulos_estimados?: boolean;
  tags?: string[];
  comentario_fixado?: string;
};

type Level = "ok" | "warn" | "error";

export interface PublicationProps {
  runs: RunSummary[];
  loadArtifacts?: (runId: string) => Promise<Artifact[]>;
  /** Execução aberta a partir do botão Publicar da Produção. */
  initialRunId?: string | null;
  /** Catálogo do canal por execução: data real de publicação no YouTube. */
  catalogo?: Map<string, VideoPublicado>;
}

/** Conta como o `len()` do Python: por code point, não por unidade UTF-16. */
function chars(text: string): number {
  return Array.from(text).length;
}

function latest(artifacts: Artifact[], match: (artifact: Artifact) => boolean): Artifact | undefined {
  return artifacts
    .filter((artifact) => artifact.is_current !== false && match(artifact))
    .sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""))[0];
}

function completedAt(summary: RunSummary): string {
  return summary.run.finished_at ?? summary.run.created_at ?? "";
}

function defaultRunId(runs: RunSummary[]): string | null {
  const completed = runs
    .filter((summary) => summary.run?.status === "completed")
    .sort((a, b) => completedAt(b).localeCompare(completedAt(a)));
  return completed[0]?.run.id ?? null;
}

function fileName(artifact: Artifact): string {
  return artifact.relative_path.split("/").pop() ?? artifact.relative_path;
}

function Empty({ title, detail }: { title: string; detail: string }) {
  return <div className="output-empty pub-empty"><span aria-hidden="true">◇</span><h3>{title}</h3><p>{detail}</p></div>;
}

function CopyButton({ label, text }: { label: string; text: string }) {
  const [state, setState] = React.useState<"idle" | "copied" | "failed">("idle");
  React.useEffect(() => {
    if (state === "idle") return;
    const timer = setTimeout(() => setState("idle"), 2000);
    return () => clearTimeout(timer);
  }, [state]);

  async function copy() {
    const clipboard = typeof navigator !== "undefined" ? navigator.clipboard : undefined;
    if (!clipboard?.writeText) {
      setState("failed");
      return;
    }
    try {
      await clipboard.writeText(text);
      setState("copied");
    } catch {
      setState("failed");
    }
  }

  return (
    <span className="pub-copy">
      <button className="btn" type="button" aria-label={label} onClick={copy}>Copiar</button>
      <span className={`pub-copy-status ${state}`} role="status" aria-live="polite">
        {state === "copied" ? "Copiado" : state === "failed" ? "Copie manualmente" : ""}
      </span>
    </span>
  );
}

function Counter({ testId, count, max, recommended, warnText }: {
  testId: string; count: number; max: number; recommended?: number; warnText?: string;
}) {
  const level: Level = count > max ? "error" : recommended !== undefined && count > recommended ? "warn" : "ok";
  const note = level === "error" ? "acima do limite" : level === "warn" ? warnText ?? "perto do limite" : "";
  return (
    <span className={`pub-counter ${level}`} data-testid={testId} data-level={level}>
      {count}/{max}{note && ` · ${note}`}
    </span>
  );
}

function Field({ title, headingId, actions, children }: {
  title: string; headingId: string; actions?: React.ReactNode; children: React.ReactNode;
}) {
  return (
    <section className="pub-field" aria-labelledby={headingId}>
      <div className="pub-field-head">
        <h3 id={headingId}>{title}</h3>
        {actions && <div className="pub-field-actions">{actions}</div>}
      </div>
      {children}
    </section>
  );
}

type EmbalagemState = { data: Embalagem | null; loading: boolean; failed: boolean };

function useEmbalagem(artifact: Artifact | undefined) {
  const [state, setState] = React.useState<{ data: Embalagem | null; loading: boolean; failed: boolean }>({
    data: null, loading: Boolean(artifact), failed: false,
  });
  const id = artifact?.id;
  React.useEffect(() => {
    if (!id) {
      setState({ data: null, loading: false, failed: false });
      return;
    }
    const controller = new AbortController();
    setState({ data: null, loading: true, failed: false });
    studioFetch(artifactContentUrl(id), { cache: "no-store", signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error("embalagem_indisponivel");
        return response.text();
      })
      .then((raw) => {
        if (controller.signal.aborted) return;
        const parsed = JSON.parse(raw) as unknown;
        if (typeof parsed !== "object" || parsed === null) throw new Error("embalagem_invalida");
        setState({ data: parsed as Embalagem, loading: false, failed: false });
      })
      .catch(() => {
        if (controller.signal.aborted) return;
        setState({ data: null, loading: false, failed: true });
      });
    return () => controller.abort();
  }, [id]);
  return state;
}

function parseView(value: unknown): PublicacaoView | null {
  if (typeof value !== "object" || value === null) return null;
  const v = value as Partial<PublicacaoView>;
  if (typeof v.conectado !== "boolean") return null;
  return {
    estado: v.estado ?? null, em_andamento: v.em_andamento === true, conectado: v.conectado, short: v.short ?? null,
  };
}

/** ISO (UTC) -> valor de `datetime-local` no fuso local; o inverso de `new Date(quando).toISOString()`. */
function paraCampoLocal(iso: string): string {
  const data = new Date(iso);
  if (Number.isNaN(data.getTime())) return "";
  const dois = (n: number) => String(n).padStart(2, "0");
  return `${data.getFullYear()}-${dois(data.getMonth() + 1)}-${dois(data.getDate())}T${dois(data.getHours())}:${dois(data.getMinutes())}`;
}

function VideoLongo({ short, busy, onSalvar }: {
  short: ShortDerivado; busy: boolean; onSalvar: (link: string) => void;
}) {
  const [link, setLink] = React.useState("");
  const { longo } = short;
  return (
    <section className="pub-longo" aria-labelledby="pub-longo-h">
      <h4 id="pub-longo-h">Vídeo longo</h4>
      {longo ? (
        <>
          <p><b>{longo.titulo ?? short.origem_tema}</b></p>
          <a href={`https://youtu.be/${longo.video_id}`} target="_blank" rel="noopener noreferrer">
            {`https://youtu.be/${longo.video_id}`}
          </a>
          {longo.publicar_em && <p className="pub-muted">Agendado para {new Date(longo.publicar_em).toLocaleString("pt-BR")}</p>}
        </>
      ) : (
        <>
          <p className="pub-warning" role="note">Publique o vídeo longo antes, ou informe o link dele</p>
          <label>
            Link do vídeo longo
            <input type="text" value={link} onChange={(event) => setLink(event.target.value)} />
          </label>
          <button className="btn" type="button" disabled={busy || link.trim() === ""} onClick={() => onSalvar(link.trim())}>
            Salvar link
          </button>
        </>
      )}
    </section>
  );
}

const POLL_MS = 3000;
function PublishPanel({ runId, titulos, short = false }: { runId: string; titulos: string[]; short?: boolean }) {
  const [view, setView] = React.useState<PublicacaoView | null>(null);
  const [loaded, setLoaded] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [chosen, setChosen] = React.useState<string | null>(null);
  const [agendar, setAgendar] = React.useState(false);
  const [quando, setQuando] = React.useState("");

  React.useEffect(() => {
    let active = true;
    getPublication(runId)
      .then((value) => { if (active) setView(parseView(value)); })
      .catch(() => undefined)
      .finally(() => { if (active) setLoaded(true); });
    return () => { active = false; };
  }, [runId]);

  const emAndamento = view?.em_andamento === true;
  React.useEffect(() => {
    if (!emAndamento) return;
    let active = true;
    const timer = setInterval(() => {
      getPublication(runId)
        .then((value) => { if (active) { const next = parseView(value); if (next) setView(next); }; })
        .catch(() => undefined);
    }, POLL_MS);
    return () => { active = false; clearInterval(timer); };
  }, [runId, emAndamento]);

  const canalId = canalDaAba();

  async function enviar(titulo: string, publicarEm: string | null, canal: string | null = canalId) {
    setBusy(true);
    setError(null);
    try {
      setView(parseView(await publishRun(runId, { titulo, publicar_em: publicarEm, canal_id: canal })));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Não foi possível enviar ao YouTube.");
    } finally {
      setBusy(false);
    }
  }

  async function salvarLink(link: string) {
    setBusy(true);
    setError(null);
    try {
      const short = await vincularLongo(runId, link);
      setView((atual) => (atual ? { ...atual, short } : atual));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Não foi possível salvar o link.");
    } finally {
      setBusy(false);
    }
  }

  const estado = view?.estado ?? null;
  const derivado = view?.short ?? null;
  const semLongo = derivado !== null && derivado.longo === null;
  const sugestaoLocal = derivado?.sugestao_publicar_em ? paraCampoLocal(derivado.sugestao_publicar_em) : "";
  const longoSemData = derivado?.longo != null && !derivado.longo.publicar_em;
  function escolherAgendar() {
    setAgendar(true);
    if (sugestaoLocal && !quando) setQuando(sugestaoLocal);
  }
  const titulo = chosen && titulos.includes(chosen) ? chosen : titulos[0] ?? "";
  const quandoIso = agendar && quando && !Number.isNaN(new Date(quando).getTime()) ? new Date(quando).toISOString() : null;
  const podeEnviar = view?.conectado && canalId !== null && !busy && titulo !== "" && !semLongo && (!agendar || quandoIso !== null);
  const alerta = error && <p className="pub-warning" role="alert">{error}</p>;

  const accountBlock = !view?.conectado && canalId && <VinculoCanal canalId={canalId} />;

  let body: React.ReactNode;
  if (!loaded) {
    body = <p className="pub-muted">Consultando o estado do envio…</p>;
  } else if (!view) {
    body = <p className="pub-muted">Estado do envio indisponível.</p>;
  } else if (view.em_andamento && (!estado || estado.etapa === "falhou")) {
    // A thread acabou de começar e ainda não gravou: nem formulário nem
    // "Tentar de novo", que só renderiam um 409 publication_running.
    body = <p>Iniciando envio…</p>;
  } else if (!estado) {
    body = (
      <>
        {accountBlock}
        <fieldset className="pub-publish-form">
          <legend className="pub-muted">Título</legend>
          {titulos.map((texto) => (
            <label key={texto}>
              <input type="radio" name="pub-titulo" checked={texto === titulo} onChange={() => setChosen(texto)} />
              {texto}
            </label>
          ))}
        </fieldset>
        <fieldset className="pub-publish-form">
          <legend className="pub-muted">Visibilidade</legend>
          <label><input type="radio" name="pub-quando" checked={!agendar} onChange={() => setAgendar(false)} />Privado</label>
          <label><input type="radio" name="pub-quando" checked={agendar} onChange={escolherAgendar} />Agendar</label>
          {longoSemData && (
            <small className="pub-muted">Se o vídeo longo ainda for privado sem data, o envio agendado será recusado</small>
          )}
          {agendar && (
            <label>
              Data e hora
              <input type="datetime-local" value={quando} onChange={(event) => setQuando(event.target.value)} />
            </label>
          )}
        </fieldset>
        <p className="pub-muted">O vídeo sobe privado (ou agendado). Revise e libere no YouTube Studio.</p>
        <button className="btn btn-primary" type="button" disabled={!podeEnviar} onClick={() => enviar(titulo, quandoIso)}>
          Enviar ao YouTube
        </button>
        {alerta}
      </>
    );
  } else if (estado.etapa === "concluida") {
    body = (
      <>
        <p><b>Enviado ao YouTube</b></p>
        {estado.url && (
          <a className="btn btn-primary pub-download" href={estado.url} target="_blank" rel="noopener noreferrer">
            Abrir no YouTube Studio
          </a>
        )}
        {estado.canal_titulo && <p>Canal: {estado.canal_titulo}</p>}
        <p className="pub-muted">
          {estado.publicar_em ? `Agendado para ${new Date(estado.publicar_em).toLocaleString("pt-BR")}` : "Privado"}
        </p>
        {estado.avisos.length > 0 && <ul className="pub-avisos">{estado.avisos.map((aviso, i) => <li key={`${i}-${aviso}`}>{aviso}</li>)}</ul>}
        {derivado && derivado.checklist.map((item) => (
          <section key={item.id} className="pub-field pub-checklist" aria-label="Vínculo com o vídeo longo">
            <p>
              <b>{item.texto}</b>
              {item.titulo_longo && <> — {item.titulo_longo}</>}
            </p>
            {item.url_studio && (
              <a href={item.url_studio} target="_blank" rel="noopener noreferrer">Abrir o Short no Studio</a>
            )}
          </section>
        ))}
        {!short && <p className="pub-muted">Fixe o comentário manualmente — a API do YouTube não fixa.</p>}
      </>
    );
  } else if (estado.etapa === "falhou") {
    body = (
      <>
        <p className="pub-warning" role="note">Envio falhou{estado.erro ? `: ${estado.erro}` : "."}</p>
        <button className="btn btn-primary" type="button" disabled={busy} onClick={() => enviar(estado.titulo, estado.publicar_em, estado.canal_id ?? canalId)}>
          Tentar de novo
        </button>
        {alerta}
      </>
    );
  } else if (view.em_andamento) {
    const pct = estado.total_bytes > 0 ? Math.min(100, Math.floor((100 * estado.bytes_enviados) / estado.total_bytes)) : 0;
    body = estado.etapa === "enviando" ? (
      <>
        <p>Enviando vídeo… {pct}%</p>
        <div className="pub-progress" role="progressbar" aria-label="Progresso do envio" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
          <div className="pub-progress-bar" style={{ transform: `scaleX(${pct / 100})` }} />
        </div>
      </>
    ) : (
      <p>{estado.etapa === "thumbnail" ? "Enviando thumbnail…" : "Enviando legenda…"}</p>
    );
  } else {
    body = (
      <>
        <p>Envio interrompido.</p>
        <button className="btn btn-primary" type="button" disabled={busy} onClick={() => enviar(estado.titulo, estado.publicar_em, estado.canal_id ?? canalId)}>
          Retomar envio
        </button>
        {alerta}
      </>
    );
  }

  return (
    <Field title="Publicar no YouTube" headingId="pub-youtube">
      {derivado && loaded && <VideoLongo short={derivado} busy={busy} onSalvar={salvarLink} />}
      <div className="pub-publish">{body}</div>
      {estado?.etapa === "concluida" && estado.video_id && <DesempenhoPublicacao runId={runId} />}
    </Field>
  );
}

/** SRT → WebVTT: o `<track>` do navegador só lê VTT. */
export function srtParaVtt(srt: string): string {
  const corpo = srt
    .replace(/\r\n?/g, "\n")
    .replace(/(\d{2}:\d{2}:\d{2}),(\d{3})/g, "$1.$2")
    .trim();
  return "WEBVTT\n\n" + corpo + "\n";
}

/**
 * O vídeo final tocando na própria página, para conferir antes de postar. No
 * vídeo longo a legenda em português entra como faixa (a mesma que sobe ao
 * YouTube); no Short ela já está queimada na imagem.
 */
function VideoPreview({ video, thumbnail, legenda, short }: {
  video?: Artifact; thumbnail?: Artifact; legenda?: Artifact; short: boolean;
}) {
  const [faixa, setFaixa] = React.useState<string | null>(null);
  const [falhou, setFalhou] = React.useState(false);
  // O formato chega com a embalagem, depois da legenda às vezes: no Short a faixa nunca entra.
  const faixaAtiva = short ? null : faixa;

  React.useEffect(() => {
    setFalhou(false);
    if (!legenda || short) { setFaixa(null); return; }
    let ativo = true;
    let url: string | null = null;
    fetch(artifactContentUrl(legenda.id), { credentials: "same-origin" })
      .then((resposta) => (resposta.ok ? resposta.text() : Promise.reject(new Error("legenda"))))
      .then((texto) => {
        if (!ativo) return;
        url = URL.createObjectURL(new Blob([srtParaVtt(texto)], { type: "text/vtt" }));
        setFaixa(url);
      })
      .catch(() => { if (ativo) setFaixa(null); });
    return () => {
      ativo = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [legenda, short, video?.id]);

  return (
    <section className={`pub-field pub-player${short ? " vertical" : ""}`} aria-labelledby="pub-player-h">
      <div className="pub-field-head">
        <h3 id="pub-player-h">Assistir antes de postar</h3>
        {video && <span className="pub-player-nota">
          {short ? "Short vertical, legenda queimada na imagem" : faixaAtiva ? "Com a legenda que sobe ao YouTube" : "Sem legenda carregada"}
        </span>}
      </div>
      {!video ? (
        <Empty title="Vídeo ausente" detail="A montagem ainda não produziu o vídeo final." />
      ) : falhou ? (
        <Empty title="Vídeo indisponível" detail="O arquivo não pôde ser reproduzido aqui; o download na lateral pode funcionar." />
      ) : (
        // A faixa entra quando a legenda carrega; no Short ela já está queimada na imagem.
        // eslint-disable-next-line jsx-a11y/media-has-caption
        <video key={video.id} className="pub-video" controls preload="metadata" playsInline
          src={artifactContentUrl(video.id)}
          poster={thumbnail && !short ? artifactContentUrl(thumbnail.id) : undefined}
          onError={() => setFalhou(true)}
          aria-label="Vídeo final">
          {faixaAtiva && <track kind="subtitles" srcLang="pt-BR" label="Português" src={faixaAtiva} default />}
        </video>
      )}
    </section>
  );
}

function PackageView({ artifact, state }: { artifact?: Artifact; state: EmbalagemState }) {
  const { data, loading, failed } = state;
  if (!artifact) return <Empty title="Embalagem ausente" detail="Esta execução não gerou títulos, descrição e tags." />;
  if (loading) return <Empty title="Abrindo embalagem" detail="Títulos e descrição aparecem assim que o arquivo carregar." />;
  if (failed || !data) return <Empty title="Embalagem indisponível" detail="O arquivo da embalagem não pôde ser lido." />;

  const titulos = (data.titulos ?? []).filter((titulo) => typeof titulo?.texto === "string");
  const descricao = typeof data.descricao === "string" ? data.descricao : "";
  const tags = (data.tags ?? []).filter((tag) => typeof tag === "string");
  const tagsTexto = tags.join(",");
  const comentario = typeof data.comentario_fixado === "string" ? data.comentario_fixado : "";
  const short = data.formato === "short";

  return (
    <div className="pub-package">
      {!short && data.capitulos_estimados === true && (
        <p className="pub-warning" role="note">
          Atenção: tempos dos capítulos são estimados; confira antes de publicar.
        </p>
      )}

      <Field title="Títulos" headingId="pub-titulos">
        {titulos.length === 0
          ? <p className="pub-muted">Nenhum título proposto.</p>
          : (
            <ol className="pub-titles">
              {titulos.map((titulo, index) => (
                <li key={`${index}-${titulo.texto}`}>
                  <div className="pub-title-text">
                    <b>{titulo.texto}</b>
                    {titulo.angulo && <small>{titulo.angulo}</small>}
                  </div>
                  <Counter
                    testId={`contador-titulo-${index + 1}`}
                    count={chars(titulo.texto)}
                    max={short ? TITULO_SHORT_MAXIMO : TITULO_MAXIMO}
                    recommended={short ? undefined : TITULO_RECOMENDADO}
                    warnText="corta no celular"
                  />
                  <CopyButton label={`Copiar título ${index + 1}`} text={titulo.texto} />
                </li>
              ))}
            </ol>
          )}
      </Field>

      <Field
        title="Descrição"
        headingId="pub-descricao-h"
        actions={<><Counter testId="contador-descricao" count={chars(descricao)} max={DESCRICAO_MAXIMO} /><CopyButton label="Copiar descrição" text={descricao} /></>}
      >
        {descricao
          ? <pre className="pub-pre" data-testid="pub-descricao">{descricao}</pre>
          : <p className="pub-muted">Descrição vazia.</p>}
      </Field>

      <Field
        title="Tags"
        headingId="pub-tags"
        actions={<><Counter testId="contador-tags" count={chars(tagsTexto)} max={TAGS_MAXIMO} /><CopyButton label="Copiar tags" text={tagsTexto} /></>}
      >
        {tags.length
          ? <p className="pub-pre pub-tags">{tagsTexto}</p>
          : <p className="pub-muted">Nenhuma tag proposta.</p>}
      </Field>

      {!short && (
        <Field
          title="Comentário fixado"
          headingId="pub-comentario"
          actions={comentario ? <CopyButton label="Copiar comentário fixado" text={comentario} /> : undefined}
        >
          {comentario
            ? <p className="pub-pre">{comentario}</p>
            : <p className="pub-muted">Sem comentário fixado.</p>}
        </Field>
      )}
    </div>
  );
}

function FilesView({ thumbnail, legenda, video, short = false }: {
  thumbnail?: Artifact; legenda?: Artifact; video?: Artifact; short?: boolean;
}) {
  const [thumbFailed, setThumbFailed] = React.useState(false);
  return (
    <div className="pub-files">
      {!short && (
        <Field
          title="Thumbnail"
          headingId="pub-thumb"
          actions={thumbnail ? <a className="btn" href={artifactDownloadUrl(thumbnail.id)} download={fileName(thumbnail)}>Baixar thumbnail</a> : undefined}
        >
          {!thumbnail
            ? <Empty title="Thumbnail ausente" detail="A etapa de imagens ainda não gerou a thumbnail." />
            : thumbFailed
              ? <Empty title="Thumbnail indisponível" detail="A prévia não pôde ser aberta; o download pode funcionar." />
              : <img className="pub-thumb" src={artifactContentUrl(thumbnail.id)} alt="Thumbnail do vídeo" onError={() => setThumbFailed(true)} />}
        </Field>
      )}

      {/* Sem vídeo, o aviso já aparece no player ao lado. */}
      {video && <Field title="Vídeo final" headingId="pub-video">
        <a className="btn pub-download" href={artifactDownloadUrl(video.id)} download={fileName(video)}>Baixar vídeo</a>
      </Field>}

      <Field title="Legenda" headingId="pub-legenda">
        {legenda
          ? <a className="btn pub-download" href={artifactDownloadUrl(legenda.id)} download={fileName(legenda)}>Baixar legenda</a>
          : <Empty title="Legenda ausente" detail="A montagem ainda não gerou a legenda em português." />}
      </Field>
    </div>
  );
}

function Checklist({ runId, short = false }: { runId: string; short?: boolean }) {
  const [checked, setChecked] = React.useState<Record<string, boolean>>({});
  React.useEffect(() => setChecked({}), [runId]);
  const itens = short ? CHECKLIST.filter((item) => !SO_DO_LONGO.has(item.id)) : CHECKLIST;
  return (
    <section className="pub-field pub-checklist" aria-labelledby="pub-checklist-h">
      <div className="pub-field-head"><h3 id="pub-checklist-h">Conferência do upload</h3></div>
      <ul>
        {itens.map((item) => (
          <li key={item.id}>
            <label>
              <input
                type="checkbox"
                checked={Boolean(checked[item.id])}
                onChange={(event) => setChecked((current) => ({ ...current, [item.id]: event.target.checked }))}
              />
              {item.label}
            </label>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function Publication({ runs, loadArtifacts = listRunArtifacts, initialRunId = null, catalogo }: PublicationProps) {
  const fallbackRunId = React.useMemo(() => defaultRunId(runs), [runs]);
  const [chosenRunId, setChosenRunId] = React.useState<string | null>(initialRunId);
  const prontas = runs.filter((summary) => summary.run?.status === "completed");
  const outras = runs.filter((summary) => summary.run?.status !== "completed");
  const opcao = (summary: RunSummary) => (
    <option key={summary.run.id} value={summary.run.id}>
      {formatoDaRun(summary.run) === "short" ? "Short · " : "Longo · "}{(summary.video?.tema || summary.run.id)}{summary.run.status === "completed" ? "" : ` · ${serviceStatusLabel(summary.run.status)}`}
    </option>
  );
  const runId = chosenRunId && runs.some((summary) => summary.run?.id === chosenRunId) ? chosenRunId : fallbackRunId;
  const selecionada = runs.find((summary) => summary.run?.id === runId);
  const [artifacts, setArtifacts] = React.useState<{ runId: string; items: Artifact[] } | null>(null);
  const [failedRunId, setFailedRunId] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!runId) return;
    let active = true;
    setFailedRunId(null);
    loadArtifacts(runId)
      .then((items) => { if (active) setArtifacts({ runId, items: Array.isArray(items) ? items : [] }); })
      .catch(() => { if (active) setFailedRunId(runId); });
    return () => { active = false; };
  }, [runId, loadArtifacts]);

  const current = artifacts && artifacts.runId === runId ? artifacts.items : null;
  const embalagem = current ? latest(current, (a) => a.kind === "embalagem") : undefined;
  const thumbnail = current ? latest(current, (a) => a.kind === "thumbnail.jpg") : undefined;
  const legenda = current ? latest(current, (a) => a.kind === "legendas.srt") : undefined;
  const video = current ? latest(current, (a) => a.kind === "video/final.mp4") : undefined;
  const embalagemState = useEmbalagem(embalagem);
  const short = embalagemState.data?.formato === "short";
  const titulosEmbalagem = React.useMemo(
    () => (embalagemState.data?.titulos ?? []).map((t) => t?.texto).filter((t): t is string => typeof t === "string"),
    [embalagemState.data],
  );

  return (
    <main className="main">
      <PageHeader
        screen="publicacao"
        title="Publicação"
        description="Pacote de publicação da execução e envio ao YouTube."
        actions={runs.length > 0 && runId ? (
          <div className="pub-run-picker">
            <label htmlFor="pub-run-select">Vídeo a publicar</label>
            <select
              id="pub-run-select"
              className="select"
              value={runId}
              onChange={(event) => setChosenRunId(event.target.value)}
            >
              {prontas.length > 0 && <optgroup label="Prontos para publicar">{prontas.map(opcao)}</optgroup>}
              {outras.length > 0 && <optgroup label="Ainda em produção ou com falha">{outras.map(opcao)}</optgroup>}
            </select>
          </div>
        ) : undefined}
      />

      {!runId ? (
        <Empty title="Nenhuma execução concluída" detail="A embalagem aparece aqui quando uma execução terminar." />
      ) : failedRunId === runId ? (
        <Empty title="Arquivos indisponíveis" detail="Os arquivos desta execução não puderam ser carregados." />
      ) : !current ? (
        <Empty title="Abrindo execução" detail="Buscando os arquivos desta execução." />
      ) : (
        <>
        {selecionada && <div className="pub-identidade">
          <TagFormato formato={formatoDaRun(selecionada.run)} />
          <b className="pub-identidade-tema" title={selecionada.video?.tema}>{selecionada.video?.tema || selecionada.run.id}</b>
          <DatasVideo criadoEm={selecionada.run.created_at} publicacao={publicacaoDe(selecionada, catalogo)} />
        </div>}
        <div className="pub-layout" key={runId}>
          <div className="pub-main">
            <VideoPreview video={video} thumbnail={thumbnail} legenda={legenda} short={short} />
            <PackageView artifact={embalagem} state={embalagemState} />
          </div>
          <aside className="pub-side">
            <PublishPanel runId={runId} titulos={titulosEmbalagem} short={short} />
            <FilesView thumbnail={thumbnail} legenda={legenda} video={video} short={short} />
            <Checklist runId={runId} short={short} />
          </aside>
        </div>
        </>
      )}
    </main>
  );
}
