// Thread marks: a small device drawn from a conversation's id (decoration; 2026-11-13).

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Bar, Sidebar } from "../components/Chrome";
import { Sigil, sigilOf } from "../components/Sigil";
import bindings from "../fixtures/bindings.json";
import conversation from "../fixtures/conversation.json";
import conversations from "../fixtures/conversations.json";
import type { Binding, Conversation, ConversationSummary } from "../types";

const list = conversations.conversations as unknown as ConversationSummary[];
const garden = conversation as unknown as Conversation;
const noop = () => {};

describe("a thread's mark", () => {
  it("is the same for the same id, and usually different for another", () => {
    expect(sigilOf("conv_0123456789abcdef")).toEqual(sigilOf("conv_0123456789abcdef"));
    const ids = Array.from({ length: 200 }, (_, i) => `conv_${(i * 2654435761 >>> 0).toString(16).padStart(8, "0")}${i}`);
    const marks = new Set(ids.map((id) => Object.values(sigilOf(id)).join(".")));
    expect(marks.size).toBeGreaterThan(150); // 1,280 marks for 200 threads: some share one, most do not
    for (const id of ids) {
      const { base, turn, inner, corner } = sigilOf(id);
      expect([base < 8, turn < 4, inner < 8, corner < 5].every(Boolean)).toBe(true);
    }
  });

  it("is drawn in the page itself and hidden from assistive technology", () => {
    const { container } = render(<Sigil id="conv_a" />);
    const svg = container.querySelector("svg.sigil")!;
    expect(svg.getAttribute("aria-hidden")).toBe("true");
    expect(svg.getAttribute("stroke")).toBe("currentColor"); // it takes the text's colour; no image is loaded
    expect(svg.querySelector("image, use, [href], [style]")).toBeNull();
    expect(svg.getAttribute("data-sigil")).toBe(Object.values(sigilOf("conv_a")).join("."));
  });

  it("stands before each conversation in the rail, and the open one's is in the bar", () => {
    const { container } = render(
      <>
        <Sidebar conversations={list} current={list[0].id} archived={false} onArchived={noop} onOpen={noop} onCreate={noop}
          options={{ system: "", project: "", memory: true, web: "auto" }} onOptions={noop} onChanged={noop}
          onDeleted={noop} notify={noop} collapsed={false} onCollapsed={noop} />
        <Bar bindings={bindings.bindings as Binding[]} binding="hosted" busy={false} conversation={garden} />
      </>,
    );
    const rows = [...container.querySelectorAll(".conversations li")];
    expect(rows.length).toBe(list.length);
    // The rail groups its rows by project, so compare the marks as a set of the conversations' own.
    expect(rows.map((row) => row.querySelector("svg.sigil")!.getAttribute("data-sigil")).sort())
      .toEqual(list.map((c) => Object.values(sigilOf(c.id)).join(".")).sort());
    // The row's name is still its title: the mark adds nothing to what a screen reader hears.
    expect(screen.getAllByRole("button", { name: new RegExp(`^${(list[0].title ?? "\\(untitled\\)").slice(0, 12)}`) }).length).toBeGreaterThan(0);
    expect(container.querySelector(".bar svg.sigil")!.getAttribute("data-sigil")).toBe(Object.values(sigilOf(garden.id)).join("."));
  });

  it("is not in the bar when no conversation is open", () => {
    const { container } = render(<Bar bindings={bindings.bindings as Binding[]} binding="hosted" busy={false} conversation={null} />);
    expect(container.querySelector(".bar svg.sigil")).toBeNull();
  });
});
