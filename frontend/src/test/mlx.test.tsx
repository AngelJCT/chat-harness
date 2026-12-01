// An MLX model folder on mlx_lm.server (T47a): the picker names the folder, the readout says the capacity is
// configured and how counts are labeled; llama-server and hosted bindings read as they did.

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Chips, bindingLabel, bindingText, verificationLines } from "../components/Chrome";
import bindings from "../fixtures/bindings.json";
import verified from "../fixtures/verify_counting.json";
import type { Binding, Verification } from "../types";

const all = bindings.bindings as Binding[];
const byName = (name: string) => all.find((b) => b.name === name)!;

// Synthetic: the shape `/api/bindings` gives an MLX binding; the folder, sizes and hash are made up.
const mlx: Binding = {
  name: "mlx",
  model_id: "fixture-mlx",
  ready: true,
  problem: null,
  destination: "local",
  input_counting: "estimate",
  context: {
    capacity: 16384, working: 8192, soft: null, margin: 32, output_reserve: 512, input_allowance: 7648,
    capacity_source: "config: fixture",
  },
  notes: ["MLX server: http://127.0.0.1:8081 · model folder Fixture-9B-MLX-8bit"],
  detects: false,
  model: {
    file: "Fixture-9B-MLX-8bit", path: "/fixture/mlx/Fixture-9B-MLX-8bit", size_bytes: 1234,
    modified: "2026-11-22T00:00:00+00:00", build: null, template_sha256: "ab".repeat(32),
    request_model: "/fixture/mlx/Fixture-9B-MLX-8bit", capacity: 16384, slots: null,
    read_at: "2026-11-22T00:00:00+00:00",
  },
  counting_basis: "byte estimate (utf8_bytes)",
  runtime: "mlx",
  endpoint: "http://127.0.0.1:8081/v1/chat/completions",
};

describe("an MLX binding", () => {
  it("is named by its folder in the picker, or says the folder was not read", () => {
    expect(bindingLabel(mlx)).toBe("mlx · Fixture-9B-MLX-8bit");
    expect(bindingLabel({ ...mlx, ready: false, model: null, context: null })).toBe("mlx · model not read (not ready)");
    expect(bindingLabel({ ...mlx, ready: false })).toBe("mlx · Fixture-9B-MLX-8bit (not ready)");
  });

  it("reads its folder, a configured capacity, and byte-estimate counting", () => {
    expect(bindingText(mlx)).toBe(
      "Fixture-9B-MLX-8bit · answers generated: local · capacity 16384, from config · " +
        "input allowance 7648 of working 8192 · counting estimate (byte estimate (utf8_bytes))",
    );
  });

  it("shows the problem when it is not ready", () => {
    const down = "cannot use the MLX server at http://127.0.0.1:8081: /health: could not connect";
    expect(bindingText({ ...mlx, ready: false, problem: down, model: null, context: null })).toBe(down);
  });
});

describe("other bindings read as before", () => {
  it("a detecting llama-server binding", () => {
    const detected = byName("detected");
    expect(bindingLabel(detected)).toBe("detected · Orchard-3B-Q8_0.gguf");
    expect(bindingText(detected)).toBe(
      "Orchard-3B-Q8_0.gguf · answers generated: local · capacity 8192, read from llama-server " +
        `${detected.model?.read_at} · input allowance 4000 of working 4096 · counting estimate (not verified)`,
    );
    const { runtime: _, ...withoutRuntime } = detected;
    expect(bindingText(withoutRuntime)).toBe(bindingText(detected));
  });

  it("a hosted binding and a pinned llama-server binding", () => {
    const hosted = byName("hosted");
    expect(bindingLabel(hosted)).toBe("hosted · fixture.invalid");
    expect(bindingText(hosted)).toBe(
      "fixture-model · answers generated: fixture.invalid · counting estimate · input allowance 4000 of working 4096",
    );
    expect(bindingLabel(byName("local"))).toBe("local · local");
  });
});

// T47b: Verify counting is offered for a ready MLX binding.
function chips(list: Binding[], binding: string) {
  const noop = () => {};
  render(
    <Chips bindings={list} binding={binding} busy={false} conversation={null} onBinding={noop} onMemory={noop}
      onWeb={noop} onVerify={noop} />,
  );
}

describe("Verify counting", () => {
  it("is offered for a ready MLX binding, with a title that does not name llama-server", () => {
    chips([mlx, ...all], "mlx");
    const button = screen.getByRole("button", { name: "Verify counting" });
    expect(button.getAttribute("title")).toBe(
      "Compare the model folder's own count with the input the MLX server reports (two short requests)",
    );
  });

  it("offers lamq verification with native count and reused input labels", () => {
    chips([{ ...mlx, name: "inkling", runtime: "lamq" }], "inkling");
    expect(screen.getByRole("button", { name: "Verify counting" }).title).toContain("lamq");
    const result = { ...verified.verification, runtime: "lamq" } as Verification;
    expect(verificationLines(result)[2]).toBe("probe 2: own count 19 · server reported 19 input tokens (13 reused) · match");
  });

  it("is not offered for an MLX binding that is not ready", () => {
    chips([{ ...mlx, ready: false }, ...all], "mlx");
    expect(screen.queryByRole("button", { name: "Verify counting" })).toBeNull();
  });

  it("is not offered for a hosted binding", () => {
    chips(all, "hosted");
    expect(screen.queryByRole("button", { name: "Verify counting" })).toBeNull();
  });

  it("is offered for a detecting llama-server binding as before", () => {
    chips(all, "detected");
    expect(screen.getByRole("button", { name: "Verify counting" }).getAttribute("title")).toBe(
      "Compare llama-server's own count with what it processes, on the loaded model (two short requests)",
    );
  });
});

describe("a Verify counting record's probe lines", () => {
  const record = verified.verification as Verification;

  it("word an MLX record's numbers as the server's reported total and reused part", () => {
    const mlxRecord: Verification = {
      ...record, runtime: "mlx",
      probes: [{ native: 29, prompt_n: 24, cache_n: 5, matches: true }, { native: 30, prompt_n: 24, cache_n: 5, matches: false }],
    };
    expect(verificationLines(mlxRecord).slice(1)).toEqual([
      "probe 1: own count 29 · server reported 29 input tokens (5 reused) · match",
      "probe 2: own count 30 · server reported 29 input tokens (5 reused) · MISMATCH",
    ]);
  });

  it("read as before for a llama-server record", () => {
    expect(record.runtime).toBe("llama-server");
    expect(verificationLines(record).slice(1)).toEqual([
      "probe 1: native 13 · prompt_n 13 + cache_n 0 = 13 · match",
      "probe 2: native 19 · prompt_n 6 + cache_n 13 = 19 · match",
    ]);
  });

  it("keeps an older record's input totals without attributing them to a runtime", () => {
    expect(verificationLines({ ...record, runtime: "unknown" })[1]).toBe(
      "probe 1: own count 13 · recorded input total 13 · runtime unrecorded · match");
  });
});
