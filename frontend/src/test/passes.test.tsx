// Coverage for the three UI/UX & visual design passes:
// Pass 1: Reading Inspector vs Runtime Sheet split, Editorial Frontispiece empty sheet, segmented Web switch & colophon, inline Turn Retry
// Pass 2: Bidirectional Proof/Source folio highlighting, Context Budget Waterfall & Prompt Cache Reuse bars, Live Research Ledger, Palette index
// Pass 3: Paper / Night / System theme switcher, keyboard-first reading navigation (j/k, p, i, [/]), 1.5px vector primitives

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { TurnDiagnostics } from "../components/Diagnostics";
import { IS_MAC, Log, ResearchLedger } from "../components/Log";
import bindings from "../fixtures/bindings.json";
import candidates from "../fixtures/candidates.json";
import garden from "../fixtures/conversation.json";
import conversations from "../fixtures/conversations.json";
import diagnostics from "../fixtures/diagnostics.json";
import diagnosticsLocal from "../fixtures/diagnostics_local.json";
import listedModels from "../fixtures/local_models.json";
import maintenance from "../fixtures/maintenance.json";
import memory from "../fixtures/memory.json";
import memoryPinned from "../fixtures/memory_pinned.json";
import pinsFixture from "../fixtures/pins.json";
import sources from "../fixtures/sources.json";
import { EDITION_KEY, THEME_KEY } from "../theme";
import { watched, type Mark } from "../trace";
import type { Binding, Conversation, HarnessSettings } from "../types";
import { json, mockFetch, type Route } from "./mock";

const allBindings = bindings.bindings as Binding[];

const settingsFixture: HarnessSettings = {
  web: {
    online: true,
    library: { roots: ["library"], indexed: true, built_at: "2026-11-12T10:00:00+00:00", files: 4, passages: 82,
      file_code: "flat", file_code_wanted: "flat" },
    coverage_trigger: "no_passages", corroboration: "check", query_form: "message",
    selection: "bm25", min_passage_words: 0, entity_check: false, pronoun_subject: false, release_model: false, library_cue: "factual", unread_page: "snippet", fresh_pages: "cached", result_dates: "off",
  },
  computed: ["arithmetic", "dates"],
  context: { history_window: "fit", history_step: 4, history_digest: false, evidence_fit: "stop" },
  changed: ["web.corroboration"],
};

const reads: Record<string, Route> = {
  "GET /api/bindings": bindings,
  "GET /api/settings": settingsFixture,
  "GET /api/conversations": conversations,
  "GET /api/maintenance": maintenance,
  "GET /api/memory": memory,
  "GET /api/candidates": candidates,
  "GET /api/local-models": listedModels,
  "GET /api/conversations/*": garden,
  "GET /api/turns/*/sources": sources,
  "GET /api/turns/*/diagnostics": diagnostics,
};

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  localStorage.clear();
  document.documentElement.removeAttribute("data-theme");
  document.documentElement.removeAttribute("data-edition");
});

afterEach(() => {
  vi.restoreAllMocks();
  watched.clear();
  document.documentElement.removeAttribute("data-theme");
  document.documentElement.removeAttribute("data-edition");
});

describe("Pass 1: spatial layout, Frontispiece sheet, Runtime sheet & contextual Retry", () => {
  it("dedicates the right-hand inspector to Turn & Memory (with integrated Suggested notes) and moves Models/Maintenance/Settings to Runtime", async () => {
    mockFetch(reads);
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });

    const inspectorTabs = within(screen.getByRole("tablist", { name: "Panel tabs" })).getAllByRole("tab");
    expect(inspectorTabs.map((t) => t.textContent?.replace(/\d+$/, ""))).toEqual(["Turn", "Memory"]);

    fireEvent.click(screen.getByRole("tab", { name: "Memory" }));
    const memPanel = screen.getByRole("tabpanel", { name: "Memory" });
    expect(within(memPanel).getByText("Suggested notes")).toBeTruthy();
    expect(await within(memPanel).findByLabelText("Suggested note (edit before accepting)")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Runtime" }));
    const sheet = screen.getByRole("dialog", { name: "Runtime and settings" });
    const rtTabs = within(sheet).getAllByRole("tab");
    expect(rtTabs.map((t) => t.getAttribute("id"))).toEqual(["rt-tab-models", "rt-tab-maintenance", "rt-tab-settings"]);

    fireEvent.keyDown(within(sheet).getByRole("tablist", { name: "Runtime tabs" }), { key: "ArrowRight" });
    expect(within(sheet).getByRole("tab", { name: "Maintenance" }).getAttribute("aria-selected")).toBe("true");
    fireEvent.keyDown(sheet, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Runtime and settings" })).toBeNull();
  });

  it("renders the Frontispiece working sheet on the empty view and wires project pills + system prompt to the first conversation", async () => {
    const calls = mockFetch({
      ...reads,
      "POST /api/conversations": () => json({ ...garden, id: "conv_front", turns: [], project: "garden", system_prompt: "Cite concisely" }, 201),
    });
    render(<App />);
    const sheet = await screen.findByRole("region", { name: "New conversation sheet" });
    expect(within(sheet).getByText("Open a conversation, or send a message to start one.")).toBeTruthy();
    expect(within(sheet).getByText(/library: 4 files \(82 passages\)/)).toBeTruthy();

    // No Retry button clutters the composer before any turn exists
    expect(within(document.querySelector(".composer-bar") as HTMLElement).queryByRole("button", { name: "Retry" })).toBeNull();

    fireEvent.click(within(sheet).getByRole("button", { name: "garden" }));
    fireEvent.click(within(sheet).getByRole("button", { name: "+ Add system instructions" }));
    fireEvent.change(within(sheet).getByLabelText("New conversation system prompt"), { target: { value: "Cite concisely" } });
    fireEvent.click(screen.getByRole("button", { name: "Start new conversation" }));

    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/conversations")).toBe(true));
    expect(calls.find((c) => c.method === "POST" && c.url === "/api/conversations")?.body).toEqual({
      project: "garden",
      system_prompt: "Cite concisely",
      memory_enabled: true,
      web_mode: "auto",
    });
  });

  it("separates read-only ambient state into the colophon and offers inline Retry on an unanswered or computed last turn", () => {
    const onRetry = vi.fn();
    const unanswered: Conversation = {
      ...(garden as unknown as Conversation),
      turns: (garden as unknown as Conversation).turns.map((t, i, arr) =>
        i === arr.length - 1 ? { ...t, answer_text: null, attempts_used: 1, max_attempts: 2 } : t,
      ),
    };
    render(<Log conversation={unanswered} live={null} ended={new Map()} onRetry={onRetry} />);
    const retryBtn = screen.getByRole("button", { name: "Retry turn" });
    fireEvent.click(retryBtn);
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});

describe("Pass 2: bidirectional Proof/Source folio, epistemic budget/cache bars, Live Research Ledger & Palette index", () => {
  it("illuminates citing sentences in the thread when a source card is hovered in the Turn tab, and toggles the Source Lens", async () => {
    mockFetch(reads);
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /What did the b11669 release add\?/ }));
    const turn1 = await screen.findByRole("region", { name: "turn 1" });
    fireEvent.click(turn1);
    const panel = await screen.findByLabelText("turn 1 in focus");
    const card = await waitFor(() => panel.querySelector<HTMLElement>("#source-t1-S1")!);

    fireEvent.mouseEnter(card);
    expect(turn1.querySelectorAll(".s-lit").length).toBeGreaterThan(0);
    expect(turn1.querySelectorAll("a.cite.cite-lit").length).toBeGreaterThan(0);
    fireEvent.mouseLeave(card);
    expect(turn1.querySelectorAll(".s-lit")).toHaveLength(0);

    // Hovering a cited sentence in Proof View marks its source card and highlights shared words in the Turn tab passage
    fireEvent.click(screen.getByRole("button", { name: "Proof view" }));
    const citedSpan = turn1.querySelector<HTMLElement>(".s-cited")!;
    fireEvent.mouseOver(citedSpan);
    await waitFor(() => expect(panel.querySelectorAll(".passage mark.lens-hit").length).toBeGreaterThan(0));
    fireEvent.click(within(panel).getByRole("button", { name: "Hide lens" }));
    expect(panel.querySelectorAll(".passage mark.lens-hit")).toHaveLength(0);
  });

  it("renders the frozen Context Budget Waterfall (distinguishing exact vs estimate) and llama-server Prompt Cache Reuse bar", async () => {
    const exactLocal = {
      ...diagnosticsLocal,
      attempts: diagnosticsLocal.attempts.map((a) => ({
        ...a,
        admitted_input: a.admitted_input
          ? { ...a.admitted_input, exactness: "exact", label: `${a.admitted_input.value} (${a.admitted_input.method}, exact)` }
          : null,
      })),
    };
    mockFetch({ "GET /api/turns/*/diagnostics": exactLocal });
    const { container, unmount } = render(
      <TurnDiagnostics turnId="turn_local" bindings={allBindings} liveTurn={null} liveUsage={null} reloadKey={0} />,
    );
    const budget = await screen.findByLabelText("Frozen turn budget");
    expect(budget.querySelector(".bv-input.exact")).toBeTruthy();
    expect(container.querySelector(".cache-bar")).toBeTruthy();
    unmount();

    mockFetch({ "GET /api/turns/*/diagnostics": diagnostics });
    render(<TurnDiagnostics turnId="turn_est" bindings={allBindings} liveTurn={null} liveUsage={null} reloadKey={0} />);
    const estBudget = await screen.findByLabelText("Frozen turn budget");
    expect(estBudget.querySelector(".bv-input.estimate")).toBeTruthy();
  });

  it("renders the Live Research Ledger from observed stream marks without fabricating stages", () => {
    const marks: Mark[] = [
      { kind: "preparing", at: 0 },
      { kind: "searching", at: 300 },
      { kind: "reading", at: 1500 },
      { kind: "thinking", at: 3100 },
    ];
    render(<ResearchLedger marks={marks} live />);
    const ledger = screen.getByRole("list", { name: "Turn stages" });
    const items = within(ledger).getAllByRole("listitem");
    expect(items.map((li) => li.querySelector(".rl-name")?.textContent)).toEqual([
      "Routing", "Searching web", "Reading pages", "Thinking",
    ]);
    expect(items.at(-1)?.classList.contains("active")).toBe(true);
  });

  it("indexes active saved memory notes and conversation Sigils in the command palette", async () => {
    mockFetch(reads);
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.keyDown(window, { key: "k", ctrlKey: !IS_MAC, metaKey: IS_MAC });
    const dialog = screen.getByRole("dialog", { name: "Command palette" });
    const search = within(dialog).getByRole("combobox");

    await waitFor(() => expect(within(dialog).getAllByRole("option").some((o) => o.textContent?.startsWith("Saved note"))).toBe(true));
    expect(dialog.querySelectorAll(".palette-label svg.sigil").length).toBeGreaterThan(0);

    fireEvent.change(search, { target: { value: "b11669" } });
    expect(dialog.querySelector("mark.pal-hit")?.textContent).toBe("b11669");
  });
});

describe("Pass 3: Paper / Night / System theme engine & keyboard-first reading navigation", () => {
  it("cycles System -> Paper -> Night -> System, sets data-theme on <html>, and persists the choice", async () => {
    mockFetch(reads);
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });

    const btn = screen.getByRole("button", { name: "Theme: System" });
    expect(document.documentElement.hasAttribute("data-theme")).toBe(false);

    fireEvent.click(btn);
    expect(screen.getByRole("button", { name: "Theme: Paper" })).toBeTruthy();
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
    expect(localStorage.getItem(THEME_KEY)).toBe("light");

    fireEvent.click(screen.getByRole("button", { name: "Theme: Paper" }));
    expect(screen.getByRole("button", { name: "Theme: Night" })).toBeTruthy();
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    expect(localStorage.getItem(THEME_KEY)).toBe("dark");

    fireEvent.click(screen.getByRole("button", { name: "Theme: Night" }));
    expect(screen.getByRole("button", { name: "Theme: System" })).toBeTruthy();
    expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
    expect(localStorage.getItem(THEME_KEY)).toBeNull();
  });

  it("supports j/k turn stepping, p for Proof view, i for Panels, and [/] sentence stepping only outside inputs", async () => {
    mockFetch(reads);
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /What did the b11669 release add\?/ }));
    await screen.findByLabelText(`turn ${garden.turns.length} in focus`);

    const thread = screen.getByLabelText("Thread");
    thread.focus();

    fireEvent.keyDown(thread, { key: "k" });
    await screen.findByLabelText(`turn ${garden.turns.length - 1} in focus`);
    fireEvent.keyDown(thread, { key: "j" });
    await screen.findByLabelText(`turn ${garden.turns.length} in focus`);

    fireEvent.keyDown(thread, { key: "p" });
    expect(thread.getAttribute("data-proof")).toBe("on");

    // Step to turn 1 and step notable sentences with `]`
    fireEvent.click(screen.getByRole("region", { name: "turn 1" }));
    fireEvent.keyDown(thread, { key: "]" });
    expect(document.querySelector('[data-turn-id] .s-focus')).toBeTruthy();

    fireEvent.keyDown(thread, { key: "i" });
    expect(document.querySelector(".app")?.getAttribute("data-panels")).toBe("closed");

    // Typing `p` or `i` inside the composer textarea must NOT toggle Proof view or Panels
    const msg = screen.getByLabelText("Message");
    msg.focus();
    fireEvent.keyDown(msg, { key: "p" });
    fireEvent.keyDown(msg, { key: "i" });
    expect(thread.getAttribute("data-proof")).toBe("on");
    expect(document.querySelector(".app")?.getAttribute("data-panels")).toBe("closed");
  });
});

describe("Five-dimension editorial upgrades: Editions, Zen, Evidence Ribbon, Marginalia, Pins Pill & Drafting Dock", () => {
  it("cycles Ink Editions (Cobalt -> Copyedit -> Studio Brass -> Cobalt), sets data-edition, and persists", async () => {
    mockFetch(reads);
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });

    expect(document.documentElement.hasAttribute("data-edition")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Ink edition: Cobalt" }));
    expect(screen.getByRole("button", { name: "Ink edition: Copyedit" })).toBeTruthy();
    expect(document.documentElement.getAttribute("data-edition")).toBe("copyedit");
    expect(localStorage.getItem(EDITION_KEY)).toBe("copyedit");

    fireEvent.click(screen.getByRole("button", { name: "Ink edition: Copyedit" }));
    expect(screen.getByRole("button", { name: "Ink edition: Studio Brass" })).toBeTruthy();
    expect(document.documentElement.getAttribute("data-edition")).toBe("brass");
    expect(localStorage.getItem(EDITION_KEY)).toBe("brass");

    fireEvent.click(screen.getByRole("button", { name: "Ink edition: Studio Brass" }));
    expect(screen.getByRole("button", { name: "Ink edition: Cobalt" })).toBeTruthy();
    expect(document.documentElement.hasAttribute("data-edition")).toBe(false);
    expect(localStorage.getItem(EDITION_KEY)).toBeNull();
  });

  it("toggles Zen focus mode with `z` outside inputs, ignores `z` in composer, and exits with Escape or button", async () => {
    mockFetch(reads);
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /What did the b11669 release add\?/ }));
    await screen.findByLabelText(`turn ${garden.turns.length} in focus`);

    const thread = screen.getByLabelText("Thread");
    thread.focus();
    fireEvent.keyDown(thread, { key: "z" });
    expect(document.querySelector(".app")?.getAttribute("data-zen")).toBe("on");
    const exitBtn = screen.getByRole("button", { name: "Exit focus Z" });
    expect(exitBtn).toBeTruthy();

    fireEvent.click(exitBtn);
    expect(document.querySelector(".app")?.hasAttribute("data-zen")).toBe(false);

    fireEvent.keyDown(thread, { key: "z" });
    expect(document.querySelector(".app")?.getAttribute("data-zen")).toBe("on");
    fireEvent.keyDown(window, { key: "Escape" });
    expect(document.querySelector(".app")?.hasAttribute("data-zen")).toBe(false);

    const msg = screen.getByLabelText("Message");
    msg.focus();
    fireEvent.keyDown(msg, { key: "z" });
    expect(document.querySelector(".app")?.hasAttribute("data-zen")).toBe(false);
  });

  it("renders the Evidence Ribbon, Tufte marginalia when Panels is closed, Drafting Dock top gauge, and Status Floor", async () => {
    mockFetch(reads);
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /What did the b11669 release add\?/ }));
    const turn1 = await screen.findByRole("region", { name: "turn 1" });

    // Evidence Ribbon chips appear above the answer and open the matching source in the Turn panel
    const ribbon = within(turn1).getByLabelText("Sources sent");
    const chips = within(ribbon).getAllByRole("button");
    expect(chips.length).toBe(garden.turns[0].sources.length);

    // Drafting Dock top-edge hairline gauge + bottom Status Floor
    await waitFor(() => expect(document.querySelector(".dock-gauge.estimate")).toBeTruthy());
    const floor = screen.getByRole("contentinfo", { name: "Workspace status" });
    expect(floor.textContent).toContain("scope: General + project garden");

    // Closing Panels enables Tufte floating marginalia without duplicating #source-t1-S1 IDs
    fireEvent.click(screen.getByRole("button", { name: "Panels" }));
    expect(document.querySelector(".app")?.getAttribute("data-panels")).toBe("closed");
    const margin = await within(turn1).findByLabelText("turn 1 margin notes");
    expect(within(margin).getAllByRole("button").length).toBeGreaterThan(0);
    expect(margin.querySelector('[id^="source-"]')).toBeNull();
    expect(margin.querySelector('[data-margin-source="t1-S1"]')).toBeTruthy();

    // Clicking a ribbon chip re-opens the Turn panel at that source
    fireEvent.click(chips[0]);
    expect(document.querySelector(".app")?.getAttribute("data-panels")).toBe("open");
  });

  it("shows the Active Pins pill and popover in the top bar when the open scope has pinned notes", async () => {
    mockFetch({
      ...reads,
      "GET /api/memory": memoryPinned,
      "GET /api/memory/pins": pinsFixture,
    });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /What did the b11669 release add\?/ }));
    await screen.findByLabelText(`turn ${garden.turns.length} in focus`);

    const pill = await screen.findByRole("button", { name: /2 pins/ });
    fireEvent.click(pill);
    const pop = screen.getByRole("dialog", { name: "Active pinned notes" });
    expect(within(pop).getByText(/1,023 \/ 2,000 chars/)).toBeTruthy();
  });
});
