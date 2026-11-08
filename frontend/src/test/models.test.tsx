// Any local model (T13a): the picker names the loaded file, Verify counting shows only what the server stored,
// a changed model is noticed in the turn, and diagnostics name each attempt's model.

import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { parseEvents } from "../api";
import { App } from "../App";
import { Bar, Chips, bindingLabel } from "../components/Chrome";
import { TurnDiagnostics } from "../components/Diagnostics";
import { LiveTurn, Log } from "../components/Log";
import bindings from "../fixtures/bindings.json";
import candidates from "../fixtures/candidates.json";
import conversationDetected from "../fixtures/conversation_detected.json";
import conversations from "../fixtures/conversations.json";
import diagnosticsDetected from "../fixtures/diagnostics_detected.json";
import maintenance from "../fixtures/maintenance.json";
import memory from "../fixtures/memory.json";
import swap from "../fixtures/stream_detected_swap.json";
import verified from "../fixtures/verify_counting.json";
import type { Binding, Conversation, TurnEvent } from "../types";
import { deferred, json, mockFetch } from "./mock";

const allBindings = bindings.bindings as Binding[];
const detected = allBindings.find((b) => b.name === "detected")!;
const noop = () => {};

/** The top bar keeps the binding readout; the picker and Verify counting are composer chips (T17). */
function bar(binding: string, list: Binding[] = allBindings) {
  render(
    <>
      <Bar bindings={list} binding={binding} busy={false} conversation={null} />
      <Chips bindings={list} binding={binding} busy={false} conversation={null} onBinding={noop} onMemory={noop}
        onWeb={noop} onVerify={noop} />
    </>,
  );
}

describe("the picker", () => {
  it("names the file llama-server has loaded, its capacity's source, and how counts are labeled", () => {
    bar("detected");
    expect(screen.getByRole("option", { name: "detected · Orchard-3B-Q8_0.gguf" })).toBeTruthy();
    const line = screen.getByText(/^Orchard-3B-Q8_0.gguf · answers generated: local/).textContent!;
    expect(line).toContain(`capacity 8192, read from llama-server ${detected.context!.capacity_read_at}`);
    expect(line).toContain("counting estimate (not verified)");
    expect(screen.getByRole("button", { name: "Verify counting" })).toBeTruthy();
  });

  it("offers Verify counting only for a binding that detects its model", () => {
    bar("local");
    expect(screen.getByRole("option", { name: "local · local" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Verify counting" })).toBeNull();
  });

  it("says when the limits were cut to the loaded model", () => {
    const cut: Binding = { ...detected, context: { ...detected.context!, working: 2048, cut: true, profile_working: 4096 } };
    bar("detected", [cut]);
    expect(screen.getByText(/of working 2048 \(cut from 4096\)/)).toBeTruthy();
  });

  it("names a detecting binding whose model was not read", () => {
    expect(bindingLabel({ ...detected, ready: false, model: null })).toBe("detected · model not read (not ready)");
  });
});

describe("Verify counting in the app", () => {
  it("shows each probe's numbers only after the server confirms the record, then reads the bindings again", async () => {
    const answer = deferred<Response>();
    const calls = mockFetch({
      "GET /api/bindings": bindings,
      "GET /api/conversations": conversations,
      "GET /api/maintenance": maintenance,
      "GET /api/memory": memory,
      "GET /api/candidates": candidates,
      "POST /api/bindings/detected/verify-counting": () => answer.promise,
    });
    render(<App />);
    await screen.findByRole("option", { name: /detected/ });
    fireEvent.change(screen.getByLabelText("Model"), { target: { value: "detected" } });
    fireEvent.click(screen.getByRole("button", { name: "Verify counting" }));

    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/verify-counting"))).toBe(true));
    expect(screen.queryByText(/probe 1/)).toBeNull();
    expect((screen.getByRole("button", { name: "Verify counting" }) as HTMLButtonElement).disabled).toBe(true);
    const before = calls.filter((c) => c.url === "/api/bindings").length;

    await act(async () => answer.resolve(json(verified)));
    const [first, second] = verified.verification.probes;
    await screen.findByText(`Verify counting on detected: Garden-7B-Q4_K_M.gguf · exact (${verified.verification.basis}) · 2 dispatches`);
    expect(screen.getByText(`probe 1: native ${first.native} · prompt_n ${first.prompt_n} + cache_n ${first.cache_n} = ${first.native} · match`)).toBeTruthy();
    expect(screen.getByText(new RegExp(`^probe 2: native ${second.native} `))).toBeTruthy();
    await waitFor(() => expect(calls.filter((c) => c.url === "/api/bindings").length).toBe(before + 1));
  });

  it("reports a refusal in the server's words", async () => {
    mockFetch({
      "GET /api/bindings": bindings,
      "GET /api/conversations": conversations,
      "GET /api/maintenance": maintenance,
      "GET /api/memory": memory,
      "GET /api/candidates": candidates,
      "POST /api/bindings/detected/verify-counting": () =>
        json({ error: { code: "busy", message: "the local generation pool is busy with conversation conv_x" } }, 409),
    });
    render(<App />);
    await screen.findByRole("option", { name: /detected/ });
    fireEvent.change(screen.getByLabelText("Model"), { target: { value: "detected" } });
    fireEvent.click(screen.getByRole("button", { name: "Verify counting" }));
    await screen.findByText("Verify counting: the local generation pool is busy with conversation conv_x");
    expect(screen.queryByText(/probe 1/)).toBeNull();
  });
});

describe("a changed model", () => {
  it("is named in the turn that noticed it", () => {
    const turn = parseEvents(swap.sse).events[0].data as TurnEvent;
    render(<LiveTurn live={{ conversationId: turn.conversation_id, userText: "And now?", turn, text: "", usage: null, end: null, errors: [] }} />);
    const region = screen.getByRole("region", { name: "current turn" });
    expect(region.textContent).toContain("llama-server now serves Orchard-3B-Q8_0.gguf (was Garden-7B-Q4_K_M.gguf)");
    expect(region.textContent).toContain("detected · Orchard-3B-Q8_0.gguf · attempt 1/2");
  });

  it("stays on the stored turn after the stream, with each turn's readable model name", () => {
    render(<Log conversation={conversationDetected as Conversation} live={null} ended={new Map()} />);
    const [first, second] = screen.getAllByRole("region", { name: /^turn / });
    expect(first.textContent).not.toContain("now serves");
    expect(first.textContent).toContain("detected (Garden-7B-Q4_K_M.gguf)");
    expect(second.textContent).toContain("llama-server now serves Orchard-3B-Q8_0.gguf (was Garden-7B-Q4_K_M.gguf)");
    expect(second.textContent).toContain("detected (Orchard-3B-Q8_0.gguf)");
  });

  it("shows in diagnostics as the model the turn and each attempt ran on", async () => {
    mockFetch({ "GET /api/turns/*/diagnostics": diagnosticsDetected });
    render(<TurnDiagnostics turnId="turn_x" bindings={allBindings} liveTurn={null} liveUsage={null} reloadKey={0} />);
    await screen.findByText(/^Admitted on Orchard-3B-Q8_0.gguf · build b0000-fixture · template sha256 [0-9a-f]{12}$/);
    expect(screen.getByText("Notice: llama-server now serves Orchard-3B-Q8_0.gguf (was Garden-7B-Q4_K_M.gguf)")).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Model" })).toBeTruthy();
    expect(screen.getByRole("cell", { name: /^Orchard-3B-Q8_0.gguf · build b0000-fixture/ })).toBeTruthy();
  });
});
