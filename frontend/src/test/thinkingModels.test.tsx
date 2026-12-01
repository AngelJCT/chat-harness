import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ModelsPanel } from "../components/ModelsPanel";
import listed from "../fixtures/local_models.json";
import loaded from "../fixtures/local_models_load.json";
import type { LocalModels, ThinkingChoice, ThinkingMode } from "../types";
import { json, mockFetch } from "./mock";

const noop = () => {};
afterEach(() => vi.restoreAllMocks());

function setup(modes: ThinkingMode[], current?: ThinkingChoice) {
  const state = structuredClone(current ? loaded.local_models : listed) as LocalModels;
  const model = current ? state.models.find(m => m.loaded)! : state.models[0];
  model.thinking_modes = modes;
  state.models = [model];
  if (current) state.server!.thinking = current;
  const calls = mockFetch({
    "GET /api/local-models": state,
    "POST /api/local-models/load": (init?: RequestInit) => {
      const request = JSON.parse(init!.body as string) as { thinking?: ThinkingChoice };
      state.server = { ...loaded.local_models.server, thinking: request.thinking, serving: model.path } as LocalModels["server"];
      model.loaded = true;
      return json({ ...loaded, local_models: state });
    },
  });
  render(<ModelsPanel busy={false} reloadKey={0} onBusy={noop} onLoaded={noop} notify={noop} />);
  return { model, calls };
}

it.each([
  ["default", "off", "on", "budget", "low", "high"],
  ["default", "off", "on"],
  ["default", "off", "minimal", "max"],
  ["default"],
] as ThinkingMode[][])("starts with Runtime default and offers only advertised controls (%j)", async (...modes) => {
  const { model, calls } = setup(modes);
  const select = await screen.findByRole("combobox", { name: `Thinking for ${model.name}` }) as HTMLSelectElement;
  expect(select.value).toBe("default");
  expect(within(select).getAllByRole("option").map(o => (o as HTMLOptionElement).value)).toEqual(modes);
  expect(select.disabled).toBe(modes.length === 1);
  vi.spyOn(window, "confirm").mockReturnValue(true);
  fireEvent.click(screen.getByRole("button", { name: `Load ${model.name}` }));
  await waitFor(() => expect(calls.filter(c => c.method === "POST")).toHaveLength(1));
  expect(calls.find(c => c.method === "POST")?.body).toEqual({ path: model.path });
});

it("requires a positive integer budget and sends it only after confirmation", async () => {
  const { model, calls } = setup(["default", "off", "on", "budget"]);
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
  fireEvent.change(await screen.findByRole("combobox", { name: `Thinking for ${model.name}` }), { target: { value: "budget" } });
  const load = screen.getByRole("button", { name: `Load ${model.name}` }) as HTMLButtonElement;
  const budget = screen.getByRole("spinbutton", { name: `Thinking token limit for ${model.name}` });
  for (const value of ["", "0", "-1", "1.5", "2147483648"]) {
    fireEvent.change(budget, { target: { value } });
    expect(load.disabled).toBe(true);
  }
  fireEvent.change(budget, { target: { value: "512" } });
  expect(load.disabled).toBe(false);
  fireEvent.click(load);
  expect(confirm.mock.calls[0][0]).toContain("Thinking: Custom budget (512 tokens)");
  expect(calls.filter(c => c.method === "POST")).toHaveLength(0);
  confirm.mockReturnValue(true);
  fireEvent.click(load);
  await waitFor(() => expect(calls.find(c => c.method === "POST")?.body).toEqual({ path: model.path, thinking: { mode: "budget", tokens: 512 } }));
});

it("reloads the same model with a new choice and resets it to the configured default", async () => {
  const { model, calls } = setup(["default", "off", "on"], { mode: "off" });
  vi.spyOn(window, "confirm").mockReturnValue(true);
  const select = await screen.findByRole("combobox", { name: `Thinking for ${model.name}` });
  const load = screen.getByRole("button", { name: `Load ${model.name}` }) as HTMLButtonElement;
  expect((select as HTMLSelectElement).value).toBe("default");
  expect(load.disabled).toBe(false);
  expect(screen.getByText("Thinking requested for this load: Off")).toBeTruthy();
  fireEvent.change(select, { target: { value: "off" } });
  expect(load.disabled).toBe(true);
  fireEvent.change(select, { target: { value: "on" } });
  fireEvent.click(load);
  await screen.findByText("Thinking requested for this load: On");
  expect(load.disabled).toBe(true);
  fireEvent.change(select, { target: { value: "default" } });
  fireEvent.click(load);
  await waitFor(() => expect(calls.filter(c => c.method === "POST").map(c => c.body)).toEqual([
    { path: model.path, thinking: { mode: "on" } }, { path: model.path },
  ]));
  await waitFor(() => expect(load.disabled).toBe(true));
  expect(screen.queryByText("Thinking requested for this load: On")).toBeNull();
});
