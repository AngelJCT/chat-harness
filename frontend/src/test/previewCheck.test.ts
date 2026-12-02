// T51a (D57, decision 16a): the page's check passes every cleaned copy the cleaner writes, and withholds the same
// blocks as written. The cases are shared with tests/test_preview.py; the list is the harness's own file.

import { describe, expect, it } from "vitest";
import allowedList from "../../../src/chat_harness/preview_allowed.json";
import { type Allowed, checkCleaned, cssHasUnsafeAddress } from "../previewCheck";
import shared from "./preview_clean.cases.json";

const allowed: Allowed = allowedList;
type Case = { name: string; block: string; cleaned: string; refused_as_written?: boolean };
const cases: Case[] = shared.cases;

/** Every attribute value the block holds, as the browser reads it, so a message can be checked against them. */
function values(block: string): string[] {
  const doc = new DOMParser().parseFromString(block, "text/html");
  return Array.from(doc.getElementsByTagName("*")).flatMap((el) =>
    Array.from(el.attributes).map((a) => a.value).filter((v) => v.length > 1),
  );
}

describe("the page's check of a cleaned copy", () => {
  it.each(cases)("passes the cleaned copy: $name", ({ cleaned }) => {
    expect(checkCleaned(cleaned, allowed)).toEqual({ ok: true });
  });

  it.each(cases.filter((c) => c.refused_as_written))("withholds the block as written: $name", ({ block }) => {
    const result = checkCleaned(block, allowed);
    expect(result.ok).toBe(false);
    if (result.ok) return;
    expect(result.found).not.toBe("");
    for (const value of values(block)) expect(result.found).not.toContain(value);
  });

  it("blocks CSS dimension-escape bypasses in cssHasUnsafeAddress", () => {
    expect(cssHasUnsafeAddress("body { width: 1\\/*; }\nbody { background: url(https://evil.example/x); }", allowed)).toBe(true);
    expect(cssHasUnsafeAddress('width: 1\\"; background: url(https://evil.example/x);', allowed)).toBe(true);
  });
});
