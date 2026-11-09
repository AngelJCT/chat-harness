// The Turn tab's Coverage section (T19): one line per anchor of the sent passages, fewest hits first.

import { render, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { TurnPanel } from "../components/TurnPanel";
import type { Live } from "../components/Log";
import conversation from "../fixtures/conversation.json";
import type { Conversation, Coverage, Turn, TurnEvent, WebRecord } from "../types";

const garden = conversation as unknown as Conversation;

function panel(c: Conversation, turn: Turn) {
  return render(<TurnPanel conversation={c} focused={turn.id} live={null} ended={new Map()} bindings={[]}
    reloadKey={0} hover={null} target={null} />);
}

function section(tab: HTMLElement, title: string): HTMLElement | undefined {
  return [...tab.querySelectorAll<HTMLElement>(".tp-section")].find(
    (s) => s.querySelector("h3")?.textContent === title);
}

function withWeb(coverage: Coverage | null): { c: Conversation; turn: Turn } {
  const web = { ...garden.turns[0].web!, coverage };
  const turn = { ...garden.turns[0], sources: [], web } as Turn;
  return { c: { ...garden, turns: [turn] }, turn };
}

const COVERED: Coverage = {
  passages: 2,
  terms: [
    { text: "Zorvale", kind: "name", hits: 0, in: [] },
    { text: "kestrel", kind: "word", hits: 2, in: ["S1", "S2"] },
    { text: "Kestrel Province", kind: "name", hits: 2, in: ["S1", "S2"] },
  ],
};

describe("the Turn tab's Coverage section", () => {
  it("shows one line per anchor, fewest hits first, and no words", () => {
    const { c, turn } = withWeb(COVERED);
    const tab = panel(c, turn).getByLabelText(`turn ${turn.seq} in focus`);
    const lines = [...section(tab, "Coverage")!.querySelectorAll("div.meta")].map((d) => d.textContent);
    expect(lines).toEqual(["'Zorvale' in 0 of 2 passages", "'Kestrel Province' in 2 of 2 passages"]);
  });

  const WITHHELD: Coverage = { ...COVERED, trigger: { rule: "r1", form: "no_passages",
    reason: "none of the 2 passages read mentions 'Zorvale'" } };

  it("names a fired trigger before the anchors (no_passages form)", () => {
    const { c, turn } = withWeb(WITHHELD);
    const tab = panel(c, turn).getByLabelText(`turn ${turn.seq} in focus`);
    const lines = [...section(tab, "Coverage")!.querySelectorAll("div.meta")].map((d) => d.textContent);
    expect(lines[0]).toBe("D9 trigger 2 (r1) fired: none of the 2 passages read mentions 'Zorvale'; the 2 withheld, "
      + "answer not from sources");
    expect(lines.slice(1)).toEqual(["'Zorvale' in 0 of 2 passages", "'Kestrel Province' in 2 of 2 passages"]);
  });

  it("names a fired trigger in the boundary form", () => {
    const { c, turn } = withWeb({ ...WITHHELD, trigger: { ...WITHHELD.trigger!, form: "boundary" } });
    const tab = panel(c, turn).getByLabelText(`turn ${turn.seq} in focus`);
    const lines = [...section(tab, "Coverage")!.querySelectorAll("div.meta")].map((d) => d.textContent);
    expect(lines[0]).toBe("D9 trigger 2 (r1) fired: none of the 2 passages read mentions 'Zorvale'; passages sent "
      + "with that stated");
  });

  it("reads not recorded for a turn stored before coverage", () => {
    const { c, turn } = withWeb(null);
    const tab = panel(c, turn).getByLabelText(`turn ${turn.seq} in focus`);
    expect(within(section(tab, "Coverage")!).getByText("not recorded")).toBeTruthy();
  });

  it("reads no key terms for a message without anchors", () => {
    const words: Coverage = { passages: 3, terms: [{ text: "kestrel", kind: "word", hits: 3, in: ["S1", "S2", "S3"] }] };
    const { c, turn } = withWeb(words);
    const tab = panel(c, turn).getByLabelText(`turn ${turn.seq} in focus`);
    expect(within(section(tab, "Coverage")!).getByText("no key terms in the message")).toBeTruthy();
  });

  it("is absent when the turn did no web work", () => {
    const web: WebRecord = { ...garden.turns[0].web!, searched: false, urls_supplied: 0,
      from_sources: null, no_source_reason: null, reason: "no factual cue (D10 rules)", query: null };
    const turn = { ...garden.turns[0], sources: [], web } as Turn;
    const tab = panel({ ...garden, turns: [turn] }, turn).getByLabelText(`turn ${turn.seq} in focus`);
    expect([...tab.querySelectorAll("h3")].map((h) => h.textContent)).not.toContain("Coverage");
  });

  it("shows the live turn's coverage while it streams", () => {
    const turn = garden.turns[0];
    const t = {
      conversation_id: garden.id, turn_id: "turn-live", attempt_id: "a1", attempt: 1, max_attempts: 2,
      binding: "hosted", model_id: "m", model: null, notices: [], destination: "local",
      context: null, input: null, memory: null,
      web: { ...turn.web!, sources: [], coverage: COVERED },
      notes: [],
    } as unknown as TurnEvent;
    const live = { conversationId: garden.id, userText: "q", turn: t, text: "", usage: null, end: null,
      errors: [] } as Live;
    const { getByLabelText } = render(<TurnPanel conversation={{ ...garden, turns: [] }} focused="turn-live"
      live={live} ended={new Map()} bindings={[]} reloadKey={0} hover={null} target={null} />);
    const tab = getByLabelText("turn 1 in focus");
    expect(section(tab, "Coverage")!.textContent).toContain("'Zorvale' in 0 of 2 passages");
  });
});
