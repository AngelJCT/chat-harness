// Load a model you pick (T13b): the GGUF files in the configured folders, what llama-server serves and who
// started it, Load, and Stop for a server an earlier run left running. Results come from the server's answer.

import { useCallback, useEffect, useState, type SyntheticEvent } from "react";
import { get, post } from "../api";
import type { ApiError, LocalModel, LocalModels, ModelLoaded, ServerStopped } from "../types";
import type { Status } from "./MemoryPanel";

/** What answers on the port, in the server's terms. */
export function serverLine(s: LocalModels): string {
  const server = s.server!;
  const file = server.serving_file ?? "no model it reports";
  switch (server.started_by) {
    case "app":
      return `llama-server (pid ${server.pid}, started by the app at ${server.started_at}) serves ${file}`;
    case "earlier":
      return `a llama-server started by an earlier run still runs (pid ${server.pid}, ${file}); Stop it before loading`;
    case "other":
      return `a llama-server started by another chat-harness process runs (pid ${server.pid}, ${file})`;
    case "you":
      return `a llama-server you started answers (${file}); the app does not stop it: stop it yourself before loading`;
    default:
      return `no llama-server answers for ${s.binding}`;
  }
}

/** The confirmation before a load: it names the model the load unloads. */
export function loadQuestion(s: LocalModels, model: LocalModel): string {
  const server = s.server!;
  if (server.started_by === "app") {
    return (
      `Load ${model.name}?\n\nThis stops llama-server (pid ${server.pid}), which serves ` +
      `${server.serving_file ?? "no model it reports"}, and starts it with ${model.name}.`
    );
  }
  return `Load ${model.name}?\n\nThis starts llama-server with it.`;
}

export const sizeText = (bytes: number) => `${bytes.toLocaleString("en-US")} bytes`;

function modelText(m: LocalModel): string {
  const parts = m.parts === null ? "" : ` · split: ${m.parts_found} of ${m.parts} parts found`;
  return `${sizeText(m.size_bytes)}${parts} · ${m.path.slice(m.folder.length + 1)}`;
}

export function ModelsPanel({
  busy,
  reloadKey,
  onBusy,
  onLoaded,
  notify,
  open,
  onToggle,
}: {
  busy: boolean;
  reloadKey: number;
  onBusy: (busy: boolean) => void;
  /** After a load or a stop; a load names the binding it was for, when that binding is ready. */
  onLoaded: (binding?: string) => void;
  notify: (text: string, tone?: Status["tone"]) => void;
  open?: boolean;
  onToggle?: (open: boolean) => void;
}) {
  const shell = {
    id: "models-panel",
    className: "panel",
    open,
    onToggle: (e: SyntheticEvent<HTMLDetailsElement>) => onToggle?.((e.target as HTMLDetailsElement).open),
  };
  const [state, setState] = useState<LocalModels | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [failure, setFailure] = useState<ApiError | null>(null);
  const [waiting, setWaiting] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    const r = await get<LocalModels>("/api/local-models");
    if (r.ok) {
      setState(r.data);
      setProblem(null);
    } else setProblem(r.error.message);
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh, reloadKey]);

  /** Runs one action; its outcome is shown from the server's answer only. */
  const act = async <T extends { lines: string[]; local_models: LocalModels }>(what: string, url: string, body?: unknown) => {
    setWaiting(what);
    setFailure(null);
    onBusy(true);
    try {
      const r = await post<T>(url, body);
      if (!r.ok) {
        setFailure(r.error);
        await refresh();
        return null;
      }
      setState(r.data.local_models);
      r.data.lines.forEach((l) => notify(l));
      return r.data;
    } finally {
      setWaiting(null);
      onBusy(false);
    }
  };

  const load = async (model: LocalModel) => {
    if (!state || !window.confirm(loadQuestion(state, model))) return;
    const done = await act<ModelLoaded>(`Loading ${model.name}: waiting for llama-server to report it`,
      "/api/local-models/load", { path: model.path });
    if (done) {
      if (!done.binding.ready) notify(`${done.binding.name} is not ready on ${model.name}: ${done.binding.problem}`, "warn");
      onLoaded(done.binding.ready ? done.binding.name : undefined);
    }
  };

  const stop = async () => {
    if (await act<ServerStopped>("Stopping the llama-server from an earlier run", "/api/local-models/stop")) onLoaded();
  };

  if (!state?.configured) {
    // Before the first answer there is nothing to say about the config.
    const line = problem ?? (state ? "no [local_models] section in the config: no model can be loaded here" : null);
    return (
      <details {...shell}>
        <summary>Models</summary>
        {line && <div className="meta">{line}</div>}
      </details>
    );
  }
  const server = state.server!;
  const foreign = server.started_by === "you" || server.started_by === "earlier" || server.started_by === "other";
  const summary = `Models (${server.serving_file ?? "none loaded"}${server.started_by ? ` · started by ${
    server.started_by === "app" ? "the app" : server.started_by === "you" ? "you" : "another run"}` : ""})`;
  return (
    <details {...shell}>
      <summary>{summary}</summary>
      <div className={foreign ? "meta warn" : "meta"}>{serverLine(state)}</div>
      {server.started_by === "earlier" && (
        <div className="row">
          <button type="button" disabled={busy || waiting !== null} onClick={stop}>
            Stop
          </button>
        </div>
      )}
      {state.loading && <div className="meta">busy {state.loading}</div>}
      {waiting && <div className="meta">{waiting}</div>}
      {failure && (
        <pre className="meta bad">
          {failure.message}
          {failure.exit_status !== undefined && failure.exit_status !== null ? `\nexit status ${failure.exit_status}` : ""}
        </pre>
      )}
      {state.exited && <div className="meta warn">{state.exited.note}</div>}
      {state.problems.map((p) => (
        <div key={p} className="meta warn">{p}</div>
      ))}
      <ul className="items models" aria-label="Models">
        {state.models.map((m) => (
          <li key={m.path} className={m.loaded ? "loaded" : undefined}>
            <div className="row">
              <b className="name">{m.name}</b>
              {m.loaded && <span className="tag">loaded</span>}
              <button type="button" disabled={busy || waiting !== null || foreign || m.loaded}
                title={foreign ? serverLine(state) : undefined} onClick={() => load(m)} aria-label={`Load ${m.name}`}>
                Load
              </button>
            </div>
            <div className="meta">{modelText(m)}</div>
          </li>
        ))}
      </ul>
      {state.models.length === 0 && <div className="meta">no GGUF files in {state.folders.join(", ")}</div>}
      <div className="meta">llama-server's log: {server.log}</div>
    </details>
  );
}
