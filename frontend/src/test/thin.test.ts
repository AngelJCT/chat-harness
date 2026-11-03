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
});
