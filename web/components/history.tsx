import React from "react";
import { RunSummary } from "../lib/contracts";
import { formatDuration, shortId } from "../lib/format";
import { stageStatus } from "../lib/stage-map";
import type { VideoPublicado } from "../lib/midia-mapa";
import { DataCriado, DataPublicacao, DatasVideo, TagFormato, ehShort, formatoDaRun, publicacaoDe } from "./formato-video";
import { RunStatusBadge, runTone } from "./status-badge";

export interface HistoryProps {
  runs: RunSummary[];
  selectedRunId?: string | null;
  onSelectRun?: (runId: string) => void;
  /** Catálogo do canal por execução: data real de publicação no YouTube. */
  catalogo?: Map<string, VideoPublicado>;
}

function origemDe(r: RunSummary): string | null {
  const origem = r.run?.config_snapshot?.origem_tema;
  return ehShort(r.run) && typeof origem === "string" && origem ? origem : null;
}

function progressOf(r: RunSummary): number {
  return Math.round(Math.min(1, Math.max(0, r.progress ?? 0)) * 100);
}

/**
 * Duração da execução: fechada quando há `finished_at`, corrente enquanto a
 * run anda. Run parada sem `finished_at` (falha, pausa) não tem duração
 * confiável, e contar até agora inventaria um número que só cresce.
 */
function durationText(r: RunSummary): string {
  const started = r.run?.started_at;
  if (!started) return "—";
  if (r.run?.finished_at) return formatDuration(started, r.run.finished_at);
  return ["preparing", "running", "validating", "pausing"].includes(r.run?.status ?? "")
    ? formatDuration(started)
    : "—";
}

/** Tabela completa de execuções (tela Runs). */
export function History({ runs, selectedRunId, onSelectRun, catalogo }: HistoryProps) {
  if (!runs || runs.length === 0) {
    return (
      <div className="empty-inline">
        <p className="empty-state">Nenhuma execução registrada</p>
        <small>Cada vídeo enfileirado vira uma execução e fica registrado aqui.</small>
      </div>
    );
  }

  return (
    <div className="table-wrap">
      <table className="history-table" aria-label="Histórico de runs">
        <thead>
          <tr>
            <th scope="col">Vídeo</th>
            <th scope="col">Status</th>
            <th scope="col">Etapa</th>
            <th scope="col" className="num">Progresso</th>
            <th scope="col">Criado</th>
            <th scope="col">Publicação</th>
            <th scope="col" className="num">Duração</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((r) => {
            const id = r.run?.id;
            const selected = selectedRunId != null && selectedRunId === id;
            const pct = progressOf(r);
            const origem = origemDe(r);
            return (
              // A linha inteira abre a execução com o mouse; o botão da
              // primeira coluna é o caminho do teclado e do leitor de tela.
              <tr
                key={id ?? "—"}
                className={`history-row${selected ? " history-selected" : ""}`}
                onClick={(event) => {
                  if ((event.target as HTMLElement).closest("button")) return;
                  if (id) onSelectRun?.(id);
                }}
              >
                <td className="hist-name">
                  <button
                    className="history-select"
                    type="button"
                    aria-pressed={selected}
                    aria-label={`Abrir execução ${r.video?.tema || id || "desconhecida"}`}
                    onClick={() => id && onSelectRun?.(id)}
                  >
                    <span className="hist-cabeca">
                      <TagFormato formato={formatoDaRun(r.run)} />
                      <span className="hist-tema" title={r.video?.tema || undefined}>{r.video?.tema || "Sem tema"}</span>
                    </span>
                    <small className="hist-meta">
                      {origem && <span className="marca-short-origem">do vídeo: {origem}</span>}
                      <span className="mono" title={id}>{shortId(id)}</span>
                    </small>
                  </button>
                </td>
                <td><RunStatusBadge status={r.run?.status} /></td>
                <td>{r.current_stage ? stageStatus(r.current_stage) : "—"}</td>
                <td className="num">
                  <span className={`meter tone-${runTone(r.run?.status)}`} aria-hidden="true">
                    <span style={{ clipPath: `inset(0 ${100 - pct}% 0 0)` }} />
                  </span>
                  {r.progress ? `${pct}%` : "—"}
                </td>
                <td className="muted"><DataCriado criadoEm={r.run?.created_at} /></td>
                <td><DataPublicacao publicacao={r.run ? publicacaoDe(r, catalogo) : null} semPublicacao="—" /></td>
                <td className="num muted">{durationText(r)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** Lista curta das últimas execuções (tela Produção). */
export function RecentRuns({
  runs,
  selectedRunId,
  onSelectRun,
  limit = 5,
  catalogo,
}: HistoryProps & { limit?: number }) {
  const items = (runs ?? []).slice(0, limit);
  if (items.length === 0) {
    return (
      <div className="empty-inline">
        <p className="empty-state">Nenhuma execução recente</p>
      </div>
    );
  }
  return (
    <ul className="recent-list">
      {items.map((r) => {
        const id = r.run?.id;
        const selected = selectedRunId != null && selectedRunId === id;
        return (
          <li key={id ?? "—"}>
            <button
              type="button"
              className={`recent-item${selected ? " selected" : ""}`}
              aria-pressed={selected}
              onClick={() => id && onSelectRun?.(id)}
            >
              <span className="recent-cabeca">
                <TagFormato formato={formatoDaRun(r.run)} />
                <span className="recent-tema" title={r.video?.tema || undefined}>{r.video?.tema || "Sem tema"}</span>
              </span>
              <span className="recent-datas"><DatasVideo criadoEm={r.run?.created_at} publicacao={r.run ? publicacaoDe(r, catalogo) : null} /></span>
              <span className="recent-meta">
                <RunStatusBadge status={r.run?.status} />
                <span className="muted">{r.progress ? `${progressOf(r)}%` : ""}</span>
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
