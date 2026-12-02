import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { InteractivePreviewPanel } from "../components/InteractivePreviewPanel";
import { Log } from "../components/Log";
import conversation from "../fixtures/conversation.json";
import type { Conversation, HarnessSettings, Turn } from "../types";
import { json } from "./mock";
import allowedPreview from "../../../src/chat_harness/preview_allowed.json";
import { mockFetch } from "./mock";

const target = { kind: "block" as const, turnId: "turn_x", answerId: "answer_x", n: 0 };
const session = { allowed: true, token: "tok", url: "http://127.0.0.1:9999/s/tok/index.html",
  origin: "http://127.0.0.1:9999", mappings: [{ from: "three", to: "three.module.js" }], line_count: 3, source_sha256: "x" };
const START = "POST /api/interactive-preview/sessions";
const STOP = "DELETE /api/interactive-preview/sessions/*";

function show(paused = false) {
  return render(<InteractivePreviewPanel target={target} paused={paused} onClose={() => {}} />);
}

describe("InteractivePreviewPanel", () => {
  it("starts a session, shows offline mappings and renders a scripts-only sandboxed iframe", async () => {
    const calls = mockFetch({ [START]: session, [STOP]: { stopped: true } });
    const { unmount } = show();
    expect(await screen.findByText(/Offline Three.js 0.180.0 mapped: three/)).toBeTruthy();
    const frame = document.querySelector("iframe")!;
    expect(frame.getAttribute("sandbox")).toBe("allow-scripts");
    expect(frame.getAttribute("sandbox")).not.toContain("allow-same-origin");
    expect(frame.getAttribute("src")).toBe(session.url);
    expect(calls[0].body).toEqual({ kind: "block", turn_id: "turn_x", answer_message_id: "answer_x", block_index: 0 });
    unmount();
    await waitFor(() => expect(calls.some(c => c.method === "DELETE" && c.url.includes("tok"))).toBe(true));
  });

  it("uses the multi-library label when non-Three.js assets are mapped", async () => {
    mockFetch({ [START]: { ...session, mappings: [
      { from: "https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js", to: "chartjs/chart.umd.min.js" },
      { from: "https://cdn.jsdelivr.net/npm/katex@0.16.21/dist/katex.min.css", to: "katex/katex.min.css" },
    ] }, [STOP]: { stopped: true } });
    show();
    expect(await screen.findByText(/Offline libraries mapped:/)).toBeTruthy();
    expect(screen.queryByText(/Offline Three.js 0.180.0 mapped:/)).toBeNull();
  });

  it("renders blocked pre-flight issues without an iframe", async () => {
    mockFetch({ [START]: { allowed: false, issues: ["external module import 'https://evil'", "fetch is not allowed"], mappings: [] } });
    show();
    expect(await screen.findByText("external module import 'https://evil'")).toBeTruthy();
    expect(screen.getByText("Blocked")).toBeTruthy();
    expect(document.querySelector("iframe")).toBeNull();
  });

  it("accepts only exact session messages and renders errors as text", async () => {
    mockFetch({ [START]: session, [STOP]: { stopped: true } });
    const fix = vi.fn();
    render(<InteractivePreviewPanel target={target} paused={false} onClose={() => {}} onFixError={fix} fileName="water.html" />);
    const frame = await waitFor(() => {
      const f = document.querySelector("iframe");
      if (!f) throw new Error("no frame");
      return f;
    });
    const valid = { type: "t59:error", session: "tok", kind: "error", message: "<b>boom</b>", line: null, source: null, location_kind: "unavailable" };
    for (const [origin, source, data] of [
      ["http://evil", frame.contentWindow, valid],
      ["null", null, valid],
      ["null", frame.contentWindow, { ...valid, session: "wrong" }],
    ] as const) {
      fireEvent(window, new MessageEvent("message", { origin, source: source as MessageEventSource, data }));
    }
    expect(screen.queryByText(/boom/)).toBeNull();
    fireEvent(window, new MessageEvent("message", { origin: "null", source: frame.contentWindow as MessageEventSource, data: valid }));
    expect(await screen.findByText(/<b>boom<\/b>/)).toBeTruthy();
    expect(screen.getByText(/source location unavailable/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Copy error" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Fix in chat" }));
    expect(fix.mock.calls[0][0]).toContain("Fix this preview error in water.html:");
    expect(fix.mock.calls[0][0]).toContain("error: <b>boom</b> (source location unavailable)");
    expect(screen.getByText(/<b>boom<\/b>/).tagName).not.toBe("B");
  });

  it("posts pause state and shows the paused banner", async () => {
    mockFetch({ [START]: session, [STOP]: { stopped: true } });
    const view = show(false);
    const frame = await waitFor(() => {
      const f = document.querySelector("iframe");
      if (!f) throw new Error("no frame");
      return f;
    });
    const posted = vi.spyOn(frame.contentWindow!, "postMessage");
    view.rerender(<InteractivePreviewPanel target={target} paused={true} onClose={() => {}} />);
    await waitFor(() => expect(document.querySelector(".interactive-paused")).toBeTruthy());
    expect(posted).toHaveBeenCalledWith({ type: "t59:pause", session: "tok", paused: true }, "*");
  });


  it("sends an already-true pause as soon as the iframe reports ready", async () => {
    mockFetch({ [START]: session, [STOP]: { stopped: true } });
    show(true);
    const frame = await waitFor(() => {
      const f = document.querySelector("iframe");
      if (!f) throw new Error("no frame");
      return f;
    });
    const posted = vi.spyOn(frame.contentWindow!, "postMessage");
    posted.mockClear();
    fireEvent(window, new MessageEvent("message", { origin: "null", source: frame.contentWindow as MessageEventSource,
      data: { type: "t59:ready", session: "tok" } }));
    await waitFor(() => expect(posted).toHaveBeenCalledWith({ type: "t59:pause", session: "tok", paused: true }, "*"));
  });


  it("isolates non-Escape key propagation inside the panel", async () => {
    mockFetch({ [START]: session, [STOP]: { stopped: true } });
    show();
    await screen.findByText("Running");
    const heard = vi.fn();
    window.addEventListener("keydown", heard);
    fireEvent.keyDown(document.querySelector(".interactive-preview-panel")!, { key: "j" });
    expect(heard).not.toHaveBeenCalled();
    window.removeEventListener("keydown", heard);
  });

  it("Stop deletes the session and closes", async () => {
    const calls = mockFetch({ [START]: session, [STOP]: { stopped: true } });
    const close = vi.fn();
    render(<InteractivePreviewPanel target={target} paused={false} onClose={close} />);
    await screen.findByText("Running");
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(close).toHaveBeenCalled();
    expect(calls.some(c => c.method === "DELETE" && c.url.includes("tok"))).toBe(true);
  });


  it("Log answers expose Run interactive, keep it exclusive with static preview, and hide it when archived", async () => {
    const base = conversation as unknown as Conversation;
    const text = "```html\n<p>interactive integration</p>\n```";
    const turn = { ...base.turns[0], answer_text: text, check: null, citations: [], sentences: [] } as Turn;
    const conv = { ...base, archived_at: null, turns: [turn, ...base.turns.slice(1)] } as Conversation;
    const settings = { preview: { offered: true } } as HarnessSettings;
    mockFetch({
      [START]: session,
      [STOP]: { stopped: true },
      "GET /api/turns/*/answers/*/blocks/*/preview/check": () => json({ cleaned: "<p>interactive integration</p>", removed: {}, allowed: allowedPreview }),
    });
    const view = render(<Log conversation={conv} live={null} ended={new Map()} settings={settings} />);
    const region = screen.getByRole("region", { name: "turn 1" });
    const run = region.querySelector(".md-interactive") as HTMLButtonElement;
    expect(run).toBeTruthy();
    fireEvent.click(region.querySelector(".md-preview") as HTMLButtonElement);
    await screen.findByTitle("Preview of HTML block 1");
    fireEvent.click(run);
    await screen.findByTitle("Interactive HTML preview");
    expect(region.querySelector(".preview-panel")).toBeNull();
    expect(region.querySelector(".interactive-preview-panel")).toBeTruthy();
    view.unmount();
    render(<Log conversation={{ ...conv, archived_at: "fixture" }} live={null} ended={new Map()} settings={settings} />);
    expect(screen.queryByText("Run interactive")).toBeNull();
  });

  it("validates t59:error messages, keeps Escape local, names vendor libraries, and avoids double-DELETE", async () => {
    const calls = mockFetch({ [START]: session, [STOP]: { stopped: true } });
    const close = vi.fn();
    const outerKey = vi.fn();
    const view = render(
      <div onKeyDown={outerKey}>
        <InteractivePreviewPanel target={target} paused={false} onClose={close} />
      </div>,
    );
    const frame = await waitFor(() => {
      const f = document.querySelector("iframe");
      if (!f) throw new Error("no frame");
      return f;
    });
    const sendMsg = (data: unknown) =>
      fireEvent(window, new MessageEvent("message", { origin: "null", source: frame.contentWindow as MessageEventSource, data }));
    sendMsg({ type: "t59:error", session: "tok", kind: { bad: 1 }, message: { bad: 2 } });
    expect(screen.queryByText("Preview errors")).toBeNull();
    sendMsg({
      type: "t59:error", session: "tok", kind: "error", message: "m".repeat(1200),
      source: "chartjs/chart.umd.min.js", line: 12, location_kind: "vendor",
    });
    expect(await screen.findByText(/Vendor library \(chartjs\/chart\.umd\.min\.js:12\)/)).toBeTruthy();
    expect(screen.getByText(new RegExp(`m{1000}`)).textContent).not.toContain("m".repeat(1001));
    fireEvent.keyDown(screen.getByRole("button", { name: "Stop" }), { key: "Escape" });
    expect(outerKey).not.toHaveBeenCalled();
    expect(close).toHaveBeenCalledTimes(1);
    view.unmount();
    expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(1);
  });
});
