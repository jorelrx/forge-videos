import React from "react";
import type { StudioEvent, StudioEventsState } from "../hooks/use-studio-events";
import { shortId } from "../lib/format";
import { IconClose } from "./icons";

const CONNECTION_TEXT: Record<StudioEventsState["connection"], string> = {
  connecting: "Conectando…",
  live: "Ao vivo",
  reconnecting: "Reconectando…",
  offline: "Desconectado",
};

type Scope = "foco" | "todas";
type Nivel = "tudo" | "problemas";

const NIVEIS_DE_PROBLEMA = new Set(["warn", "warning", "error"]);

/** Uma linha do registro: um evento, ou vários `item.planned` seguidos da mesma etapa. */
type Linha =
  | { tipo: "evento"; evento: StudioEvent }
  | { tipo: "planejados"; chave: string; eventos: StudioEvent[] };

/** Junta `item.planned` consecutivos do mesmo `stage_run_id`: dezenas de linhas iguais afogam o resto. */
function agrupar(events: StudioEvent[]): Linha[] {
  const linhas: Linha[] = [];
  for (const evento of events) {
    const ultima = linhas[linhas.length - 1];
    if (evento.kind !== "item.planned") {
      linhas.push({ tipo: "evento", evento });
    } else if (
      ultima?.tipo === "planejados" &&
      ultima.eventos[0].stage_run_id === evento.stage_run_id
    ) {
      ultima.eventos.push(evento);
    } else {
      linhas.push({ tipo: "planejados", chave: `p${evento.id}`, eventos: [evento] });
    }
  }
  // Um planejado sozinho continua sendo um evento comum.
  return linhas.map((l) =>
    l.tipo === "planejados" && l.eventos.length === 1
      ? { tipo: "evento" as const, evento: l.eventos[0] }
      : l,
  );
}

function levelClass(level: string): string {
  if (level === "error") return "log-err";
  if (level === "warn" || level === "warning") return "log-warn";
  if (level === "ok" || level === "success") return "log-ok";
  return "";
}

/** Hora local; eventos de outro dia levam a data junto, para não parecerem de agora. */
function eventTime(event: StudioEvent, today: string): string {
  const date = typeof event.created_at === "string" ? new Date(event.created_at) : null;
  if (!date || Number.isNaN(date.getTime())) return "—";
  const time = date.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  if (date.toDateString() === today) return time;
  return `${date.toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" })} ${time}`;
}

function PayloadList({ payload }: { payload: StudioEvent["payload"] }) {
  const entries = Object.entries(payload ?? {});
  if (entries.length === 0) return <p className="log-detail-empty">Sem detalhes.</p>;
  return (
    <dl className="log-payload">
      {entries.map(([key, value]) => (
        <React.Fragment key={key}>
          <dt>{key}</dt>
          <dd>
            {value !== null && typeof value === "object" ? (
              <pre>{JSON.stringify(value, null, 2)}</pre>
            ) : (
              String(value)
            )}
          </dd>
        </React.Fragment>
      ))}
    </dl>
  );
}

/**
 * Painel de atividade: o fluxo SSE do worker, de todas as execuções. Cada
 * linha diz de qual execução veio, e o filtro "Em foco" deixa só a que está
 * aberta na Produção. Rola sozinho para o fim enquanto o operador já estiver
 * no fim; se ele subiu para ler, a rolagem fica onde está. Cada linha expande
 * para o payload; em foco, o histórico persistido completa o que o SSE perdeu.
 */
export function ActivityDock({
  events,
  connection,
  runLabels = {},
  focusRunId = null,
  onClose,
  onOpenChamada,
  loadHistory,
}: {
  events: StudioEvent[];
  connection: StudioEventsState["connection"];
  /** run_id → tema, para identificar a origem de cada evento. */
  runLabels?: Record<string, string>;
  focusRunId?: string | null;
  onClose?: () => void;
  onOpenChamada?: (runId: string, chamadaId: string) => void;
  /** Eventos persistidos da run, para completar o que o SSE não trouxe. */
  loadHistory?: (runId: string) => Promise<StudioEvent[]>;
}) {
  const logRef = React.useRef<HTMLDivElement>(null);
  const stickToEnd = React.useRef(true);
  const [scope, setScope] = React.useState<Scope>("todas");
  const [etapa, setEtapa] = React.useState("");
  const [nivel, setNivel] = React.useState<Nivel>("tudo");
  const [abertas, setAbertas] = React.useState<ReadonlySet<string>>(new Set());
  const [historico, setHistorico] = React.useState<Record<string, StudioEvent[]>>({});
  const requested = React.useRef<Set<string>>(new Set());
  const effectiveScope: Scope = focusRunId ? scope : "todas";

  React.useEffect(() => {
    if (effectiveScope !== "foco" || !focusRunId || !loadHistory) return;
    if (requested.current.has(focusRunId)) return;
    requested.current.add(focusRunId);
    loadHistory(focusRunId)
      .then((items) => setHistorico((h) => ({ ...h, [focusRunId]: items })))
      .catch(() => {
        // Sem histórico o painel segue só com o que chegou ao vivo.
      });
  }, [effectiveScope, focusRunId, loadHistory]);

  const merged = React.useMemo(() => {
    const extra = Object.values(historico).flat();
    if (extra.length === 0) return events;
    const byId = new Map<number, StudioEvent>();
    for (const e of [...extra, ...events]) byId.set(e.id, e);
    return [...byId.values()].sort((a, b) => a.id - b.id);
  }, [events, historico]);

  const scoped =
    effectiveScope === "foco" ? merged.filter((e) => e.run_id === focusRunId) : merged;
  const etapas = [...new Set(scoped.map((e) => e.stage).filter((v): v is string => !!v))];
  // Etapa que saiu do escopo (trocou de foco) não filtra em silêncio.
  const etapaEfetiva = etapas.includes(etapa) ? etapa : "";
  const filtered = scoped.filter(
    (e) =>
      (!etapaEfetiva || e.stage === etapaEfetiva) && (nivel === "tudo" || NIVEIS_DE_PROBLEMA.has(e.level)),
  );
  // Agrupa antes de cortar: um grupo de itens planejados vale uma linha.
  const linhas = agrupar(filtered).slice(-120);
  const today = new Date().toDateString();

  const alternar = (chave: string) =>
    setAbertas((atual) => {
      const next = new Set(atual);
      if (next.has(chave)) next.delete(chave);
      else next.add(chave);
      return next;
    });

  React.useEffect(() => {
    const el = logRef.current;
    if (el && stickToEnd.current) el.scrollTop = el.scrollHeight;
  }, [linhas.length, effectiveScope]);

  return (
    <aside className="dock" id="painel-atividade" aria-label="Atividade">
      <header className="dock-head">
        <h2>Atividade</h2>
        <span className={`conn-pill conn-${connection}`}>
          <span className="conn-dot" aria-hidden="true" />
          {CONNECTION_TEXT[connection]}
        </span>
        {onClose && (
          <button type="button" className="btn btn-icon" onClick={onClose} aria-label="Fechar atividade">
            <IconClose size={15} />
          </button>
        )}
      </header>

      {focusRunId && (
        <div className="segmented segmented-full" role="group" aria-label="Origem dos eventos">
          <button type="button" aria-pressed={effectiveScope === "todas"} onClick={() => setScope("todas")}>
            Todas as execuções
          </button>
          <button type="button" aria-pressed={effectiveScope === "foco"} onClick={() => setScope("foco")}>
            Em foco
          </button>
        </div>
      )}

      <div className="log-filters">
        <label>
          Etapa
          <select value={etapaEfetiva} onChange={(event) => setEtapa(event.target.value)}>
            <option value="">Todas</option>
            {etapas.map((nome) => (
              <option key={nome} value={nome}>
                {nome}
              </option>
            ))}
          </select>
        </label>
        <label>
          Nível
          <select value={nivel} onChange={(event) => setNivel(event.target.value as Nivel)}>
            <option value="tudo">Tudo</option>
            <option value="problemas">Avisos e erros</option>
          </select>
        </label>
      </div>

      <div
        ref={logRef}
        className="log-view"
        role="log"
        aria-label="Registros ao vivo"
        // Região rolável: precisa de foco pelo teclado para rolar sem mouse.
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        onScroll={(event) => {
          const el = event.currentTarget;
          stickToEnd.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
        }}
      >
        {linhas.length === 0 ? (
          <p className="log-empty">
            {scoped.length > 0
              ? "Nenhum evento corresponde aos filtros."
              : effectiveScope === "foco"
                ? "Nenhum evento desta execução desde que o painel abriu."
                : "Nenhum evento ainda. O progresso de pesquisa, áudio, imagens e montagem aparece aqui enquanto o worker trabalha."}
          </p>
        ) : (
          linhas.map((linha) => {
            if (linha.tipo === "planejados") {
              const aberta = abertas.has(linha.chave);
              return (
                <div key={linha.chave} className="log-row">
                  <button
                    type="button"
                    className="log-line log-line-btn"
                    aria-expanded={aberta}
                    onClick={() => alternar(linha.chave)}
                  >
                    <time className="log-time">{eventTime(linha.eventos[0], today)}</time>
                    <span className="log-kind">item.planned</span>
                    <span className="log-msg">{linha.eventos.length} itens planejados</span>
                  </button>
                  {aberta && (
                    <ul className="log-detail log-planned">
                      {linha.eventos.map((p) => (
                        <li key={p.id}>{p.message || "—"}</li>
                      ))}
                    </ul>
                  )}
                </div>
              );
            }
            const e = linha.evento;
            const chave = `e${e.id}`;
            const aberta = abertas.has(chave);
            const origin = e.run_id ? runLabels[e.run_id] ?? shortId(e.run_id) : null;
            const chamadaId = e.kind === "llm.call" ? e.payload?.chamada_id : null;
            const previa = typeof e.payload?.previa === "string" ? e.payload.previa : null;
            return (
              <div key={e.id} className="log-row">
                <button
                  type="button"
                  className={`log-line log-line-btn ${levelClass(e.level)}`}
                  aria-expanded={aberta}
                  onClick={() => alternar(chave)}
                >
                  <time className="log-time">{eventTime(e, today)}</time>
                  <span className="log-kind">
                    {effectiveScope === "todas" && origin ? <span className="log-origin">{origin}</span> : null}
                    {e.stage ? <span className="log-stage">{e.stage}</span> : null}
                    {e.kind}
                  </span>
                  <span className="log-msg">{e.message || "—"}</span>
                </button>
                {aberta && (
                  <div className="log-detail">
                    {previa && <p className="log-previa">{previa}</p>}
                    {typeof chamadaId === "string" && e.run_id && onOpenChamada && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => onOpenChamada(e.run_id as string, chamadaId)}
                      >
                        Ver chamada
                      </button>
                    )}
                    <PayloadList payload={e.payload} />
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
}
