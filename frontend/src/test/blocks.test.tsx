// T51a block parity: the page finds the blocks tests/test_blocks.py finds, from the same cases, with LF and CRLF;
// what is drawn, copied and saved for each block is its body.

import { act, fireEvent, render, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Answer } from "../components/Answer";
import { fencedBlocks, hasTruncatedCodeBlock, parse } from "../markdown";
import shared from "./code_blocks.cases.json";
import { captureSaves } from "./mock";

const crlf = (text: string) => text.replace(/\r?\n/g, "\r\n");
const variants = shared.cases.flatMap((c) => [
  { ...c, ending: "as written", text: c.text },
  { ...c, ending: "crlf", text: crlf(c.text) },
]);

describe("fenced blocks, as Python reads them", () => {
  it.each(variants)("$name ($ending)", async ({ text, blocks }) => {
    expect(fencedBlocks(text).map((b) => ({ lang: b.lang ?? null, body: b.body }))).toEqual(blocks);

    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    const saves = captureSaves();
    const { container } = render(<Answer text={text} answerId="msg_fixture" />);
    const drawn = [...container.querySelectorAll<HTMLElement>(".md-codeblock")];
    expect(drawn.map((d) => d.querySelector("pre.md-code")!.textContent)).toEqual(blocks.map((b) => b.body));
    for (const [n, block] of drawn.entries()) {
      await act(async () => fireEvent.click(within(block).getByRole("button", { name: "Copy" })));
      expect(writeText).toHaveBeenLastCalledWith(blocks[n].body);
      fireEvent.click(within(block).getByRole("button", { name: "Save" }));
      expect(saves[n].name).toMatch(new RegExp(`^answer-msg_fixture-block-${n}\\.[a-z]+$`));
      expect(await saves[n].blob.text()).toBe(blocks[n].body);
      expect(saves[n].blob.type).toBe("text/plain; charset=utf-8");
    }
    expect(saves).toHaveLength(blocks.length);
  });
});

describe("bare search/replace patches", () => {
  const complete = [
    "before", "<<<<<<< SEARCH", "old line", "=======", "new line", ">>>>>>> REPLACE", "after",
    "```html", "<p>x</p>", "```",
  ].join("\n");

  it("parses complete and incomplete patches without becoming fenced blocks", () => {
    const parsed = parse(complete);
    const patch = parsed.blocks.find((b) => b.kind === "patch");
    expect(patch).toMatchObject({ closed: true });
    if (patch?.kind !== "patch") throw new Error("patch missing");
    expect(patch.search.map((l) => complete.slice(l.start, l.end))).toEqual(["old line"]);
    expect(patch.replace.map((l) => complete.slice(l.start, l.end))).toEqual(["new line"]);
    expect(fencedBlocks(complete)).toEqual([{ lang: "html", body: "<p>x</p>" }]);

    const cut = ["<<<<<<< SEARCH", "old", "=======", "new"].join("\n");
    const incomplete = parse(cut).blocks[0];
    expect(incomplete).toMatchObject({ kind: "patch", closed: false });
    if (incomplete.kind !== "patch") throw new Error("incomplete patch missing");
    expect(incomplete.replace.map((l) => cut.slice(l.start, l.end))).toEqual(["new"]);
  });

  it("renders a collapsible diff card rather than raw prose", () => {
    const { container } = render(<Answer text={complete} />);
    const card = container.querySelector<HTMLDetailsElement>(".md-patch");
    expect(card).toBeTruthy();
    expect(card!.open).toBe(false);
    expect(card!.querySelector(".md-patch-head")!.textContent).toContain("Code patch");
    expect(card!.querySelector(".md-patch-head")!.textContent).toContain("−1 / +1 lines");
    expect(card!.querySelector(".md-patch-del")!.textContent).toBe("old line\n");
    expect(card!.querySelector(".md-patch-add")!.textContent).toBe("new line");
    expect(container.querySelector(".md-p")!.textContent).not.toContain("<<<<<<< SEARCH");
  });

  it("keeps an incomplete patch open", () => {
    const { container } = render(<Answer text={["<<<<<<< SEARCH", "old", "=======", "new"].join("\n")} />);
    const card = container.querySelector<HTMLDetailsElement>(".md-patch");
    expect(card!.open).toBe(true);
    expect(card!.querySelector(".md-patch-head")!.textContent).toContain("Code patch (incomplete)");
  });
});

describe("truncated code detection", () => {
  it("recognizes unclosed fences and HTML missing its close only in the last code block", () => {
    expect(hasTruncatedCodeBlock(["```html", "<!doctype html", "<html", "<body>"].join("\n"))).toBe(true);
    expect(hasTruncatedCodeBlock(["```html", "<!doctype html", "<html></html>", "```"].join("\n"))).toBe(false);
    expect(hasTruncatedCodeBlock(["```js", "const x ="].join("\n"))).toBe(true);
    expect(hasTruncatedCodeBlock(["```js", "const x = 1;", "```", "trail"].join("\n"))).toBe(false);
  });
});

describe("a block's file", () => {
  it("is named by its fence's language, and an unknown or missing language is plain text", () => {
    const saves = captureSaves();
    const text = "```HTML\n<b/>\n```\n```Python\nx\n```\n```c++\ny\n```\n```brainfeck\nz\n```\n```\nw\n```";
    const { container } = render(<Answer text={text} answerId="a1" />);
    for (const button of within(container).getAllByRole("button", { name: "Save" })) fireEvent.click(button);
    expect(saves.map((s) => s.name)).toEqual([
      "answer-a1-block-0.html", "answer-a1-block-1.py", "answer-a1-block-2.cpp", "answer-a1-block-3.txt",
      "answer-a1-block-4.txt",
    ]);
  });

  it("is not offered while the answer has no stored id (the live turn)", () => {
    const { container } = render(<Answer text={"```html\n<p>x</p>\n```"} />);
    expect(within(container).queryByRole("button", { name: "Save" })).toBeNull();
    expect(within(container).getByRole("button", { name: "Copy" })).toBeTruthy();
  });

  it("keeps block indices aligned when patch markers enclose code fences", () => {
    const text = "<<<<<<< SEARCH\n```html\n<p>a</p>\n```\n=======\n```html\n<p>b</p>\n```\n>>>>>>> REPLACE\n\n```html\n<p>c</p>\n```";
    expect(fencedBlocks(text).map((b) => b.body)).toEqual(["<p>a</p>", "<p>b</p>", "<p>c</p>"]);
  });
});
