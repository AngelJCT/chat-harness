// T44: pinned notes on the page. The memory panel pins and unpins from the server's reply and shows each scope's
// pinned characters; the turn panel shows what a turn's pinned block was, or why none was sent.

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { parseEvents } from "../api";
import type { Live } from "../components/Log";
import { MemoryPanel } from "../components/MemoryPanel";
import { TurnPanel } from "../components/TurnPanel";
import conversation from "../fixtures/conversation.json";
import conversationPinned from "../fixtures/conversation_pinned.json";
import diagnosticsPinned from "../fixtures/diagnostics_pinned.json";
import memoryAll from "../fixtures/memory_all.json";
import memoryPinned from "../fixtures/memory_pinned.json";
import pin from "../fixtures/pin.json";
import pinRefused from "../fixtures/pin_refused.json";
import pins from "../fixtures/pins.json";
import streamCompleted from "../fixtures/stream_completed.json";
import streamPinned from "../fixtures/stream_pinned.json";
import streamPinnedOff from "../fixtures/stream_pinned_off.json";
import unpin from "../fixtures/unpin.json";
import type { Conversation, MemoryItem, TurnEvent } from "../types";
import { json, mockFetch, refusal } from "./mock";

const listed = memoryPinned.memory as unknown as MemoryItem[];
const general = listed.find((m) => m.id === pin.id)!;
const rule = listed.find((m) => m.id === unpin.id)!;
const east = listed.find((m) => !m.pinned && m.project === "garden")!;

function note(item: MemoryItem): HTMLElement {
  return screen.getByText(item.original_text!).closest("li")!;
}

function usageLines(): string[] {
  const box = screen.queryByLabelText("Pinned characters per scope");
  return box ? [...box.querySelectorAll(".meta")].map((d) => d.textContent ?? "") : [];
}

function panel() {
  return render(<MemoryPanel project="garden" conversationId={null} reloadKey={0} onChanged={() => {}} />);
}

describe("pinning in the memory panel", () => {
  it("marks pinned notes and shows each scope's characters, in the listing's order", async () => {
    mockFetch({ "GET /api/memory": memoryPinned, "GET /api/memory/pins": pins });
    panel();
    await screen.findByText(rule.original_text!);
    expect(usageLines()).toEqual([
      "Pinned in General: 28 of 1,000 characters",
      "Pinned in project garden: 995 of 1,000 characters",
    ]);
    expect(usageLines().join(" ")).not.toMatch(/token/i);
    const order = [...document.querySelectorAll("ul.items .item-text")].map((d) => d.firstChild?.textContent);
    expect(order).toEqual(listed.map((m) => m.original_text));
    for (const m of listed) {
      const button = within(note(m)).getByRole("button", { name: m.pinned ? "Unpin" : "Pin" });
      expect(button.getAttribute("aria-pressed")).toBe(String(m.pinned === true));
      expect(within(note(m)).getByText(/r\d+ ·/).textContent?.endsWith(" · Pinned")).toBe(m.pinned === true);
    }
  });

  it("pins a note from the server's reply", async () => {
    const unpinned = { ...memoryPinned, memory: listed.map((m) => (m.id === general.id ? { ...m, pinned: false } : m)) };
    const before = { scopes: pins.scopes.filter((u) => u.project !== null) };
    const calls = mockFetch({ "GET /api/memory": unpinned, "GET /api/memory/pins": before, "POST /api/memory/*/pin": pin });
    const onPinsChanged = vi.fn();
    render(<MemoryPanel project="garden" conversationId={null} reloadKey={0} onChanged={() => {}} onPinsChanged={onPinsChanged} />);
    await screen.findByText(general.original_text!);
    expect(usageLines()).toEqual(["Pinned in project garden: 995 of 1,000 characters"]);
    fireEvent.click(within(note(general)).getByRole("button", { name: "Pin" }));

    const button = await within(note(general)).findByRole("button", { name: "Unpin" });
    expect(button.getAttribute("aria-pressed")).toBe("true");
    expect(onPinsChanged).toHaveBeenCalledTimes(1);
    expect(calls.some((c) => c.method === "POST" && c.url === `/api/memory/${general.id}/pin`)).toBe(true);
    expect(within(note(general)).getByText(/r\d+ ·/).textContent).toMatch(/ · Pinned$/);
    expect(usageLines()).toContain("Pinned in General: 28 of 1,000 characters");
    expect((await screen.findByRole("status")).textContent).toBe(`${pin.short_id} pinned · General`);
  });

  it("unpins a note and updates its scope's line from the reply's pin_usage", async () => {
    const calls = mockFetch({ "GET /api/memory": memoryPinned, "GET /api/memory/pins": pins, "POST /api/memory/*/unpin": unpin });
    panel();
    await screen.findByText(rule.original_text!);
    fireEvent.click(within(note(rule)).getByRole("button", { name: "Unpin" }));

    const button = await within(note(rule)).findByRole("button", { name: "Pin" });
    expect(button.getAttribute("aria-pressed")).toBe("false");
    expect(calls.some((c) => c.method === "POST" && c.url === `/api/memory/${rule.id}/unpin`)).toBe(true);
    expect(within(note(rule)).getByText(/r\d+ ·/).textContent).not.toMatch(/Pinned/);
    expect(usageLines()).toEqual([
      "Pinned in General: 28 of 1,000 characters",
      "Pinned in project garden: 0 of 1,000 characters",
    ]);
    const order = [...document.querySelectorAll("ul.items .item-text")].map((d) => d.firstChild?.textContent);
    expect(order).toEqual(listed.map((m) => m.original_text));
  });

  it("shows a refused pin's message beside that note and changes nothing", async () => {
    mockFetch({
      "GET /api/memory": memoryPinned,
      "GET /api/memory/pins": pins,
      "POST /api/memory/*/pin": refusal(pinRefused, 400),
    });
    panel();
    await screen.findByText(east.original_text!);
    fireEvent.click(within(note(east)).getByRole("button", { name: "Pin" }));

    expect(await within(note(east)).findByText(pinRefused.error.message)).toBeTruthy();
    expect(within(note(east)).getByRole("button", { name: "Pin" }).getAttribute("aria-pressed")).toBe("false");
    expect(within(note(east)).getByText(/r\d+ ·/).textContent).not.toMatch(/Pinned/);
    expect(usageLines()).toEqual([
      "Pinned in General: 28 of 1,000 characters",
      "Pinned in project garden: 995 of 1,000 characters",
    ]);
    for (const m of listed.filter((m) => m.id !== east.id)) {
      expect(within(note(m)).queryByText(pinRefused.error.message)).toBeNull();
    }
  });

  it("offers no Pin button on an example or a forgotten note, and one on every other note", async () => {
    const all = memoryAll.memory as unknown as MemoryItem[];
    expect(all.some((m) => m.kind === "exemplar")).toBe(true);
    expect(all.some((m) => m.status !== "active")).toBe(true);
    mockFetch({ "GET /api/memory": memoryAll, "GET /api/memory/pins": { scopes: [] } });
    panel();
    await screen.findAllByRole("button", { name: "Edit" });
    const rows = [...document.querySelectorAll<HTMLElement>("ul.items > li")];
    expect(rows.length).toBe(all.length);
    for (const m of all) {
      const li = rows.find((r) => r.querySelector(".meta")?.textContent?.startsWith(`${m.short_id} `))!;
      const pinnable = m.kind !== "exemplar" && m.status === "active";
      expect(within(li).queryAllByRole("button", { name: /^(Pin|Unpin)$/ }).length).toBe(pinnable ? 1 : 0);
    }
  });

  it("shows no usage line when no scope has a pinned note", async () => {
    mockFetch({ "GET /api/memory": memoryPinned, "GET /api/memory/pins": { scopes: [] } });
    panel();
    await screen.findByText(rule.original_text!);
    expect(screen.queryByLabelText("Pinned characters per scope")).toBeNull();
  });
});

function turnEvent(sse: string): TurnEvent {
  const turn = parseEvents(sse).events.find((e) => e.event === "turn");
  return turn!.data as TurnEvent;
}

function section(tab: HTMLElement, title: string): HTMLElement | undefined {
  return [...tab.querySelectorAll<HTMLElement>(".tp-section")].find((s) => s.querySelector("h3")?.textContent === title);
}

function liveTurn(t: TurnEvent) {
  const live = { conversationId: t.conversation_id, userText: "q", turn: t, text: "", usage: null, end: null, errors: [] } as unknown as Live;
  const empty = { ...(conversation as unknown as Conversation), id: t.conversation_id, turns: [] };
  return render(<TurnPanel conversation={empty} focused={t.turn_id} live={live} ended={new Map()} bindings={[]}
    reloadKey={0} hover={null} target={null} />);
}

describe("pinned notes in the turn panel", () => {
  it("shows the labels sent and the block's typed count, apart from the memory line", () => {
    const t = turnEvent(streamPinned.sse);
    const { getByLabelText } = liveTurn(t);
    const pinned = section(getByLabelText(/in focus/), "Pinned")!;
    expect(pinned.textContent).toContain(`sent: ${t.pinned!.sent.map((r) => r.label).join(", ")}`);
    const count = pinned.querySelector(".count")!;
    expect(count.getAttribute("data-exactness")).toBe(t.pinned!.tokens!.exactness);
    expect(section(getByLabelText(/in focus/), "Memory")!.textContent).not.toContain(t.pinned!.sent[0].label);
  });

  it("says why none was sent", () => {
    const t = turnEvent(streamPinnedOff.sse);
    expect(t.pinned!.sent).toEqual([]);
    const { getByLabelText } = liveTurn(t);
    expect(section(getByLabelText(/in focus/), "Pinned")!.textContent).toBe(`Pinnednone sent: ${t.pinned!.label}`);
  });

  it("shows nothing when the scope has no pins", () => {
    const t = turnEvent(streamCompleted.sse);
    const { getByLabelText } = liveTurn(t);
    expect(section(getByLabelText(/in focus/), "Pinned")).toBeUndefined();
    expect(section(getByLabelText(/in focus/), "Memory")).toBeDefined();
  });

  it("shows a stored turn's pins, and its diagnostics show them apart from retrieved notes", async () => {
    const c = conversationPinned as unknown as Conversation;
    const turn = c.turns[0];
    mockFetch({ "GET /api/turns/*/diagnostics": diagnosticsPinned, "GET /api/turns/*/sources": () => json({ sources: [] }) });
    const { getByLabelText } = render(<TurnPanel conversation={c} focused={turn.id} live={null} ended={new Map()}
      bindings={[]} reloadKey={0} hover={null} target={null} />);
    const tab = getByLabelText(/in focus/);
    expect(section(tab, "Pinned")!.textContent).toBe(`Pinnedsent: ${turn.pinned_used!.map((r) => r.label).join(", ")}`);
    await waitFor(() => expect(tab.querySelector('td[data-label="Memory sent"]')).not.toBeNull());
    const cell = tab.querySelector('td[data-label="Memory sent"]')!.textContent!;
    expect(cell.startsWith(`pinned: ${turn.pinned_used![0].label} · retrieved: `)).toBe(true);
  });

  it("shows nothing for a stored turn without pins", async () => {
    const c = conversation as unknown as Conversation;
    mockFetch({ "GET /api/turns/*/diagnostics": () => json({ error: { code: "x", message: "x" } }, 404),
      "GET /api/turns/*/sources": () => json({ sources: [] }) });
    const { getByLabelText } = render(<TurnPanel conversation={c} focused={c.turns[0].id} live={null} ended={new Map()}
      bindings={[]} reloadKey={0} hover={null} target={null} />);
    expect(section(getByLabelText(/in focus/), "Pinned")).toBeUndefined();
  });
});
