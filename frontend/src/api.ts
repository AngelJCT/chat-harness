// The harness API, same origin. Every call returns what the server said; nothing is assumed on success.

import type { ApiError, StreamEvent } from "./types";

export type Result<T> = { ok: true; data: T } | { ok: false; status: number; error: ApiError };

const enc = encodeURIComponent;
export const path = {
  conversation: (id: string) => `/api/conversations/${enc(id)}`,
  conversations: (archived: boolean, cursor?: string, limit?: number) => {
    const params = new URLSearchParams();
    if (archived) params.set("archived", "true");
    if (cursor) params.set("cursor", cursor);
    if (limit !== undefined) params.set("limit", String(limit));
    const query = params.toString();
    return query ? `/api/conversations?${query}` : "/api/conversations";
  },
  deletion: (id: string) => `/api/conversations/${enc(id)}/deletion`,
  export: (id: string) => `/api/conversations/${enc(id)}/export`,
  messages: (id: string) => `/api/conversations/${enc(id)}/messages`,
  attachment: (id: string) => `/api/conversations/${enc(id)}/attachment`,
  continueAnswer: (id: string) => `/api/conversations/${enc(id)}/continue`,
  continueCode: (id: string) => `/api/conversations/${enc(id)}/continue-code`,
  retry: (id: string) => `/api/conversations/${enc(id)}/retry`,
  suggest: (id: string) => `/api/conversations/${enc(id)}/suggest`,
  grants: (id: string) => `/api/conversations/${enc(id)}/grants`,
  cancel: (attempt: string) => `/api/attempts/${enc(attempt)}/cancel`,
  resetCache: (binding: string) => `/api/bindings/${enc(binding)}/reset-cache`,
  verifyCounting: (binding: string) => `/api/bindings/${enc(binding)}/verify-counting`,
  memory: (id: string) => `/api/memory/${enc(id)}`,
  feedback: "/api/feedback",
  undo: (id: string) => `/api/memory/${enc(id)}/undo`,
  pin: (id: string, pinned: boolean) => `/api/memory/${enc(id)}/${pinned ? "pin" : "unpin"}`,
  pins: "/api/memory/pins",
  candidate: (id: string, action: "accept" | "reject" | "erase") => `/api/candidates/${enc(id)}/${action}`,
  diagnostics: (turn: string) => `/api/turns/${enc(turn)}/diagnostics`,
  sources: (turn: string) => `/api/turns/${enc(turn)}/sources`,
  answerExport: (turn: string, answer: string) => `/api/turns/${enc(turn)}/answers/${enc(answer)}/export`,
  preview: (turn: string, answer: string, n: number) =>
    `/api/turns/${enc(turn)}/answers/${enc(answer)}/blocks/${n}/preview`,
  previewCheck: (turn: string, answer: string, n: number) =>
    `/api/turns/${enc(turn)}/answers/${enc(answer)}/blocks/${n}/preview/check`,
  interactivePreviewSessions: "/api/interactive-preview/sessions",
  interactivePreviewSession: (token: string) => `/api/interactive-preview/sessions/${enc(token)}`,
};

async function errorOf(response: Response): Promise<ApiError> {
  try {
    const body = await response.json();
    if (body && body.error) return body.error as ApiError;
  } catch {
    // not JSON
  }
  return { code: "http", message: `HTTP ${response.status}` };
}

/** One request and its outcome. `init` is built inside the try, so a body that cannot be written is a connection error too. */
async function send<T>(url: string, init: () => RequestInit): Promise<Result<T>> {
  let response: Response;
  try {
    response = await fetch(url, init());
  } catch (e) {
    return { ok: false, status: 0, error: { code: "connection", message: `connection: ${String(e)}` } };
  }
  if (!response.ok) return { ok: false, status: response.status, error: await errorOf(response) };
  try {
    return { ok: true, data: (await response.json()) as T };
  } catch {
    return { ok: false, status: response.status, error: { code: "invalid_response", message: "Could not read the server's response." } };
  }
}

export function request<T>(method: string, url: string, body?: unknown): Promise<Result<T>> {
  const headers: Record<string, string> = body === undefined ? {} : { "Content-Type": "application/json" };
  return send<T>(url, () => ({ method, headers, body: body === undefined ? undefined : JSON.stringify(body) }));
}

/** Sends a file's bytes as the request body (T27). Its name travels in a header, percent-encoded, not in the URL. */
export function upload<T>(url: string, file: File, operation?: string): Promise<Result<T>> {
  const headers: Record<string, string> = { "X-Attachment-Name": enc(file.name) };
  if (operation) headers["X-Attachment-Upload"] = operation;
  return send<T>(url, () => ({ method: "PUT", headers, body: file }));
}

export const get = <T>(url: string) => request<T>("GET", url);

/** A download's bytes as the server sent them (T51a), or its refusal. */
export async function fetchFile(url: string): Promise<Result<Blob>> {
  let response: Response;
  try {
    response = await fetch(url);
  } catch (e) {
    return { ok: false, status: 0, error: { code: "connection", message: `connection: ${String(e)}` } };
  }
  if (!response.ok) return { ok: false, status: response.status, error: await errorOf(response) };
  try {
    return { ok: true, data: await response.blob() };
  } catch (e) {
    return { ok: false, status: response.status, error: { code: "connection", message: `connection: ${String(e)}` } };
  }
}
export const post = <T>(url: string, body?: unknown) => request<T>("POST", url, body ?? {});

/** Splits server-sent event text into complete events; returns the events and the unfinished rest. */
export function parseEvents(buffer: string): { events: StreamEvent[]; rest: string } {
  const events: StreamEvent[] = [];
  let rest = buffer;
  let cut: number;
  while ((cut = rest.indexOf("\n\n")) >= 0) {
    const block = rest.slice(0, cut);
    rest = rest.slice(cut + 2);
    const kind = /^event: (.*)$/m.exec(block)?.[1];
    const data = /^data: (.*)$/m.exec(block)?.[1];
    if (kind && data !== undefined) events.push({ event: kind, data: JSON.parse(data) } as StreamEvent);
  }
  return { events, rest };
}

/** Starts a turn (or a retry) and hands each streamed event to `onEvent`. A refusal returns as an error: before
 * any event, or after the `stage` events of a turn whose web work had begun. */
export async function stream(url: string, body: unknown, onEvent: (e: StreamEvent) => void, signal?: AbortSignal): Promise<Result<null>> {
  const interrupted: Result<null> = { ok: false, status: 0, error: {
    code: "stream_interrupted", message: "Connection lost before completion was confirmed. Checking the saved answer.",
  } };
  const aborted = (): Result<null> => ({ ok: false, status: 0, error: { code: "aborted", message: "Stopped." } });
  let response: Response;
  try {
    response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body ?? {}),
      signal,
    });
  } catch {
    return signal?.aborted ? aborted() : interrupted;
  }
  if (!response.ok) return { ok: false, status: response.status, error: await errorOf(response) };
  if (!response.body) return interrupted;
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let reported = false; // the server said why the stream is ending (an `error` event), so its end is not a lost connection
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) return signal?.aborted ? aborted() : reported ? { ok: true, data: null } : interrupted;
      buffer += decoder.decode(value, { stream: true });
      const parsed = parseEvents(buffer);
      buffer = parsed.rest;
      for (const event of parsed.events) {
        // T17c: a turn refused after its web work began says so in the stream, with the body an HTTP refusal has.
        if (event.event === "refused") return { ok: false, status: event.data.status, error: event.data.error };
        onEvent(event);
        if (event.event === "error") reported = true;
        if (["completed", "failed", "cancelled"].includes(event.event)) return { ok: true, data: null };
      }
    }
  } catch {
    return signal?.aborted ? aborted() : interrupted;
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
