// The frozen thin client at /thin, run in jsdom against the same recorded API responses.

import { act, fireEvent, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import thinPage from "../../../src/chat_harness/web/index.html?raw";
import bindings from "../fixtures/bindings.json";
import candidates from "../fixtures/candidates.json";
import garden from "../fixtures/conversation.json";
import conversations from "../fixtures/conversations.json";
import maintenance from "../fixtures/maintenance.json";
import memory from "../fixtures/memory.json";
import memoryOff from "../fixtures/memory_off.json";
import completed from "../fixtures/stream_completed.json";
import { deferred, events, json, mockFetch, type Route } from "./mock";

const $ = (id: string) => document.getElementById(id) as HTMLElement;

/** Loads the page and runs its script, as a browser would; its maintenance poll is not started. */
function openThinClient() {
  vi.spyOn(globalThis, "setInterval").mockReturnValue(0 as unknown as ReturnType<typeof setInterval>);
  document.documentElement.innerHTML = new DOMParser().parseFromString(thinPage, "text/html").documentElement.innerHTML;
  const script = document.querySelector("script")?.textContent ?? "";
  new Function(script)();
}

describe("the thin client", () => {
  it("sends to a conversation just started, even before the server has answered the start", async () => {
    const started = deferred<Response>();
    const calls = mockFetch({
      "GET /api/bindings": bindings,
      "GET /api/conversations": conversations,
      "GET /api/memory": memory,
      "GET /api/candidates": candidates,
      "GET /api/maintenance": maintenance,
      [`GET /api/conversations/${garden.id}`]: garden,
      [`GET /api/conversations/${memoryOff.id}`]: memoryOff,
      "POST /api/conversations": () => started.promise,
      "POST /api/conversations/*/messages": () => events(completed.sse),
    } satisfies Record<string, Route>);
    openThinClient();
    await waitFor(() => expect(calls.some((c) => c.url === "/api/maintenance")).toBe(true));
    const gardenItem = [...$("conversations").children].find((li) => li.textContent?.startsWith(garden.title ?? ""));
    fireEvent.click(gardenItem as HTMLElement);
    await waitFor(() => expect($("scope").textContent).toBe("scope: General + project garden"));

    fireEvent.click($("new"));
    ($("text") as HTMLTextAreaElement).value = "for the new one";
    fireEvent.submit($("composer"));
    await act(async () => started.resolve(json(memoryOff, 201)));

    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/messages"))).toBe(true));
    expect(calls.filter((c) => c.url.endsWith("/messages")).map((c) => c.url)).toEqual([
      `/api/conversations/${memoryOff.id}/messages`,
    ]);
    await waitFor(() => expect(($("send") as HTMLButtonElement).disabled).toBe(false));
    expect($("log").textContent).toContain("for the new one");
  });

  const routes = (more: Record<string, Route> = {}) => ({
    "GET /api/bindings": bindings,
    "GET /api/conversations": conversations,
    "GET /api/memory": memory,
    "GET /api/candidates": candidates,
    "GET /api/maintenance": maintenance,
    [`GET /api/conversations/${garden.id}`]: garden,
    ...more,
  });

  async function openGarden(calls: { url: string }[]) {
    openThinClient();
    await waitFor(() => expect(calls.some((c) => c.url === "/api/maintenance")).toBe(true));
    const item = [...$("conversations").children].find((li) => li.textContent?.startsWith(garden.title ?? ""));
    fireEvent.click(item as HTMLElement);
    await waitFor(() => expect($("scope").textContent).toBe("scope: General + project garden"));
  }

  it("says why a turn was refused after its web work began (T17c)", async () => {
    const error = { code: "context_refused", message: "the sources do not fit this model's context" };
    const sse = `event: stage\ndata: {"stage":"searching"}\n\nevent: refused\ndata: ${JSON.stringify({ status: 422, error })}\n\n`;
    const calls = mockFetch(routes({ "POST /api/conversations/*/messages": () => events(sse) }));
    await openGarden(calls);

    ($("text") as HTMLTextAreaElement).value = "what changed this week?";
    fireEvent.submit($("composer"));

    await waitFor(() => expect($("log").textContent).toContain(`not sent: ${error.message}`));
    await waitFor(() => expect(($("send") as HTMLButtonElement).disabled).toBe(false));
  });

  it("keeps a binding's startup notes for the first turn that has them (T34)", async () => {
    const blocks = completed.sse.trim().split("\n\n");
    const withNotes = (notes: string[] | null) => blocks.map((b) => {
      if (!b.startsWith("event: turn\n")) return b + "\n\n";
      return `event: turn\ndata: ${JSON.stringify({ ...JSON.parse(b.slice(b.indexOf("data: ") + 6)), notes })}\n\n`;
    }).join("");
    const streams = [withNotes(null), withNotes(["warning: synthetic startup note"])];
    const calls = mockFetch(routes({ "POST /api/conversations/*/messages": () => events(streams.shift()!) }));
    await openGarden(calls);
    for (const [text, left] of [["2 + 2", 1], ["a second message", 0]] as const) {
      ($("text") as HTMLTextAreaElement).value = text;
      fireEvent.submit($("composer"));
      await waitFor(() => expect(streams).toHaveLength(left));
      await waitFor(() => expect(($("send") as HTMLButtonElement).disabled).toBe(false));
      expect($("log").textContent?.includes("synthetic startup note")).toBe(left === 0);
    }
  });

  it("lists a suggestion whose source message is gone", async () => {
    const orphan = { ...candidates.candidates[0], source_text: null };
    const calls = mockFetch(routes({ "GET /api/candidates": { ...candidates, candidates: [orphan] } }));
    await openGarden(calls);

    await waitFor(() => expect($("candidate-list").querySelector("textarea")?.value).toBe(orphan.text));
    expect($("candidate-list").querySelector(".source")?.textContent).toBe("");
  });

  it("places citations and flags by code points, a flag inside a flag as a mark inside its mark", async () => {
    const text = "😀 The ferry carried 4810 people [S1], see https://unsent.example/x for more. Plain end.";
    const at = (part: string) => [...text.slice(0, text.indexOf(part))].length; // as Python counts
    const span = (part: string) => ({ start: at(part), end: at(part) + [...part].length });
    const turn = {
      ...garden.turns[0],
      answer_text: text,
      citations: [{ ...garden.turns[0].citations[0], ...span("S1") }],
      check: {
        ...garden.turns[0].check,
        flags: [
          { ...span("https://unsent.example/x"), kind: "unsent_link", detail: "not a link that was sent" },
          { ...span("The ferry carried 4810 people [S1], see https://unsent.example/x for more."), kind: "unsupported", detail: "not in S1: 4810" },
        ],
      },
    };
    const calls = mockFetch(routes({ [`GET /api/conversations/${garden.id}`]: { ...garden, turns: [turn] } }));
    await openGarden(calls);

    const answer = $("log").querySelector(".msg.assistant") as HTMLElement;
    expect(answer.querySelector("a.cite")?.textContent).toBe("S1");
    const outer = answer.querySelector("mark.unsupported") as HTMLElement;
    const inner = outer.querySelector("mark.unsent_link") as HTMLElement;
    expect(inner.textContent).toBe("https://unsent.example/x");
    expect(outer.textContent).toBe("The ferry carried 4810 people [S1], see https://unsent.example/x[unsent_link] for more.");
    expect(answer.textContent).toBe(
      "😀 The ferry carried 4810 people [S1], see https://unsent.example/x[unsent_link] for more.[unsupported] Plain end.",
    );
  });
});
