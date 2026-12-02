// Managed GGUF and MLX models, and the ownership and readiness reported by their launchers.

import { useCallback, useEffect, useRef, useState } from "react";
import { get, post } from "../api";
import type { ApiError, LocalModel, LocalModels, LocalRuntime, ManagedServer, ModelLoaded, ServerStopped, ThinkingChoice, ThinkingMode } from "../types";
import type { Status } from "./MemoryPanel";

/** What answers on the port, in the server's terms. */
function runtimeName(runtime?: LocalRuntime, backend?: "nari"): string {
  if (backend === "nari") return "Nari llama.cpp";
  return runtime === "lamq" ? "lamq serve" : runtime === "mlx" ? "mlx_lm.server" : "llama-server";
}

export function serverLine(s: ManagedServer): string {
  const runtime = runtimeName(s.runtime, s.server?.backend);
  const server = s.server!;
  const file = server.serving_file ?? "no model it reports";
  switch (server.started_by) {
    case "app":
      return `${runtime} (pid ${server.pid}, started by the app at ${server.started_at}) serves ${file}`;
    case "earlier":
      return `a ${runtime} started by an earlier run still runs (pid ${server.pid}, ${file}); Stop it before loading`;
    case "other":
      return `a ${runtime} started by another chat-harness process runs (pid ${server.pid}, ${file})`;
    case "you":
      return server.stoppable_external
        ? `a ${runtime} you started answers (${file}); Load will not stop it automatically — use Stop server or stop it yourself`
        : `a ${runtime} you started answers (${file}); the app does not stop it: stop it yourself before loading`;
    default:
      return `no ${runtime} answers for ${s.binding}`;
  }
}

/** The confirmation before a load: it names the model the load unloads. */
export function loadQuestion(s: LocalModels, model: LocalModel): string {
  const server = s.server!;
  const current = s.servers?.find((x) => x.binding === s.binding);
  const next = runtimeName(model.runtime, model.backend);
  if (server.started_by === "app" && ((current?.runtime && current.runtime !== model.runtime) || server.backend !== model.backend)) {
    return `Load ${model.name}?

This stops ${runtimeName(current?.runtime, server.backend)} serving ${server.serving_file ?? "no reported model"} ` +
      `and starts ${next} with ${model.name}.`;
  }
  if (server.started_by === "app") {
    return (
      `Load ${model.name}?\n\nThis stops ${next} (pid ${server.pid}), which serves ` +
      `${server.serving_file ?? "no model it reports"}, and starts it with ${model.name}.`
    );
  }
  return `Load ${model.name}?\n\nThis starts ${next} with it.`;
}

export const sizeText = (bytes: number) => `${bytes.toLocaleString("en-US")} bytes`;

const thinkingLabels: Record<ThinkingMode, string> = {
  default: "Runtime default", off: "Off", on: "On", budget: "Custom budget",
  minimal: "Minimal", low: "Low", medium: "Medium", high: "High", xhigh: "Extra high", max: "Max",
};
const thinkingText = (choice?: ThinkingChoice) => choice?.mode === "budget"
  ? `Custom budget (${choice.tokens} tokens)` : thinkingLabels[choice?.mode ?? "default"];

function modelText(m: LocalModel): string {
  const parts = m.parts === null ? "" : ` · split: ${m.parts_found} of ${m.parts} parts found`;
  const format = m.backend === "nari" ? "GGUF · Nari · " : m.runtime ? { mlx: "MLX · ", lamq: "LookAtMyQuant · ", "llama-server": "GGUF · " }[m.runtime] : "";
  return `${format}${sizeText(m.size_bytes)}${parts} · ${m.path.slice(m.folder.length + 1)}`;
}

export function ModelsPanel({
  busy,
  reloadKey,
  onBusy,
  onLoaded,
  notify,
}: {
  busy: boolean;
  reloadKey: number;
  onBusy: (busy: boolean) => void;
  /** After a load or a stop; a load names the binding it was for, when that binding is ready. */
  onLoaded: (binding?: string) => void | Promise<void>;
  notify: (text: string, tone?: Status["tone"]) => void;
}) {
  const shell = { id: "models-panel", className: "panel" };
  const [state, setState] = useState<LocalModels | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [failure, setFailure] = useState<ApiError | null>(null);
  const [waiting, setWaiting] = useState<string | null>(null);
  const [choices, setChoices] = useState<Record<string, { mode: ThinkingMode; budget: string }>>({});
  const refreshVersion = useRef(0);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  const selection = (model: LocalModel): ThinkingChoice | null => {
    const selected = choices[model.path];
    const mode = selected && model.thinking_modes?.includes(selected.mode) ? selected.mode : "default";
    if (mode !== "budget") return { mode };
    const tokens = Number(selected.budget);
    return /^\d+$/.test(selected.budget) && Number.isSafeInteger(tokens) && tokens > 0 && tokens <= 2147483647
      ? { mode, tokens } : null;
  };

  const refresh = useCallback(async () => {
    const version = ++refreshVersion.current;
    const r = await get<LocalModels>("/api/local-models");
    if (!mountedRef.current || version !== refreshVersion.current) return;
    if (r.ok) {
      setState(r.data);
      setProblem(null);
    } else setProblem(r.error.message);
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh, reloadKey]);

  /** Runs one action; its outcome is shown from the server's answer only. */
  const act = async <T extends { lines: string[]; local_models: LocalModels }>(
    what: string, url: string, body?: unknown, after?: (result: T) => void | Promise<void>,
  ) => {
    ++refreshVersion.current; // an older status read cannot describe this load or stop
    setWaiting(what);
    setFailure(null);
    onBusy(true);
    try {
      const r = await post<T>(url, body);
      ++refreshVersion.current; // also supersede reads started while the action was pending
      if (!r.ok) {
        if (mountedRef.current) {
          setFailure(r.error);
          await refresh();
        } else {
          notify(r.error.message, "bad");
        }
        if (state?.server?.started_by === "app") await onLoaded();
        return null;
      }
      if (mountedRef.current) setState(r.data.local_models);
      r.data.lines.forEach((l) => notify(l));
      await after?.(r.data);
      return r.data;
    } finally {
      if (mountedRef.current) setWaiting(null);
      onBusy(false);
    }
  };

  const load = async (model: LocalModel) => {
    const thinking = selection(model);
    if (!state || !thinking || model.compatibility?.status === "blocked") return;
    const note = thinking.mode !== "default" || model.loaded
      ? `\n\nThinking: ${thinkingText(thinking)}. This choice applies to this load only.` : "";
    if (!window.confirm(loadQuestion(state, model) + note)) return;
    await act<ModelLoaded>(`Loading ${model.name}: waiting for ${runtimeName(model.runtime, model.backend)} to report it`,
      "/api/local-models/load", { path: model.path, ...(thinking.mode !== "default" ? { thinking } : {}) }, async done => {
        if (!done.binding.ready) notify(`${done.binding.name} is not ready on ${model.name}: ${done.binding.problem}`, "warn");
        await onLoaded(done.binding.ready ? done.binding.name : undefined);
      });
  };

  const stop = async (item: ManagedServer) => {
    const body = state?.servers ? { binding: item.binding } : undefined;
    await act<ServerStopped>(`Stopping the ${runtimeName(item.runtime)} from an earlier run`,
      "/api/local-models/stop", body, () => onLoaded());
  };

  const unload = async (item: ManagedServer) => {
    if (!window.confirm(`Unload ${item.server?.serving_file ?? "this model"} and stop ${runtimeName(item.runtime, item.server?.backend)}?`)) return;
    await act<ServerStopped>(`Unloading ${item.server?.serving_file ?? "the model"}`,
      "/api/local-models/unload", state?.servers ? { binding: item.binding } : undefined, () => onLoaded());
  };

  const stopExternal = async (item: ManagedServer) => {
    if (!window.confirm(`Stop external ${runtimeName(item.runtime)} (pid ${item.server?.pid}) serving ${item.server?.serving_file ?? "no reported model"}?`)) return;
    const body: Record<string, unknown> = {};
    if (state?.servers) body.binding = item.binding;
    if (item.server?.pid) body.pid = item.server.pid;
    await act<ServerStopped>(`Stopping external ${runtimeName(item.runtime)}`,
      "/api/local-models/stop-external", Object.keys(body).length ? body : undefined, () => onLoaded());
  };

  if (!state?.configured) {
    // Before the first answer there is nothing to say about the config.
    const line = problem ?? (state ? "Configure [local_models] for GGUF, [mlx_models] for MLX, or [lamq_models] for packed Inkling." : null);
    return (
      <section {...shell}>
        <h2 className="panel-head">Models</h2>
        {line && <div className="meta">{line}</div>}
      </section>
    );
  }
  const server = state.server!;
  const servers = state.servers ?? [state];
  const foreign = servers.find((s) => s.server?.started_by && s.server.started_by !== "app");
  const summary = `Models (${server.serving_file ?? "none loaded"}${server.started_by ? ` · started by ${
    server.started_by === "app" ? "the app" : server.started_by === "you" ? "you" : "another run"}` : ""})`;
  return (
    <section {...shell}>
      <h2 className="panel-head">{summary}</h2>
      {servers.map((item) => (
        <div key={item.binding}>
          <div className={item === foreign ? "meta warn" : "meta"}>{serverLine(item)}</div>
          {item.server?.thinking && <div className="meta">Thinking requested for this load: {thinkingText(item.server.thinking)}</div>}
          {item.server?.started_by === "earlier" && (
            <button type="button" disabled={busy || waiting !== null} onClick={() => stop(item)}>Stop</button>
          )}
          {item.server?.started_by === "app" && (
            <button type="button" disabled={busy || waiting !== null} onClick={() => unload(item)}>Unload</button>
          )}
          {item.server?.started_by === "you" && item.server?.stoppable_external && (
            <button type="button" disabled={busy || waiting !== null} onClick={() => stopExternal(item)}>Stop server</button>
          )}
          {item.server?.started_by === "app" && <div className="meta">Click Load on any GGUF, MLX, or Inkling model to switch runtimes in this chat, or Unload to free memory.</div>}
          {item.exited && <div className="meta warn">{item.exited.note}</div>}
        </div>
      ))}
      {state.loading && <div className="meta">busy {state.loading}</div>}
      {waiting && <div className="meta">{waiting}</div>}
      {failure && (
        <pre className="meta bad">
          {failure.message}
          {failure.exit_status !== undefined && failure.exit_status !== null ? `\nexit status ${failure.exit_status}` : ""}
        </pre>
      )}
      {state.problems.map((p) => (
        <div key={p} className="meta warn">{p}</div>
      ))}
      <ul className="items models" aria-label="Models">
        {state.models.map((m) => {
          const selected = selection(m);
          const current = servers.find(s => s.server?.serving === m.path)?.server?.thinking;
          const unchanged = m.loaded && selected?.mode === (current?.mode ?? "default") && selected?.tokens === current?.tokens;
          const disabled = busy || waiting !== null || !!state.loading || !!foreign || m.compatibility?.status === "blocked";
          const modes = m.thinking_modes ?? ["default"];
          const mode = selected?.mode ?? "budget";
          return (
          <li key={m.path} className={m.loaded ? "loaded" : undefined}>
            <div className="row">
              <b className="name">{m.name}</b>
              {m.loaded && <span className="tag">loaded</span>}
              <button type="button" disabled={disabled || unchanged || !selected}
                title={m.compatibility?.status === "blocked" ? m.compatibility.message : foreign ? serverLine(foreign) : undefined}
                onClick={() => load(m)} aria-label={`Load ${m.name}`}>
                {m.loaded ? "Reload" : "Load"}
              </button>
            </div>
            <div className="meta">{modelText(m)}</div>
            <div className="model-thinking">
              <label>Thinking
                <select aria-label={`Thinking for ${m.name}`} value={mode} disabled={disabled || modes.length === 1}
                  onChange={e => setChoices(prev => ({ ...prev, [m.path]: {
                    mode: e.target.value as ThinkingMode, budget: prev[m.path]?.budget ?? "",
                  } }))}>
                  {modes.map(value => <option key={value} value={value}>{thinkingLabels[value]}</option>)}
                </select>
              </label>
              {mode === "budget" && <label>Thinking token limit
                <input type="number" min="1" max="2147483647" step="1" aria-label={`Thinking token limit for ${m.name}`}
                  value={choices[m.path]?.budget ?? ""} disabled={disabled} aria-invalid={!selected}
                  onChange={e => setChoices(prev => ({ ...prev, [m.path]: { mode: "budget", budget: e.target.value } }))} />
              </label>}
            </div>
            <div className="meta">{modes.length === 1 ? "Thinking controls unavailable for this runtime; configured settings are preserved."
              : mode === "default" ? "Uses configured runtime settings. Change a choice, then Load or Reload to apply."
              : "Requested behavior depends on the model’s template. The overall output limit still applies."}</div>
            {m.compatibility && (!m.loaded || m.compatibility.status !== "recognized") &&
              <div className={m.compatibility.status === "recognized" ? "meta" : "meta warn"}>
              {m.compatibility.message}
            </div>}
          </li>
        ); })}
      </ul>
      {state.models.length === 0 && <div className="meta">no {state.servers ? "loadable models" : "GGUF files"} in {state.folders.join(", ")}</div>}
      {servers.map((item) => <div key={item.binding} className="meta">{runtimeName(item.runtime)}'s log: {item.server?.log}</div>)}
    </section>
  );
}
