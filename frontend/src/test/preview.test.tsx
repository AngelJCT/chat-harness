// T51a (D57): the Preview panel asks the check route, checks the cleaned copy itself, and only then shows a frame
// with no sandbox allowance on the preview route. A refusal or a withheld copy leaves no frame in the page.

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import allowed from "../../../src/chat_harness/preview_allowed.json";
import { Log, type Live } from "../components/Log";
import conversation from "../fixtures/conversation.json";
import type { Conversation, HarnessSettings, Turn, TurnEvent } from "../types";
import { json, mockFetch } from "./mock";

const garden = conversation as unknown as Conversation;
// A non-html block first, so the html blocks' indexes count every fenced block (synthetic text).
const TEXT = "Two pages.\n\n```python\nprint(1)\n```\n\n```html\n<p>MARKER_ONE</p>\n```\n\n```html\n<p>MARKER_TWO</p>\n```\n";
const turn: Turn = { ...garden.turns[0], answer_text: TEXT, check: null, citations: [], sentences: [] };
const withTurn: Conversation = { ...garden, turns: [turn, ...garden.turns.slice(1)] };
const offered = { preview: { offered: true } } as HarnessSettings;
const CHECK = "GET /api/turns/*/answers/*/blocks/*/preview/check";
const checkUrl = (n: number) => `/api/turns/${turn.id}/answers/${turn.answer_message_id}/blocks/${n}/preview/check`;
const passing = (cleaned: string, removed: Record<string, number>) => () => json({ cleaned, removed, allowed });

const first = () => screen.getByRole("region", { name: "turn 1" });
/** The frame once it is there; waitFor retries only on a throw. */
const frameIn = (root: HTMLElement) => waitFor(() => {
  const frame = root.querySelector("iframe");
  if (frame === null) throw new Error("no frame yet");
  return frame;
});
const previewButtons = () => [...first().querySelectorAll<HTMLButtonElement>(".md-preview")];
const show = (settings: HarnessSettings | null = offered, onFocusTurn = () => {}) =>
  render(<Log conversation={withTurn} live={null} ended={new Map()} settings={settings} onFocusTurn={onFocusTurn} />);

describe("the Preview action", () => {
  it("is absent when the preview is not offered, and on a block that is not html", () => {
    for (const settings of [null, { preview: { offered: false } } as HarnessSettings, {} as HarnessSettings]) {
      const { unmount } = show(settings);
      expect(document.querySelector(".md-preview")).toBeNull();
      unmount();
    }
    show();
    const blocks = [...first().querySelectorAll(".md-codeblock")];
    expect(blocks.map((b) => b.querySelector(".md-preview") !== null)).toEqual([false, true, true]);
    expect(previewButtons()[0].title).toBe("Draw a cleaned copy of this page");
  });

  it("is absent on a live turn", () => {
    const event = { turn_id: "turn_live", conversation_id: garden.id, answered_by: null, attempt: 1, max_attempts: 2,
      binding: "local", notices: [], web: null } as unknown as TurnEvent;
    const live: Live = { conversationId: garden.id, userText: "q", turn: event, text: TEXT, usage: null, end: null, errors: [] };
    render(<Log conversation={withTurn} live={live} ended={new Map()} settings={offered} />);
    const current = screen.getByRole("region", { name: "current turn" });
    expect(current.querySelectorAll(".md-codeblock")).toHaveLength(3);
    expect(current.querySelector(".md-preview")).toBeNull();
  });
});

describe("the Preview panel", () => {
  it("asks the check route for the block's index among all fenced blocks, and shows a frame with no allowance", async () => {
    const calls = mockFetch({ [CHECK]: passing("<p>MARKER_TWO</p>", { address: 2, script: 3, handler: 2, comment: 1 }) });
    const onFocus = vi.fn();
    show(offered, onFocus);
    fireEvent.click(previewButtons()[1]);
    const panel = first().querySelector<HTMLElement>(".preview-panel")!;
    expect(within(panel).getByText("Checking…")).toBeTruthy();
    expect(panel.querySelector(".preview-line")!.textContent).toBe(
      "A cleaned copy: no scripts, and nothing loaded from outside this page. It can look different from the page as written.");
    const frame = await frameIn(panel);
    expect(calls.map((c) => c.url)).toEqual([checkUrl(2)]);
    expect(document.querySelectorAll("iframe")).toHaveLength(1);
    expect(frame.hasAttribute("sandbox") && frame.getAttribute("sandbox")).toBe("");
    expect(frame.getAttribute("src")).toBe(`/api/turns/${turn.id}/answers/${turn.answer_message_id}/blocks/2/preview`);
    expect(frame.title).toBe("Preview of HTML block 3");
    for (const name of ["srcdoc", "allow", "inert"]) expect(frame.hasAttribute(name)).toBe(false);
    expect(panel.querySelector(".preview-removed")!.textContent).toBe(
      "Removed: 3 scripts, 2 outside addresses, 2 event handlers, 1 comment");
    // The panel sits under its own block, and the other html block has none.
    expect(panel.previousElementSibling).toBe(first().querySelectorAll(".md-codeblock")[2]);
    expect(first().querySelectorAll(".preview-panel")).toHaveLength(1);
    fireEvent.click(within(panel).getByRole("button", { name: "Reload" }));
    expect(onFocus).not.toHaveBeenCalled(); // previewing is not focusing the turn
  });

  it("says nothing was removed when the route removed nothing, and names a kind it has no words for", async () => {
    mockFetch({ [CHECK]: passing("<p>MARKER_ONE</p>", {}) });
    show();
    fireEvent.click(previewButtons()[0]);
    expect(await within(first()).findByText("Nothing was removed.")).toBeTruthy();
    mockFetch({ [CHECK]: passing("<p>MARKER_ONE</p>", { object: 1, embed: 2, meta: 1 }) });
    fireEvent.click(within(first()).getByRole("button", { name: "Reload" }));
    expect(await within(first()).findByText("Removed: 2 embed elements, 1 object element, 1 meta tag")).toBeTruthy();
  });

  it("withholds a cleaned copy that fails the page's check, and no frame exists", async () => {
    mockFetch({ [CHECK]: passing('<p>x</p><link rel="prerender" href="//e/x">', {}) });
    show();
    fireEvent.click(previewButtons()[0]);
    const status = await within(first()).findByRole("status");
    expect(status.textContent).toMatch(/^Preview withheld: the cleaned copy still holds .*link.*\.$/);
    expect(document.querySelector("iframe")).toBeNull();
    expect(first().querySelector(".preview-removed")).toBeNull();
  });

  it.each([
    [409, "answer_replaced", "this answer is no longer the one kept for its turn; reload the conversation"],
    [403, "preview_browser", "the preview is offered to Google Chrome only"],
  ])("shows a refusal from the check route (%i %s) and no frame", async (status, code, message) => {
    mockFetch({ [CHECK]: () => json({ error: { code, message } }, status) });
    show();
    fireEvent.click(previewButtons()[1]);
    const line = await within(first()).findByRole("status");
    expect(line.textContent).toBe(`Preview refused: ${message}`);
    expect(document.querySelector("iframe")).toBeNull();
  });

  it("asks again on Reload with a new frame, and Close or a second press removes the panel and its frame", async () => {
    const calls = mockFetch({ [CHECK]: passing("<p>MARKER_ONE</p>", { script: 1 }) });
    show();
    fireEvent.click(previewButtons()[0]);
    const before = await frameIn(first());
    fireEvent.click(within(first()).getByRole("button", { name: "Reload" }));
    await waitFor(() => expect(calls).toHaveLength(2));
    const after = await waitFor(() => {
      const frame = first().querySelector("iframe");
      expect(frame).not.toBeNull();
      expect(frame).not.toBe(before);
      return frame!;
    });
    expect(before.isConnected).toBe(false);
    expect(calls.map((c) => c.url)).toEqual([checkUrl(1), checkUrl(1)]);

    fireEvent.click(within(first()).getByRole("button", { name: "Close" }));
    expect(first().querySelector(".preview-panel")).toBeNull();
    expect(after.isConnected).toBe(false);
    expect(document.querySelector("iframe")).toBeNull();

    fireEvent.click(previewButtons()[0]);
    await waitFor(() => expect(first().querySelector("iframe")).not.toBeNull());
    fireEvent.click(previewButtons()[0]);
    expect(first().querySelector(".preview-panel")).toBeNull();
    expect(document.querySelector("iframe")).toBeNull();
  });

  it("keeps a panel per block: two may be open at once", async () => {
    mockFetch({ [CHECK]: passing("<p>x</p>", {}) });
    show();
    fireEvent.click(previewButtons()[0]);
    fireEvent.click(previewButtons()[1]);
    await waitFor(() => expect(document.querySelectorAll("iframe")).toHaveLength(2));
    expect([...document.querySelectorAll("iframe")].map((f) => f.title)).toEqual(
      ["Preview of HTML block 2", "Preview of HTML block 3"]);
  });
});
