import React, { useEffect, useRef, useState } from "react";
import { screenHref, type Screen } from "../hooks/use-screen";
import { IconActivity, IconChart, IconHistory, IconFluxos, IconIdea, IconMap, IconMente, IconPlus } from "./icons";
import { SCREEN_META } from "./screen-meta";
import { useSharedDashboard } from "./dashboard-provider";
import { pendencias } from "../lib/pendencias";
import type { StudioEventsState } from "../hooks/use-studio-events";
import Link from "next/link";

const CONNECTION_TEXT: Record<StudioEventsState["connection"], string> = {
  connecting: "Conectando",
  live: "Ao vivo",
  reconnecting: "Reconectando",
  offline: "Desconectado",
};

/**
 * Grupos do menu na ordem do trabalho de um episódio: planejar, produzir,
 * publicar, acompanhar. Serviços fica no rodapé: é diagnóstico, não etapa.
 */
const GRUPOS: { titulo: string; telas: Screen[] }[] = [
  { titulo: "Produzir", telas: ["producao", "fila", "runs"] },
  { titulo: "Publicar", telas: ["publicacao"] },
];

function meta(screen: Screen) {
  return SCREEN_META.find((item) => item.screen === screen)!;
}

export function Sidebar({
  screen,
  onNavigate,
  onNewRun,
  queueCount,
  pendingCount,
  channelBase,
  boardAtivo = false,
  mapaAtivo = false,
  menteAtivo = false,
  linhaDoTempoAtiva = false,
  fluxosAtivo = false,
  activityOpen,
  onToggleActivity,
  connection,
}: {
  screen?: Screen;
  onNavigate?: (screen: Screen) => void;
  onNewRun?: () => void;
  queueCount?: number;
  pendingCount?: number;
  channelBase?: string;
  boardAtivo?: boolean;
  mapaAtivo?: boolean;
  menteAtivo?: boolean;
  linhaDoTempoAtiva?: boolean;
  fluxosAtivo?: boolean;
  /** Só a produção tem o painel de atividade; fora dela o botão não aparece. */
  activityOpen?: boolean;
  onToggleActivity?: () => void;
  connection?: StudioEventsState["connection"];
}) {
  const [open, setOpen] = useState(false);
  const menu = useRef<HTMLButtonElement>(null);
  const nav = useRef<HTMLElement>(null);
  const production = channelBase ? channelBase + "/producao" : "";
  // Fora da produção (insights, Próximo vídeo) os números vêm do estado compartilhado do canal.
  const shared = useSharedDashboard();
  const fila = queueCount ?? shared?.state.queue?.length ?? 0;
  const pendentes = pendingCount ?? (shared ? pendencias(shared.state.runs ?? []).length : 0);
  const insightsAtivo = !!channelBase && !screen && !boardAtivo && !mapaAtivo && !menteAtivo && !linhaDoTempoAtiva && !fluxosAtivo;

  useEffect(() => {
    if (!open) return;
    nav.current?.querySelector("a")?.focus();
    function fechar(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
        menu.current?.focus();
      }
    }
    document.addEventListener("keydown", fechar);
    return () => document.removeEventListener("keydown", fechar);
  }, [open]);

  function telaLink(target: Screen) {
    const { label, Icon } = meta(target);
    const active = target === screen;
    const contador =
      target === "producao" && pendentes > 0 ? (
        <span className="nav-count tone-warn" aria-label={`${pendentes} ${pendentes === 1 ? "pendência" : "pendências"}`}>
          {pendentes}
        </span>
      ) : target === "fila" && fila > 0 ? (
        <span className="nav-count" aria-label={`${fila} na fila`}>{fila}</span>
      ) : null;
    return (
      <Link
        key={target}
        href={onNavigate ? screenHref(target) : production + screenHref(target)}
        className={`nav-item${active ? " active" : ""}`}
        data-screen={target}
        aria-current={active ? "page" : undefined}
        title={label}
        onClick={(event) => {
          if (onNavigate && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
            event.preventDefault();
            onNavigate(target);
          }
          if (open) {
            setOpen(false);
            menu.current?.focus();
          }
        }}
      >
        <Icon size={17} />
        <span className="nav-label">{label}</span>
        {contador}
      </Link>
    );
  }

  return (
    <aside className="sidebar" aria-label="Navegação">
      <div className="brand">
        <span className="brand-mark" aria-hidden="true">
          <svg viewBox="0 0 20 20" width="15" height="15">
            <path d="M5 3h11v3H8.5v3H14v3H8.5v5H5z" fill="currentColor" />
          </svg>
        </span>
        <span className="brand-name">Forge Studio</span>
      </div>

      {channelBase && <button className="btn studio-menu" type="button" ref={menu}
        aria-expanded={open} aria-controls="studio-navigation" onClick={() => setOpen(!open)}>Menu</button>}
      {onNewRun ? (
        <button className="new-run-btn" data-choice="new-run" type="button" onClick={onNewRun}>
          <IconPlus size={16} />
          <span>Novo vídeo</span>
        </button>
      ) : channelBase && (
        <Link className="new-run-btn" href={production + "#/producao?novo=1"}>
          <IconPlus size={16} />
          <span>Novo vídeo</span>
        </Link>
      )}

      <nav ref={nav} id="studio-navigation" className={`nav${open ? " nav-open" : ""}`}
        aria-label={channelBase ? "Canal" : "Telas"}>
        {channelBase && (
          <div className="nav-group" role="group" aria-labelledby="nav-grupo-planejar">
            <span className="nav-group-title" id="nav-grupo-planejar">Planejar</span>
            <Link href={channelBase + "/mente"} className={`nav-item${menteAtivo ? " active" : ""}`}
              onClick={() => setOpen(false)} data-screen="mente" aria-current={menteAtivo ? "page" : undefined} title="Mente do canal">
              <IconMente size={17} /><span className="nav-label">Mente</span>
            </Link>
            <Link href={channelBase + "/proximo-video"} className={`nav-item${boardAtivo ? " active" : ""}`}
              onClick={() => setOpen(false)} data-screen="board" aria-current={boardAtivo ? "page" : undefined} title="Próximo vídeo">
              <IconIdea size={17} /><span className="nav-label">Próximo vídeo</span>
            </Link>
          </div>
        )}
        {GRUPOS.map((grupo) => {
          const id = "nav-grupo-" + grupo.titulo.toLowerCase();
          return (
            <div key={grupo.titulo} className="nav-group" role="group" aria-labelledby={id}>
              <span className="nav-group-title" id={id}>{grupo.titulo}</span>
              {grupo.telas.map(telaLink)}
            </div>
          );
        })}
        {channelBase && (
          <div className="nav-group" role="group" aria-labelledby="nav-grupo-acompanhar">
            <span className="nav-group-title" id="nav-grupo-acompanhar">Acompanhar</span>
            <Link href={channelBase} className={`nav-item${insightsAtivo ? " active" : ""}`}
              onClick={() => setOpen(false)} data-screen="insights" aria-current={insightsAtivo ? "page" : undefined} title="Vídeos e insights">
              <IconChart size={17} /><span className="nav-label">Vídeos e insights</span>
            </Link>
            <Link href={channelBase + "/fluxos"} className={`nav-item${fluxosAtivo ? " active" : ""}`}
              onClick={() => setOpen(false)} data-screen="fluxos" aria-current={fluxosAtivo ? "page" : undefined} title="Fluxos">
              <IconFluxos size={17} /><span className="nav-label">Fluxos</span>
            </Link>
            <Link href={channelBase + "/linha-do-tempo"} className={`nav-item${linhaDoTempoAtiva ? " active" : ""}`}
              onClick={() => setOpen(false)} data-screen="linha-do-tempo" aria-current={linhaDoTempoAtiva ? "page" : undefined} title="Linha do tempo">
              <IconHistory size={17} /><span className="nav-label">Linha do tempo</span>
            </Link>
            <Link href={channelBase + "/mapa"} className={`nav-item${mapaAtivo ? " active" : ""}`}
              onClick={() => setOpen(false)} data-screen="mapa" aria-current={mapaAtivo ? "page" : undefined} title="Mapa de conteúdo">
              <IconMap size={17} /><span className="nav-label">Mapa de conteúdo</span>
            </Link>
          </div>
        )}
        <div className="nav-foot">
          {telaLink("servicos")}
          {onToggleActivity && (
            <button type="button" className={`nav-item nav-activity conn-${connection ?? "offline"}`}
              aria-pressed={!!activityOpen} aria-controls="painel-atividade" onClick={onToggleActivity}
              title="Registro de eventos do worker">
              <IconActivity size={17} />
              <span className="nav-label">Atividade</span>
              <span className="nav-conn">
                <span className="conn-dot" aria-hidden="true" />
                <span className="nav-conn-text">{CONNECTION_TEXT[connection ?? "offline"]}</span>
              </span>
            </button>
          )}
        </div>
      </nav>
    </aside>
  );
}
