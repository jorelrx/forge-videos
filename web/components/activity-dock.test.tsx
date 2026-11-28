import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ActivityDock } from "./activity-dock";
import type { StudioEvent } from "../lib/contracts";

function ev(id: number, over: Partial<StudioEvent> = {}): StudioEvent {
  return {
    id,
    run_id: "r1",
    stage_run_id: null,
    work_item_id: null,
    kind: "stage.started",
    level: "info",
    message: `msg ${id}`,
    payload: {},
    created_at: "2026-09-14T14:48:41Z",
    ...over,
  };
}

describe("ActivityDock detalhado", () => {
  it("expande linha e mostra payload", () => {
    render(<ActivityDock events={[ev(1, { payload: { query: "q" } })]} connection="live" />);
    const row = screen.getByRole("button", { name: /msg 1/ });
    expect(row.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(row);
    expect(row.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByText("query")).not.toBeNull();
    expect(screen.getByText("q")).not.toBeNull();
  });

  it("llm.call abre chamada", () => {
    const onOpenChamada = vi.fn();
    render(
      <ActivityDock
        events={[ev(1, { kind: "llm.call", payload: { chamada_id: "003", previa: "Você já..." } })]}
        connection="live"
        onOpenChamada={onOpenChamada}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: /msg 1/ }));
    expect(screen.getAllByText("Você já...").length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "Ver chamada" }));
    expect(onOpenChamada).toHaveBeenCalledWith("r1", "003");
  });

  it("filtra por nível", () => {
    render(<ActivityDock events={[ev(1), ev(2, { level: "error" })]} connection="live" />);
    fireEvent.change(screen.getByLabelText("Nível"), { target: { value: "problemas" } });
    expect(screen.queryByText("msg 1")).toBeNull();
    expect(screen.getByText("msg 2")).not.toBeNull();
  });

  it("filtra por etapa", () => {
    render(
      <ActivityDock
        events={[ev(1, { stage: "roteiro" }), ev(2, { stage: "audio" })]}
        connection="live"
      />,
    );
    fireEvent.change(screen.getByLabelText("Etapa"), { target: { value: "roteiro" } });
    expect(screen.getByText("msg 1")).not.toBeNull();
    expect(screen.queryByText("msg 2")).toBeNull();
  });

  it("agrupa item.planned", () => {
    const events = [1, 2, 3, 4, 5].map((i) =>
      ev(i, { kind: "item.planned", stage_run_id: "s1", message: `item ${i}` }),
    );
    render(<ActivityDock events={events} connection="live" />);
    expect(screen.getByText("5 itens planejados")).not.toBeNull();
    expect(screen.queryByText("item 1")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /5 itens planejados/ }));
    expect(screen.getByText("item 1")).not.toBeNull();
  });

  it("completa histórico em foco", async () => {
    const loadHistory = vi.fn().mockResolvedValue([ev(1, { message: "antigo" })]);
    render(
      <ActivityDock events={[ev(2)]} connection="live" focusRunId="r1" loadHistory={loadHistory} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Em foco" }));
    await waitFor(() => expect(screen.getByText("antigo")).not.toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "Todas as execuções" }));
    fireEvent.click(screen.getByRole("button", { name: "Em foco" }));
    expect(loadHistory).toHaveBeenCalledTimes(1);
    expect(loadHistory).toHaveBeenCalledWith("r1");
  });

  it("agrupa antes de cortar: 130 planejados não expulsam as linhas anteriores", () => {
    const antes = [ev(1), ev(2), ev(3)];
    const planejados = Array.from({ length: 130 }, (_, i) =>
      ev(10 + i, { kind: "item.planned", stage_run_id: "sr1", message: `item ${i}` }),
    );
    render(<ActivityDock events={[...antes, ...planejados]} connection="live" />);
    expect(screen.getByText("msg 1")).not.toBeNull();
    expect(screen.getByText("130 itens planejados")).not.toBeNull();
  });

  it("etapa fora do escopo não filtra e filtros vazios têm mensagem própria", () => {
    const eventos = [ev(1, { run_id: "r1", stage: "roteiro" }), ev(2, { run_id: "r2", stage: "audio" })];
    const { rerender } = render(<ActivityDock events={eventos} connection="live" focusRunId="r2" />);
    fireEvent.click(screen.getByRole("button", { name: "Em foco" }));
    fireEvent.change(screen.getByLabelText("Etapa"), { target: { value: "audio" } });
    rerender(<ActivityDock events={eventos} connection="live" focusRunId="r1" />);
    expect((screen.getByLabelText("Etapa") as HTMLSelectElement).value).toBe("");
    expect(screen.getByText("msg 1")).not.toBeNull();

    fireEvent.change(screen.getByLabelText("Nível"), { target: { value: "problemas" } });
    expect(screen.getByText("Nenhum evento corresponde aos filtros.")).not.toBeNull();
  });
});
