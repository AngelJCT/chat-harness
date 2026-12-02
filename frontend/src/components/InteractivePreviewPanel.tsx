import { useEffect, useRef, useState } from "react";
import { path, post, request } from "../api";

export type InteractiveTarget =
  | { kind: "block"; turnId: string; answerId: string; n: number }
  | { kind: "file"; conversationId: string; fileId: string; revision: number };

type Mapping = { from: string; to: string };
type Session = { token: string; url: string; mappings: Mapping[]; ready: boolean };
type State =
  | { kind: "starting" }
  | { kind: "refused"; message: string }
  | { kind: "blocked"; issues: string[]; mappings: Mapping[] }
  | { kind: "running"; session: Session }
  | { kind: "stopped" };
type ErrorEntry = { kind: string; message: string; line: number | null; source: string | null; location_kind?: string };

function parseErrorMessage(data: unknown): ErrorEntry | null {
  if (!data || typeof data !== "object") return null;
  const raw = data as Record<string, unknown>;
  if (typeof raw.kind !== "string" || typeof raw.message !== "string") return null;
  const line = typeof raw.line === "number" && Number.isFinite(raw.line) && raw.line > 0 ? Math.trunc(raw.line) : null;
  const source = typeof raw.source === "string" ? raw.source.slice(0, 200) : null;
  const location_kind = raw.location_kind === "vendor" || raw.location_kind === "source" || raw.location_kind === "unavailable"
    ? raw.location_kind
    : "unavailable";
  return {
    kind: raw.kind.slice(0, 60),
    message: raw.message.slice(0, 1000),
    line,
    source,
    location_kind,
  };
}

function payload(target: InteractiveTarget) {
  return target.kind === "block"
    ? { kind: "block", turn_id: target.turnId, answer_message_id: target.answerId, block_index: target.n }
    : { kind: "file", conversation_id: target.conversationId, file_id: target.fileId, revision: target.revision };
}

function location(e: ErrorEntry): string {
  if (e.location_kind === "vendor") {
    const label = !e.source || /^(?:three|addons\/)/.test(e.source) ? "Three.js" : "Vendor library";
    return `${label} (${e.source ?? "vendor"}${e.line ? `:${e.line}` : ""})`;
  }
  if (e.location_kind === "source" && e.line) return `line ${e.line}`;
  return "source location unavailable";
}

export function InteractivePreviewPanel({ target, paused, onClose, onFixError, fileName }: {
  target: InteractiveTarget; paused: boolean; onClose: () => void; onFixError?: (promptText: string) => void; fileName?: string;
}) {
  const [state, setState] = useState<State>({ kind: "starting" });
  const [errors, setErrors] = useState<ErrorEntry[]>([]);
  const [copied, setCopied] = useState(false);
  const iframeRef = useRef<HTMLIFrameElement>(null);
  const tokenRef = useRef<string | null>(null);
  const requestRef = useRef(0);
  const mountedRef = useRef(true);
  const copiedTimerRef = useRef<number | null>(null);
  const token = state.kind === "running" ? state.session.token : null;

  const revokeCurrent = (keepalive = false) => {
    const current = tokenRef.current;
    tokenRef.current = null;
    if (!current) return;
    if (keepalive && typeof fetch === "function") {
      void fetch(path.interactivePreviewSession(current), { method: "DELETE", keepalive: true }).catch(() => {});
    } else {
      void request("DELETE", path.interactivePreviewSession(current));
    }
  };

  const start = async () => {
    const id = ++requestRef.current;
    revokeCurrent();
    setState({ kind: "starting" }); setErrors([]);
    const result = await post<any>(path.interactivePreviewSessions, payload(target));
    if (!mountedRef.current || id !== requestRef.current) {
      if (result.ok && result.data?.allowed && result.data.token) void request("DELETE", path.interactivePreviewSession(result.data.token));
      return;
    }
    if (!result.ok) { setState({ kind: "refused", message: result.error.message }); return; }
    if (!result.data.allowed) { setState({ kind: "blocked", issues: result.data.issues ?? [], mappings: result.data.mappings ?? [] }); return; }
    tokenRef.current = result.data.token;
    setState({ kind: "running", session: { token: result.data.token, url: result.data.url, mappings: result.data.mappings ?? [], ready: false } });
  };
  useEffect(() => {
    mountedRef.current = true;
    const onUnload = () => revokeCurrent(true);
    window.addEventListener("pagehide", onUnload);
    window.addEventListener("beforeunload", onUnload);
    return () => {
      mountedRef.current = false;
      window.removeEventListener("pagehide", onUnload);
      window.removeEventListener("beforeunload", onUnload);
      if (copiedTimerRef.current !== null) window.clearTimeout(copiedTimerRef.current);
    };
  }, []);
  useEffect(() => {
    void start();
    return () => {
      requestRef.current += 1;
      revokeCurrent();
    };
  }, [JSON.stringify(target)]);

  useEffect(() => {
    const listener = (event: MessageEvent) => {
      if (!tokenRef.current || event.source !== iframeRef.current?.contentWindow || event.origin !== "null") return;
      const data = event.data;
      if (!data || typeof data !== "object" || (data as { session?: unknown }).session !== tokenRef.current) return;
      const msgType = (data as { type?: unknown }).type;
      if (msgType === "t59:ready") setState(s => s.kind === "running" ? { ...s, session: { ...s.session, ready: true } } : s);
      if (msgType === "t59:error") {
        const entry = parseErrorMessage(data);
        if (entry) setErrors(items => [...items, entry].slice(-20));
      }
    };
    window.addEventListener("message", listener);
    return () => window.removeEventListener("message", listener);
  }, []);

  useEffect(() => {
    if (token) iframeRef.current?.contentWindow?.postMessage({ type: "t59:pause", session: token, paused }, "*");
  }, [paused, token, state.kind === "running" && state.session.ready]);

  const stop = () => {
    requestRef.current += 1;
    revokeCurrent();
    setState({ kind: "stopped" }); onClose();
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(errors.map(e => `${e.kind}: ${e.message} (${location(e)})`).join("\n"));
      setCopied(true);
      if (copiedTimerRef.current !== null) window.clearTimeout(copiedTimerRef.current);
      copiedTimerRef.current = window.setTimeout(() => setCopied(false), 1200);
    } catch {
      setCopied(false);
    }
  };
  const mappings = state.kind === "running" ? state.session.mappings : state.kind === "blocked" ? state.mappings : [];
  const badge = paused && state.kind === "running" ? "Paused — local model generating" :
    state.kind === "starting" ? "Starting…" : state.kind === "running" ? "Running" :
    state.kind === "blocked" ? "Blocked" : state.kind === "refused" ? "Refused" : "Stopped";
  return <section className="interactive-preview-panel" onClick={e => e.stopPropagation()} onKeyDown={e => {
    e.stopPropagation();
    if (e.key === "Escape") { e.preventDefault(); stop(); }
  }}>
    <header className="interactive-head"><h3>Interactive preview</h3><span className="interactive-badge">{badge}</span>
      <button type="button" onClick={() => void start()}>Reload</button><button type="button" onClick={stop}>Stop</button></header>
    {mappings.length > 0 && <p className="meta">{mappings.every(m => !/^(chartjs|mermaid|katex|p5)\//.test(m.to)) ? "Offline Three.js 0.180.0 mapped" : "Offline libraries mapped"}: {mappings.map(m => m.from).join(", ")}</p>}
    {state.kind === "blocked" && <ul className="interactive-errors">{state.issues.map(x => <li key={x}>{x}</li>)}</ul>}
    {state.kind === "refused" && <p className="interactive-errors">{state.message}</p>}
    {state.kind === "running" && <div className="interactive-frame-wrap">
      {paused && <div className="interactive-paused">Paused — local model generating</div>}
      <iframe ref={iframeRef} className="interactive-frame" sandbox="allow-scripts" src={state.session.url} title="Interactive HTML preview" />
    </div>}
    {errors.length > 0 && <div className="interactive-errors"><b>Preview errors</b>
      {errors.map((e, i) => <div key={i}>{e.kind}: {e.message} — {location(e)}</div>)}
      <button type="button" onClick={() => void copy()}>{copied ? "Copied" : "Copy error"}</button>
      {onFixError && <button type="button" onClick={() => onFixError(`Fix this preview error${fileName ? ` in ${fileName}` : ""}:\n` +
        errors.slice(0, 5).map(e => `${e.kind}: ${e.message} (${location(e)})`).join("\n"))}>Fix in chat</button>}</div>}
  </section>;
}
