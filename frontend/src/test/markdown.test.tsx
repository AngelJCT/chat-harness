// Markdown in answers: shown as layout, its marks hidden, the stored text unchanged; citations and D8 flags still
// cover the characters they name; nothing in the text becomes HTML or a non-web link.

import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Answer, segments } from "../components/Answer";
import type { Check, Citation } from "../types";

const texts = (root: Element, selector: string) => [...root.querySelectorAll(selector)].map((e) => e.textContent);

function cite(text: string, from: number): Citation {
  const start = text.indexOf("S1", from);
  return { start, end: start + 2, turn: 1, alias: "S1", status: "current", url: "https://fixture.invalid/a", title: "A" };
}

function flagged(start: number, end: number): Check {
  return { checked: 1, unsupported: 1, uncited: 0, unknown_citations: 0, unsent_links: null, label: "number check: fixture",
    flags: [{ start, end, kind: "unsupported", detail: "not in S1: 2031" }] };
}

describe("Markdown in an answer", () => {
  it("shows headings, lists, emphasis, code, quotes, rules, and tables as layout, hiding only the marks", () => {
    const text = [
      "## Top picks", "", "- **OpenCode** is `fast`", "  - *Kimi* nested", "1. first", "",
      "```", "let x = **y**;", "```", "", "| Name | Stars |", "|---|---:|", "| A | 1 |", "", "---", "> quoted",
    ].join("\n");
    const { container } = render(<Answer text={text} />);
    expect(texts(container, ".md-h")).toEqual(["Top picks"]);
    expect(texts(container, ".md-marker")).toEqual(["•", "•", "1."]);
    expect(texts(container, ".md-li")).toEqual(["•OpenCode is fast", "•Kimi nested", "1.first"]);
    expect(texts(container, "strong")).toEqual(["OpenCode"]);
    expect(texts(container, "em")).toEqual(["Kimi"]);
    expect(texts(container, "pre code")).toEqual(["let x = **y**;"]); // code is shown as written
    expect(texts(container, "th")).toEqual(["Name", "Stars"]);
    expect(texts(container, "td")).toEqual(["A", "1"]);
    expect(container.querySelectorAll("hr")).toHaveLength(1);
    expect(texts(container, "blockquote")).toEqual(["quoted"]);
    expect(segments(text, null, []).map((s) => s.text).join("")).toBe(text); // the stored text is unchanged
  });

  it("keeps a flag and a citation on the characters they cover, through the marks", () => {
    const text = "**Bold claim 2031** [S1]\n- item [S1]";
    const citations = [cite(text, 0), cite(text, text.indexOf("item"))];
    const { container } = render(<Answer text={text} check={flagged(0, 19)} citations={citations} />);
    const marks = container.querySelectorAll("mark.flag");
    expect(marks).toHaveLength(1);
    expect(marks[0].querySelector("strong")!.textContent).toBe("Bold claim 2031");
    expect(texts(container, ".flag-label")).toEqual(["[unsupported]"]);
    expect([...container.querySelectorAll<HTMLAnchorElement>("a.cite")].map((a) => [a.textContent, a.getAttribute("href")]))
      .toEqual([["S1", "#source-t1-S1"], ["S1", "#source-t1-S1"]]);
  });

  it("labels a flag once when it runs over two lines", () => {
    const text = "first line\nsecond line";
    const { container } = render(<Answer text={text} check={flagged(0, text.length)} />);
    expect(container.querySelectorAll("mark.flag")).toHaveLength(2);
    expect(texts(container, ".flag-label")).toEqual(["[unsupported]"]);
    expect(container.querySelector(".flag-label")!.closest("p")!.textContent).toContain("second line");
  });

  it("never makes HTML or a non-web link from the text, and leaves snake_case alone", () => {
    const text = "<b>bold</b> [x](javascript:alert(1)) [y](https://example.org/a_b) snake_case_name";
    const { container } = render(<Answer text={text} />);
    expect(container.querySelector("b")).toBeNull();
    expect(container.textContent).toContain("<b>bold</b>");
    expect(container.textContent).toContain("[x](javascript:alert(1))");
    const links = [...container.querySelectorAll<HTMLAnchorElement>("a")];
    expect(links.map((a) => [a.textContent, a.getAttribute("href"), a.getAttribute("rel")]))
      .toEqual([["y", "https://example.org/a_b", "noopener noreferrer"]]);
    expect(container.querySelector("em")).toBeNull();
    expect(container.textContent).toContain("snake_case_name");
  });

  it("reads a line that opens with inline code as prose, not as a fence (T46)", () => {
    const text = "```inline``` works.\nThe cost is 9999 dollars and https://invented.example/x.";
    const { container } = render(<Answer text={text} />);
    expect(container.querySelector("pre")).toBeNull();
    expect(texts(container, "code")).toEqual(["inline"]);
    expect(container.textContent).toContain("The cost is 9999 dollars");
    const tilde = render(<Answer text={"~~~ `sh` here\nx = 1\n~~~\nafter"} />).container;
    expect(texts(tilde, "pre code")).toEqual(["x = 1"]); // a tilde fence may hold backticks after it
    const fenced = render(<Answer text={"````md\n```inline``` x\n````\nafter"} />).container;
    expect(texts(fenced, "pre code")).toEqual(["```inline``` x"]); // inside a block, the line is code
  });
});
