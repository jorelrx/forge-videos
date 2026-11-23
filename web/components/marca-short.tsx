import React from "react";

/** Run do formato Short? Run antiga ou longa não grava `formato` no snapshot. */
export function ehShort(run?: { config_snapshot?: Record<string, unknown> | null } | null): boolean {
  return run?.config_snapshot?.formato === "short";
}

export function MarcaShort({ run }: { run?: { config_snapshot?: Record<string, unknown> | null } | null }) {
  if (!ehShort(run)) return null;
  const origem = run?.config_snapshot?.origem_tema;
  return (
    <>
      <span className="badge badge-neutral marca-short">Short</span>
      {typeof origem === "string" && origem && <small className="marca-short-origem"> do vídeo: {origem}</small>}
    </>
  );
}
