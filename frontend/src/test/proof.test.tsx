// The proof view (ink by support), the source lens (shared words) and the live margin (a turn's time), 2026-11-13.

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Answer } from "../components/Answer";
import { Bar } from "../components/Chrome";
import { Log, Trace, type Live } from "../components/Log";
import bindings from "../fixtures/bindings.json";
import conversation from "../fixtures/conversation.json";
import sources from "../fixtures/sources.json";
import { keyWords, shared } from "../lens";
import { marked, seconds, speed, stretches, summary, watched, type Mark } from "../trace";
import type { Binding, Conversation, Sentence, StreamEvent, TurnEvent } from "../types";
import { mockFetch } from "./mock";

afterEach(() => {
  vi.unstubAllGlobals();
  watched.clear();
});

const garden = conversation as unknown as Conversation;

describe("the proof view", () => {
  const text = "## Findings\n\nThe ferry carried 4810 passengers [S1]. 😀 Its captain is well liked.";
  const at = (needle: string) => [...text.slice(0, text.indexOf(needle))].length; // code points, as the API counts
  const sentences: Sentence[] = [
    { start: at("## Findings"), end: at("## Findings") + 11, support: "label", cites: [] },
    { start: at("The ferry"), end: at("😀") - 1, support: "cited", cites: [{ turn: 1, alias: "S1" }] },
    { start: at("😀"), end: [...text].length, support: "plain", cites: [] },
  ];

  it("marks each shown run with its sentence and that sentence's support", () => {
    const { container } = render(<Answer text={text} sentences={sentences} sourced />);
    const of = (support: string) => [...container.querySelectorAll(`.s-${support}`)].map((e) => e.textContent).join("");
    expect(of("label")).toBe("Findings"); // the heading's own marks stay hidden
    expect(of("cited")).toBe("The ferry carried 4810 passengers [S1].");
    expect(of("plain")).toBe("😀 Its captain is well liked."); // offsets after an emoji still land
    expect(container.querySelector(".msg")!.hasAttribute("data-sourced")).toBe(true);
    expect(container.textContent).toBe("FindingsThe ferry carried 4810 passengers [S1]. 😀 Its captain is well liked.");
  });

  it("does not single out sentences on a turn that sent no sources", () => {
    const { container } = render(<Answer text={text} sentences={sentences} />);
    expect(container.querySelector(".msg")!.hasAttribute("data-sourced")).toBe(false);
  });

  it("is a switch on the bar, and says what it does not show", () => {
    const onProof = vi.fn();
    const { rerender } = render(<Bar bindings={bindings.bindings as Binding[]} binding="hosted" busy={false}
      conversation={garden} proof={false} onProof={onProof} />);
    const button = screen.getByRole("button", { name: "Proof view" });
    expect(button.getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(button);
    expect(onProof).toHaveBeenCalled();
    rerender(<Log conversation={garden} live={null} ended={new Map()} proof />);
    expect(screen.getByLabelText("Thread").getAttribute("data-proof")).toBe("on");
    expect(screen.getByRole("note").textContent).toContain("It shows what is cited, not what is true.");
    rerender(<Log conversation={garden} live={null} ended={new Map()} />);
    expect(screen.getByLabelText("Thread").hasAttribute("data-proof")).toBe(false);
    expect(screen.queryByRole("note")).toBeNull();
  });

  it("renders the stored conversation's sentences from the API", () => {
    const { container } = render(<Log conversation={garden} live={null} ended={new Map()} proof />);
    const first = garden.turns[0];
    const cited = first.sentences!.filter((s) => s.support === "cited").length;
    expect(cited).toBeGreaterThan(0);
    expect(new Set([...container.querySelectorAll(".turn")][0].querySelectorAll(".s-cited")).size).toBeGreaterThan(0);
  });
});

describe("the source lens", () => {
  it("finds the words a sentence and a passage share, whatever their accents and case", () => {
    expect([...keyWords("The Zorvale ferry carried 4,810 passengers in 2031 [S1, S2].")].sort())
      .toEqual(["2031", "4810", "carried", "ferry", "passengers", "zorvale"]);
    const pieces = shared("El Transbordador llevó 4810 pasajeros [S1].", "El transbordador de Zorvale llevo 4,810 pasajeros.");
    expect(pieces.filter((p) => p.hit).map((p) => p.text)).toEqual(["transbordador", "llevo", "4,810", "pasajeros"]);
    expect(pieces.map((p) => p.text).join("")).toBe("El transbordador de Zorvale llevo 4,810 pasajeros."); // nothing lost
    expect(shared("Nothing in common here.", "Tides and harbours.").some((p) => p.hit)).toBe(false);
  });

  it("marks the shared words in the citation's card, and says they are not proof", async () => {
    mockFetch({ "GET /api/turns/*/sources": sources });
    const { container } = render(<Log conversation={garden} live={null} ended={new Map()} />);
    const cite = container.querySelector<HTMLAnchorElement>("a.cite")!;
    fireEvent.mouseOver(cite);
    await waitFor(() => expect(document.querySelectorAll(".cite-preview mark.lens-hit").length).toBeGreaterThan(0));
    const card = screen.getByRole("tooltip");
    const marks = [...card.querySelectorAll("mark.lens-hit")].map((m) => m.textContent!.toLowerCase());
    const sentence = [...container.querySelectorAll(`[data-s="${cite.closest<HTMLElement>("[data-s]")!.dataset.s}"]`)]
      .map((e) => e.textContent).join("").toLowerCase();
    expect(marks.every((word) => sentence.includes(word))).toBe(true);
    expect(card.textContent).toContain("Shared words are not proof.");
  });

  it("answers to the whole cited sentence in proof view, and only to the marker outside it", async () => {
    mockFetch({ "GET /api/turns/*/sources": sources });
    const { container, rerender } = render(<Log conversation={garden} live={null} ended={new Map()} proof />);
    const words = [...container.querySelectorAll<HTMLElement>(".msg .s-cited")].find((e) => !e.querySelector("a.cite"))!;
    fireEvent.mouseOver(words);
    expect(await screen.findByRole("tooltip")).toBeTruthy();
    fireEvent.mouseOut(words);
    expect(screen.queryByRole("tooltip")).toBeNull();
    rerender(<Log conversation={garden} live={null} ended={new Map()} />);
    fireEvent.mouseOver(container.querySelectorAll<HTMLElement>(".msg .s-cited")[0]);
    expect(screen.queryByRole("tooltip")).toBeNull();
  });
});

describe("the live margin", () => {
  const ev = (event: string, data: unknown = {}) => ({ event, data }) as StreamEvent;

  it("stamps each phase once, and a notch for each citation that arrives", () => {
    let marks: Mark[] = [{ kind: "preparing", at: 0 }];
    marks = marked(marks, ev("stage", { stage: "searching", host: "h" }), 400);
    marks = marked(marks, ev("stage", { stage: "reading", pages: 2 }), 2400);
    marks = marked(marks, ev("turn"), 5000);
    marks = marked(marks, ev("progress", { reasoning_chars: 10 }), 6000);
    marks = marked(marks, ev("progress", { reasoning_chars: 300 }), 9000); // still thinking: no new mark
    marks = marked(marks, ev("text_delta", { text: "The ferry " }), 18000, "", "The ferry ");
    marks = marked(marks, ev("text_delta", { text: "sails [S1]. And [S2, S3]." }), 20000, "The ferry ", "The ferry sails [S1]. And [S2, S3].");
    marks = marked(marks, ev("progress", { reasoning_chars: 400 }), 21000); // after writing began: ignored
    marks = marked(marks, ev("completed"), 38000);
    expect(marks.map((m) => m.kind)).toEqual(
      ["preparing", "searching", "reading", "model", "thinking", "writing", "cite", "cite", "end"]);
    const { parts, total, cites } = stretches(marks, 99999);
    expect(parts).toEqual([
      { kind: "preparing", ms: 400 }, { kind: "searching", ms: 2000 }, { kind: "reading", ms: 2600 },
      { kind: "model", ms: 1000 }, { kind: "thinking", ms: 12000 }, { kind: "writing", ms: 20000 },
    ]);
    expect(total).toBe(38000); // it stopped at the end mark, not at `now`
    expect(cites.map((c) => c.toFixed(3))).toEqual(["0.526", "0.526"]);
    expect(summary(parts)).toBe("preparing 0.4 s · searching 2.0 s · reading pages 2.6 s · prompt 1.0 s · thinking 12 s · writing 20 s");
    expect(speed(marks, 600, 99999)).toBe(30); // 600 characters over the 20 s of writing
    expect([seconds(950), seconds(12400)]).toEqual(["0.9 s", "12 s"]);
  });

  it("grows with the clock while the turn runs, and gives no speed before a second of writing", () => {
    const marks: Mark[] = [{ kind: "preparing", at: 0 }, { kind: "model", at: 1000 }, { kind: "writing", at: 3000 }];
    expect(stretches(marks, 3500).parts.at(-1)).toEqual({ kind: "writing", ms: 500 });
    expect(speed(marks, 40, 3500)).toBeNull();
    expect(speed(marks, 40, 5000)).toBe(20);
    expect(stretches([], 10).parts).toEqual([]);
  });

  it("draws one stretch per phase with its times in words", () => {
    const marks: Mark[] = [{ kind: "preparing", at: 0 }, { kind: "model", at: 1000 }, { kind: "thinking", at: 2000 },
      { kind: "writing", at: 8000 }, { kind: "cite", at: 9000 }, { kind: "end", at: 12000 }];
    const { container } = render(<Trace marks={marks} chars={200} />);
    expect([...container.querySelectorAll(".tr")].map((e) => e.className)).toEqual(
      ["tr tr-preparing", "tr tr-model", "tr tr-thinking", "tr tr-writing"]);
    expect(container.querySelectorAll(".tr-cite")).toHaveLength(1);
    expect(screen.getByRole("img").getAttribute("aria-label")).toBe(
      "Watched on this page, by this browser's clock: preparing 1.0 s · prompt 1.0 s · thinking 6.0 s · writing 4.0 s · 50 chars/s · 12 s in all");
  });

  it("stays on a turn this page watched after it is stored, and is absent from one it did not", () => {
    const stored = garden.turns[0];
    const turn = { turn_id: stored.id, answered_by: null, attempt: 1, max_attempts: 2, binding: "local", web: null } as unknown as TurnEvent;
    const live: Live = { conversationId: garden.id, userText: "q", turn, text: stored.answer_text ?? "", usage: null,
      end: null, errors: [], sentAt: 0,
      marks: [{ kind: "preparing", at: 0 }, { kind: "model", at: 500 }, { kind: "writing", at: 1500 }, { kind: "end", at: 4500 }] };
    const { container, rerender } = render(<Log conversation={garden} live={live} ended={new Map()} />);
    rerender(<Log conversation={garden} live={null} ended={new Map()} />); // the next message was sent, or none is live
    const turns = [...container.querySelectorAll(".turn")];
    expect(turns[0].classList.contains("traced")).toBe(true);
    expect(turns[0].querySelector(".trace-line")!.textContent).toContain("watched: preparing 0.5 s · prompt 1.0 s · writing 3.0 s");
    expect(turns.slice(1).some((t) => t.classList.contains("traced"))).toBe(false);
  });
});
