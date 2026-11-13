// Code colour (highlight.ts) and unsent drafts (drafts.ts), 2026-11-12.

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Answer } from "../components/Answer";
import { Composer } from "../components/Chrome";
import { NEW_DRAFT, readDraft, writeDraft } from "../drafts";
import { MAX_HIGHLIGHT_CHARS, knows, tokens } from "../highlight";
import { parse } from "../markdown";

const noop = () => {};

describe("code colour", () => {
  it("reads the language from the fence and colours only a language it has", () => {
    const blocks = parse("```python\nx = 1\n```\n\n```\nplain\n```\n\n~~~Rust title=\"a\"\nfn main() {}\n~~~").blocks;
    expect(blocks.map((b) => (b.kind === "code" ? b.lang : null))).toEqual(["python", undefined, "rust"]);
    expect([knows("python"), knows("py"), knows("toml"), knows("klingon"), knows(undefined)])
      .toEqual([true, true, true, false, false]);
  });

  it("gives ranges that account for the code, and none for an unknown language or a very long block", () => {
    const code = "def area(r):\n    return 3.14 * r ** 2  # a circle";
    const found = tokens("python", code);
    const word = (className: string) => found.filter((t) => t.className.includes(className)).map((t) => code.slice(t.start, t.end));
    expect(word("hljs-keyword")).toEqual(["def", "return"]);
    expect(word("hljs-number")).toEqual(["3.14", "2"]);
    expect(word("hljs-comment")).toEqual(["# a circle"]);
    expect(tokens("klingon", code)).toEqual([]);
    expect(tokens("python", "x = 1\n".repeat(MAX_HIGHLIGHT_CHARS / 6 + 1))).toEqual([]);
  });

  it("colours a block without changing its text, its copy, or a citation inside it", () => {
    const text = "Run:\n\n```python\nprint(\"tide\")  # see [S1]\ntotal = 42\n```\n\nDone.";
    const at = text.indexOf("S1");
    const { container } = render(<Answer text={text} citations={[{ start: at, end: at + 2, turn: 1, alias: "S1",
      status: "current", url: "https://fixture.invalid", title: "Synthetic" }]} />);
    const pre = container.querySelector("pre.md-code")!;
    expect(pre.textContent).toBe("print(\"tide\")  # see [S1]\ntotal = 42"); // every character, in order
    expect(container.querySelector(".md-codeblock")!.getAttribute("data-lang")).toBe("python");
    expect([...pre.querySelectorAll(".hljs-string")].map((e) => e.textContent)).toEqual(["\"tide\""]);
    expect([...pre.querySelectorAll(".hljs-number")].map((e) => e.textContent)).toEqual(["42"]);
    expect(pre.querySelector("a.cite")!.textContent).toBe("S1"); // the citation is still a link, inside the comment
    expect(pre.querySelector("a.cite .hljs-comment")).toBeTruthy(); // and keeps the comment's colour
  });

  it("leaves a block with no language plain", () => {
    const { container } = render(<Answer text={"```\nprint(1)\n```"} />);
    expect(container.querySelector("pre.md-code [class^=hljs]")).toBeNull();
    expect(container.querySelector(".md-codeblock")!.hasAttribute("data-lang")).toBe(false);
  });
});

describe("an unsent message", () => {
  const composer = (draft: string | undefined, onSend = noop as (t: string) => void) =>
    <Composer busy={false} onSend={onSend} onStop={noop} onRetry={noop} onReset={noop} draft={draft} />;
  const box = () => screen.getByLabelText("Message") as HTMLTextAreaElement;

  it("is kept per conversation as it is typed and comes back when that conversation is opened again", () => {
    const { rerender, unmount } = render(composer("conv_a"));
    fireEvent.change(box(), { target: { value: "half a thought" } });
    expect(readDraft("conv_a")).toBe("half a thought");
    rerender(composer("conv_b"));
    expect(box().value).toBe(""); // another conversation has its own box
    fireEvent.change(box(), { target: { value: "for b" } });
    rerender(composer("conv_a"));
    expect(box().value).toBe("half a thought");
    unmount();
    render(composer("conv_b")); // the page reloaded
    expect(box().value).toBe("for b");
  });

  it("is removed when it is sent or the box is emptied", () => {
    const onSend = vi.fn();
    render(composer("conv_a", onSend));
    fireEvent.change(box(), { target: { value: "send me" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(onSend).toHaveBeenCalledWith("send me");
    expect([box().value, readDraft("conv_a"), localStorage.length]).toEqual(["", "", 0]);
    fireEvent.change(box(), { target: { value: "x" } });
    fireEvent.change(box(), { target: { value: "" } });
    expect(localStorage.length).toBe(0);
  });

  it("typed before any conversation goes with the conversation that then opens", () => {
    const { rerender } = render(composer(NEW_DRAFT));
    fireEvent.change(box(), { target: { value: "first words" } });
    expect(readDraft(NEW_DRAFT)).toBe("first words");
    rerender(composer("conv_new"));
    expect(box().value).toBe("first words");
    expect([readDraft("conv_new"), readDraft(NEW_DRAFT)]).toEqual(["first words", ""]);
  });

  it("does not replace a draft the opened conversation already has", () => {
    writeDraft("conv_old", "already here");
    const { rerender } = render(composer(NEW_DRAFT));
    fireEvent.change(box(), { target: { value: "typed with nothing open" } });
    rerender(composer("conv_old"));
    expect(box().value).toBe("already here");
    expect(readDraft(NEW_DRAFT)).toBe("typed with nothing open");
  });

  it("is not kept by a box that was given no key", () => {
    render(composer(undefined));
    fireEvent.change(box(), { target: { value: "not kept" } });
    expect(localStorage.length).toBe(0);
  });
});
