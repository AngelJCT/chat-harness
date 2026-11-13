// Colour for code blocks whose fence names a language. The grammar comes from lowlight (highlight.js's common
// set, MIT and BSD-3-Clause); the result is a list of ranges with class names, never HTML: the answer's text is
// still rendered as text, and its citation and flag spans still cover the characters they name.
// A block with no language, or one the set does not have, is left plain: nothing is guessed.

import { common, createLowlight } from "lowlight";

const lowlight = createLowlight(common);

export const MAX_HIGHLIGHT_CHARS = 20000; // a longer block is shown plain; a policy value

export interface Token {
  start: number; // offsets into the code passed in
  end: number;
  className: string; // e.g. "hljs-keyword"; nested scopes are joined with a space
}

type Node = { type: string; value?: string; properties?: { className?: unknown }; children?: Node[] };

export function knows(lang: string | undefined): lang is string {
  return Boolean(lang) && lowlight.registered(lang as string);
}

export function tokens(lang: string, code: string): Token[] {
  if (!knows(lang) || code.length > MAX_HIGHLIGHT_CHARS) return [];
  const out: Token[] = [];
  let at = 0;
  const walk = (nodes: Node[], classes: string[]) => {
    for (const node of nodes) {
      if (node.type === "text") {
        const length = (node.value ?? "").length;
        if (classes.length && length) out.push({ start: at, end: at + length, className: classes.join(" ") });
        at += length;
      } else if (node.children) {
        const own = Array.isArray(node.properties?.className) ? (node.properties.className as string[]) : [];
        walk(node.children, [...classes, ...own]);
      }
    }
  };
  try {
    walk(lowlight.highlight(lang, code).children as Node[], []);
  } catch {
    return []; // a grammar that fails on this text leaves the block plain
  }
  return at === code.length ? out : []; // ranges are used only when they account for every character
}
