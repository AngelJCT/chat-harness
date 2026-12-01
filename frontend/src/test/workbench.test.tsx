// The workbench layout (T17): the collapsible rail and its project groups, the inspector's Turn tab, turn focus and
// citations, the command palette, the composer's chips and context meter, and the turn minimap.

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ContextMeter, NEXT_DEFAULTS, Sidebar, webText } from "../components/Chrome";
import { IS_MAC } from "../components/Log";
import bindings from "../fixtures/bindings.json";
import candidates from "../fixtures/candidates.json";
import garden from "../fixtures/conversation.json";
import conversations from "../fixtures/conversations.json";
import preview from "../fixtures/deletion_preview.json";
import diagnostics from "../fixtures/diagnostics.json";
import maintenance from "../fixtures/maintenance.json";
import memory from "../fixtures/memory.json";
import sources from "../fixtures/sources.json";
import type { ConversationSummary, Diagnostics } from "../types";
import { deferred, json, mockFetch, type Route } from "./mock";

const list = conversations.conversations as ConversationSummary[];
const stored = diagnostics as unknown as Diagnostics;
// The recorded fixture's last admitted input and input allowance, read rather than copied, so a change to what the
// recorded session sends does not mean editing the tests. The hosted fixture binding estimates.
const admitted = [...stored.attempts].reverse().find((a) => a.admitted_input)!.admitted_input!;
const METER = `${admitted.value} / ${stored.context!.input_allowance} (${admitted.method}, ${admitted.exactness})`;

const reads: Record<string, Route> = {
  "GET /api/bindings": bindings,
  "GET /api/conversations": conversations,
  "GET /api/maintenance": maintenance,
  "GET /api/memory": memory,
  "GET /api/candidates": candidates,
  "GET /api/conversations/*": garden,
  "GET /api/turns/*/sources": sources,
  "GET /api/turns/*/diagnostics": diagnostics,
};

const scrolled = vi.fn();
beforeEach(() => {
  scrolled.mockClear();
  Element.prototype.scrollIntoView = scrolled; // jsdom has no layout; the call and its element are what we check
});
afterEach(() => vi.restoreAllMocks());

const app = () => document.querySelector(".app")!;
const turn = (seq: number) => screen.getByRole("region", { name: `turn ${seq}` });

/** The App with the garden conversation open; it opens on its last turn. */
async function openGarden() {
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: /What did the b11669 release add\?/ }));
  await screen.findByLabelText(`turn ${garden.turns.length} in focus`);
}

function palette() {
  fireEvent.keyDown(window, { key: "k", ctrlKey: !IS_MAC, metaKey: IS_MAC });
  return screen.getByRole("dialog", { name: "Command palette" });
}

describe("the conversation rail", () => {
  it("reaches older active and archived conversations from the rail and palette", async () => {
    const rows = (archived: boolean): ConversationSummary[] => {
      const scope = archived ? "archived" : "active";
      return Array.from({ length: 51 }, (_, i) => ({
        ...list[0], id: `${scope}-${i}`, project: null, archived_at: archived ? list[0].updated_at : null,
        title: i === 50 ? `Old ${scope} target` : `Recent ${scope} ${i}`,
      }));
    };
    const active = rows(false);
    const archives = rows(true);
    const calls = mockFetch({
      ...reads,
      "GET /api/conversations": { conversations: active.slice(0, 50), next_cursor: "active-2" },
      "GET /api/conversations?cursor=active-2": { conversations: active.slice(50), next_cursor: null },
      "GET /api/conversations?archived=true": { conversations: archives.slice(0, 50), next_cursor: "archived-2" },
      "GET /api/conversations?archived=true&cursor=archived-2": { conversations: archives.slice(50), next_cursor: null },
      "GET /api/conversations/active-50": { ...garden, ...active[50], turns: [] },
      "GET /api/conversations/archived-50": { ...garden, ...archives[50], turns: [] },
    });
    render(<App />);
    const rail = within(screen.getByRole("complementary", { name: "Conversations" }));
    expect(rail.queryByRole("button", { name: /Old active target/ })).toBeNull();
    fireEvent.click(await rail.findByRole("button", { name: "Load older conversations" }));
    expect(rail.getByRole("button", { name: /Recent active 0/ })).toBeTruthy();
    fireEvent.click(await rail.findByRole("button", { name: /Old active target/ }));
    await waitFor(() => expect(calls.some((c) => c.url === "/api/conversations/active-50")).toBe(true));
    expect(rail.queryByRole("button", { name: "Load older conversations" })).toBeNull();

    const dialog = within(palette());
    const search = dialog.getByRole("combobox");
    fireEvent.change(search, { target: { value: "show archived" } });
    fireEvent.keyDown(search, { key: "Enter" });
    await rail.findByRole("button", { name: /Recent archived 0/ });
    expect(rail.queryByRole("button", { name: /Old active target/ })).toBeNull();
    fireEvent.change(search, { target: { value: "Old archived target" } });
    expect(dialog.queryByRole("option", { name: /Old archived target/ })).toBeNull();
    expect(dialog.getByRole("option", { name: /Load older conversations/ })).toBeTruthy();
    fireEvent.keyDown(search, { key: "Enter" });
    expect(await dialog.findByRole("option", { name: /Old archived target/ })).toBeTruthy();
    expect((search as HTMLInputElement).value).toBe("Old archived target");
    expect(rail.getByRole("button", { name: /Old archived target/ })).toBeTruthy();
    fireEvent.keyDown(search, { key: "Enter" });
    await waitFor(() => expect(calls.some((c) => c.url === "/api/conversations/archived-50")).toBe(true));
    expect(screen.queryByRole("dialog", { name: "Command palette" })).toBeNull();
  }, 10000);

  it("discards a late older page after switching scopes and back", async () => {
    const older = deferred<Response>();
    const calls = mockFetch({
      ...reads,
      "GET /api/conversations": { conversations: list, next_cursor: "active-2" },
      "GET /api/conversations?cursor=active-2": () => older.promise,
      "GET /api/conversations?archived=true": { conversations: [], next_cursor: null },
    });
    render(<App />);
    const rail = within(screen.getByRole("complementary", { name: "Conversations" }));
    fireEvent.click(await rail.findByRole("button", { name: "Load older conversations" }));
    expect(calls.some((c) => c.url === "/api/conversations?cursor=active-2")).toBe(true);
    fireEvent.click(rail.getByRole("button", { name: "Archived" }));
    await rail.findByText("No archived conversations");
    fireEvent.click(rail.getByRole("button", { name: "Conversations" }));
    await rail.findByRole("button", { name: "Load older conversations" });
    await act(async () => older.resolve(json({
      conversations: [{ ...list[0], id: "late-row", title: "Late older conversation" }], next_cursor: null,
    })));
    expect(rail.queryByRole("button", { name: /Late older conversation/ })).toBeNull();
    expect(rail.getByRole("button", { name: "Load older conversations" })).toBeTruthy();
  });

  it("collapses to a strip and remembers it for this viewer", async () => {
    mockFetch(reads);
    const { unmount } = render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /What did the b11669 release add\?/ }));
    await screen.findByLabelText(`turn ${garden.turns.length} in focus`);
    fireEvent.click(screen.getByRole("button", { name: "Collapse conversation list" }));
    expect(app().getAttribute("data-rail")).toBe("collapsed");
    const strip = screen.getByRole("complementary", { name: "Conversations" });
    expect(within(strip).getByRole("button", { name: "Start new conversation" })).toBeTruthy();
    expect(within(strip).getByRole("button", { name: "Search conversations and actions" })).toBeTruthy();
    expect(within(strip).getByLabelText(`Open: ${garden.title}`)).toBeTruthy();
    expect(localStorage.getItem("chat-harness.rail")).toBe("collapsed");

    unmount();
    render(<App />);
    expect(app().getAttribute("data-rail")).toBe("collapsed");
    fireEvent.click(screen.getByRole("button", { name: "Expand conversation list" }));
    expect(app().getAttribute("data-rail")).toBe("expanded");
    expect(localStorage.getItem("chat-harness.rail")).toBe("expanded");
  });

  it("still collapses and expands when storage is blocked", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new DOMException("blocked", "SecurityError");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("blocked", "SecurityError");
    });
    mockFetch(reads);
    render(<App />);
    await screen.findByRole("button", { name: /What did the b11669 release add\?/ });
    fireEvent.click(screen.getByRole("button", { name: "Collapse conversation list" }));
    expect(app().getAttribute("data-rail")).toBe("collapsed");
    fireEvent.click(screen.getByRole("button", { name: "Expand conversation list" }));
    expect(app().getAttribute("data-rail")).toBe("expanded");
  });

  it("groups rows by project, General first, and a folded group keeps Select and the row menu working", async () => {
    const calls = mockFetch({ "GET /api/conversations/*/deletion": preview });
    render(<Sidebar conversations={list} current={null} options={NEXT_DEFAULTS} onOptions={() => {}} onOpen={() => {}}
      onCreate={() => {}} />);
    const heads = screen.getAllByRole("button", { expanded: true }).filter((b) => b.classList.contains("group-head"));
    expect(heads.map((h) => h.textContent)).toEqual([
      `General${list.filter((c) => !c.project).length}`,
      `garden${list.filter((c) => c.project === "garden").length}`,
    ]);

    fireEvent.click(heads[1]);
    expect(heads[1].getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("button", { name: /Is Ponce warm in winter\?/ })).toBeNull();
    expect(JSON.parse(localStorage.getItem("chat-harness.groups")!)).toEqual(["garden"]);

    fireEvent.click(screen.getByRole("button", { name: "Select" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select Which model answers?" }));
    expect(screen.getByText("1 selected")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Select" }));

    fireEvent.click(heads[1]);
    const row = screen.getByRole("button", { name: /Is Ponce warm in winter\?/ }).closest("li")!;
    fireEvent.click(within(row).getByRole("button", { name: "More actions" }));
    fireEvent.click(within(row).getByRole("menuitem", { name: "Delete" }));
    await screen.findByRole("dialog");
    expect(calls.map((c) => c.method)).toEqual(["GET"]); // the confirmation reads the preview and deletes nothing
  });
});

describe("the Turn tab", () => {
  it("shows the focused turn's sources, passages, memory, check and diagnostics, with their labels unchanged", async () => {
    mockFetch(reads);
    await openGarden();
    expect(turn(4).classList.contains("focused")).toBe(true);
    fireEvent.click(turn(1));
    expect(turn(1).getAttribute("aria-current")).toBe("true");

    const tab = screen.getByLabelText("turn 1 in focus");
    expect(within(tab).getByRole("heading", { name: `Sources (${garden.turns[0].sources.length})` })).toBeTruthy();
    expect(await within(tab).findByText(/added an erase action for server slots/)).toBeTruthy(); // a passage
    expect(within(tab).getByText(garden.turns[0].check!.label)).toBeTruthy();
    expect(await within(tab).findByText(/Limits frozen for this turn/)).toBeTruthy();
    expect(within(tab).getAllByText(admitted.label).length).toBeGreaterThan(0);
  });

  it("moves the focus with the arrow keys only while the thread has focus", async () => {
    mockFetch(reads);
    await openGarden();
    const thread = screen.getByLabelText("Thread");
    fireEvent.keyDown(thread, { key: "ArrowUp" });
    await screen.findByLabelText("turn 3 in focus");
    fireEvent.keyDown(thread, { key: "ArrowDown" });
    await screen.findByLabelText("turn 4 in focus");
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "ArrowUp" }); // the composer keeps its cursor keys
    expect(screen.getByLabelText("turn 4 in focus")).toBeTruthy();
  });

  it("highlights a citation's source while it is hovered, and a click opens the tab at it", async () => {
    mockFetch(reads);
    await openGarden();
    fireEvent.click(turn(1));
    const cite = turn(1).querySelector<HTMLAnchorElement>("a.cite")!;
    const card = await waitFor(() => document.getElementById("source-t1-S1")!);
    fireEvent.mouseOver(cite);
    expect(card.classList.contains("marked")).toBe(true);
    fireEvent.mouseOut(cite);
    expect(card.classList.contains("marked")).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Panels" }));
    fireEvent.click(screen.getByRole("tab", { name: "Memory" }));
    expect(app().getAttribute("data-panels")).toBe("closed");
    fireEvent.click(cite);
    expect(app().getAttribute("data-panels")).toBe("open");
    expect(screen.getByRole("tab", { name: "Turn" }).getAttribute("aria-selected")).toBe("true");
    await waitFor(() => expect(scrolled.mock.contexts).toContain(document.getElementById("source-t1-S1")));
    expect(document.getElementById("source-t1-S1")!.classList.contains("marked")).toBe(true);
  });
});

describe("the composer's chips", () => {
  it("send the same PATCH as before, and report only after the server answers", async () => {
    const reply = deferred<Response>();
    const calls = mockFetch({ ...reads, "PATCH /api/conversations/*": () => reply.promise });
    await openGarden();
    const webGroup = screen.getByRole("group", { name: "Web mode" });
    fireEvent.click(within(webGroup).getByRole("button", { name: "Off" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "PATCH")).toHaveLength(1));
    expect(calls.find((c) => c.method === "PATCH")).toEqual({
      method: "PATCH", url: `/api/conversations/${garden.id}`, body: { web_mode: "off" },
    });
    expect(screen.queryByText(webText("off"))).toBeNull();
    await act(async () => reply.resolve(json({ ...garden, web_mode: "off" })));
    expect(await screen.findByText(webText("off"))).toBeTruthy();
    expect(within(screen.getByRole("group", { name: "Web mode" })).getByRole("button", { name: "Off" }).getAttribute("aria-pressed")).toBe("true");
  });
});

describe("the context meter", () => {
  it("shows the last stored turn's admitted input against its allowance, with the stored label", async () => {
    const calls = mockFetch(reads);
    await openGarden();
    expect(admitted.exactness).toBe("estimate");
    const count = await screen.findByText(METER);
    expect(count.getAttribute("data-exactness")).toBe("estimate");
    expect(calls.some((c) => c.url === `/api/turns/${garden.turns.at(-1)!.id}/diagnostics`)).toBe(true);
  });

  it("reads not recorded when nothing was stored, and shows nothing before a conversation's first turn", async () => {
    const { container, rerender } = render(<ContextMeter diagnostics={{ ...stored, attempts: [] }} />);
    expect(container.textContent).toBe("contextnot recorded");
    rerender(<ContextMeter diagnostics={null} problem />);
    expect(container.textContent).toBe("contextnot recorded");
    rerender(<ContextMeter diagnostics={null} />);
    expect(container.textContent).toBe("");

    const calls = mockFetch({ ...reads, "GET /api/conversations/*": { ...garden, turns: [] } });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /What did the b11669 release add\?/ }));
    await screen.findByText("This conversation has no turns yet.");
    expect(document.querySelector(".meter")).toBeNull();
    expect(calls.some((c) => c.url.endsWith("/diagnostics"))).toBe(false);
  });
});

describe("the command palette", () => {
  it("opens a conversation found by its title, and closes on Esc with the focus back where it was", async () => {
    const calls = mockFetch(reads);
    render(<App />);
    await screen.findByRole("button", { name: /What did the b11669 release add\?/ });
    const message = screen.getByLabelText("Message");
    message.focus();

    let dialog = palette();
    const search = within(dialog).getByRole("combobox", { name: "Search conversations and actions" });
    expect(document.activeElement).toBe(search);
    fireEvent.keyDown(search, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(message);

    dialog = palette();
    fireEvent.change(within(dialog).getByRole("combobox"), { target: { value: "b11669" } });
    expect(within(dialog).getAllByRole("option").map((o) => o.textContent)).toEqual([`Open${garden.title}`]);
    fireEvent.keyDown(within(dialog).getByRole("combobox"), { key: "Enter" });
    await screen.findByLabelText(`turn ${garden.turns.length} in focus`);
    expect(calls.some((c) => c.url === `/api/conversations/${garden.id}`)).toBe(true);
  });

  it("sets the web mode with the same call as the chip, and Delete goes through the confirmation", async () => {
    const calls = mockFetch({ ...reads, "PATCH /api/conversations/*": json({ ...garden, web_mode: "auto" }),
      "GET /api/conversations/*/deletion": preview });
    await openGarden();

    let dialog = palette();
    fireEvent.change(within(dialog).getByRole("combobox"), { target: { value: "web auto" } });
    fireEvent.click(within(dialog).getByRole("option", { name: /Auto/ }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ web_mode: "auto" }));
    expect(await screen.findByText(webText("auto"))).toBeTruthy();

    dialog = palette();
    fireEvent.change(within(dialog).getByRole("combobox"), { target: { value: "delete" } });
    const options = within(dialog).getAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual(["This conversationDelete…"]);
    fireEvent.keyDown(within(dialog).getByRole("combobox"), { key: "Enter" });
    expect(await screen.findByRole("dialog")).not.toBe(dialog); // the T16 confirmation, not the palette
    expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(0);
    expect(calls.some((c) => c.url === `/api/conversations/${garden.id}/deletion`)).toBe(true);
  });

  it("offers only ready bindings as models, and nothing matches an unknown word", async () => {
    mockFetch(reads);
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    const dialog = palette();
    const offered = within(dialog).getAllByRole("option").filter((o) => o.textContent!.startsWith("Model"));
    const ready = bindings.bindings.filter((b) => b.ready).length - 1; // the chosen binding is not offered again
    expect(offered).toHaveLength(ready);
    expect(offered.some((o) => o.textContent!.includes("keyless"))).toBe(false);
    fireEvent.change(within(dialog).getByRole("combobox"), { target: { value: "zzzz-nothing" } });
    expect(within(dialog).getByText("No conversation or action matches")).toBeTruthy();
  });
});

describe("the turn minimap", () => {
  it("marks each turn from its stored state, and a click focuses that turn", async () => {
    const unanswered = { ...garden, turns: garden.turns.map((t) => (t.seq === 3 ? { ...t, answer_text: null } : t)) };
    mockFetch({ ...reads, "GET /api/conversations/*": unanswered });
    await openGarden();
    const ticks = within(screen.getByRole("navigation", { name: "Turns" })).getAllByRole("button");
    expect(ticks.map((t) => t.getAttribute("aria-label"))).toEqual([
      "Turn 1: answered, flagged by the check",
      "Turn 2: answered",
      "Turn 3: unanswered",
      "Turn 4: answered",
    ]);
    fireEvent.click(ticks[1]);
    await screen.findByLabelText("turn 2 in focus");
    expect(turn(2).getAttribute("aria-current")).toBe("true");
    expect(ticks[1].classList.contains("focused")).toBe(true);
  });
});
