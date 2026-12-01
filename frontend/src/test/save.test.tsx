// T51a: an answer's Save menu acts on the answer its view shows; a cut-off answer says it was cut off.

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Log } from "../components/Log";
import conversation from "../fixtures/conversation.json";
import type { Conversation, Turn } from "../types";
import { captureSaves, json, mockFetch } from "./mock";
import { textOf, unzip } from "./zip";

const garden = conversation as unknown as Conversation;
const A_TEXT = "Answer A\n\n```html\n<p>MARKER_ALPHA</p>\n```\n";

/** The recorded conversation, its first turn's answer replaced (synthetic) and its fields changed. */
const withFirst = (change: Partial<Turn>): Conversation => ({
  ...garden, turns: [{ ...garden.turns[0], check: null, citations: [], sentences: [], ...change }, ...garden.turns.slice(1)],
});

const choose = (turn: HTMLElement, item: string) => {
  fireEvent.click(turn.querySelector<HTMLElement>(".foot-actions .save-answer > button")!); // not a code block's Save
  fireEvent.click(within(turn).getByRole("menuitem", { name: item }));
};

describe("the cut-off notice", () => {
  it("says a kept answer stopped at the configured output limit, and only that turn", () => {
    render(<Log conversation={withFirst({ answer_finish_reason: "length", max_output_tokens: 1536 })} live={null} ended={new Map()} />);
    const first = screen.getByRole("region", { name: "turn 1" });
    expect(first.querySelector(".meta.warn.cutoff")!.textContent).toBe(
      "Stopped at the output limit (configured limit: 1,536 tokens)");
    expect(document.querySelectorAll(".cutoff")).toHaveLength(1); // the recorded turns finished with "stop"
  });

  it("is absent when the answer ended with stop, or no finish was recorded", () => {
    for (const reason of ["stop", null]) {
      const { unmount } = render(<Log conversation={withFirst({ answer_finish_reason: reason })} live={null} ended={new Map()} />);
      expect(document.querySelector(".cutoff")).toBeNull();
      unmount();
    }
  });
});

describe("saving an answer", () => {
  it("cancels a pending print when a retry replaces the selected answer", async () => {
    vi.useFakeTimers();
    const print = vi.fn();
    vi.stubGlobal("print", print);
    try {
      const { rerender } = render(<div className="app"><Log conversation={withFirst({ answer_text: A_TEXT })}
        live={null} ended={new Map()} /></div>);
      choose(screen.getByRole("region", { name: "turn 1" }), "PDF (print)");
      rerender(<div className="app"><Log conversation={withFirst({ answer_message_id: "synthetic-replacement", answer_text: "Replacement answer" })}
        live={null} ended={new Map()} /></div>);
      await act(() => vi.runAllTimersAsync());
      expect(print).not.toHaveBeenCalled();
      expect(document.querySelector(".app")!.hasAttribute("data-print-answer")).toBe(false);
      expect(document.querySelector(".print-target")).toBeNull();
      choose(screen.getByRole("region", { name: "turn 1" }), "PDF (print)");
      await act(() => vi.runAllTimersAsync());
      expect(print).toHaveBeenCalledOnce();
      expect(document.querySelector(".app")!.getAttribute("data-print-answer")).toBe("synthetic-replacement");
    } finally {
      vi.useRealTimers();
    }
  });

  it("offers Markdown, PDF and Word in a menu that closes on Escape and on an outside click", () => {
    render(<Log conversation={garden} live={null} ended={new Map()} />);
    const first = screen.getByRole("region", { name: "turn 1" });
    const trigger = within(first.querySelector<HTMLElement>(".foot-actions")!).getByRole("button", { name: "Save" });
    fireEvent.click(trigger);
    expect(within(first).getAllByRole("menuitem").map((m) => m.textContent)).toEqual(
      ["Markdown (.md)", "PDF (print)", "Word (.docx)"]);
    fireEvent.keyDown(within(first).getByRole("menu"), { key: "Escape" });
    expect(within(first).queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(trigger);
    fireEvent.click(trigger);
    fireEvent.mouseDown(document.body);
    expect(within(first).queryByRole("menu")).toBeNull();
  });

  it("saves the stored Markdown under the answer's id", async () => {
    const turn = garden.turns[0];
    const calls = mockFetch({ "GET /api/turns/*/answers/*/export": () => new Response(A_TEXT, { headers: { "content-type": "text/markdown; charset=utf-8" } }) });
    const saves = captureSaves();
    render(<Log conversation={garden} live={null} ended={new Map()} />);
    choose(screen.getByRole("region", { name: "turn 1" }), "Markdown (.md)");
    await waitFor(() => expect(saves).toHaveLength(1));
    expect(calls.map((c) => c.url)).toEqual([`/api/turns/${turn.id}/answers/${turn.answer_message_id}/export`]);
    expect(saves[0].name).toBe(`answer-${turn.answer_message_id}.md`);
    expect(await saves[0].blob.text()).toBe(A_TEXT);
  });

  it("from a view of answer A after a retry kept B: the server refuses, and the page's own files hold A", async () => {
    const message = "this answer is no longer the one kept for its turn; reload the conversation";
    const calls = mockFetch({
      "GET /api/turns/*/answers/*/export": () => json({ error: { code: "answer_replaced", message } }, 409),
    });
    const saves = captureSaves();
    const onFocus = vi.fn();
    render(<Log conversation={withFirst({ answer_text: A_TEXT })} live={null} ended={new Map()} onFocusTurn={onFocus} />);
    const first = screen.getByRole("region", { name: "turn 1" });

    choose(first, "Markdown (.md)");
    expect(await within(first).findByText(message)).toBeTruthy();
    expect(within(first).getByText(message).className).toContain("meta warn");
    expect(saves).toHaveLength(0);
    expect(calls).toHaveLength(1);

    choose(first, "Word (.docx)");
    await waitFor(() => expect(saves.length).toBe(1));
    expect(within(first).queryByText(message)).toBeNull(); // a later save clears the refusal
    expect(saves[0].name).toBe(`answer-${garden.turns[0].answer_message_id}.docx`);
    expect(saves[0].blob.type).toBe("application/vnd.openxmlformats-officedocument.wordprocessingml.document");
    const document_ = textOf(unzip(new Uint8Array(await saves[0].blob.arrayBuffer())), "word/document.xml");
    expect(document_).toContain("MARKER_ALPHA");

    fireEvent.click(within(first.querySelector(".md-codeblock") as HTMLElement).getByRole("button", { name: "Save" }));
    expect(saves[1].name).toBe(`answer-${garden.turns[0].answer_message_id}-block-0.html`);
    expect(await saves[1].blob.text()).toBe("<p>MARKER_ALPHA</p>");
    expect(calls).toHaveLength(1); // Word and the block were made without asking the server
    expect(onFocus).not.toHaveBeenCalled(); // saving is not focusing the turn
  });

  it("prints only the chosen answer: marks it, prints once, and clears the mark after printing", async () => {
    const print = vi.fn();
    vi.stubGlobal("print", print);
    const { container } = render(<div className="app"><Log conversation={garden} live={null} ended={new Map()} /></div>);
    const app = container.querySelector(".app")!;
    const second = screen.getByRole("region", { name: "turn 2" });
    choose(second, "PDF (print)");
    await waitFor(() => expect(print).toHaveBeenCalledTimes(1));
    expect(app.getAttribute("data-print-answer")).toBe(garden.turns[1].answer_message_id);
    expect([...container.querySelectorAll(".turn.print-target")]).toEqual([second]);

    await act(async () => window.dispatchEvent(new Event("afterprint")));
    expect(app.hasAttribute("data-print-answer")).toBe(false);
    expect(container.querySelector(".print-target")).toBeNull();
    await new Promise((r) => setTimeout(r, 10));
    expect(print).toHaveBeenCalledTimes(1);
  });

  it("is not offered on a turn without a kept answer", () => {
    render(<Log conversation={withFirst({ answer_text: null, answer_message_id: null })} live={null} ended={new Map()} />);
    const first = screen.getByRole("region", { name: "turn 1" });
    expect(within(first).queryByRole("button", { name: "Save" })).toBeNull();
  });
});
