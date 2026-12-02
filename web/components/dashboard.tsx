"use client";

import React from "react";
import { NewVideoForm, type NewVideoFormProps } from "./new-video-form";
import { ActiveRun, lastStageWithData } from "./active-run";
import { ActivityDock } from "./activity-dock";
import { Queue } from "./queue";
import { RecentRuns } from "./history";
import { RunOutputs } from "./run-outputs";
import { EditorialReview } from "./editorial-review";
import { PautaExecucao } from "./pauta-execucao";
import { Publication } from "./publication";
import { Sidebar } from "./sidebar";
import { PendenciasPanel } from "./pendencias";
import { publicacaoDe } from "./formato-video";
import { useCatalogoCanal } from "../hooks/use-catalogo-canal";
import { pendencias } from "../lib/pendencias";
import { useSharedDashboard } from "./dashboard-provider";
import {
  GPU_SERVICES,
  PageHeader,
  QueueScreen,
  RunsScreen,
  ServicesScreen,
  gpuSlotLabel,
  serviceName,
} from "./screens";
import {
  IconAlert,
  IconArrowRight,
  IconHistory,
  IconPause,
  IconPlay,
  IconPlus,
  IconQueue,
  IconRefresh,
  IconUpload,
} from "./icons";
import { runTone, serviceTone } from "./status-badge";
import { useDashboard, type DashboardState } from "../hooks/use-dashboard";
import { screenHref, useScreen } from "../hooks/use-screen";
import { ChamadaDetalhe } from "./chamada-detalhe";
import { createStudioApi, listRunEvents, type StudioApi } from "../lib/api";
import type { Artifact, ServiceHealth, StageName, StudioEvent } from "../lib/contracts";
import { serviceStatusLabel, stageStatus } from "../lib/stage-map";

export interface DashboardProps {
  api?: StudioApi;
  eventSource?: typeof EventSource;
  channelBase?: string;
}

export interface DashboardViewProps {
  state: DashboardState;
  fluxosApi?: NewVideoFormProps["fluxosApi"];
  /** Injetável para teste; padrão é `GET /api/runs/{id}/artifacts`. */
  loadArtifacts?: (runId: string) => Promise<Artifact[]>;
  channelBase?: string;
}

const defaultApi = createStudioApi();

/**
 * Ordem canônica do domínio (forge.domain.operacao.StageName / ETAPAS): é a
 * ordem em que o worker executa e em que `GET /api/runs/{id}` devolve `stages`.
 * `audio` roda antes de `imagens` (o broker encerra o ComfyUI antes do TTS).
 */
const STAGE_ORDER: StageName[] = [
  "preparacao",
  "pesquisa",
  "roteiro",
  "plano_midia",
  "audio",
  "imagens",
  "montagem",
  "validacao",
];

const PIPELINE_STAGES: { key: StageName; sub: string }[] = [
  { key: "pesquisa", sub: "fontes do acervo" },
  { key: "roteiro", sub: "9 seções revisadas" },
  { key: "audio", sub: "narração por bloco" },
  { key: "imagens", sub: "uma por cena" },
  { key: "montagem", sub: "trilha e legendas" },
  { key: "validacao", sub: "codecs e duração" },
];

type ChipStatus = "ok" | "live" | "wait" | "fail";

/**
 * Status do chip a partir do `stage_run.status` real da API. O índice na ordem
 * canônica é só fallback para quando a projeção não traz `stages`: por posição,
 * a etapa `imagens` aparecia como concluída enquanto `audio` executava, e uma
 * run em `preparacao`/`plano_midia` não mostrava nenhuma etapa ativa.
 */
function pipelineChipStatus(
  stage: StageName,
  stageStatusValue: string | undefined,
  currentStage: StageName | null,
): ChipStatus {
  switch (stageStatusValue) {
    case "succeeded":
      return "ok";
    case "failed":
    case "interrupted":
      return "fail";
    case "running":
    case "pausing":
    case "paused":
      return "live";
    case "pending":
    case "invalidated":
      return "wait";
  }
  const currentIdx = currentStage ? STAGE_ORDER.indexOf(currentStage) : -1;
  const idx = STAGE_ORDER.indexOf(stage);
  if (currentIdx < 0 || idx < 0) return "wait";
  if (idx === currentIdx) return "live";
  return idx < currentIdx ? "ok" : "wait";
}

const CHIP_STATUS_TEXT: Record<ChipStatus, string> = {
  ok: "concluída",
  live: "em andamento",
  wait: "aguardando",
  fail: "falhou",
};

function PipelineStage({
  stage,
  status,
  sub,
  num,
  items,
}: {
  stage: StageName;
  status: ChipStatus;
  sub: string;
  num: number;
  items?: string;
}) {
  return (
    <li
      className={`stage ${status}`}
      data-stage={stage}
      aria-current={status === "live" ? "step" : undefined}
    >
      <div className="stage-topline">
        <span className="stage-num">{String(num).padStart(2, "0")}</span>
        <span className="statusdot" aria-hidden="true" />
        <span className="sr-only">{CHIP_STATUS_TEXT[status]}</span>
      </div>
      <b>{stageStatus(stage)}</b>
      <small>
        {sub}
        {items ? ` · ${items}` : ""}
      </small>
    </li>
  );
}

/**
 * Faixa compacta de serviços na Produção: nome e estado. A mensagem só
 * aparece quando o serviço não está disponível; latência e detalhes ficam na
 * tela Serviços.
 */
function ServicesStrip({
  services,
  onOpen,
}: {
  services: Record<string, ServiceHealth>;
  onOpen: () => void;
}) {
  // Só o que a configuração usa; os fora de uso ficam na tela Serviços.
  const entries = Object.entries(services).filter(
    ([key, svc]) => key !== "gpu" && svc.enabled !== false,
  );
  const slot = gpuSlotLabel(services);
  if (entries.length === 0 && !slot) return null;
  return (
    <div className="services-strip" aria-label="Status dos serviços">
      {entries.map(([key, svc]) => {
        const tone = serviceTone(svc.state);
        return (
          <span
            key={key}
            className={`service-chip tone-${tone}${GPU_SERVICES.includes(key) ? " gpu" : ""}`}
            title={svc.message || undefined}
          >
            <span className="led" aria-hidden="true" />
            <span>{serviceName(key)}</span>
            {tone !== "ok" && svc.message && <span className="chip-msg">· {svc.message}</span>}
          </span>
        );
      })}
      {slot && (
        <span className="service-chip slot">
          <span className="led" aria-hidden="true" />
          GPU · {slot}
        </span>
      )}
      <a
        className="strip-link"
        href={screenHref("servicos")}
        onClick={(event) => {
          event.preventDefault();
          onOpen();
        }}
      >
        Detalhes
      </a>
    </div>
  );
}

const LIMITE_HISTORICO = 1000;

/** Pagina os eventos persistidos da run até o fim ou até o limite. */
async function carregarHistorico(runId: string): Promise<StudioEvent[]> {
  const todos: StudioEvent[] = [];
  let antes: number | undefined;
  while (todos.length < LIMITE_HISTORICO) {
    const pagina = await listRunEvents(runId, antes);
    todos.push(...pagina.items);
    if (pagina.next_before_id == null || pagina.items.length === 0) break;
    antes = pagina.next_before_id;
  }
  return todos;
}

export function DashboardView({ state, loadArtifacts, fluxosApi, channelBase }: DashboardViewProps) {
  const focusRun = state.focusRun;
  const formRef = React.useRef<HTMLFormElement>(null);
  const [screen, navigate] = useScreen();
  const [focusFormPending, setFocusFormPending] = React.useState(false);
  const [dockOpen, setDockOpen] = useDockPreference();
  const [publishRunId, setPublishRunId] = React.useState<string | null>(null);
  // Chamada ao modelo aberta pelo dock; renderizada pelo detalhe da chamada.
  const [chamadaAberta, setChamadaAberta] = React.useState<{ runId: string; chamadaId: string } | null>(null);
  const canal = channelBase?.match(/^\/canais\/([^/]+)/)?.[1];
  const catalogo = useCatalogoCanal(canal ? decodeURIComponent(canal) : null);
  React.useEffect(() => {
    if (window.location.hash === "#/producao?novo=1") setFocusFormPending(true);
  }, []);
  const { selectRun } = state;
  const runDoLink = React.useRef(true);
  React.useEffect(() => {
    // O Board abre a execução criada pela aprovação com #/producao?run=<id>, uma vez.
    if (!runDoLink.current) return;
    runDoLink.current = false;
    const run = /[?&]run=([^&]+)/.exec(window.location.hash)?.[1];
    if (!run) return;
    // O Mapa de conteúdo abre a Publicação de um vídeo com #/publicacao?run=<id>.
    if (window.location.hash.startsWith("#/publicacao")) setPublishRunId(decodeURIComponent(run));
    else void selectRun(decodeURIComponent(run));
  }, [selectRun]);
  const services = state.services ?? {};
  const events = state.events ?? [];
  const queue = state.queue ?? [];
  const runs = state.runs ?? [];
  const loading = state.loading;
  const error = state.error;
  const connection = state.connection ?? "offline";

  const focusStatus = focusRun?.run?.status ?? "queued";
  // Mesmas regras de run-actions.tsx, que espelham o ControlPlane: retry_stage
  // só é aceito a partir de paused/failed/completed e resume a partir de
  // paused/failed/interrupted (fora disso a API responde 409
  // "transition_invalid"). Oferecer o que a API recusa faz o clique não
  // acontecer do ponto de vista do operador.
  const canPauseRun = ["preparing", "running", "validating"].includes(focusStatus);
  const checkpointEditorial = focusRun?.run.config_snapshot?.aguardando_editorial;
  const canResumeRun = ["paused", "failed", "interrupted"].includes(focusStatus) &&
    !checkpointEditorial;
  const canRetryRun = ["paused", "failed", "completed"].includes(focusStatus);
  const limiteRetry = checkpointEditorial === "propostas_editoriais" ? "pesquisa" :
    checkpointEditorial === "previa_abertura" ? "plano_midia" : "validacao";
  const etapasRetry = PIPELINE_STAGES.filter((etapa) =>
    STAGE_ORDER.indexOf(etapa.key) <= STAGE_ORDER.indexOf(limiteRetry));

  const activePipeline: { stage: StageName; status: ChipStatus; sub: string; items?: string }[] = [];
  if (focusRun) {
    for (const s of PIPELINE_STAGES) {
      const stageView = focusRun.stages?.[s.key];
      const status = pipelineChipStatus(
        s.key,
        stageView?.stage_run?.status,
        focusRun.current_stage ?? null,
      );
      const cur = stageView?.stage_run?.current_items;
      const tot = stageView?.stage_run?.total_items;
      const items = cur != null && tot != null && tot > 0 ? `${cur}/${tot}` : "";
      activePipeline.push({ stage: s.key, status, sub: s.sub, items });
    }
  }

  // O formulário só existe na tela de produção: vindo de outra tela, troca
  // primeiro e foca depois que ele montar.
  React.useEffect(() => {
    if (!focusFormPending || screen !== "producao") return;
    setFocusFormPending(false);
    focusNewVideoForm();
  }, [focusFormPending, screen]);

  function requestNewVideo() {
    if (screen === "producao") {
      focusNewVideoForm();
      return;
    }
    navigate("producao");
    setFocusFormPending(true);
  }

  function focusNewVideoForm() {
    const field =
      formRef.current?.querySelector<HTMLInputElement>("#tema") ??
      document.getElementById("tema");
    if (!field) return;
    const reduceMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    field.scrollIntoView?.({ behavior: reduceMotion ? "auto" : "smooth", block: "center" });
    field.focus();
  }

  function openRun(id: string) {
    void state.selectRun?.(id);
    navigate("producao");
  }

  const progressPct = progressPercent(focusRun?.progress ?? 0);
  const failureMessage = focusRun?.run?.failure_message;
  const failureCode = focusRun?.run?.failure_code;
  const showActions = focusStatus === "pausing" || canPauseRun || canResumeRun || canRetryRun;
  const listaPendencias = pendencias(runs);
  const decisaoPendente = focusStatus === "paused" && !!checkpointEditorial;

  async function abrirPendencia(id: string) {
    await state.selectRun?.(id);
    const reduceMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    document.getElementById("execucao-em-foco")?.scrollIntoView?.({
      behavior: reduceMotion ? "auto" : "smooth", block: "start",
    });
  }

  function publicar(id: string) {
    setPublishRunId(id);
    navigate("publicacao");
  }

  // Com uma decisão editorial pendente, o painel dela vem antes do progresso:
  // o worker não segue sem ela. Fora disso fica abaixo, como registro.
  const paineisDecisao = focusRun ? (
    <>
      <PautaExecucao key={focusRun.run.id + "-pauta"} run={focusRun}
        decidir={state.decidirConflitoPauta} />
      <EditorialReview key={focusRun.run.id + "-editorial"} run={focusRun}
        escolher={state.escolherProposta} decidir={state.decidirAbertura} />
    </>
  ) : null;

  const production = (
    <main className="main">
      <PageHeader
        screen="producao"
        title="Produção"
        description="Acompanhe a execução em foco e enfileire o próximo vídeo."
      />

      <ServicesStrip services={services} onOpen={() => navigate("servicos")} />

      <PendenciasPanel itens={listaPendencias} focoId={focusRun?.run?.id ?? null}
        abrir={(id) => void abrirPendencia(id)} />

      <div className="prod-grid">
        <div className="prod-primary">
          {focusRun ? (
            <>
              {decisaoPendente && (
                <div className="decisao-pendente" id="execucao-em-foco">
                  <p className="decisao-aviso">
                    <IconAlert size={15} />
                    <span><b>{focusRun.video?.tema || "Esta execução"}</b> está pausada esperando sua decisão.</span>
                  </p>
                  {paineisDecisao}
                </div>
              )}
              <section
                id={decisaoPendente ? undefined : "execucao-em-foco"}
                className={`panel active-run-card tone-${runTone(focusStatus)}`}
                data-stage={focusRun.current_stage ?? lastStageWithData(focusRun.stages) ?? undefined}
                aria-label="Execução em foco"
              >
                <ActiveRun
                  run={focusRun}
                  statusLabel={serviceStatusLabel(focusStatus)}
                  progressPercent={progressPct}
                  publicacao={publicacaoDe(focusRun, catalogo)}
                />

                <div
                  className="progress-bar"
                  role="progressbar"
                  aria-label="Progresso da execução"
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={progressPct}
                >
                  {/* O preenchimento é o espectro das etapas inteiro, recortado até o
                      progresso: a cor na ponta diz em que trecho do pipeline a run está. */}
                  <div
                    className="progress-bar-fill"
                    style={{ clipPath: `inset(0 ${100 - progressPct}% 0 0 round 999px)` }}
                  />
                </div>

                <ol className="pipeline" aria-label="Pipeline de etapas">
                  {activePipeline.map((p) => (
                    <PipelineStage
                      key={p.stage}
                      stage={p.stage}
                      status={p.status}
                      sub={p.sub}
                      num={PIPELINE_STAGES.findIndex((s) => s.key === p.stage) + 1}
                      items={p.items}
                    />
                  ))}
                </ol>

                {failureMessage && (
                  <div className="run-failure">
                    <b>A execução parou</b>
                    <p>{failureMessage}</p>
                    {failureCode && <code>{failureCode}</code>}
                  </div>
                )}

                {showActions && (
                  <div className="run-actions">
                    {focusStatus === "completed" && (
                      <button
                        className="btn btn-primary"
                        data-choice="publish"
                        type="button"
                        onClick={() => publicar(focusRun.run.id)}
                      >
                        <IconUpload size={14} />
                        Publicar
                      </button>
                    )}
                    {focusStatus === "pausing" && (
                      <span className="safe-note">
                        A pausa entra ao fim do bloco atual. Nenhum arquivo fica pela metade.
                      </span>
                    )}
                    {state.pause && canPauseRun && (
                      <button
                        className="btn"
                        data-choice="pause"
                        type="button"
                        onClick={() => state.pause()}
                        disabled={loading}
                      >
                        <IconPause size={14} />
                        Solicitar pausa
                      </button>
                    )}
                    {canResumeRun && state.resume && (
                      <button
                        className="btn btn-primary"
                        data-choice="resume"
                        type="button"
                        onClick={() => state.resume()}
                        disabled={loading}
                      >
                        <IconPlay size={14} />
                        Retomar
                      </button>
                    )}
                    {state.retry && canRetryRun && (
                      <select
                        className="select"
                        aria-label="Repetir etapa"
                        value=""
                        disabled={loading}
                        onChange={(e) => {
                          const val = e.target.value as StageName | "";
                          if (val) state.retry(val);
                        }}
                      >
                        <option value="">Repetir etapa…</option>
                        {etapasRetry.map((s) => (
                          <option key={s.key} value={s.key}>
                            {stageStatus(s.key)}
                          </option>
                        ))}
                      </select>
                    )}
                  </div>
                )}
              </section>

              {!decisaoPendente && paineisDecisao}
              <RunOutputs key={focusRun.run.id} run={focusRun} onOpenRun={openRun} onEditar={state.editar} />
            </>
          ) : (
            <section className="panel empty-hero" aria-label="Execução em foco">
              {state.selectedRunId ? (
                <p className="empty-state">
                  {error
                    ? "A execução selecionada não pôde ser carregada."
                    : "Abrindo execução selecionada…"}
                </p>
              ) : (
                <>
                  <h2>Nenhuma execução em andamento</h2>
                  <p>
                    Escreva um tema em <b>Novo vídeo</b>. O worker pesquisa o acervo, escreve o
                    roteiro, narra, gera as imagens e monta o vídeo; cada etapa aparece aqui.
                  </p>
                </>
              )}
            </section>
          )}
        </div>

        <div className="prod-side">
          <section className="panel" aria-labelledby="novo-video-title">
            <div className="panel-heading">
              <h3 id="novo-video-title" className="titled" data-screen="producao">
                <span className="title-icon" aria-hidden="true"><IconPlus size={14} /></span>
                Novo vídeo
              </h3>
            </div>
            <NewVideoForm
              ref={formRef}
              onSubmit={(input) => state.createVideo?.(input)}
              disabled={loading}
              fluxosApi={fluxosApi}
            />
          </section>

          <section className="panel queue-list-panel" aria-label="Fila de vídeos">
            <div className="panel-heading">
              <h3 className="titled" data-screen="fila">
                <span className="title-icon" aria-hidden="true"><IconQueue size={14} /></span>
                Fila
              </h3>
              <span>{queue.length} aguardando</span>
            </div>
            <Queue runs={queue} />
          </section>

          <section className="panel" aria-label="Runs recentes">
            <div className="panel-heading">
              <h3 className="titled" data-screen="runs">
                <span className="title-icon" aria-hidden="true"><IconHistory size={14} /></span>
                Recentes
              </h3>
              <a
                className="link"
                href={screenHref("runs")}
                onClick={(event) => {
                  event.preventDefault();
                  navigate("runs");
                }}
              >
                Ver todas
                <IconArrowRight size={13} />
              </a>
            </div>
            <RecentRuns runs={runs} selectedRunId={state.selectedRunId} onSelectRun={openRun} catalogo={catalogo} />
          </section>
        </div>
      </div>
    </main>
  );

  let content: React.ReactNode;
  switch (screen) {
    case "publicacao":
      content = (
        <Publication key={publishRunId ?? "auto"} runs={runs} loadArtifacts={loadArtifacts}
          initialRunId={publishRunId} catalogo={catalogo} />
      );
      break;
    case "fila":
      content = <QueueScreen queue={queue} onNewVideo={requestNewVideo} />;
      break;
    case "runs":
      content = (
        <RunsScreen runs={runs} selectedRunId={state.selectedRunId} onOpenRun={openRun} catalogo={catalogo} />
      );
      break;
    case "servicos":
      content = <ServicesScreen services={services} />;
      break;
    default:
      content = production;
  }

  const runLabels: Record<string, string> = {};
  for (const r of runs) {
    if (r.run?.id && r.video?.tema) runLabels[r.run.id] = r.video.tema;
  }

  return (
    <div className={dockOpen ? "app" : "app dock-closed"}>
      <Sidebar
        channelBase={channelBase}
        screen={screen}
        onNavigate={navigate}
        onNewRun={requestNewVideo}
        queueCount={queue.length}
        pendingCount={listaPendencias.length}
        activityOpen={dockOpen}
        onToggleActivity={() => setDockOpen(!dockOpen)}
        connection={connection}
      />
      <div className="main-col">
        {error != null && (
          // Fica no topo de toda tela: em larguras menores o painel de
          // atividade desce para o fim da página e o aviso sumiria de vista.
          <div className="app-alert" role="alert" aria-label="Falhas recentes">
            <IconAlert size={16} />
            <div className="app-alert-body">
              <b>{error.message || "Falha desconhecida"}</b>
              <p>Os dados na tela podem estar desatualizados. O que já foi produzido continua salvo.</p>
            </div>
            {state.refresh && (
              <button className="btn btn-sm" data-choice="retry-failed" type="button" onClick={() => void state.refresh()}>
                <IconRefresh size={14} />
                Recarregar
              </button>
            )}
          </div>
        )}
        {content}
      </div>
      {dockOpen && (
        <ActivityDock
          events={events}
          connection={connection}
          runLabels={runLabels}
          focusRunId={focusRun?.run?.id ?? null}
          onClose={() => setDockOpen(false)}
          onOpenChamada={(runId, chamadaId) => setChamadaAberta({ runId, chamadaId })}
          loadHistory={carregarHistorico}
        />
      )}
      {chamadaAberta && (
        <ChamadaDetalhe runId={chamadaAberta.runId} chamadaId={chamadaAberta.chamadaId} onClose={() => setChamadaAberta(null)} />
      )}
    </div>
  );
}

const CHAVE_ATIVIDADE = "forge:atividade-aberta";

/**
 * O registro de eventos fica recolhido por padrão: é diagnóstico, não tarefa.
 * A escolha do operador vale entre visitas. Lido depois de montar, para o
 * HTML do servidor e o primeiro render do cliente coincidirem.
 */
function useDockPreference(): [boolean, (aberto: boolean) => void] {
  const [aberto, setAberto] = React.useState(false);
  React.useEffect(() => {
    try {
      if (window.localStorage.getItem(CHAVE_ATIVIDADE) === "1") setAberto(true);
    } catch { /* Armazenamento opcional. */ }
  }, []);
  const mudar = React.useCallback((valor: boolean) => {
    setAberto(valor);
    try { window.localStorage.setItem(CHAVE_ATIVIDADE, valor ? "1" : "0"); } catch { /* Armazenamento opcional. */ }
  }, []);
  return [aberto, mudar];
}

function progressPercent(progress: number): number {
  return Math.round(Math.min(1, Math.max(0, progress)) * 100);
}

export function Dashboard(props: DashboardProps) {
  const shared = useSharedDashboard();
  if (shared) {
    return <DashboardView state={shared.state} fluxosApi={shared.api} channelBase={props.channelBase} />;
  }
  return <StandaloneDashboard {...props} />;
}

function StandaloneDashboard({ api, eventSource, channelBase }: DashboardProps) {
  const state = useDashboard(api ?? defaultApi, {
    EventSource: eventSource,
  });
  return <DashboardView state={state} fluxosApi={api ?? defaultApi} channelBase={channelBase} />;
}
