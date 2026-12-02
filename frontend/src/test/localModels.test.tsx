// Load a model you pick (T13b): the Models panel lists the files with their sizes, says who started the server,
// asks before a load naming the model it unloads, and shows a load's result only from the server's answer.

import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ModelsPanel } from "../components/ModelsPanel";
import bindings from "../fixtures/bindings.json";
import candidates from "../fixtures/candidates.json";
import conversations from "../fixtures/conversations.json";
import listed from "../fixtures/local_models.json";
import failed from "../fixtures/local_models_failed.json";
import loaded from "../fixtures/local_models_load.json";
import maintenance from "../fixtures/maintenance.json";
import memory from "../fixtures/memory.json";
import type { LocalModels } from "../types";
import { deferred, json, mockFetch, refusal } from "./mock";

const running = loaded.local_models as LocalModels;
const noop = () => {};

function panel(state: LocalModels, routes: Record<string, unknown> = {}, notify = noop, onLoaded = noop) {
  const calls = mockFetch({ "GET /api/local-models": state, ...routes });
  render(<ModelsPanel busy={false} reloadKey={0} onBusy={noop} onLoaded={onLoaded} notify={notify} />);
  return calls;
}

afterEach(() => vi.restoreAllMocks());

describe("the Models panel", () => {
  it.each([false, true])("identifies and confirms a Nari switch (returning: %s)", async returning => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const candidate = { ...running.models[0], runtime: "llama-server" as const,
      ...(returning ? {} : { backend: "nari" as const }) };
    const state: LocalModels = { ...running, models: [candidate],
      server: { ...running.server!, ...(returning ? { backend: "nari" as const } : {}) } };
    const calls = panel(state);
    fireEvent.click(await screen.findByRole("button", { name: `Load ${candidate.name}` }));
    const from = returning ? "Nari llama.cpp" : "llama-server";
    const to = returning ? "llama-server" : "Nari llama.cpp";
    expect(confirm.mock.calls[0][0]).toContain(`stops ${from} serving Orchard-3B-Q8_0.gguf and starts ${to} with ${candidate.name}`);
    expect(screen.getByText(new RegExp(`^${from.replace(".", "\\.")} \\(pid`))).toBeTruthy();
    expect(screen.getByText(new RegExp(returning ? "^GGUF · 1,000 bytes" : "^GGUF · Nari · 1,000 bytes"))).toBeTruthy();
    expect(calls.filter(c => c.method === "POST")).toHaveLength(0);
  });

  it("shows why a custom format is blocked and never sends its load", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    const candidate = { ...listed.models[0], compatibility: {
      status: "blocked" as const, architecture: "qwen35", message: "NariQ needs the Nari runtime.",
    } };
    const calls = panel({ ...listed, models: [candidate] } as LocalModels);
    expect(await screen.findByText(candidate.compatibility.message)).toBeTruthy();
    const button = screen.getByRole("button", { name: `Load ${candidate.name}` });
    expect((button as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(button);
    expect(confirm).not.toHaveBeenCalled();
    expect(calls.filter(c => c.method === "POST")).toHaveLength(0);
  });

  it.each(["unknown", "recognized"] as const)("keeps %s compatibility distinct from a loaded model", async status => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const candidate = { ...listed.models[0], compatibility: {
      status, architecture: "fixture", message: status === "unknown" ? "Compatibility is unknown." : "Architecture recognized; loading is not verified.",
    } };
    panel({ ...listed, models: [candidate] } as LocalModels);
    expect(await screen.findByText(candidate.compatibility.message)).toBeTruthy();
    const button = screen.getByRole("button", { name: `Load ${candidate.name}` });
    expect((button as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(button);
    expect(confirm).toHaveBeenCalledOnce();
    expect(screen.queryByText("loaded")).toBeNull();
  });

  it.each(["before", "during"])("ignores a delayed refresh started %s a load", async timing => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const pending = deferred<Response>();
    const loading = deferred<Response>();
    let reads = 0;
    mockFetch({
      "GET /api/local-models": () => ++reads === 1 ? json(listed) : pending.promise,
      "POST /api/local-models/load": () => loading.promise,
    });
    const props = { busy: false, onBusy: noop, onLoaded: noop, notify: noop };
    const { rerender } = render(<ModelsPanel {...props} reloadKey={0} />);
    await screen.findByText("Models (none loaded)");
    if (timing === "before") rerender(<ModelsPanel {...props} reloadKey={1} />);
    fireEvent.click(screen.getByRole("button", { name: "Load Orchard-3B-Q8_0.gguf" }));
    if (timing === "during") rerender(<ModelsPanel {...props} reloadKey={1} />);
    await waitFor(() => expect(reads).toBe(2));
    await act(async () => loading.resolve(json(loaded)));
    await screen.findByText("Models (Orchard-3B-Q8_0.gguf · started by the app)");
    await act(async () => pending.resolve(json(listed)));
    expect(screen.getByText("Models (Orchard-3B-Q8_0.gguf · started by the app)")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Load Orchard-3B-Q8_0.gguf" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it.each(["success", "failure"])("keeps chat busy until a load's %s refresh settles", async outcome => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const refreshed = deferred<void>();
    const onBusy = vi.fn();
    const onLoaded = vi.fn(() => refreshed.promise);
    mockFetch({
      "GET /api/local-models": running,
      "POST /api/local-models/load": outcome === "success" ? loaded : refusal(failed, 502),
    });
    render(<ModelsPanel busy={false} reloadKey={0} onBusy={onBusy} onLoaded={onLoaded} notify={noop} />);
    fireEvent.click(await screen.findByRole("button", { name: "Load Garden-7B-Q4_K_M.gguf" }));
    await waitFor(() => expect(onLoaded).toHaveBeenCalledOnce());
    expect(onBusy.mock.calls).toEqual([[true]]);
    expect((screen.getByRole("button", { name: "Load Garden-7B-Q4_K_M.gguf" }) as HTMLButtonElement).disabled).toBe(true);
    await act(async () => refreshed.resolve());
    expect(onBusy.mock.calls).toEqual([[true], [false]]);
  });

  it("explains an installed packed model when there are no loadable models", async () => {
    const problem = "/fixture/models/Fixture-Packed contains packed NPZ weights. mlx_lm.server requires model*.safetensors to load it.";
    const state = listed as LocalModels;
    panel({ ...state, models: [], problems: [problem], servers: [{ ...state, runtime: "mlx" }] });
    expect(await screen.findByText(problem)).toBeTruthy();
    expect(screen.getByText(/^no loadable models in /)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Load/ })).toBeNull();
  });

  it.each([
    { runtime: "mlx" as const, name: "Ornith-9B", label: "MLX", server: "mlx_lm.server", binding: "mlx" },
    { runtime: "lamq" as const, name: "Packed-Inkling", label: "LookAtMyQuant", server: "lamq serve", binding: "inkling" },
  ])("labels $name, confirms the runtime switch and selects $binding", async ({ runtime, name, label, server, binding }) => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    const pick = vi.fn();
    const folder = { ...running.models[0], runtime, name, path: "/fixture/models/" + name };
    const dual: LocalModels = { ...running, models: [...running.models, folder], servers: [
      { binding: running.binding, runtime: "llama-server", server: running.server, exited: null },
      { binding, runtime, server: { ...listed.server, started_by: null }, exited: null },
    ] };
    panel(dual, { "POST /api/local-models/load": { ...loaded, binding: { ...loaded.binding, name: binding } } }, noop, pick);
    expect(await screen.findByText(label + " · 1,000 bytes · " + name)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Load " + name }));
    expect(confirm.mock.calls[0][0]).toContain("stops llama-server serving Orchard-3B-Q8_0.gguf and starts " + server + " with " + name);
    await waitFor(() => expect(pick).toHaveBeenCalledWith(binding));
  });

  it("lists each file with its size in bytes, and says nothing answers before a load", async () => {
    panel(listed as LocalModels);
    await screen.findByText("Models (none loaded)");
    expect(screen.getByText(`no llama-server answers for ${listed.binding}`)).toBeTruthy();
    expect(screen.getByText("1,000 bytes · fixture-pub/Garden-7B/Garden-7B-Q4_K_M.gguf")).toBeTruthy();
    expect(screen.getByText("700 bytes · fixture-pub/Orchard-3B/Orchard-3B-Q8_0.gguf")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Load Garden-7B-Q4_K_M.gguf" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("refreshes the chat bindings after a failed replacement of a running model", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const refresh = vi.fn();
    panel(running, { "POST /api/local-models/load": refusal(failed, 502) }, noop, refresh);
    fireEvent.click(await screen.findByRole("button", { name: "Load Garden-7B-Q4_K_M.gguf" }));
    await waitFor(() => expect(refresh).toHaveBeenCalledWith());
  });

  it("names the loaded file and that the app started its server", async () => {
    panel(running);
    await screen.findByText("Models (Orchard-3B-Q8_0.gguf · started by the app)");
    const pid = running.server!.pid;
    expect(screen.getByText(new RegExp(`^llama-server \\(pid ${pid}, started by the app at .*\\) serves Orchard-3B-Q8_0.gguf$`))).toBeTruthy();
    expect((screen.getByRole("button", { name: "Load Orchard-3B-Q8_0.gguf" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  });

  it("confirms and posts an explicit stop for a verified external server", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const done = vi.fn();
    const server = { ...listed.server!, started_by: "you" as const, answering: true, pid: 4321,
      serving: "/models/yours/Yours-1B.gguf", serving_file: "Yours-1B.gguf", stoppable_external: true };
    const state = { ...listed, server, servers: [{ binding: listed.binding, runtime: "llama-server" as const, server, exited: null }] } as LocalModels;
    const stoppedServer = { ...server, started_by: null, stoppable_external: false };
    const stopped = { lines: ["stopped external llama-server"], local_models: { ...state, server: stoppedServer,
      servers: [{ binding: listed.binding, runtime: "llama-server" as const, server: stoppedServer, exited: null }] } };
    const calls = panel(state, { "POST /api/local-models/stop-external": stopped }, noop, done);
    fireEvent.click(await screen.findByRole("button", { name: "Stop server" }));
    expect(window.confirm).toHaveBeenCalledWith("Stop external llama-server (pid 4321) serving Yours-1B.gguf?");
    await waitFor(() => expect(done).toHaveBeenCalled());
    const post = calls.find(c => c.method === "POST" && c.url === "/api/local-models/stop-external");
    expect(post?.body).toEqual({ binding: listed.binding, pid: 4321 });
  });

  it.each([undefined, false])("hides Stop server when external ownership is not verified (%s)", value => {
    const server = { ...listed.server!, started_by: "you" as const, answering: true, pid: 4321,
      serving_file: "Yours-1B.gguf", ...(value === undefined ? {} : { stoppable_external: value }) };
    panel({ ...listed, server } as LocalModels);
    return screen.findByText(/you started answers/).then(() => {
      expect(screen.queryByRole("button", { name: "Stop server" })).toBeNull();
    });
  });

  it("asks first, naming the model the load unloads, and sends nothing when declined", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const calls = panel(running);
    fireEvent.click(await screen.findByRole("button", { name: "Load Garden-7B-Q4_K_M.gguf" }));
    expect(confirm.mock.calls[0][0]).toBe(
      `Load Garden-7B-Q4_K_M.gguf?\n\nThis stops llama-server (pid ${running.server!.pid}), which serves ` +
        "Orchard-3B-Q8_0.gguf, and starts it with Garden-7B-Q4_K_M.gguf.",
    );
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("shows a load's result only after the server reports the model", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const answer = deferred<Response>();
    const notify = vi.fn();
    const onLoaded = vi.fn();
    const calls = panel(listed as LocalModels, { "POST /api/local-models/load": () => answer.promise }, notify, onLoaded);
    fireEvent.click(await screen.findByRole("button", { name: "Load Orchard-3B-Q8_0.gguf" }));

    await screen.findByText("Loading Orchard-3B-Q8_0.gguf: waiting for llama-server to report it");
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ path: listed.models[1].path });
    expect(notify).not.toHaveBeenCalled();
    expect(screen.getByText("Models (none loaded)")).toBeTruthy();

    await act(async () => answer.resolve(json(loaded)));
    await screen.findByText("Models (Orchard-3B-Q8_0.gguf · started by the app)");
    expect(notify).toHaveBeenCalledWith(loaded.lines[0]);
    expect(onLoaded).toHaveBeenCalledTimes(1);
    expect(screen.queryByText(/waiting for llama-server/)).toBeNull();
  });

  it("shows a failed start with its exit status and the last lines of the log", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const onLoaded = vi.fn();
    panel(listed as LocalModels, { "POST /api/local-models/load": refusal(failed, 502) }, noop, onLoaded);
    fireEvent.click(await screen.findByRole("button", { name: "Load Garden-7B-Q4_K_M.gguf" }));
    const shown = await screen.findByText(/^llama-server exited with status 1 before it reported Garden-7B-Q4_K_M.gguf/);
    expect(shown.textContent).toContain("fixture llama-server: failed to load model");
    expect(shown.textContent).toContain("exit status 1");
    expect(onLoaded).not.toHaveBeenCalled();
  });

  it("offers Stop for a server an earlier run left running, and no Load until it is stopped", async () => {
    const earlier: LocalModels = { ...running, server: { ...running.server!, started_by: "earlier" } };
    const stopped = { lines: ["stopped llama-server from an earlier run (pid 4202, Orchard-3B-Q8_0.gguf) with SIGTERM"],
      local_models: listed };
    const notify = vi.fn();
    const calls = panel(earlier, { "POST /api/local-models/stop": stopped }, notify);
    await screen.findByText(/^a llama-server started by an earlier run still runs \(pid 4202, Orchard-3B-Q8_0.gguf\)/);
    expect((screen.getByRole("button", { name: "Load Garden-7B-Q4_K_M.gguf" }) as HTMLButtonElement).disabled).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    await screen.findByText("Models (none loaded)");
    expect(calls.some((c) => c.method === "POST" && c.url === "/api/local-models/stop")).toBe(true);
    expect(notify).toHaveBeenCalledWith(stopped.lines[0]);
  });

  it("says a server you started is yours to stop", async () => {
    panel({ ...running, server: { ...running.server!, started_by: "you", pid: null } });
    await screen.findByText(/^a llama-server you started answers \(Orchard-3B-Q8_0.gguf\); the app does not stop it/);
    expect((screen.getByRole("button", { name: "Load Garden-7B-Q4_K_M.gguf" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("says nothing about the config before the server answers", async () => {
    const answer = deferred<Response>();
    mockFetch({ "GET /api/local-models": () => answer.promise });
    render(<ModelsPanel busy={false} reloadKey={0} onBusy={noop} onLoaded={noop} notify={noop} />);
    expect(screen.getByText("Models")).toBeTruthy();
    expect(screen.queryByText(/Configure \[local_models\]/)).toBeNull();
    await act(async () => answer.resolve(json(listed)));
    await screen.findByText("Models (none loaded)");
  });

  it("explains when no model can be loaded here", async () => {
    panel({ ...(listed as LocalModels), configured: false, server: null, models: [] });
    await screen.findByText("Configure [local_models] for GGUF, [mlx_models] for MLX, or [lamq_models] for packed Inkling.");
  });
});

describe("loading in the app", () => {
  const routes = {
    "GET /api/conversations": conversations,
    "GET /api/maintenance": maintenance,
    "GET /api/memory": memory,
    "GET /api/candidates": candidates,
    "GET /api/local-models": listed,
  };

  it("does not replace the newly loaded chat binding with a delayed startup snapshot", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const pending = deferred<Response>();
    let reads = 0;
    mockFetch({ ...routes,
      "GET /api/bindings": () => ++reads === 1 ? pending.promise : json(bindings),
      "POST /api/local-models/load": loaded,
    });
    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: "Runtime" }));
    fireEvent.click(await screen.findByRole("button", { name: "Load Orchard-3B-Q8_0.gguf" }));
    await waitFor(() => expect((screen.getByLabelText("Model") as HTMLSelectElement).value).toBe(loaded.binding.name));
    const stale = { ...bindings, bindings: bindings.bindings.map(b =>
      b.name === loaded.binding.name ? { ...b, ready: false, model: null, problem: "old startup snapshot" } : b) };
    await act(async () => pending.resolve(json(stale)));
    expect(screen.getByRole("option", { name: "detected · Orchard-3B-Q8_0.gguf" })).toBeTruthy();
    expect((screen.getByLabelText("Model") as HTMLSelectElement).value).toBe(loaded.binding.name);
  });

  it("reads the bindings again after the load, and picks the binding the model was loaded for", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const calls = mockFetch({ ...routes, "GET /api/bindings": bindings, "POST /api/local-models/load": loaded });
    render(<App />);
    await waitFor(() => expect((screen.getByLabelText("Model") as HTMLSelectElement).value).toBe("local"));
    fireEvent.click(screen.getByRole("button", { name: "Runtime" })); // Models lives in the Runtime sheet
    expect(screen.getByRole("tab", { name: "Models" }).getAttribute("aria-selected")).toBe("true");
    fireEvent.click(await screen.findByRole("button", { name: "Load Orchard-3B-Q8_0.gguf" }));
    const notice = await screen.findByText(loaded.lines[0]);
    await waitFor(() => expect(calls.filter((c) => c.url === "/api/bindings").length).toBe(2));
    expect(screen.getByRole("option", { name: "detected · Orchard-3B-Q8_0.gguf" })).toBeTruthy();
    expect((screen.getByLabelText("Model") as HTMLSelectElement).value).toBe(loaded.binding.name);
    const notices = notice.closest("details")!; // notices wait folded in the bar until opened
    expect(notices.open).toBe(false);
    expect(notices.querySelector("summary")!.textContent).toMatch(/^Notices \(\d+\)$/);
  });

  it("opens the Runtime sheet on the Models tab while a detecting binding has no model read", async () => {
    const unread = {
      ...bindings,
      bindings: bindings.bindings.map((b) => (b.detects ? { ...b, ready: false, model: null, problem: "no llama-server answers" } : b)),
    };
    mockFetch({ ...routes, "GET /api/bindings": unread });
    render(<App />);
    expect(screen.queryByRole("dialog", { name: "Runtime and settings" })).toBeNull();
    fireEvent.click(await screen.findByRole("button", { name: "Load a model" }));
    const dialog = screen.getByRole("dialog", { name: "Runtime and settings" });
    expect(dialog).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Models" }).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByRole("tabpanel", { name: "Models" }).contains(document.getElementById("models-panel"))).toBe(true);
  });

  it("offers no Load a model button when every detecting binding has its model", async () => {
    mockFetch({ ...routes, "GET /api/bindings": bindings });
    render(<App />);
    await screen.findByRole("option", { name: "detected · Orchard-3B-Q8_0.gguf" });
    expect(screen.queryByRole("button", { name: "Load a model" })).toBeNull();
  });
});

describe("unloading and switching local models", () => {
  it("unloads an app-started server", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const onLoaded = vi.fn();
    const calls = panel(running, {
      "POST /api/local-models/unload": { lines: ["stopped"], local_models: listed },
    }, noop, onLoaded);
    fireEvent.click(await screen.findByRole("button", { name: "Unload" }));
    await waitFor(() => expect(calls.some(c => c.method === "POST" && c.url === "/api/local-models/unload")).toBe(true));
    expect(onLoaded).toHaveBeenCalled();
  });

  it("offers Switch model without reintroducing Load a model when a local model is ready", async () => {
    mockFetch({ "GET /api/bindings": bindings, "GET /api/conversations": conversations,
      "GET /api/maintenance": maintenance, "GET /api/memory": memory, "GET /api/candidates": candidates });
    render(<App />);
    expect(await screen.findByRole("button", { name: "Switch model" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Load a model" })).toBeNull();
  });

  it("handles null serving_file in loadQuestion, hides Load a model when MLX is ready, and notifies on unmount failure", async () => {
    const ggufReady = {
      ...running,
      runtime: "llama-server" as const,
      server: { ...running.server!, serving_file: null },
      servers: [{ binding: running.binding, runtime: "llama-server" as const,
        server: { ...running.server!, serving_file: null }, exited: null }],
    };
    const { ModelsPanel, loadQuestion } = await import("../components/ModelsPanel");
    const mlxModel = { ...(listed as LocalModels).models[0], runtime: "mlx" as const };
    expect(loadQuestion(ggufReady, mlxModel)).toContain("serving no reported model and starts mlx_lm.server");
    expect(loadQuestion(ggufReady, mlxModel)).not.toContain("serving null");

    const mlxReadyBindings = {
      ...bindings,
      bindings: [
        { ...bindings.bindings[0], ready: false, detects: true, runtime: "llama-server" },
        { ...bindings.bindings[1], ready: true, detects: false, runtime: "mlx" },
      ],
    };
    mockFetch({ "GET /api/bindings": mlxReadyBindings, "GET /api/conversations": conversations,
      "GET /api/maintenance": maintenance, "GET /api/memory": memory, "GET /api/candidates": candidates });
    render(<App />);
    expect(await screen.findByRole("button", { name: "Switch model" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Load a model" })).toBeNull();

    vi.spyOn(window, "confirm").mockReturnValue(true);
    const pending = deferred<Response>();
    const notify = vi.fn();
    mockFetch({ "GET /api/local-models": listed, "POST /api/local-models/load": () => pending.promise });
    const view = render(<ModelsPanel busy={false} reloadKey={0} onBusy={noop} onLoaded={noop} notify={notify} />);
    fireEvent.click(await screen.findByRole("button", { name: "Load Garden-7B-Q4_K_M.gguf" }));
    view.unmount();
    await act(async () => pending.resolve(json({ error: { code: "load_failed", message: "boom after close" } }, 500)));
    expect(notify).toHaveBeenCalledWith("boom after close", "bad");
  });
});
