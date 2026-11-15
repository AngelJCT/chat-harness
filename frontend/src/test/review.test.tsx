// Regression tests for the page defects found in the review of 2026-11-13.

import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { stream } from "../api";
import { App } from "../App";
import { Answer } from "../components/Answer";
import { Composer } from "../components/Chrome";
import { Log } from "../components/Log";
import bindings from "../fixtures/bindings.json";
import candidates from "../fixtures/candidates.json";
import conversation from "../fixtures/conversation.json";
import conversations from "../fixtures/conversations.json";
import maintenance from "../fixtures/maintenance.json";
import memory from "../fixtures/memory.json";
import memoryOff from "../fixtures/memory_off.json";
import sources from "../fixtures/sources.json";
import completed from "../fixtures/stream_completed.json";
import diagnostics from "../fixtures/diagnostics.json";
import { parse } from "../markdown";
import { marked, watched, type Mark } from "../trace";
import type { Conversation, PendingAttachment, StreamEvent } from "../types";
import { deferred, events, json, mockFetch, type Route } from "./mock";

afterEach(() => {
  vi.unstubAllGlobals();
  watched.clear();
});

const garden = conversation as unknown as Conversation;
const noop = () => {};
const reads: Record<string, Route> = {
  "GET /api/bindings": bindings,
  "GET /api/conversations": conversations,
  "GET /api/maintenance": maintenance,
  "GET /api/memory": memory,
  "GET /api/candidates": candidates,
};
const waiting: PendingAttachment = { name: "notes.md", bytes: 153, sha256: "ab".repeat(32), passages: 2, waits_s: 600 };
const file = (name = "notes.md") => new File(["# Harbor notes\n\nThe ferry has 42 berths.\n"], name, { type: "text/markdown" });

describe("a link whose address holds brackets", () => {
  it("keeps its closing bracket in the address and out of the text", () => {
    const url = "https://en.wikipedia.org/wiki/Python_(programming_language)";
    const text = `See [Python](${url}) now.`;
    const { marks } = parse(text);
    expect(marks.link[text.indexOf("Python")]).toBe(url);
    const { container } = render(<Answer text={text} />);
    expect(container.querySelector("a")!.getAttribute("href")).toBe(url);
    expect(container.textContent).toBe("See Python now.");
  });
});

describe("the live margin's citation notches", () => {
  const ev = (text: string) => ({ event: "text_delta", data: { text } }) as StreamEvent;
  const notches = (answer: string) =>
    marked([{ kind: "writing", at: 0 }] as Mark[], ev(answer), 10, "", answer).filter((m) => m.kind === "cite").length;

  it("count citation markers as the answer check reads them, and nothing else in brackets", () => {
    expect(notches("One [S1]. Two [S1, S3]. Three [S2-S4]. Four [t2:S1]. Five [any of S1, S2].")).toBe(5);
    expect(notches("See the [AWS S3 bucket] and [the S3 docs](https://example.invalid) and arr[S].")).toBe(0);
  });
});

describe("a stream that ends after the server said why", () => {
  it("is not also reported as a lost connection", async () => {
    mockFetch({ "POST /api/x": () => events('event: error\ndata: {"message":"the attempt\'s outcome was not recorded"}\n\n') });
    const seen: StreamEvent[] = [];
    expect(await stream("/api/x", {}, (e) => seen.push(e))).toEqual({ ok: true, data: null });
    expect(seen.map((e) => e.event)).toEqual(["error"]);
  });
});

describe("attaching a file", () => {
  it("a message sent while the file is still being read waits for it, in one conversation", async () => {
    const reading = deferred<Response>();
    const calls = mockFetch({ ...reads,
      "POST /api/conversations": () => json(memoryOff, 201),
      "PUT /api/conversations/*/attachment": () => reading.promise,
      "POST /api/conversations/*/messages": () => events(completed.sse),
      "GET /api/conversations/*": memoryOff,
      "GET /api/turns/*/diagnostics": diagnostics,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    expect((await screen.findByRole("status")).textContent).toContain("reading the file…");
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "About this file" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    await act(async () => new Promise((r) => setTimeout(r, 30)));
    expect(calls.some((c) => c.url.endsWith("/messages"))).toBe(false); // held back: the file is not there yet
    await act(async () => reading.resolve(json({ attachment: waiting })));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/messages"))).toBe(true));
    const order = calls.filter((c) => c.method !== "GET").map((c) => `${c.method} ${c.url.replace(memoryOff.id, "ID")}`);
    expect(order).toEqual(["POST /api/conversations", "PUT /api/conversations/ID/attachment", "POST /api/conversations/ID/messages"]);
  });

  it("stops offering the file once the turn that took it has begun", async () => {
    let held: PendingAttachment | null = waiting;
    mockFetch({ ...reads,
      "POST /api/conversations": () => json(memoryOff, 201),
      "PUT /api/conversations/*/attachment": () => json({ attachment: waiting }),
      "POST /api/conversations/*/messages": () => {
        held = null;
        return events(completed.sse.slice(0, completed.sse.indexOf("\n\n", completed.sse.indexOf("event: turn")) + 2));
      },
      "GET /api/conversations/*": () => json({ ...memoryOff, attachment: held }),
      "GET /api/turns/*/diagnostics": diagnostics,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file()] } });
    expect(await screen.findByRole("button", { name: "Remove notes.md" })).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "About this file" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Remove notes.md" })).toBeNull());
  });

  it("starts no conversation for a kind of file that is never read", async () => {
    const calls = mockFetch({ ...reads, "POST /api/conversations": () => json(memoryOff, 201) });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("File to attach"), { target: { files: [file("photo.png")] } });
    expect(await screen.findByText(/not attached: photo.png: only .md, .txt, .html and .pdf files are read/)).toBeTruthy();
    expect(calls.some((c) => c.method === "POST" || c.method === "PUT")).toBe(false);
  });

  it("says a file is being read, in place of the one already waiting", () => {
    render(<Composer busy={false} onSend={noop} onStop={noop} onRetry={noop} onAttach={noop}
      onDetach={noop} attachment={waiting} attaching="other.pdf" />);
    expect(screen.getByRole("status").textContent).toBe("other.pdfreading the file… a message sent now waits for it");
  });
});

describe("the lens in proof view", () => {
  it("stays put while the pointer crosses the pieces of one sentence, and goes when it leaves it", async () => {
    mockFetch({ "GET /api/turns/*/sources": sources });
    const { container } = render(<Log conversation={garden} live={null} ended={new Map()} proof />);
    const cite = container.querySelector<HTMLAnchorElement>(".msg a.cite")!;
    const sentence = cite.closest<HTMLElement>("[data-s]")!.dataset.s;
    const pieces = [...cite.closest(".msg")!.querySelectorAll<HTMLElement>(`[data-s="${sentence}"]`)];
    expect(pieces.length).toBeGreaterThan(1); // the words, and the marker inside its brackets
    fireEvent.mouseOver(pieces[0]);
    const card = await screen.findByRole("tooltip");
    fireEvent.mouseOut(pieces[0], { relatedTarget: pieces[1] }); // across an edge inside the sentence
    fireEvent.mouseOver(pieces[1]);
    expect(screen.getByRole("tooltip")).toBe(card); // the same card, not a new one that starts reading again
    const other = [...container.querySelectorAll<HTMLElement>(".msg [data-s]")].find((e) => e.dataset.s !== sentence)!;
    fireEvent.mouseOut(pieces[1], { relatedTarget: other });
    expect(screen.queryByRole("tooltip")).toBeNull();
  });
});

describe("deleting a conversation", () => {
  it("drops the passages this page had read", async () => {
    const { forgetPassages } = await import("../components/Log");
    const calls = mockFetch({ "GET /api/turns/*/sources": sources });
    const { container } = render(<Log conversation={garden} live={null} ended={new Map()} />);
    const cite = container.querySelector<HTMLAnchorElement>("a.cite")!;
    const read = () => calls.filter((c) => c.url.endsWith("/sources")).length;
    fireEvent.mouseOver(cite);
    await waitFor(() => expect(document.querySelector(".cite-preview .cp-text")).toBeTruthy());
    fireEvent.mouseOut(cite);
    const before = read();
    fireEvent.mouseOver(cite);
    fireEvent.mouseOut(cite);
    expect(read()).toBe(before); // kept, as long as nothing was deleted
    forgetPassages();
    fireEvent.mouseOver(cite);
    await waitFor(() => expect(read()).toBe(before + 1)); // read again: the page no longer held it
  });
});
