// While an answer streams, each new token parses only the live answer; the stored answers above it are not parsed again.

import { render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Log, type Live } from "../components/Log";
import conversation from "../fixtures/conversation.json";
import { parse } from "../markdown";
import type { Conversation } from "../types";

vi.mock("../markdown", async (original) => {
  const actual = await original<typeof import("../markdown")>();
  return { ...actual, parse: vi.fn(actual.parse) };
});

const garden = conversation as unknown as Conversation;
const noop = () => {};
const live = (text: string): Live =>
  ({ conversationId: garden.id, userText: "next", turn: null, text, usage: null, end: null, errors: [] });

describe("a streaming answer", () => {
  it("parses only the live text for a new token", () => {
    const log = (text: string) =>
      <Log conversation={garden} live={live(text)} ended={new Map()} streaming onDiagnostics={noop} />;
    const { rerender } = render(log("The greenhouse"));
    expect(vi.mocked(parse).mock.calls.length).toBe(garden.turns.length + 1); // every stored answer, then the live one
    vi.mocked(parse).mockClear();
    rerender(log("The greenhouse faces"));
    expect(vi.mocked(parse).mock.calls.map(([text]) => text)).toEqual(["The greenhouse faces"]);
  });
});
