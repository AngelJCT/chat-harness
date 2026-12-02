// The turn stream: parsing, Stop, a partial answer that was not kept, and a host that was not granted.

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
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

/** The stream up to and including its `turn` event: a turn with web work sends its stages first (T17c). */
const throughTurn = (sse: string) => sse.slice(0, sse.indexOf("\n\n", sse.indexOf("event: turn")));

describe("a turn in the app", () => {
  it.each(["completed", "failed"])("reconciles a dropped stream with its stored %s attempt", async (status) => {
    const incoming = controlledStream();
    const first = parseEvents(completed.sse).events.find((e) => e.event === "turn")!;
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
    await act(async () => incoming.push(throughTurn(completed.sse) +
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

  it("keeps a binding's startup notes for the first turn that has them (T34)", async () => {
    // A computed turn asks the runtime nothing, so its binding is not prepared yet and its notes are null.
    const withNotes = (notes: string[] | null) => parseEvents(completed.sse).events
      .map((e) => `event: ${e.event}\ndata: ${JSON.stringify(e.event === "turn" ? { ...e.data, notes } : e.data)}\n\n`).join("");
    const streams = [withNotes(null), withNotes(["warning: synthetic startup note"])];
    mockFetch({ ...reads,
      "POST /api/conversations": () => json(memoryOff, 201),
      "POST /api/conversations/*/messages": () => events(streams.shift()!),
      "GET /api/conversations/*": memoryOff,
      "GET /api/turns/*/diagnostics": refusal({ error: { code: "unknown_turn" } }, 404),
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    const send = async (text: string) => {
      fireEvent.change(screen.getByLabelText("Message"), { target: { value: text } });
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
      await waitFor(() => expect(streams).toHaveLength(text === "2 + 2" ? 1 : 0));
      await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
    };
    await send("2 + 2");
    expect(screen.queryByText(/synthetic startup note/)).toBeNull();
    await send("Synthetic request");
    expect((await screen.findAllByText(/synthetic startup note/)).length).toBeGreaterThan(0);
  });

  it("shows a completion with no text as unanswered, not as an empty answer", async () => {
    const first = parseEvents(completed.sse).events.find((e) => e.event === "turn")!;
    if (first.event !== "turn") throw new Error("fixture must start with turn");
    const end = { status: "completed", summary: "completed · no answer text · finish: length · usage: unknown · attempt 1/2",
      warnings: [], finish_reason: "length", interrupted: false, answer: false, error: null };
    const sse = throughTurn(completed.sse) + `\n\nevent: completed\ndata: ${JSON.stringify(end)}\n\n`;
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
    const turn = throughTurn(completed.sse);
    await act(async () => incoming.push(turn + '\n\nevent: text_delta\ndata: {"text":"Unconfirmed answer"}\n\n'));
    await act(async () => failure === "eof" ? incoming.close() : incoming.fail());
    expect(await screen.findByText("[partial: completion not confirmed]")).toBeTruthy();
    expect(screen.queryByText(/not sent:/)).toBeNull();
    await waitFor(() => expect(calls.some((c) => c.method === "GET" && c.url === `/api/conversations/${memoryOff.id}`)).toBe(true));
    await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
  });

  it("offers Web and memory in the message box before any conversation, and starts the first one with them", async () => {
    const calls = mockFetch({ ...reads,
      "POST /api/conversations": () => json({ ...memoryOff, web_mode: "off" }, 201),
      "POST /api/conversations/*/messages": () => events(completed.sse),
      "GET /api/conversations/*": { ...memoryOff, web_mode: "off" },
      "GET /api/turns/*/diagnostics": diagnostics,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    const web = screen.getByRole("group", { name: "Web mode" }); // in the message box, with nothing open
    expect(web.closest(".composer")).toBeTruthy();
    expect(within(web).getByRole("button", { name: "Auto" }).getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(within(web).getByRole("button", { name: "Off" }));
    // The sidebar's options are the same choice, not a second one.
    expect((screen.getByLabelText("Web for the new conversation") as HTMLSelectElement).value).toBe("off");
    const remember = within(web.closest(".composer") as HTMLElement).getByLabelText("Remember across chats") as HTMLInputElement;
    expect(remember.checked).toBe(true);
    fireEvent.click(remember);
    expect(calls.some((c) => c.method === "PATCH")).toBe(false); // nothing is stored until a conversation exists
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Synthetic request" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/messages"))).toBe(true));
    expect(calls.find((c) => c.method === "POST" && c.url === "/api/conversations")?.body)
      .toMatchObject({ web_mode: "off", memory_enabled: false });
    await waitFor(() => expect(
      within(screen.getByRole("group", { name: "Web mode" })).getByRole("button", { name: "Off" }).getAttribute("aria-pressed"),
    ).toBe("true"));
  });

  it("says in the tab's title that an answer finished while the tab was in the background", async () => {
    mockFetch({ ...reads,
      "POST /api/conversations": () => json(memoryOff, 201),
      "POST /api/conversations/*/messages": () => events(completed.sse),
      "GET /api/conversations/*": memoryOff,
      "GET /api/turns/*/diagnostics": diagnostics,
    });
    let hidden = true;
    Object.defineProperty(document, "hidden", { configurable: true, get: () => hidden });
    try {
      render(<App />);
      await screen.findByRole("option", { name: /hosted/ });
      fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Synthetic request" } });
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
      await waitFor(() => expect(document.title).toBe("● Answer ready · chat-harness"));
      hidden = false;
      act(() => void document.dispatchEvent(new Event("visibilitychange")));
      expect(document.title).toBe("chat-harness");
    } finally {
      delete (document as unknown as { hidden?: boolean }).hidden;
      document.title = "chat-harness";
    }
  });

  it("shows each stage before the model is called, then the turn, and a refusal after a stage as not sent", async () => {
    const incoming = controlledStream();
    const calls = mockFetch({ ...reads,
      "POST /api/conversations": () => json(memoryOff, 201),
      "POST /api/conversations/*/messages": () => incoming.response,
      "GET /api/conversations/*": memoryOff,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Synthetic request" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/messages"))).toBe(true));
    await act(async () => incoming.push('event: stage\ndata: {"stage":"searching","host":"search.example"}\n\n'));
    expect(screen.getByRole("status").textContent).toContain("searching on search.example");
    await act(async () => incoming.push('event: stage\ndata: {"stage":"reading","pages":3}\n\n'));
    expect(screen.getByRole("status").textContent).toContain("reading 3 pages");
    const refused = { status: 422, error: { code: "context_refused", message: "fixture refusal after the search" } };
    await act(async () => incoming.push(`event: refused\ndata: ${JSON.stringify(refused)}\n\n`));
    expect(await screen.findByText(/fixture refusal after the search/)).toBeTruthy();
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

  it("aborts a staged stream with Stop before turn arrives and protects root with ErrorBoundary", async () => {
    const incoming = controlledStream();
    const calls = mockFetch({
      ...reads,
      "POST /api/conversations": () => json(memoryOff, 201),
      "POST /api/conversations/*/messages": (init?: RequestInit) => {
        init?.signal?.addEventListener("abort", () => incoming.fail());
        return incoming.response;
      },
      "GET /api/conversations/*": memoryOff,
    });
    render(<App />);
    await screen.findByRole("option", { name: /hosted/ });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Search then stop" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/messages"))).toBe(true));
    await act(async () => incoming.push('event: stage\ndata: {"stage":"searching","host":"search.example"}\n\n'));
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
    expect(calls.some((c) => c.url.endsWith("/cancel"))).toBe(false);

    const { ErrorBoundary } = await import("../components/ErrorBoundary");
    const Boom = () => { throw new Error("widget crashed"); };
    const errSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    try {
      render(<ErrorBoundary><Boom /></ErrorBoundary>);
      expect(screen.getByRole("alert").textContent).toContain("widget crashed");
      expect(screen.getByRole("button", { name: "Reload" })).toBeTruthy();
    } finally {
      errSpy.mockRestore();
    }
  });

  it("ignores Enter while composing and preserves startup min_passage_words option in SettingsPanel", async () => {
    const { Composer } = await import("../components/Chrome");
    const { SettingsPanel } = await import("../components/SettingsPanel");
    const sent = vi.fn();
    render(<Composer busy={false} onSend={sent} onStop={() => {}} onRetry={() => {}} attachment={null} draft="comp" />);
    const box = screen.getByLabelText("Message");
    fireEvent.change(box, { target: { value: "日本語" } });
    fireEvent.keyDown(box, { key: "Enter", keyCode: 229, isComposing: true });
    expect(sent).not.toHaveBeenCalled();

    const baseWeb = {
      online: true, library: null, coverage_trigger: "off", corroboration: "off", query_form: "message",
      pronoun_subject: false, library_cue: "factual", unread_page: "snippet", fresh_pages: "cached",
      result_dates: "off", selection: "bm25", min_passage_words: 12, entity_check: false, release_model: false,
    };
    const settings = { web: baseWeb, context: { history_window: "fit", history_step: 4, history_digest: false, evidence_fit: "stop" }, computed: [], changed: [] };
    mockFetch({
      "PATCH /api/settings": () => json({ ...settings, web: { ...baseWeb, min_passage_words: 0 }, changed: ["web.min_passage_words"] }),
    });
    const view = render(<SettingsPanel settings={settings as never} busy={false} onChanged={(next) => {
      view.rerender(<SettingsPanel settings={next as never} busy={false} onChanged={() => {}} />);
    }} />);
    const select = screen.getByLabelText<HTMLSelectElement>("Shortest passage (words)");
    expect([...select.options].map((o) => o.value)).toContain("12");
    fireEvent.change(select, { target: { value: "0" } });
    await waitFor(() => expect(screen.getByLabelText<HTMLSelectElement>("Shortest passage (words)").value).toBe("0"));
    expect([...screen.getByLabelText<HTMLSelectElement>("Shortest passage (words)").options].map((o) => o.value)).toContain("12");
  });
});
