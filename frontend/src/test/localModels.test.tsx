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
  it("lists each file with its size in bytes, and says nothing answers before a load", async () => {
    panel(listed as LocalModels);
    await screen.findByText("Models (none loaded)");
    expect(screen.getByText(`no llama-server answers for ${listed.binding}`)).toBeTruthy();
    expect(screen.getByText("1,000 bytes · fixture-pub/Garden-7B/Garden-7B-Q4_K_M.gguf")).toBeTruthy();
    expect(screen.getByText("700 bytes · fixture-pub/Orchard-3B/Orchard-3B-Q8_0.gguf")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Load Garden-7B-Q4_K_M.gguf" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("names the loaded file and that the app started its server", async () => {
    panel(running);
    await screen.findByText("Models (Orchard-3B-Q8_0.gguf · started by the app)");
    const pid = running.server!.pid;
    expect(screen.getByText(new RegExp(`^llama-server \\(pid ${pid}, started by the app at .*\\) serves Orchard-3B-Q8_0.gguf$`))).toBeTruthy();
    expect((screen.getByRole("button", { name: "Load Orchard-3B-Q8_0.gguf" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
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
    expect(screen.queryByText(/no \[local_models\] section/)).toBeNull();
    await act(async () => answer.resolve(json(listed)));
    await screen.findByText("Models (none loaded)");
  });

  it("explains when no model can be loaded here", async () => {
    panel({ ...(listed as LocalModels), configured: false, server: null, models: [] });
    await screen.findByText("no [local_models] section in the config: no model can be loaded here");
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

  it("reads the bindings again after the load, and picks the binding the model was loaded for", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const calls = mockFetch({ ...routes, "GET /api/bindings": bindings, "POST /api/local-models/load": loaded });
    render(<App />);
    await waitFor(() => expect((screen.getByLabelText("Model") as HTMLSelectElement).value).toBe("local"));
    fireEvent.click(screen.getByRole("tab", { name: "Models" })); // the Models panel is a tab of the inspector (T17)
    fireEvent.click(await screen.findByRole("button", { name: "Load Orchard-3B-Q8_0.gguf" }));
    const notice = await screen.findByText(loaded.lines[0]);
    await waitFor(() => expect(calls.filter((c) => c.url === "/api/bindings").length).toBe(2));
    expect(screen.getByRole("option", { name: "detected · Orchard-3B-Q8_0.gguf" })).toBeTruthy();
    expect((screen.getByLabelText("Model") as HTMLSelectElement).value).toBe(loaded.binding.name);
    const notices = notice.closest("details")!; // notices wait folded in the bar until opened
    expect(notices.open).toBe(false);
    expect(notices.querySelector("summary")!.textContent).toMatch(/^Notices \(\d+\)$/);
  });

  it("opens the inspector on the Models tab while a detecting binding has no model read", async () => {
    const unread = {
      ...bindings,
      bindings: bindings.bindings.map((b) => (b.detects ? { ...b, ready: false, model: null, problem: "no llama-server answers" } : b)),
    };
    mockFetch({ ...routes, "GET /api/bindings": unread });
    render(<App />);
    const tab = screen.getByRole("tab", { name: "Models" });
    expect(tab.getAttribute("aria-selected")).toBe("false");
    fireEvent.click(screen.getByRole("button", { name: "Panels" })); // close the inspector first
    expect(document.querySelector(".app")!.getAttribute("data-panels")).toBe("closed");
    fireEvent.click(await screen.findByRole("button", { name: "Load a model" }));
    expect(tab.getAttribute("aria-selected")).toBe("true");
    expect(document.querySelector(".app")!.getAttribute("data-panels")).toBe("open");
    expect(screen.getByRole("tabpanel", { name: "Models" }).contains(document.getElementById("models-panel"))).toBe(true);
  });

  it("offers no Load a model button when every detecting binding has its model", async () => {
    mockFetch({ ...routes, "GET /api/bindings": bindings });
    render(<App />);
    await screen.findByRole("option", { name: "detected · Orchard-3B-Q8_0.gguf" });
    expect(screen.queryByRole("button", { name: "Load a model" })).toBeNull();
  });
});
