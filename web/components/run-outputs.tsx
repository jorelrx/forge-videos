"use client";

/* eslint-disable jsx-a11y/media-has-caption -- O áudio mostra a transcrição do trecho ao lado; a API ainda não fornece VTT, e o vídeo final expõe o roteiro na aba própria. */

import React from "react";
import { ApiError, studioFetch, artifactContentUrl } from "../lib/api";
import { publicacaoDaRun } from "../lib/publicacao-run";
import { ehShort } from "./formato-video";
import { ShortsRun } from "./shorts-run";
import { ChamadasRun } from "./chamadas-run";
import type { Artifact, EdicaoRun, RunView, StageName, WorkItem } from "../lib/contracts";

type ArtifactTab = "roteiro" | "audios" | "imagens" | "video";
type OutputTab = ArtifactTab | "chamadas";

const TABS: { id: OutputTab; label: string }[] = [
  { id: "roteiro", label: "Roteiro" },
  { id: "audios", label: "Áudios" },
  { id: "imagens", label: "Imagens" },
  { id: "video", label: "Vídeo" },
  { id: "chamadas", label: "Chamadas" },
];

type ScriptBlock = {
  texto: string;
  referencias?: string[];
  referencias_legadas?: string[];
  citacoes_literais?: { path: string; trecho: string }[];
};

type ScriptSection = {
  nome: string;
  conteudo: string;
  blocos?: ScriptBlock[];
};

type ScriptDocument = {
  tema?: string;
  tese?: string;
  secoes?: ScriptSection[];
  fontes?: { path?: string; titulo: string; autor?: string | null }[];
};

const REF_MARKER = /\[([A-Za-z0-9_.-]+(?:\/[A-Za-z0-9_.-]+)+|\d+(?:\.\d+)*(?:\.f\d+)?)\]/g;

function artifactType(artifact: Artifact): ArtifactTab | null {
  if (artifact.relative_path === "roteiro.md" || artifact.relative_path === "video/roteiro.json" || artifact.kind.startsWith("roteiro")) return "roteiro";
  if (artifact.mime_type.startsWith("audio/")) return "audios";
  if (artifact.mime_type.startsWith("image/")) return "imagens";
  if (artifact.mime_type.startsWith("video/")) return "video";
  return null;
}

function stageItems(run: RunView, stage: StageName): WorkItem[] {
  return run.stages?.[stage]?.items ?? [];
}

function stageStatus(run: RunView, stage: StageName): string {
  return run.stages?.[stage]?.stage_run?.status ?? "pending";
}

function statusText(status: string): string {
  const labels: Record<string, string> = {
    succeeded: "Pronto", running: "Gerando", pending: "Aguardando",
    failed: "Falhou", interrupted: "Interrompido", invalidated: "Aguardando nova geração",
    paused: "Pausado", pausing: "Pausando",
  };
  return labels[status] ?? "Aguardando";
}

function stageHint(run: RunView, stage: StageName): string {
  if (run.run.status === "failed") return "A execução parou antes desta saída ficar pronta.";
  const status = stageStatus(run, stage);
  if (status === "failed") return "Esta etapa falhou. O que já foi produzido continua disponível.";
  if (["running", "pausing"].includes(status)) return "Novas saídas aparecem aqui durante a geração.";
  if (status === "succeeded") return "Etapa concluída.";
  return "Esta etapa ainda não começou.";
}

function visibleText(content: string): { text: string; refs: string[] } {
  const refs = [...content.matchAll(REF_MARKER)].map((match) => match[1]);
  const text = content
    .replace(REF_MARKER, "")
    .split(/\r?\n/)
    .filter((line) => !/^\s*\([^)]*\)\s*$/.test(line))
    .join("\n")
    .replace(/[ \t]{2,}/g, " ")
    .trim();
  return { text, refs: [...new Set(refs)] };
}

function itemStatus(item: WorkItem | undefined, artifact: Artifact | undefined, stage: string): string {
  if (artifact) return "succeeded";
  return item?.status ?? stage;
}

function referencesFor(blocks: ScriptBlock[], fallback: string[]): { paths: string[]; legacy: string[]; quotes: { path: string; trecho: string }[] } {
  const paths = [...new Set(blocks.flatMap((block) => block.referencias ?? []))];
  const legacy = [...new Set([
    ...fallback,
    ...blocks.flatMap((block) => block.referencias_legadas ?? []),
  ])];
  const quotes = blocks.flatMap((block) => block.citacoes_literais ?? []);
  return { paths, legacy, quotes };
}

function ScriptView({ run, artifact }: { run: RunView; artifact?: Artifact }) {
  const [document, setDocument] = React.useState<ScriptDocument | null>(null);
  const [error, setError] = React.useState(false);
  const [loading, setLoading] = React.useState(Boolean(artifact));
  const artifactId = artifact?.id;
  const artifactMime = artifact?.mime_type;

  React.useEffect(() => {
    if (!artifactId || !artifactMime) {
      setDocument(null);
      setError(false);
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    setError(false);
    studioFetch(artifactContentUrl(artifactId), { cache: "no-store", signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error("artifact_unavailable");
        return response.text();
      })
      .then((raw) => {
        if (controller.signal.aborted) return;
        const parsed = artifactMime === "application/json"
          ? JSON.parse(raw) as ScriptDocument
          : parseMarkdownScript(raw);
        setDocument(parsed);
      })
      .catch((cause: unknown) => {
        if (cause instanceof DOMException && cause.name === "AbortError") return;
        if (controller.signal.aborted) return;
        setError(true);
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [artifactId, artifactMime]);

  if (!artifact && !document) {
    return <OutputEmpty title="Roteiro aguardando" detail={stageHint(run, "roteiro")} />;
  }
  if (loading) return <OutputEmpty title="Abrindo roteiro" detail="O texto aparece assim que o arquivo fica disponível." />;
  if (error || !document) return <OutputEmpty title="Roteiro indisponível" detail="O arquivo desta execução não pôde ser carregado." />;

  const fontes = new Map((document.fontes ?? []).filter((source) => source.path).map((source) => [source.path!, source]));
  return (
    <div className="script-output">
      {document.tese && <p className="script-thesis">{document.tese}</p>}
      {(document.secoes ?? []).map((section, index) => {
        const blocks = section.blocos ?? [];
        const clean = visibleText(section.conteudo ?? "");
        const narration = blocks.length
          ? blocks.map((block) => block.texto).join(" ")
          : clean.text;
        const refs = referencesFor(blocks, clean.refs);
        return (
          <article className="script-section" key={`${section.nome}-${index}`}>
            <header><span>{String(index + 1).padStart(2, "0")}</span><h3>{section.nome}</h3></header>
            {narration && <p>{narration}</p>}
            {(refs.paths.length > 0 || refs.legacy.length > 0 || refs.quotes.length > 0) && (
              <details className="source-details">
                <summary>Referências · {refs.paths.length + refs.legacy.length + refs.quotes.length}</summary>
                <ul>
                  {refs.paths.map((path) => {
                    const source = fontes.get(path);
                    return <li key={path}><code>{path}</code>{source && <span>{source.autor ? `${source.autor} · ` : ""}{source.titulo}</span>}</li>;
                  })}
                  {refs.legacy.map((path) => {
                    const source = fontes.get(path);
                    return <li key={`legacy-${path}`}><small>Marcador antigo · não verificado</small><code>{path}</code>{source && <span>{source.autor ? `${source.autor} · ` : ""}{source.titulo}</span>}</li>;
                  })}
                  {refs.quotes.map((quote, quoteIndex) => <li key={`${quote.path}-${quoteIndex}`}><code>{quote.path}</code><span>“{quote.trecho}”</span></li>)}
                </ul>
              </details>
            )}
          </article>
        );
      })}
    </div>
  );
}

function parseMarkdownScript(raw: string): ScriptDocument {
  const sections = raw.split(/^##\s+/m).slice(1).map((part) => {
    const newline = part.indexOf("\n");
    return {
      nome: (newline < 0 ? part : part.slice(0, newline)).trim(),
      conteudo: newline < 0 ? "" : part.slice(newline + 1).trim(),
    };
  });
  return { secoes: sections };
}

function OutputEmpty({ title, detail }: { title: string; detail: string }) {
  return <div className="output-empty"><span aria-hidden="true">◇</span><h3>{title}</h3><p>{detail}</p></div>;
}

function formatDuration(ms: number): string {
  if (ms < 60000) return `${(ms / 1000).toFixed(1).replace(".", ",")} s`;
  const total = Math.round(ms / 1000);
  return `${Math.floor(total / 60)} min ${String(total % 60).padStart(2, "0")} s`;
}

/** "Tentativa 2 · semente 1042 · GPU · gerado em 12,4 s", do metadata gravado pelo executor de áudio. */
function audioGeneration(metadata: Artifact["metadata"]): string | null {
  const tentativa = metadata.tentativa;
  const geracao = metadata.geracao_ms;
  if (typeof tentativa !== "number" || typeof geracao !== "number") return null;
  const parts = [`Tentativa ${tentativa}`];
  if (typeof metadata.seed === "number") parts.push(`semente ${metadata.seed}`);
  if (typeof metadata.backend === "string") parts.push(metadata.backend === "cpu" ? "CPU" : "GPU");
  parts.push(`gerado em ${formatDuration(geracao)}`);
  return parts.join(" · ");
}

function AudioOutputs({ run, artifacts }: { run: RunView; artifacts: Artifact[] }) {
  const items = stageItems(run, "audio");
  const byWorkItem = new Map(artifacts.filter((item) => item.work_item_id).map((item) => [item.work_item_id!, item]));
  const [selectedItem, setSelectedItem] = React.useState<string | null>(null);
  const [mediaError, setMediaError] = React.useState<string | null>(null);
  const selected = items.find((item) => item.item_key === selectedItem) ?? items.find((item) => byWorkItem.has(item.id));
  const selectedArtifact = selected
    ? byWorkItem.get(selected.id)
    : artifacts.find((artifact) => artifact.relative_path === selectedItem) ?? artifacts[0];
  const text = typeof selected?.input.texto === "string" ? visibleText(selected.input.texto).text : "";
  const generation = selectedArtifact ? audioGeneration(selectedArtifact.metadata) : null;

  if (items.length === 0 && artifacts.length === 0) return <OutputEmpty title="Áudios aguardando" detail={stageHint(run, "audio")} />;
  return (
    <div className="media-output">
      <div className="output-index" aria-label="Trechos de áudio">
        {items.map((item) => {
          const audio = byWorkItem.get(item.id);
          return (
            <button type="button" key={item.id} className={`output-index-item ${selected?.id === item.id ? "selected" : ""}`} onClick={() => { setSelectedItem(item.item_key); setMediaError(null); }} aria-pressed={selected?.id === item.id}>
              <span className="output-index-mark">{audio ? "♫" : "·"}</span>
              <span><b>{item.item_key}</b><small>{typeof item.input.secao === "string" ? item.input.secao : "Trecho"}</small></span>
              <em>{statusText(itemStatus(item, audio, stageStatus(run, "audio")))}</em>
            </button>
          );
        })}
        {items.length === 0 && artifacts.map((audio) => (
          <button type="button" key={audio.id} className={`output-index-item ${selectedArtifact?.id === audio.id ? "selected" : ""}`} onClick={() => { setSelectedItem(audio.relative_path); setMediaError(null); }}>
            <span className="output-index-mark">♫</span><span><b>{audio.relative_path.split("/").pop()}</b><small>Áudio registrado</small></span><em>Pronto</em>
          </button>
        ))}
      </div>
      <div className="output-detail">
        {selectedArtifact ? (
          <>
            <div className="output-detail-heading"><div><small>{selected?.item_key ?? selectedArtifact.relative_path.split("/").pop()}</small><h3>{selected && typeof selected.input.secao === "string" ? selected.input.secao : "Narração"}</h3></div><span className="output-ready">Pronto</span></div>
            {generation && <p className="audio-generation">{generation}</p>}
            {text && <p className="spoken-text">{text}</p>}
            {mediaError === selectedArtifact.id
              ? <div className="media-unavailable">Arquivo de áudio indisponível.</div>
              : <audio key={selectedArtifact.id} aria-label={`Áudio ${selected?.item_key ?? "selecionado"}`} controls preload="metadata" src={artifactContentUrl(selectedArtifact.id)} onError={() => setMediaError(selectedArtifact.id)} />}
            {selected && ((Array.isArray(selected.input.referencias) && selected.input.referencias.length > 0) || (Array.isArray(selected.input.referencias_legadas) && selected.input.referencias_legadas.length > 0)) && (
              <details className="source-details"><summary>Referências deste trecho</summary><ul>
                {Array.isArray(selected.input.referencias) && selected.input.referencias.map((path) => <li key={String(path)}><code>{String(path)}</code></li>)}
                {Array.isArray(selected.input.referencias_legadas) && selected.input.referencias_legadas.map((path) => <li key={`legacy-${String(path)}`}><small>Marcador antigo · não verificado</small><code>{String(path)}</code></li>)}
              </ul></details>
            )}
          </>
        ) : <OutputEmpty title="Trecho ainda sem áudio" detail={stageHint(run, "audio")} />}
      </div>
    </div>
  );
}

/** Estados em que o servidor aceita edição; fora deles os controles ficam desabilitados. */
const EDITAVEL = new Set(["paused", "failed", "completed"]);
const PAUSE_PARA_EDITAR = "Pause a run para editar";
const AVISO_PUBLICADA = "O vídeo no YouTube não muda; este novo arquivo fica só no Studio.";

/** Uma imagem escolhida para refazer: `prompt` nulo mantém o prompt atual com semente nova. */
type BeatPendente = { id: string; prompt: string | null };

type Edicao = {
  /** Ausente: painel sem edição (sem `onEditar`), nenhum controle aparece. */
  enviar?: (edicao: EdicaoRun) => Promise<void>;
  editavel: boolean;
  publicada: boolean;
};

function mensagemDeErro(cause: unknown): string {
  if (cause instanceof ApiError) return `${cause.failure.message} (${cause.failure.code})`;
  if (cause instanceof Error && cause.message) return cause.message;
  return "Falha ao enviar a edição.";
}

/** Envio de uma edição com estado de envio e erro locais ao bloco que o disparou. */
function useEnvioEdicao(enviar: Edicao["enviar"]) {
  const [enviando, setEnviando] = React.useState(false);
  const [erro, setErro] = React.useState<string | null>(null);
  const executar = React.useCallback(async (edicao: EdicaoRun): Promise<boolean> => {
    if (!enviar) return false;
    setEnviando(true);
    setErro(null);
    try {
      await enviar(edicao);
      return true;
    } catch (cause) {
      setErro(mensagemDeErro(cause));
      return false;
    } finally {
      setEnviando(false);
    }
  }, [enviar]);
  const limparErro = React.useCallback(() => setErro(null), []);
  return { enviando, erro, executar, limparErro };
}

type EnvioEdicao = ReturnType<typeof useEnvioEdicao>;

function EdicaoBloqueada({ edicao }: { edicao: Edicao }) {
  return edicao.editavel ? null : <p className="edicao-hint">{PAUSE_PARA_EDITAR}</p>;
}

function ImagemEdicao({ beat, promptAtual, edicao, planoPronto, enviando, pendente, onEscolher }: {
  beat: string;
  promptAtual: string;
  edicao: Edicao;
  planoPronto: boolean;
  /** A lista está sendo aplicada: uma escolha agora seria apagada quando o envio voltasse. */
  enviando: boolean;
  pendente?: BeatPendente;
  onEscolher: (escolha: BeatPendente) => void;
}) {
  const [editando, setEditando] = React.useState(false);
  const [texto, setTexto] = React.useState(promptAtual);
  const habilitado = edicao.editavel && planoPronto;
  const campoId = `prompt-${beat}`;
  return (
    <div className="edicao-imagem">
      <div className="edicao-acoes">
        <button type="button" className="btn btn-sm" disabled={!habilitado || enviando} onClick={() => { onEscolher({ id: beat, prompt: null }); setEditando(false); }}>Refazer</button>
        <button type="button" className="btn btn-sm" disabled={!habilitado || enviando} aria-expanded={editando} onClick={() => { setTexto(pendente?.prompt ?? promptAtual); setEditando(true); }}>Editar prompt</button>
        {pendente && <span className="edicao-marca">{pendente.prompt === null ? "Na lista: refazer" : "Na lista: prompt novo"}</span>}
      </div>
      {!edicao.editavel
        ? <EdicaoBloqueada edicao={edicao} />
        : !planoPronto && <p className="edicao-hint">Refazer imagens exige o plano de mídia concluído.</p>}
      {editando && habilitado && (
        <div className="edicao-prompt">
          <label htmlFor={campoId}>Prompt da imagem {beat}</label>
          <textarea id={campoId} rows={4} value={texto} onChange={(event) => setTexto(event.target.value)} />
          <div className="edicao-acoes">
            <button type="button" className="btn btn-sm btn-primary" disabled={!texto.trim() || enviando} onClick={() => { onEscolher({ id: beat, prompt: texto.trim() }); setEditando(false); }}>Adicionar à lista</button>
            <button type="button" className="btn btn-sm" onClick={() => setEditando(false)}>Cancelar</button>
          </div>
        </div>
      )}
    </div>
  );
}

/** O envio vem de `RunOutputs`: a aba Imagens precisa saber que ele está em curso. */
function BarraPendentes({ pendentes, edicao, envio, onAplicado, onDescartar }: {
  pendentes: BeatPendente[];
  edicao: Edicao;
  envio: EnvioEdicao;
  onAplicado: () => void;
  onDescartar: () => void;
}) {
  const { enviando, erro, executar, limparErro } = envio;
  if (pendentes.length === 0) return null;
  const n = pendentes.length;
  const aplicar = async () => {
    if (await executar({ beats: pendentes.map(({ id, prompt }) => ({ id, prompt })) })) onAplicado();
  };
  const descartar = () => {
    // O erro é da lista descartada; sem limpar, voltaria na próxima lista.
    limparErro();
    onDescartar();
  };
  return (
    <div className="edicao-barra" role="region" aria-label="Imagens para refazer">
      <div className="edicao-barra-linha">
        <span>{n === 1 ? "1 imagem para refazer" : `${n} imagens para refazer`}</span>
        <button type="button" className="btn btn-sm btn-primary" disabled={!edicao.editavel || enviando} onClick={() => void aplicar()}>Aplicar</button>
        <button type="button" className="btn btn-sm" disabled={enviando} onClick={descartar}>Descartar</button>
      </div>
      <EdicaoBloqueada edicao={edicao} />
      {edicao.publicada && <p className="edicao-aviso">{AVISO_PUBLICADA}</p>}
      {erro && <p className="edicao-erro" role="alert">{erro}</p>}
    </div>
  );
}

function ImageOutputs({ run, artifacts, edicao, enviando, pendentes, onEscolher }: {
  run: RunView;
  artifacts: Artifact[];
  edicao: Edicao;
  enviando: boolean;
  pendentes: BeatPendente[];
  onEscolher: (escolha: BeatPendente) => void;
}) {
  const items = stageItems(run, "imagens");
  const byWorkItem = new Map(artifacts.filter((item) => item.work_item_id).map((item) => [item.work_item_id!, item]));
  const [selectedId, setSelectedId] = React.useState<string | null>(null);
  const [failed, setFailed] = React.useState<string | null>(null);
  const selected = items.find((item) => item.id === selectedId) ?? items.find((item) => byWorkItem.has(item.id));
  const selectedArtifact = selected
    ? byWorkItem.get(selected.id)
    : artifacts.find((artifact) => artifact.id === selectedId) ?? artifacts[0];
  if (items.length === 0 && artifacts.length === 0) return <OutputEmpty title="Imagens aguardando" detail={stageHint(run, "imagens")} />;
  return (
    <div className="media-output">
      <div className="output-index" aria-label="Imagens da execução">
        {items.length > 0 ? items.map((item) => {
          const image = byWorkItem.get(item.id);
          const prompt = typeof item.input.prompt === "string" ? item.input.prompt : "Beat visual";
          return <button type="button" key={item.id} className={`output-index-item ${selected?.id === item.id ? "selected" : ""}`} onClick={() => { setSelectedId(item.id); setFailed(null); }} aria-pressed={selected?.id === item.id}><span className="output-index-mark">▧</span><span><b>{item.item_key}</b><small>{prompt}</small></span><em>{statusText(itemStatus(item, image, stageStatus(run, "imagens")))}</em></button>;
        }) : artifacts.map((image) => <button type="button" key={image.id} className={`output-index-item ${selectedArtifact?.id === image.id ? "selected" : ""}`} onClick={() => { setSelectedId(image.id); setFailed(null); }} aria-pressed={selectedArtifact?.id === image.id}><span className="output-index-mark">▧</span><span><b>{image.relative_path.split("/").pop()}</b><small>Imagem registrada</small></span><em>Pronto</em></button>)}
      </div>
      <div className="output-detail image-detail">
        {selectedArtifact && failed !== selectedArtifact.id
          ? <img key={selectedArtifact.id} src={artifactContentUrl(selectedArtifact.id)} alt={selected && typeof selected.input.prompt === "string" ? selected.input.prompt : "Imagem gerada"} onError={() => setFailed(selectedArtifact.id)} />
          : <OutputEmpty title={failed ? "Imagem indisponível" : "Imagem aguardando"} detail={failed ? "A prévia não pôde ser aberta." : stageHint(run, "imagens")} />}
        {selectedArtifact && selected && <p>{typeof selected.input.prompt === "string" ? selected.input.prompt : selectedArtifact.relative_path}</p>}
        {selected && edicao.enviar && (
          <ImagemEdicao
            key={selected.id}
            beat={selected.item_key}
            promptAtual={promptEfetivo(selected, selectedArtifact)}
            edicao={edicao}
            planoPronto={stageStatus(run, "plano_midia") === "succeeded"}
            enviando={enviando}
            pendente={pendentes.find((beat) => beat.id === selected.item_key)}
            onEscolher={onEscolher}
          />
        )}
      </div>
    </div>
  );
}

function promptEfetivo(item: WorkItem, artifact?: Artifact): string {
  if (typeof artifact?.metadata.prompt === "string") return artifact.metadata.prompt;
  return typeof item.input.prompt === "string" ? item.input.prompt : "";
}

const PALAVRAS_PADRAO = 3;

/** Teto da validação final do Short: o `final.mp4` inteiro, cauda incluída. */
const SHORT_MAXIMO_SEGUNDOS = 180;
const CAUDA_MAXIMA = 20;

/** Decimal simples, com ponto ou vírgula; `1e1`, `+2` e `0x5` não passam. */
const DECIMAL_DIGITADO = /^\d+(?:[.,]\d+)?$/;

/** Número digitado (aceita vírgula); vazio ou ilegível vira `null`. */
function numeroDigitado(valor: string): number | null {
  const limpo = valor.trim();
  if (!DECIMAL_DIGITADO.test(limpo)) return null;
  return Number(limpo.replace(",", "."));
}

/**
 * Soma das durações dos WAVs da narração, em segundos. A montagem os concatena
 * sem pausa entre um e outro (`linha_do_tempo`). Basta um trecho sem áudio ou
 * sem duração gravada para devolver `null`: uma soma parcial mentiria.
 */
function duracaoNarracao(items: WorkItem[], audios: Artifact[]): number | null {
  const wavs = audios.filter((audio) => audio.kind === "audio.wav");
  const duracao = (audio?: Artifact) => (typeof audio?.metadata.duration === "number" ? audio.metadata.duration : null);
  let trechos: (number | null)[];
  if (items.length > 0) {
    const porItem = new Map(wavs.filter((audio) => audio.work_item_id).map((audio) => [audio.work_item_id!, audio]));
    trechos = items.map((item) => duracao(porItem.get(item.id)));
  } else {
    trechos = wavs.map((audio) => duracao(audio));
  }
  if (trechos.length === 0 || trechos.some((valor) => valor === null)) return null;
  return trechos.reduce<number>((total, valor) => total + valor!, 0);
}

/** "2:05": segundos inteiros, arredondados para baixo. */
function minutosSegundos(segundos: number): string {
  const total = Math.floor(segundos);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

/** Cauda que ainda cabe no Short, de meio em meio segundo e para baixo, para nunca passar do teto. */
function caudaQueCabe(narracao: number): number {
  const sobra = Math.floor((SHORT_MAXIMO_SEGUNDOS - narracao) * 2) / 2;
  return Math.min(CAUDA_MAXIMA, Math.max(0, sobra));
}

function palavrasValida(valor: number): boolean {
  return Number.isInteger(valor) && valor >= 1 && valor <= 8;
}

function caudaValida(valor: number): boolean {
  return valor >= 0 && valor <= CAUDA_MAXIMA && Number.isInteger(valor * 2);
}

/**
 * Campo vazio só é "sem mudança" quando o snapshot não tem valor gravado (o
 * campo mostra o padrão); apagar um valor gravado é inválido, nunca descartado
 * em silêncio. Texto preenchido precisa ser número dentro da faixa.
 */
function campoValido(texto: string, gravado: boolean, valido: (valor: number) => boolean): boolean {
  if (texto.trim() === "") return !gravado;
  const numero = numeroDigitado(texto);
  return numero !== null && valido(numero);
}

const FAIXA_ID = "acabamento-faixa";

/**
 * Legenda e cauda da montagem. A base vem do snapshot a cada render, então
 * depois da recarga que segue a edição o valor aplicado vira a nova base;
 * o rascunho guarda só o que o criador digitou.
 */
function Acabamento({ run, edicao, narracaoSegundos }: { run: RunView; edicao: Edicao; narracaoSegundos: number | null }) {
  const snapshot = run.run.config_snapshot ?? {};
  const short = ehShort(run.run);
  const palavrasGravada = typeof snapshot.palavras_legenda === "number";
  const caudaGravada = typeof snapshot.cauda_final_segundos === "number";
  const basePalavras = palavrasGravada ? snapshot.palavras_legenda as number : PALAVRAS_PADRAO;
  const baseCauda = caudaGravada
    ? snapshot.cauda_final_segundos as number
    : short ? 0 : null;
  const [palavras, setPalavras] = React.useState<string | null>(null);
  const [cauda, setCauda] = React.useState<string | null>(null);
  const { enviando, erro, executar } = useEnvioEdicao(edicao.enviar);

  const palavrasTexto = palavras ?? String(basePalavras);
  const caudaTexto = cauda ?? (baseCauda === null ? "" : String(baseCauda));
  const palavrasNum = numeroDigitado(palavrasTexto);
  const caudaNum = numeroDigitado(caudaTexto);
  const palavrasOk = campoValido(palavrasTexto, palavrasGravada, palavrasValida);
  const caudaOk = campoValido(caudaTexto, caudaGravada, caudaValida);
  const faixa = !palavrasOk || !caudaOk ? FAIXA_ID : undefined;

  const mudancas: EdicaoRun = {};
  if (palavrasOk && palavrasNum !== null && palavrasNum !== basePalavras) mudancas.palavras_legenda = palavrasNum;
  if (caudaOk && caudaNum !== null && caudaNum !== baseCauda) mudancas.cauda_final_segundos = caudaNum;
  const mudou = Object.keys(mudancas).length > 0;
  const desabilitado = !edicao.editavel || enviando;

  const aplicar = async () => {
    if (await executar(mudancas)) {
      setPalavras(null);
      setCauda(null);
    }
  };

  return (
    <section className="edicao-acabamento" aria-labelledby="acabamento-titulo">
      <h3 id="acabamento-titulo">Acabamento</h3>
      <div className="edicao-campos">
        <div className="field">
          <label htmlFor="acabamento-palavras">Palavras por vez na legenda</label>
          {/* Texto, não `number`: no navegador em pt-BR "2,5" num campo numérico chega vazio e a mudança sumiria. */}
          <input id="acabamento-palavras" type="text" inputMode="numeric" autoComplete="off" disabled={desabilitado} aria-invalid={!palavrasOk} aria-describedby={faixa} value={palavrasTexto} onChange={(event) => setPalavras(event.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="acabamento-cauda">Segundos depois da última palavra</label>
          <input id="acabamento-cauda" type="text" inputMode="decimal" autoComplete="off" placeholder="padrão" disabled={desabilitado} aria-invalid={!caudaOk} aria-describedby={faixa} value={caudaTexto} onChange={(event) => setCauda(event.target.value)} />
        </div>
      </div>
      {narracaoSegundos !== null && <p className="edicao-hint">{`Narração: ${minutosSegundos(narracaoSegundos)}`}</p>}
      {narracaoSegundos !== null && short && (
        <p className="edicao-hint">{`Cabem até ${String(caudaQueCabe(narracaoSegundos)).replace(".", ",")} s de cauda no Short.`}</p>
      )}
      <div className="edicao-acoes">
        <button type="button" className="btn btn-sm btn-primary" disabled={desabilitado || !mudou || !palavrasOk || !caudaOk} onClick={() => void aplicar()}>Aplicar e remontar</button>
        {faixa && <span id={FAIXA_ID} className="edicao-hint">Palavras de 1 a 8; segundos de 0 a 20, de meio em meio.</span>}
      </div>
      <EdicaoBloqueada edicao={edicao} />
      {edicao.publicada && <p className="edicao-aviso">{AVISO_PUBLICADA}</p>}
      {erro && <p className="edicao-erro" role="alert">{erro}</p>}
    </section>
  );
}

function VideoOutputs({ run, artifact, edicao, narracaoSegundos }: {
  run: RunView;
  artifact?: Artifact;
  edicao: Edicao;
  narracaoSegundos: number | null;
}) {
  const [failed, setFailed] = React.useState(false);
  const player = !artifact
    ? <OutputEmpty title="Vídeo aguardando" detail={stageHint(run, "montagem")} />
    : failed
      ? <OutputEmpty title="Vídeo indisponível" detail="O arquivo final não pôde ser aberto." />
      : <div className="video-output" data-formato={ehShort(run.run) ? "short" : undefined}><video key={artifact.id} aria-label="Vídeo final; roteiro e trechos de áudio disponíveis nas outras abas" controls preload="metadata" src={artifactContentUrl(artifact.id)} onError={() => setFailed(true)} /><p>{artifact.relative_path.split("/").pop()} · {Math.round(artifact.size_bytes / 1024 / 1024 * 10) / 10} MB. Roteiro e trechos de fala disponíveis nas outras abas.</p></div>;
  if (!edicao.enviar) return player;
  return <>{player}<Acabamento run={run} edicao={edicao} narracaoSegundos={narracaoSegundos} /></>;
}

export function RunOutputs({
  run,
  onOpenRun,
  onEditar,
}: {
  run: RunView;
  onOpenRun?: (runId: string) => void;
  onEditar?: (edicao: EdicaoRun) => Promise<void>;
}) {
  const [tab, setTab] = React.useState<OutputTab>("roteiro");
  // Na raiz, e não na aba Imagens, para a lista sobreviver à troca de aba.
  const [pendentes, setPendentes] = React.useState<BeatPendente[]>([]);
  const envioImagens = useEnvioEdicao(onEditar);
  const edicao: Edicao = {
    enviar: onEditar,
    editavel: EDITAVEL.has(run.run.status),
    // O resumo só existe depois do envio com `video_id`: privado, agendado ou público, o vídeo já está no YouTube.
    publicada: publicacaoDaRun(run.publicacao, null) !== null,
  };
  const escolher = React.useCallback((escolha: BeatPendente) => {
    setPendentes((atual) => {
      const indice = atual.findIndex((beat) => beat.id === escolha.id);
      if (indice < 0) return [...atual, escolha];
      return atual.map((beat, i) => (i === indice ? escolha : beat));
    });
  }, []);
  const artifacts = React.useMemo(
    () => (run.artifacts ?? []).filter((artifact) => artifact.run_id === run.run.id && artifact.is_current),
    [run.artifacts, run.run.id],
  );
  const grouped = React.useMemo(() => {
    const result: Record<ArtifactTab, Artifact[]> = { roteiro: [], audios: [], imagens: [], video: [] };
    for (const artifact of artifacts) {
      const type = artifactType(artifact);
      if (type) result[type].push(artifact);
    }
    return result;
  }, [artifacts]);
  const scriptArtifact = grouped.roteiro.find((item) => item.relative_path === "video/roteiro.json")
    ?? grouped.roteiro.find((item) => item.relative_path === "roteiro.md")
    ?? grouped.roteiro[0];
  const finalVideo = grouped.video.find((item) => item.relative_path === "video/final.mp4") ?? grouped.video[0];
  const narracaoSegundos = duracaoNarracao(stageItems(run, "audio"), grouped.audios);

  return (
    <>
    <section className="run-outputs" aria-label="Saídas da execução">
      <header className="run-outputs-head"><h2>Saídas</h2><small>{artifacts.length} {artifacts.length === 1 ? "arquivo" : "arquivos"}</small></header>
      <div className="output-tabs" role="tablist" aria-label="Tipos de saída">
        {TABS.map((item) => {
          const count = item.id === "chamadas" ? null : item.id === "audios" ? grouped.audios.length : item.id === "imagens" ? grouped.imagens.length : item.id === "video" ? grouped.video.length : grouped.roteiro.length;
          return <button key={item.id} id={`output-tab-${item.id}`} role="tab" type="button" aria-selected={tab === item.id} aria-controls="output-tabpanel" onClick={() => setTab(item.id)}>{item.label}{count !== null && <span>{count}</span>}</button>;
        })}
      </div>
      <div id="output-tabpanel" role="tabpanel" aria-labelledby={`output-tab-${tab}`} className="output-panel">
        {tab === "roteiro" && <ScriptView run={run} artifact={scriptArtifact} />}
        {tab === "audios" && <AudioOutputs run={run} artifacts={grouped.audios} />}
        {tab === "imagens" && <ImageOutputs run={run} artifacts={grouped.imagens} edicao={edicao} enviando={envioImagens.enviando} pendentes={pendentes} onEscolher={escolher} />}
        {tab === "video" && <VideoOutputs run={run} artifact={finalVideo} edicao={edicao} narracaoSegundos={narracaoSegundos} />}
        {tab === "chamadas" && <ChamadasRun runId={run.run.id} />}
      </div>
      {edicao.enviar && <BarraPendentes pendentes={pendentes} edicao={edicao} envio={envioImagens} onAplicado={() => setPendentes([])} onDescartar={() => setPendentes([])} />}
    </section>
    {run.run.status === "completed" && !ehShort(run.run) && <ShortsRun runId={run.run.id} onOpenRun={onOpenRun} />}
    </>
  );
}
