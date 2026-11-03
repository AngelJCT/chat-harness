// Every count is shown with its exactness, as the API types it; a value that was not stored is not a zero.

import { render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DiagnosticsPanel } from "../components/DiagnosticsPanel";
import bindings from "../fixtures/bindings.json";
import diagnostics from "../fixtures/diagnostics.json";
import diagnosticsLocal from "../fixtures/diagnostics_local.json";
import type { Binding, Count, TurnEvent } from "../types";
import { mockFetch } from "./mock";

const allBindings = bindings.bindings as Binding[];

function counts(): HTMLElement[] {
  return [...document.querySelectorAll<HTMLElement>(".count")];
}

async function renderDiagnostics(fixture: unknown) {
  mockFetch({ "GET /api/turns/*/diagnostics": fixture });
  render(<DiagnosticsPanel turnId="turn_x" bindings={allBindings} liveTurn={null} liveUsage={null} open onToggle={() => {}} reloadKey={0} />);
  await screen.findByText(/Limits frozen for this turn/);
}

describe("counts in the diagnostics panel", () => {
  it("shows every stored count with its method and exactness, from the API's label", async () => {
    await renderDiagnostics(diagnostics);
    const stored = diagnostics.attempts.flatMap((a) => [a.admitted_input, a.input, a.output]).filter((c) => c !== null) as Count[];
    expect(stored.length).toBeGreaterThan(0);
    for (const count of stored) {
      const shown = counts().filter((el) => el.textContent === count.label);
      expect(shown.length).toBeGreaterThan(0);
      for (const el of shown) expect(el.dataset.exactness).toBe(count.exactness);
    }
    for (const el of counts()) {
      if (el.classList.contains("missing")) continue;
      if (el.dataset.exactness === undefined) continue; // a limit or a server counter, labeled as such
      expect(el.textContent).toContain(el.dataset.exactness!);
    }
  });

  it("never shows an estimate without the word estimate", async () => {
    await renderDiagnostics(diagnostics);
    const estimates = counts().filter((el) => el.dataset.exactness === "estimate");
    expect(estimates.length).toBeGreaterThan(0);
    for (const el of estimates) expect(el.textContent).toMatch(/estimate/);
  });

  it("shows a count the store does not have as not recorded, never as 0", async () => {
    await renderDiagnostics(diagnostics);
    const [failed] = screen.getAllByRole("row").filter((r) => within(r).queryByText(/^failed/));
    expect(diagnostics.attempts[0].input).toBeNull();
    expect(within(failed).getAllByText("not recorded").length).toBeGreaterThanOrEqual(2);
    expect(within(failed).queryByText(/^0$/)).toBeNull();
  });

  it("labels llama-server's own counters as server-reported", async () => {
    await renderDiagnostics(diagnosticsLocal);
    expect(screen.getByText(/as llama-server reported them\)/)).toBeTruthy();
    expect(screen.getByText(/Time to first token is not recorded/)).toBeTruthy();
  });

  it("shows the live turn's admitted input with its exactness, and a missing usage as not recorded", async () => {
    mockFetch({});
    const live = {
      binding: "local", attempt: 1, max_attempts: 2, context: "context 4 (llama_server_tokenize, estimate) of 4000 input allowance",
      input: { value: 4, method: "llama_server_tokenize", exactness: "estimate", label: "4 (llama_server_tokenize, estimate)" },
    } as TurnEvent;
    render(<DiagnosticsPanel turnId={null} bindings={allBindings} liveTurn={live} liveUsage={null} open onToggle={() => {}} reloadKey={0} />);
    await waitFor(() => expect(screen.getByText("4 (llama_server_tokenize, estimate)").dataset.exactness).toBe("estimate"));
    expect(screen.getAllByText("not recorded")).toHaveLength(2);
  });
});
