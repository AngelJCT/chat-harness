// The turn stream: parsing, Stop, a partial answer that was not kept, and a host that was not granted.

import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { parseEvents, stream as readStream } from "../api";
import { App } from "../App";
import bindings from "../fixtures/bindings.json";
import candidates from "../fixtures/candidates.json";
import garden from "../fixtures/conversation.json";
import conversations from "../fixtures/conversations.json";
import memory from "../fixtures/memory.json";
import maintenance from "../fixtures/maintenance.json";
import memoryOff from "../fixtures/memory_off.json";
import notGranted from "../fixtures/not_granted.json";
import cancelled from "../fixtures/stream_cancelled.json";
import diagnostics from "../fixtures/diagnostics.json";
import completed from "../fixtures/stream_completed.json";
import type { StreamEvent } from "../types";
import { controlledStream, deferred, events, json, mockFetch, refusal, type Route } from "./mock";

const reads: Record<string, Route> = {
  "GET /api/bindings": bindings,
  "GET /api/conversations": conversations,
  "GET /api/maintenance": maintenance,
  "GET /api/memory": memory,
  "GET /api/candidates": candidates,
};

describe("parsing the stream", () => {
  it.each(["eof", "read error", "invalid JSON"])("reports %s before a terminal event as interrupted", async (failure) => {
    const incoming = controlledStream();
    vi.stubGlobal("fetch", async () => incoming.response);
    const seen: StreamEvent[] = [];
    const result = readStream("/synthetic", {}, (e) => seen.push(e));
    incoming.push('event: text_delta\ndata: {"text":"Partial"}\n\n');
    await waitFor(() => expect(seen).toHaveLength(1));
    if (failure === "read error") incoming.fail();
    else {
      if (failure === "invalid JSON") incoming.push("event: completed\ndata: broken\n\n");
      incoming.close();
    }
    await expect(result).resolves.toMatchObject({ ok: false, error: { code: "stream_interrupted" } });
  });

  it("gives the same events however the bytes are split", () => {
    const whole = parseEvents(completed.sse).events;
    expect(whole.map((e) => e.event).at(-1)).toBe("completed");
    for (const size of [1, 7, 64, 500]) {
      const got: StreamEvent[] = [];
      let buffer = "";
      for (let i = 0; i < completed.sse.length; i += size) {
        const parsed = parseEvents(buffer + completed.sse.slice(i, i + size));
        buffer = parsed.rest;
        got.push(...parsed.events);
      }
      expect(got).toEqual(whole);
    }
  });
});

describe("a turn in the app", () => {
  it.each(["completed", "failed"])("reconciles a dropped stream with its stored %s attempt", async (status) => {
    const incoming = controlledStream();
    const first = parseEvents(completed.sse).events[0];
    if (first.event !== "turn") throw new Error("fixture must start with turn");
    const savedTurn = { ...garden.turns[0], id: first.data.turn_id, last_attempt_status: status,
      answer_text: status === "completed" ? "The complete saved answer." : null };
    const calls = mockFetch({ ...reads,
      "POST /api/conversations": () => json(memoryOff, 201),
      "POST /api/conversations/*/messages": () => incoming.response,
      "GET /api/conversations/*": { ...memoryOff, turns: [savedTurn] },
      "GET /api/turns/*/diagnostics": { ...diagnostics, attempts: [{ ...diagnostics.attempts[0], id: first.data.attempt_id, status }] },
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Synthetic request" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/messages"))).toBe(true));
    await act(async () => incoming.push(completed.sse.split("\n\n")[0] +
      '\n\nevent: text_delta\ndata: {"text":"Unconfirmed partial"}\n\n'));
    await act(async () => incoming.close());
    await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
    expect(screen.queryByText("[partial: completion not confirmed]")).toBeNull();
    if (status === "completed") {
      expect(screen.getByText("The complete saved answer.")).toBeTruthy();
      expect(screen.queryByText("Unconfirmed partial")).toBeNull();
    } else {
      expect(screen.getByText("[partial: not kept as the answer]")).toBeTruthy();
      expect(screen.getByText("Stored attempt: failed")).toBeTruthy();
    }
  });

  it("shows a completion with no text as unanswered, not as an empty answer", async () => {
    const first = parseEvents(completed.sse).events[0];
    if (first.event !== "turn") throw new Error("fixture must start with turn");
    const end = { status: "completed", summary: "completed · no answer text · finish: length · usage: unknown · attempt 1/2",
      warnings: [], finish_reason: "length", interrupted: false, answer: false, error: null };
    const sse = completed.sse.split("\n\n")[0] + `\n\nevent: completed\ndata: ${JSON.stringify(end)}\n\n`;
    const savedTurn = { ...garden.turns[0], id: first.data.turn_id, last_attempt_status: "completed", answer_text: null,
      answer_message_id: null, check: null, citations: [] };
    mockFetch({ ...reads,
      "POST /api/conversations": () => json(memoryOff, 201),
      "POST /api/conversations/*/messages": () => events(sse),
      "GET /api/conversations/*": { ...memoryOff, turns: [savedTurn] },
      "GET /api/turns/*/diagnostics": refusal({ error: { code: "unknown_turn" } }, 404),
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Synthetic request" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText(/no answer text: the model finished without writing an answer \(finish: length\)/)).toBeTruthy();
    await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
    const turn = screen.getByRole("region", { name: "current turn" });
    expect(turn.querySelector(".msg.assistant")).toBeNull(); // no empty answer bubble
    expect(turn.textContent).toContain("Retry runs it again");
    expect((screen.getByRole("button", { name: "Retry" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it.each(["eof", "read error"])("marks an unconfirmed partial answer after %s and refreshes its stored state", async (failure) => {
    const incoming = controlledStream();
    const calls = mockFetch({
      ...reads,
      "POST /api/conversations": () => json(memoryOff, 201),
      "POST /api/conversations/*/messages": () => incoming.response,
      "GET /api/conversations/*": memoryOff,
      "GET /api/turns/*/diagnostics": { ...diagnostics, attempts: [] },
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Synthetic request" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/messages"))).toBe(true));
    const turn = completed.sse.split("\n\n")[0];
    await act(async () => incoming.push(turn + '\n\nevent: text_delta\ndata: {"text":"Unconfirmed answer"}\n\n'));
    await act(async () => failure === "eof" ? incoming.close() : incoming.fail());
    expect(await screen.findByText("[partial: completion not confirmed]")).toBeTruthy();
    expect(screen.queryByText(/not sent:/)).toBeNull();
    await waitFor(() => expect(calls.some((c) => c.method === "GET" && c.url === `/api/conversations/${memoryOff.id}`)).toBe(true));
    await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
  });

  it("keeps a background stream in its chat and preserves navigation when it finishes", async () => {
    const incoming = controlledStream();
    const a = { ...memoryOff, id: "conv_a", title: "Chat A", system_prompt: "Synthetic A", turns: [] };
    const b = { ...memoryOff, id: "conv_b", title: "Chat B", system_prompt: "Synthetic B", turns: [] };
    const calls = mockFetch({
      ...reads,
      "GET /api/conversations": { conversations: [a, b] },
      "GET /api/conversations/conv_a": a,
      "GET /api/conversations/conv_b": b,
      "POST /api/conversations/conv_a/messages": () => incoming.response,
    });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /Chat A/ }));
    await screen.findByText("system: Synthetic A");
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Request for A" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/messages"))).toBe(true));
    const blocks = completed.sse.trim().split("\n\n");
    await act(async () => incoming.push(blocks[0] + "\n\n"));
    fireEvent.click(screen.getByRole("button", { name: /Chat B/ }));
    await screen.findByText("system: Synthetic B");
    await act(async () => incoming.push('event: text_delta\ndata: {"text":"Answer for A only"}\n\n'));
    expect(screen.queryByText("Answer for A only")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Chat A/ }));
    expect(await screen.findByText("Answer for A only")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Chat B/ }));
    await screen.findByText("system: Synthetic B");
    await act(async () => { incoming.push(blocks.at(-1)! + "\n\n"); incoming.close(); });
    await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
    expect(screen.getByText("system: Synthetic B")).toBeTruthy();
    expect(screen.queryByText("Answer for A only")).toBeNull();
  });

  it("ignores an older conversation load that returns after the user's latest selection", async () => {
    const pending = deferred<Response>();
    const a = { ...memoryOff, id: "conv_a", title: "Chat A", system_prompt: "Synthetic A", turns: [] };
    const b = { ...memoryOff, id: "conv_b", title: "Chat B", system_prompt: "Synthetic B", turns: [] };
    mockFetch({ ...reads, "GET /api/conversations": { conversations: [a, b] },
      "GET /api/conversations/conv_a": () => pending.promise, "GET /api/conversations/conv_b": b });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /Chat A/ }));
    fireEvent.click(screen.getByRole("button", { name: /Chat B/ }));
    await screen.findByText("system: Synthetic B");
    await act(async () => pending.resolve(json(a)));
    expect(screen.getByText("system: Synthetic B")).toBeTruthy();
  });

  it("stops the running attempt and keeps the partial text marked as not kept", async () => {
    const stream = controlledStream();
    const [turnBlock, ...rest] = cancelled.sse.trim().split("\n\n");
    const attemptId = (parseEvents(turnBlock + "\n\n").events[0].data as { attempt_id: string }).attempt_id;
    const calls = mockFetch({
      ...reads,
      "POST /api/conversations": () => json(memoryOff, 201),
      "POST /api/conversations/*/messages": () => stream.response,
      "POST /api/attempts/*/cancel": { cancelled: attemptId },
      "GET /api/conversations/*": memoryOff,
      "GET /api/turns/*/diagnostics": refusal({ error: { code: "unknown_turn" } }, 404),
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Answer slowly please" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/messages"))).toBe(true));
    await act(async () => stream.push(turnBlock + "\n\n" + rest[0] + "\n\n" + rest[1] + "\n\n"));
    const stop = screen.getByRole("button", { name: "Stop" }) as HTMLButtonElement;
    await waitFor(() => expect(stop.disabled).toBe(false));
    fireEvent.click(stop);
    expect(calls.at(-1)).toMatchObject({ method: "POST", url: `/api/attempts/${attemptId}/cancel` });

    await act(async () => {
      stream.push(rest.slice(2).join("\n\n") + "\n\n");
      stream.close();
    });
    await screen.findByText(/\[partial: not kept as the answer\]/);
    expect(screen.getByText(/^cancelled · partial answer not kept/)).toBeTruthy();
    expect(screen.getByRole("region", { name: "current turn" }).textContent).toContain("A fix");
    await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
  });

  it("does not send history to a host the user declines to grant", async () => {
    const calls = mockFetch({
      ...reads,
      "POST /api/conversations": () => json(memoryOff, 201),
      "POST /api/conversations/*/messages": refusal(notGranted, 403),
      "GET /api/conversations/*": memoryOff,
    });
    vi.spyOn(window, "confirm").mockReturnValue(false);
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "again" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByText("not sent: fixture.invalid is not granted for this conversation")).toBeTruthy();
    expect(calls.some((c) => c.url.endsWith("/grants"))).toBe(false);
  });

  it("sends to a conversation just started, even before the server has answered the start", async () => {
    const started = deferred<Response>();
    const calls = mockFetch({
      ...reads,
      "POST /api/conversations": () => started.promise,
      "POST /api/conversations/*/messages": () => events(completed.sse),
      [`GET /api/conversations/${garden.id}`]: garden,
      [`GET /api/conversations/${memoryOff.id}`]: memoryOff,
      "GET /api/turns/*/diagnostics": refusal({ error: { code: "unknown_turn" } }, 404),
    });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /What did the b11669 release add\?/ }));
    await screen.findByText("scope: General + project garden");

    fireEvent.click(screen.getByRole("button", { name: "Start new conversation" }));
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "for the new one" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await act(async () => started.resolve(json(memoryOff, 201)));

    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/messages"))).toBe(true));
    expect(calls.filter((c) => c.url.endsWith("/messages")).map((c) => c.url)).toEqual([
      `/api/conversations/${memoryOff.id}/messages`,
    ]);
    expect(calls.filter((c) => c.method === "POST" && c.url === "/api/conversations")).toHaveLength(1);
  });

  it("starts the first conversation with the sidebar's options when Send comes before New conversation", async () => {
    const calls = mockFetch({
      ...reads,
      "POST /api/conversations": () => json(memoryOff, 201),
      "POST /api/conversations/*/messages": () => events(completed.sse),
      [`GET /api/conversations/${memoryOff.id}`]: memoryOff,
      "GET /api/turns/*/diagnostics": refusal({ error: { code: "unknown_turn" } }, 404),
    });
    render(<App />);
    await screen.findByRole("button", { name: /What did the b11669 release add\?/ });
    fireEvent.change(screen.getByLabelText("Web for the new conversation"), { target: { value: "off" } });
    fireEvent.change(screen.getByLabelText("Project"), { target: { value: " garden " } });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "first message" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/messages"))).toBe(true));
    expect(calls.filter((c) => c.method === "POST" && c.url === "/api/conversations").map((c) => c.body))
      .toEqual([{ system_prompt: null, project: "garden", memory_enabled: true, web_mode: "off" }]);
    expect(screen.getByLabelText<HTMLSelectElement>("Web for the new conversation").value).toBe("auto"); // used once
  });
});
