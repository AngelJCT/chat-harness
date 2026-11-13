// Additions of 2026-11-12: the stages before the model is called (T17c) and the Settings tab (T31).

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { parseEvents, stream } from "../api";
import { SettingsChips } from "../components/Chrome";
import { liveStage, stageText, type Live } from "../components/Log";
import { SettingsPanel } from "../components/SettingsPanel";
import completed from "../fixtures/stream_completed.json";
import type { HarnessSettings, StreamEvent, TurnEvent } from "../types";
import { events, json, mockFetch } from "./mock";

afterEach(() => vi.unstubAllGlobals());

const base: Live = { conversationId: "c", userText: "q", turn: null, text: "", usage: null, end: null, errors: [] };

describe("the stages before the model is called", () => {
  it("are in the recorded stream of a searched turn, before its turn event", () => {
    const kinds = parseEvents(completed.sse).events.map((e) => e.event);
    const turn = kinds.indexOf("turn");
    expect(turn).toBeGreaterThan(0);
    expect(kinds.slice(0, turn).every((k) => k === "stage")).toBe(true);
  });

  it("read as what the server named", () => {
    expect(stageText({ stage: "searching", host: "search.example" })).toBe("searching on search.example");
    expect(stageText({ stage: "reading", pages: 1 })).toBe("reading 1 page");
    expect(stageText({ stage: "reading", pages: 4 })).toBe("reading 4 pages");
    expect(stageText({ stage: "library" })).toBe("reading the local library");
    expect(stageText({ stage: "waiting" })).toBe("waiting for the model: another answer is running");
    expect(stageText({ stage: "fitting" })).toBe("fitting the sources to the context");
    expect(stageText({ stage: "something_new" })).toBe("something_new");
  });

  it("replace the general preparing line until the turn event arrives", () => {
    expect(liveStage({ ...base, stage: { stage: "reading", pages: 3 } })).toBe("reading 3 pages");
    const turn = { answered_by: null } as unknown as TurnEvent;
    expect(liveStage({ ...base, turn, stage: null })).toBe("waiting for the model's first text");
  });

  it("a refusal after the first stage returns as the error an HTTP refusal would be", async () => {
    const error = { code: "context_refused", message: "fixture refusal" };
    mockFetch({ "POST /api/x": () => events(
      'event: stage\ndata: {"stage":"searching","host":"search.example"}\n\n' +
      `event: refused\ndata: ${JSON.stringify({ status: 422, error })}\n\n`) });
    const seen: StreamEvent[] = [];
    const result = await stream("/api/x", {}, (e) => seen.push(e));
    expect(result).toEqual({ ok: false, status: 422, error });
    expect(seen.map((e) => e.event)).toEqual(["stage"]);
  });
});

const settings: HarnessSettings = {
  web: { online: true, library: null, coverage_trigger: "no_passages", corroboration: "off", query_form: "message",
    selection: "bm25", min_passage_words: 0, entity_check: false, pronoun_subject: false, release_model: false },
  computed: [], context: { history_window: "fit", history_step: 4, history_digest: false }, changed: [],
};

describe("the Settings tab", () => {
  it("sends one change and shows what the server answered", async () => {
    const after = { ...settings, web: { ...settings.web!, corroboration: "check" }, changed: ["web.corroboration"] };
    const calls = mockFetch({ "PATCH /api/settings": after });
    const onChanged = vi.fn();
    render(<SettingsPanel settings={settings} busy={false} onChanged={onChanged} />);
    fireEvent.change(screen.getByLabelText("Independent sources"), { target: { value: "check" } });
    await waitFor(() => expect(onChanged).toHaveBeenCalledWith(after));
    expect(calls).toEqual([{ method: "PATCH", url: "/api/settings", body: { web: { corroboration: "check" } } }]);
  });

  it("marks a changed value and says the config file is not written", () => {
    render(<SettingsPanel settings={{ ...settings, changed: ["web.enabled"], web: { ...settings.web!, online: false } }}
      busy={false} onChanged={() => {}} />);
    expect(screen.getAllByText("changed for this run")).toHaveLength(1);
    expect(screen.getByText(/the config file is not written/)).toBeTruthy();
    expect((screen.getByLabelText("Online") as HTMLInputElement).checked).toBe(false);
  });

  it("sends computed kinds as the whole list, and context switches by name", async () => {
    const calls = mockFetch({ "PATCH /api/settings": settings });
    render(<SettingsPanel settings={{ ...settings, computed: ["dates"] }} busy={false} onChanged={() => {}} />);
    fireEvent.click(screen.getByLabelText("Computed: arithmetic"));
    fireEvent.change(screen.getByLabelText("History window"), { target: { value: "stepped" } });
    await waitFor(() => expect(calls).toHaveLength(2));
    expect(calls.map((c) => c.body)).toEqual([{ computed: ["dates", "arithmetic"] }, { context: { history_window: "stepped" } }]);
  });

  it("shows the server's refusal and changes nothing itself", async () => {
    mockFetch({ "PATCH /api/settings": () => json({ error: { code: "busy", message: "an answer is in progress; change settings when it has ended" } }, 409) });
    const onChanged = vi.fn();
    render(<SettingsPanel settings={settings} busy={false} onChanged={onChanged} />);
    fireEvent.click(screen.getByLabelText("Pronoun follow-ups"));
    expect(await screen.findByText(/an answer is in progress/)).toBeTruthy();
    expect(onChanged).not.toHaveBeenCalled();
    expect((screen.getByLabelText("Pronoun follow-ups") as HTMLInputElement).checked).toBe(false);
  });

  it("is disabled while an answer is in progress, and without a web section offers the rest", () => {
    const { rerender } = render(<SettingsPanel settings={settings} busy onChanged={() => {}} />);
    expect((screen.getByLabelText("Online") as HTMLInputElement).disabled).toBe(true);
    rerender(<SettingsPanel settings={{ ...settings, web: null }} busy={false} onChanged={() => {}} />);
    expect(screen.queryByLabelText("Online")).toBeNull();
    expect(screen.getByText(/no \[web\] section/)).toBeTruthy();
    expect((screen.getByLabelText("List earlier messages") as HTMLInputElement).disabled).toBe(false);
  });

  it("a chip counts the values changed for this run", () => {
    const { container } = render(<SettingsChips settings={{ ...settings, changed: ["web.corroboration", "computed"] }} />);
    expect(container.textContent).toContain("2 settings changed for this run");
  });
});
