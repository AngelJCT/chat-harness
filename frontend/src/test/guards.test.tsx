// T18 (DECISIONS D28) on the page: unsent links marked in the answer, the check line under it, the minimap's
// flagged state, and the Turn tab's no-lookup note per attempt. Synthetic text; recorded API fixtures.

import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Answer } from "../components/Answer";
import { CheckLine, Log } from "../components/Log";
import { tickState } from "../components/Minimap";
import { TurnPanel } from "../components/TurnPanel";
import bindings from "../fixtures/bindings.json";
import conversation from "../fixtures/conversation.json";
import diagnostics from "../fixtures/diagnostics.json";
import sources from "../fixtures/sources.json";
import type { Binding, Check, Conversation, Diagnostics, Flag } from "../types";
import { mockFetch } from "./mock";

const garden = conversation as unknown as Conversation;
const UNSENT = "this link was not in anything sent to the model";

/** A synthetic answer: a Markdown link and a bare URL in an uncited sentence, as the API would flag them. */
function invented() {
  const text =
    "The quillwort paper is [Fernspire et al.](https://papers.fixture.example/abs/2406.01234). " +
    "It is also at https://mirror.fixture.example/q/77, from 2019.";
  const span = (s: string): [number, number] => [text.indexOf(s), text.indexOf(s) + s.length];
  const [ms, me] = span("[Fernspire et al.](https://papers.fixture.example/abs/2406.01234)");
  const [us, ue] = span("https://mirror.fixture.example/q/77");
  const [ss, se] = span("It is also at https://mirror.fixture.example/q/77, from 2019.");
  const flags: Flag[] = [
    { start: ms, end: me, kind: "unsent_link", detail: UNSENT },
    { start: ss, end: se, kind: "uncited", detail: "has a number and no citation" },
    { start: us, end: ue, kind: "unsent_link", detail: UNSENT },
  ];
  const check: Check = { checked: 0, unsupported: 0, uncited: 1, unknown_citations: 0, unsent_links: 2,
    label: "number check: 0 cited sentences checked, 0 unsupported, 1 uncited, 0 unknown citations, 2 unsent links " +
      "(digits and links only; passing is not verification)", flags };
  return { text, check };
}

describe("an unsent link in an answer", () => {
  it("is marked with its detail, and a flagged Markdown link still opens with no referrer", () => {
    const { text, check } = invented();
    const { container } = render(<Answer text={text} check={check} />);
    const marks = [...container.querySelectorAll<HTMLElement>("mark.flag.unsent_link")];
    expect(marks.map((m) => m.textContent)).toEqual(["Fernspire et al.", "https://mirror.fixture.example/q/77"]);
    expect(marks[0].getAttribute("title")).toBe(`unsent_link: ${UNSENT}`);
    const link = marks[0].querySelector("a")!;
    expect(link.getAttribute("href")).toBe("https://papers.fixture.example/abs/2406.01234");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    expect(marks[1].querySelector("a")).toBeNull(); // a bare URL stays text
  });

  it("is a mark inside the mark of the sentence that holds it, each with its own label", () => {
    const { text, check } = invented();
    const { container } = render(<Answer text={text} check={check} />);
    const sentence = container.querySelector<HTMLElement>("mark.flag.uncited")!;
    // The link's label sits inside the sentence's mark, right after the link.
    expect(sentence.textContent).toBe("It is also at https://mirror.fixture.example/q/77[unsent_link], from 2019.");
    expect(sentence.querySelector("mark.flag.unsent_link")!.textContent).toBe("https://mirror.fixture.example/q/77");
    expect([...container.querySelectorAll(".flag-label")].map((l) => l.textContent))
      .toEqual(["[unsent_link]", "[unsent_link]", "[uncited]"]);
    const shown = [...container.querySelectorAll("p")].map((p) => p.textContent).join("").replace(/\[\w+\]/g, "");
    expect(shown).toBe(text.replace("[Fernspire et al.](https://papers.fixture.example/abs/2406.01234)", "Fernspire et al."));
  });
});

describe("the check line under an answer", () => {
  const base = garden.turns[0].check!;

  it("counts every flag, unsent links included, from the stored counts", () => {
    render(<CheckLine check={{ ...base, unsupported: 1, uncited: 0, unknown_citations: 1, unsent_links: 2 }} />);
    const line = screen.getByText("check: 4 flagged");
    expect(line.classList.contains("warn")).toBe(true);
    expect(line.getAttribute("title")).toBe(base.label);
  });

  it("says what a clean check covered, and does not claim links for a check stored before T18", () => {
    const clean = { ...base, unsupported: 0, uncited: 0, unknown_citations: 0, flags: [] };
    const { rerender } = render(<CheckLine check={{ ...clean, unsent_links: 0 }} />);
    expect(screen.getByText("check: nothing flagged (numbers and links only)").classList.contains("warn")).toBe(false);
    rerender(<CheckLine check={{ ...clean, unsent_links: null }} />);
    expect(screen.getByText("check: nothing flagged (numbers only)")).toBeTruthy();
    const { unsent_links: _, ...older } = clean; // a server from before T18 sends no such field
    rerender(<CheckLine check={older as unknown as Check} />);
    expect(screen.getByText("check: nothing flagged (numbers only)")).toBeTruthy();
  });

  it("shows under a stored answer that has a check, and nowhere else", () => {
    render(<Log conversation={garden} live={null} ended={new Map()} />);
    const lines = [...document.querySelectorAll(".check-line")];
    expect(lines).toHaveLength(garden.turns.filter((t) => t.answer_text !== null && t.check).length);
    const first = screen.getByRole("region", { name: "turn 1" });
    expect(within(first).getByText(/^check: \d+ flagged$/)).toBeTruthy();
    for (const t of garden.turns.filter((t) => !t.check)) {
      expect(screen.getByRole("region", { name: `turn ${t.seq}` }).querySelector(".check-line")).toBeNull();
    }
  });
});

describe("the minimap", () => {
  it("marks a turn flagged when its only flags are unsent links", () => {
    const t = garden.turns[0];
    const clean = { ...t.check!, unsupported: 0, uncited: 0, unknown_citations: 0 };
    expect(tickState({ ...t, check: { ...clean, unsent_links: 0 } })).toBe("answered");
    expect(tickState({ ...t, check: { ...clean, unsent_links: 1 } })).toBe("flagged");
    expect(tickState({ ...t, check: { ...clean, unsent_links: null } })).toBe("answered");
    expect(tickState({ ...t, check: { ...clean, unsent_links: 0, single_source: 1 } })).toBe("flagged");
    expect(tickState({ ...t, check: { ...clean, unsent_links: 0, unsupported_entities: 1 } })).toBe("flagged");
  });
});

describe("the Turn tab", () => {
  it("shows whether each attempt sent the no-lookup note, or that it was not recorded", async () => {
    const d = diagnostics as unknown as Diagnostics;
    const [first, second] = d.attempts;
    mockFetch({
      "GET /api/turns/*/sources": sources,
      // The first as a server from before T18 sends it: no such field.
      "GET /api/turns/*/diagnostics": { ...d, attempts: [(({ no_lookup_note: _, ...a }) => a)(first), { ...second, no_lookup_note: true }] },
    });
    render(<TurnPanel conversation={garden} focused={garden.turns[0].id} live={null} ended={new Map()}
      bindings={bindings.bindings as Binding[]} reloadKey={0} hover={null} target={null} />);
    const tab = screen.getByLabelText("turn 1 in focus");
    await within(tab).findByText(/Limits frozen for this turn/);
    const table = tab.querySelector("table.attempts")!;
    const column = [...table.querySelectorAll("th")].findIndex((th) => th.textContent === "No-lookup note");
    expect(column).toBeGreaterThan(-1);
    const cells = [...table.querySelectorAll("tbody tr")].map((tr) => tr.children[column].textContent);
    expect(cells).toEqual(["not recorded", "sent"]);
  });

  it("reads not sent from the recorded diagnostics", async () => {
    mockFetch({ "GET /api/turns/*/sources": sources, "GET /api/turns/*/diagnostics": diagnostics });
    render(<TurnPanel conversation={garden} focused={garden.turns[0].id} live={null} ended={new Map()}
      bindings={bindings.bindings as Binding[]} reloadKey={0} hover={null} target={null} />);
    const tab = screen.getByLabelText("turn 1 in focus");
    await within(tab).findByText(/Limits frozen for this turn/);
    expect(within(tab.querySelector("table.attempts") as HTMLElement).getAllByText("not sent")).toHaveLength(
      (diagnostics as unknown as Diagnostics).attempts.length);
  });
});
