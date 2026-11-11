// Answers, citations, D8 flags, source cards, and where each part of a turn went.

import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Answer, segments } from "../components/Answer";
import { Bar, Chips, MEMORY_OFF } from "../components/Chrome";
import { Log, Where } from "../components/Log";
import { TurnPanel } from "../components/TurnPanel";
import bindings from "../fixtures/bindings.json";
import conversation from "../fixtures/conversation.json";
import memoryOff from "../fixtures/conversation_memory_off.json";
import diagnostics from "../fixtures/diagnostics.json";
import sources from "../fixtures/sources.json";
import type { Binding, Conversation } from "../types";
import { mockFetch } from "./mock";

const garden = conversation as unknown as Conversation;
const quiet = memoryOff as unknown as Conversation;
const noop = () => {};

/** The thread and the Turn tab side by side, the first turn in focus (T17: sources and the check live in the tab). */
function withTurnTab() {
  mockFetch({ "GET /api/turns/*/sources": sources, "GET /api/turns/*/diagnostics": diagnostics });
  render(
    <>
      <Log conversation={garden} live={null} ended={new Map()} focused={garden.turns[0].id} />
      <TurnPanel conversation={garden} focused={garden.turns[0].id} live={null} ended={new Map()}
        bindings={bindings.bindings as Binding[]} reloadKey={0} hover={null} target={null} />
    </>,
  );
}

describe("an answer with citations and flags", () => {
  it("keeps Python code-point spans aligned after emoji and within Markdown", () => {
    const text = "😀 Intro. **Value is 42 [S1].** 🧑‍💻 Next [S2].";
    const points = [...text];
    const at = (needle: string) => [...text.slice(0, text.indexOf(needle))].length;
    const citations = ["S1", "S2"].map((alias) => ({ start: at(alias), end: at(alias) + 2,
      turn: 1, alias, status: "current" as const, url: "https://fixture.invalid", title: "Synthetic" }));
    const start = at("Value");
    const end = at("🧑") - 1;
    const check = { checked: 1, unsupported: 1, uncited: 0, unknown_citations: 0, unsent_links: null, label: "synthetic check",
      flags: [{ start, end, kind: "unsupported", detail: "not in S1: 42" }] };
    const { container } = render(<Answer text={text} citations={citations} check={check} />);
    expect([...container.querySelectorAll("a.cite")].map((a) => a.textContent)).toEqual(["S1", "S2"]);
    expect(container.querySelector("mark.flag")?.textContent).toBe("Value is 42 [S1].");
    expect(container.querySelector("mark.flag strong")).not.toBeNull();
    expect(segments(text, check, citations).map((s) => s.text).join("")).toBe(text);
    expect(segments(text, check, citations).filter((s) => s.flag).map((s) => s.text).join("")).toBe(points.slice(start, end).join(""));
  });

  it("keeps the answer's text exactly as stored", () => {
    const turn = garden.turns[0];
    expect(segments(turn.answer_text!, turn.check, turn.citations).map((s) => s.text).join("")).toBe(turn.answer_text);
  });

  it("links each resolved citation to its source card in the Turn tab and strikes through an unknown one", () => {
    withTurnTab();
    const first = screen.getByRole("region", { name: "turn 1" });
    const links = [...first.querySelectorAll<HTMLAnchorElement>("a.cite")];
    expect(links.map((a) => a.textContent)).toEqual(["S1", "S1"]);
    for (const a of links) expect(document.getElementById(a.getAttribute("href")!.slice(1))).not.toBeNull();
    const unknown = first.querySelector(".cite.unknown")!;
    expect(unknown.textContent).toBe("S9");
    expect(unknown.closest("a")).toBeNull();
  });

  it("marks and labels each sentence the D8 check flagged", () => {
    render(<Log conversation={garden} live={null} ended={new Map()} />);
    const first = screen.getByRole("region", { name: "turn 1" });
    const flagged = garden.turns[0].check!.flags.filter((f) => f.kind !== "unknown_citation");
    expect(first.querySelectorAll("mark.flag")).toHaveLength(flagged.length);
    expect([...first.querySelectorAll(".flag-label")].map((l) => l.textContent)).toEqual(flagged.map((f) => `[${f.kind}]`));
    expect(first.querySelector("mark.flag")!.getAttribute("title")).toContain("not in S1: 2031");
  });

  it("states the check's label once, in the Turn tab", () => {
    withTurnTab();
    const tab = screen.getByLabelText("turn 1 in focus");
    expect(within(tab).getAllByText(garden.turns[0].check!.label)).toHaveLength(1);
    expect(screen.getAllByText(garden.turns[0].check!.label)).toHaveLength(1);
  });

  it("summarizes Sources (n) and Details under the answer, and both open the turn; a citation goes to its source", () => {
    const onOpen = vi.fn();
    const onCite = vi.fn();
    render(<Log conversation={garden} live={null} ended={new Map()} onOpenTurn={onOpen} onCite={onCite} />);
    const first = screen.getByRole("region", { name: "turn 1" });
    expect(first.querySelector("details")).toBeNull(); // nothing folded under the answer any more
    fireEvent.click(within(first).getByRole("button", { name: `Sources (${garden.turns[0].sources.length})` }));
    fireEvent.click(within(first).getByRole("button", { name: "Details" }));
    expect(onOpen.mock.calls).toEqual([[garden.turns[0].id], [garden.turns[0].id]]);
    fireEvent.click(first.querySelector("a.cite")!);
    expect(onCite).toHaveBeenCalledWith({ seq: 1, alias: "S1" });
    expect(first.querySelector(".where")).not.toBeNull(); // where it went stays in view
  });

  it("opens source links without a referrer", () => {
    withTurnTab();
    const card = document.getElementById("source-t1-S1")!;
    const link = card.querySelector("a")!;
    expect(link.getAttribute("href")).toBe(garden.turns[0].sources[0].url);
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
  });
});

describe("where a turn went", () => {
  it("shows the answer's destination and the search's destination separately", () => {
    render(<Log conversation={garden} live={null} ended={new Map()} />);
    const first = screen.getByRole("region", { name: "turn 1" });
    expect(first.textContent).toContain("Answer generated: fixture.invalid");
    expect(first.textContent).toContain("Search: search.fixture.invalid (query sent off this machine)");
  });

  it("says a local answer was not searched, and why", () => {
    render(<Log conversation={quiet} live={null} ended={new Map()} />);
    const turn = screen.getByRole("region", { name: "turn 1" });
    expect(turn.textContent).toContain("Answer generated: local");
    expect(turn.textContent).toContain(`Search: not searched: ${quiet.turns[0].web!.reason}`);
  });

  it("counts the supplied pages that were read, and says so when none could be", () => {
    const supplied = (pages_read: number) => ({ ...quiet.turns[0].web!, urls_supplied: 2, pages_read });
    const { container, rerender } = render(<Where answer="local" web={supplied(0)} />);
    expect(container.textContent).toContain("Search: not searched; no page you supplied could be read");
    rerender(<Where answer="local" web={supplied(1)} />);
    expect(container.textContent).toContain("Search: not searched; pages you supplied read: 1 of 2");
  });

  it("says what Remember across chats off does and does not do", () => {
    render(<Chips bindings={bindings.bindings as Binding[]} binding="local" busy={false} conversation={quiet}
      onBinding={noop} onMemory={noop} onWeb={noop} onVerify={noop} />);
    expect(screen.getByText(MEMORY_OFF)).toBeTruthy();
    expect(MEMORY_OFF).toMatch(/retrieves no memory and saves none/);
    expect(MEMORY_OFF).toMatch(/history is still kept/);
  });

  it("names a binding that is not ready and why", () => {
    render(
      <>
        <Bar bindings={bindings.bindings as Binding[]} binding="keyless" busy={false} conversation={null} />
        <Chips bindings={bindings.bindings as Binding[]} binding="keyless" busy={false} conversation={null}
          onBinding={noop} onMemory={noop} onWeb={noop} onVerify={noop} />
      </>,
    );
    expect(screen.getByText(/FIXTURE_UNSET_KEY is not set/)).toBeTruthy();
    const option = screen.getByRole("option", { name: /keyless/ }) as HTMLOptionElement;
    expect(option.disabled).toBe(true);
  });
});

describe("computed answers (T25)", () => {
  it("names the kind and that no model was called", async () => {
    const { computedBy } = await import("../components/Log");
    expect(computedBy("controller:arithmetic")).toBe("computed by the harness (arithmetic); no model was called");
    expect(computedBy(null)).toBeNull();
    expect(computedBy(undefined)).toBeNull();
  });
});
