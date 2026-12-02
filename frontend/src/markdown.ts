// Markdown in an answer, read as layout over the stored text. Blocks and inline marks are ranges of the text; the
// marks' own characters (#, **, `, list bullets, table pipes) are hidden when shown, never removed, so citation
// and D8 flag offsets still point into the same text. Nothing is parsed as HTML: the result is rendered as text.
// A small subset: headings, paragraphs, lists, quotes, fenced code, rules, pipe tables, emphasis, inline code,
// and http(s) links.

export interface Span {
  start: number;
  end: number;
}

export type Block =
  | { kind: "p" | "quote"; gap: boolean; span: Span }
  | { kind: "h"; gap: boolean; level: number; span: Span }
  | { kind: "li"; gap: boolean; depth: number; marker: string; span: Span }
  | { kind: "code"; gap: boolean; lines: Span[]; lang?: string; closed: boolean } // `lang`: the fence's first word, when it has one
  | { kind: "patch"; gap: boolean; search: Span[]; replace: Span[]; closed: boolean }
  | { kind: "hr"; gap: boolean }
  | { kind: "table"; gap: boolean; rows: Span[][] };

/** Per character: 1 where the character is a Markdown mark (not shown), and the inline styles that cover it. */
export interface Marks {
  hidden: Uint8Array;
  bold: Uint8Array;
  italic: Uint8Array;
  code: Uint8Array;
  link: (string | undefined)[];
}

const FENCE = /^ {0,3}(`{3,}(?=[^`]*$)|~{3,})/; // a backtick fence holds no backtick after its run: "```x``` y" is prose
const RULE = /^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$/;
const HEADING = /^ {0,3}(#{1,6})[ \t]+/;
const QUOTE = /^ {0,3}>[ \t]?/;
const BULLET = /^([ \t]*)[-*+][ \t]+/;
const NUMBERED = /^([ \t]*)(\d{1,9}[.)])[ \t]+/;
const ROW = /^[ \t]*\|.*\|[ \t]*$/;
const DIVIDER = /^[ \t]*\|(?:[ \t]*:?-{3,}:?[ \t]*\|)+[ \t]*$/;
const PATCH_SEARCH = /^\s*<{4,}\s*SEARCH\s*$/;
const PATCH_DIVIDER = /^\s*={4,}\s*$/;
const PATCH_REPLACE = /^\s*>{4,}\s*REPLACE\s*$/;

const indent = (s: string) => s.replace(/\t/g, "  ").length;

/** A fenced block's body as Copy, Save and the preview use it: its lines joined with LF, fences excluded. */
export const codeBody = (text: string, lines: Span[]) => lines.map((l) => text.slice(l.start, l.end)).join("\n");

/** Every fenced block of an answer, indexed from zero in displayed order (python: chat_harness.blocks). */
export function fencedBlocks(text: string): { lang?: string; body: string }[] {
  return parse(text).blocks.flatMap((b) => (b.kind === "code" ? [{ lang: b.lang, body: codeBody(text, b.lines) }] : []));
}

/** Whether the last fenced block is cut off, or is an HTML document missing its closing tag. */
export function hasTruncatedCodeBlock(text: string): boolean {
  const code = parse(text).blocks.filter((b) => b.kind === "code");
  const block = code.at(-1);
  if (!block || block.kind !== "code") return false;
  const body = codeBody(text, block.lines);
  return !block.closed || (block.lang === "html" && /(?:<!doctype\s+html|<html\b)/i.test(body) && !/<\/html>/i.test(body));
}

export function parse(text: string): { blocks: Block[]; marks: Marks } {
  const n = text.length;
  const marks: Marks = {
    hidden: new Uint8Array(n),
    bold: new Uint8Array(n),
    italic: new Uint8Array(n),
    code: new Uint8Array(n),
    link: new Array(n),
  };
  // LF and CRLF end a line (T51a); the CR of a CRLF is in no line's span, and a lone CR stays in its line.
  const lines: Span[] = [];
  for (let start = 0; start <= n; ) {
    const nl = text.indexOf("\n", start);
    const end = nl === -1 ? n : nl;
    lines.push({ start, end: nl > start && text[nl - 1] === "\r" ? nl - 1 : end });
    start = end + 1;
  }
  const at = (i: number) => text.slice(lines[i].start, lines[i].end);
  const trimmed = (s: Span): Span => {
    let { start, end } = s;
    while (start < end && /[ \t]/.test(text[start])) start++;
    while (end > start && /[ \t]/.test(text[end - 1])) end--;
    return { start, end };
  };

  const blocks: Block[] = [];
  let gap = false;
  for (let i = 0; i < lines.length; ) {
    const line = at(i);
    const { start, end } = lines[i];
    if (!line.trim()) {
      gap = blocks.length > 0;
      i++;
      continue;
    }
    const fence = FENCE.exec(line);
    if (fence) {
      const close = new RegExp(`^ {0,3}${fence[1][0] === "`" ? "`" : "~"}{${fence[1].length},}[ \\t]*$`);
      const body: Span[] = [];
      for (i++; i < lines.length && !close.test(at(i)); i++) body.push(lines[i]);
      const closed = i < lines.length;
      i++; // the closing fence, if there is one
      const lang = /^[\w#+.-]+/.exec(line.slice(fence[0].length).trim())?.[0].toLowerCase();
      blocks.push(lang ? { kind: "code", gap, lines: body, lang, closed } : { kind: "code", gap, lines: body, closed });
    } else if (PATCH_SEARCH.test(line)) {
      const search: Span[] = [];
      const replace: Span[] = [];
      let closed = false;
      let hasFence = false;
      let k = i + 1;
      for (; k < lines.length && !PATCH_DIVIDER.test(at(k)); k++) {
        if (FENCE.test(at(k))) { hasFence = true; break; }
        search.push(lines[k]);
      }
      if (!hasFence && k < lines.length) {
        for (k++; k < lines.length && !PATCH_REPLACE.test(at(k)); k++) {
          if (FENCE.test(at(k))) { hasFence = true; break; }
          replace.push(lines[k]);
        }
        if (!hasFence && k < lines.length) {
          closed = true;
          k++;
        }
      }
      if (!hasFence) {
        blocks.push({ kind: "patch", gap, search, replace, closed });
        i = k;
      } else {
        const block: Block = { kind: "p", gap, span: trimmed({ start, end }) };
        inline(block.span);
        blocks.push(block);
        i++;
      }
    } else if (ROW.test(line) && i + 1 < lines.length && DIVIDER.test(at(i + 1))) {
      const rows: Span[][] = [cells(lines[i])]; // the header; the divider line under it is not shown
      for (i += 2; i < lines.length && ROW.test(at(i)); i++) rows.push(cells(lines[i]));
      rows.forEach((row) => row.forEach((c) => inline(c)));
      blocks.push({ kind: "table", gap, rows });
    } else if (RULE.test(line)) {
      blocks.push({ kind: "hr", gap });
      i++;
    } else {
      const heading = HEADING.exec(line);
      const quote = QUOTE.exec(line);
      const bullet = BULLET.exec(line);
      const numbered = NUMBERED.exec(line);
      let block: Block;
      if (heading) {
        const close = /[ \t]+#+[ \t]*$/.exec(line); // optional closing hashes
        const span = trimmed({ start: start + heading[0].length, end: close ? start + close.index : end });
        block = { kind: "h", gap, level: heading[1].length, span };
      } else if (quote) {
        block = { kind: "quote", gap, span: trimmed({ start: start + quote[0].length, end }) };
      } else if (bullet) {
        block = { kind: "li", gap, depth: Math.floor(indent(bullet[1]) / 2), marker: "•", span: trimmed({ start: start + bullet[0].length, end }) };
      } else if (numbered) {
        block = { kind: "li", gap, depth: Math.floor(indent(numbered[1]) / 2), marker: numbered[2], span: trimmed({ start: start + numbered[0].length, end }) };
      } else {
        block = { kind: "p", gap, span: trimmed({ start, end }) };
      }
      inline(block.span);
      blocks.push(block);
      i++;
    }
    gap = false;
  }
  return { blocks, marks };

  /** A table row's cells: the ranges between its pipes, trimmed; the pipes themselves are not in any cell. */
  function cells(row: Span): Span[] {
    const pipes: number[] = [];
    for (let k = row.start; k < row.end; k++) if (text[k] === "|" && text[k - 1] !== "\\") pipes.push(k);
    const out: Span[] = [];
    for (let k = 0; k + 1 < pipes.length; k++) out.push(trimmed({ start: pipes[k] + 1, end: pipes[k + 1] }));
    return out;
  }

  /** Inline marks within one range: code spans first (nothing inside them is read), then links, bold, italic. */
  function inline(span: Span) {
    const { start, end } = span;
    // A working copy in which characters already claimed become \0, so later patterns cannot start inside them.
    const work = text.slice(start, end).split("");
    const claim = (from: number, to: number) => {
      for (let k = from; k < to; k++) work[k - start] = "\0";
    };
    const hide = (from: number, to: number) => {
      marks.hidden.fill(1, from, to);
      claim(from, to);
    };
    const each = (pattern: RegExp, apply: (m: RegExpExecArray, at: number) => void) => {
      const s = work.join("");
      for (const m of s.matchAll(pattern)) apply(m as RegExpExecArray, start + (m.index ?? 0));
    };

    each(/(`+)([^`\n]+?)\1/g, (m, at) => {
      const inner = at + m[1].length;
      const close = inner + m[2].length;
      marks.code.fill(1, inner, close);
      hide(at, inner);
      hide(close, close + m[1].length);
      claim(inner, close);
    });
    // The URL may hold brackets that pair up, one level deep (grounding.py reads a link the same way).
    each(/\[([^\]\0\n]+)\]\((https?:\/\/(?:[^\s()\0]|\([^\s()\0]*\))+)\)/g, (m, at) => {
      const inner = at + 1;
      const close = inner + m[1].length;
      for (let k = inner; k < close; k++) marks.link[k] = m[2];
      hide(at, inner);
      hide(close, at + m[0].length);
    });
    each(/(\*\*|__)(?=[^\s\0])([^\n]*?[^\s\0])\1/g, (m, at) => {
      const inner = at + 2;
      const close = inner + m[2].length;
      if (m[1] === "__" && (/\w/.test(text[at - 1] ?? "") || /\w/.test(text[close + 2] ?? ""))) return; // snake__case
      marks.bold.fill(1, inner, close);
      hide(at, inner);
      hide(close, close + 2);
    });
    each(/(?<![\w*\0])\*(?=[^\s*\0])([^\n*]*?[^\s*\0])\*(?![\w*])/g, (m, at) => {
      marks.italic.fill(1, at + 1, at + 1 + m[1].length);
      hide(at, at + 1);
      hide(at + 1 + m[1].length, at + 2 + m[1].length);
    });
    each(/(?<![\w_\0])_(?=[^\s_\0])([^\n_]*?[^\s_\0])_(?![\w_])/g, (m, at) => {
      marks.italic.fill(1, at + 1, at + 1 + m[1].length);
      hide(at, at + 1);
      hide(at + 1 + m[1].length, at + 2 + m[1].length);
    });
  }
}
