// A fetch double that answers from the recorded API fixtures (tests/test_ui_fixtures.py writes them).

import { vi } from "vitest";

export type Route = unknown | ((init?: RequestInit) => Response | Promise<Response>);

export interface Call {
  method: string;
  url: string;
  body: unknown;
}

export const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

export const events = (text: string) => new Response(text, { headers: { "content-type": "text/event-stream" } });

/** A fixture recorded with a non-2xx status holds the error body; this gives it that status. */
export const refusal = (body: { error: { code: string } }, status: number) => () => json(body, status);

function matches(pattern: string, key: string): boolean {
  const re = new RegExp("^" + pattern.split("*").map((p) => p.replace(/[.?+^$()[\]{}|\\]/g, "\\$&")).join("[^/?]+") + "$");
  return re.test(key);
}

/** Routes are "METHOD /path", where * stands for one path segment. Unrouted calls get a 404. */
export function mockFetch(routes: Record<string, Route>): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const key = `${method} ${url}`;
      // A JSON body is parsed; any other body (a file, T27) is kept as it was sent.
      calls.push({ method, url, body: typeof init?.body === "string" ? JSON.parse(init.body) : init?.body ?? undefined });
      const pattern = Object.keys(routes).find((p) => matches(p, key));
      if (pattern === undefined) return json({ error: { code: "not_found", message: `no fixture for ${key}` } }, 404);
      const route = routes[pattern];
      return typeof route === "function" ? (route as (init?: RequestInit) => Response | Promise<Response>)(init) : json(route);
    }),
  );
  return calls;
}

/** A promise the test resolves itself, to see what is on screen before the server has answered. */
export function deferred<T>(): { promise: Promise<T>; resolve: (value: T) => void } {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((r) => (resolve = r));
  return { promise, resolve };
}

/** A streamed response whose chunks the test pushes. */
export function controlledStream() {
  let controller!: ReadableStreamDefaultController<Uint8Array>;
  const body = new ReadableStream<Uint8Array>({ start: (c) => (controller = c) });
  const encoder = new TextEncoder();
  return {
    response: new Response(body, { headers: { "content-type": "text/event-stream" } }),
    push: (text: string) => controller.enqueue(encoder.encode(text)),
    close: () => controller.close(),
    fail: () => controller.error(new TypeError("synthetic body disconnect")),
  };
}
