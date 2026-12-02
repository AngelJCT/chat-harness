// An answer with its citations and D8 flags, from the spans the API returns. The text is never parsed as HTML and
// never rewritten: its Markdown is shown as layout (markdown.ts), with the marks' characters hidden, so the
// citation and flag spans still cover the characters they name.

import { Fragment, memo, useState, type ReactNode } from "react";
import { knows, tokens } from "../highlight";
import { saveBlob, extensionOf } from "../download";
import { codeBody, parse, type Block, type Marks, type Span } from "../markdown";
import type { Check, Citation, Flag, Sentence } from "../types";
import { CopyButton } from "./Copy";
import { PreviewPanel } from "./PreviewPanel";
import { InteractivePreviewPanel } from "./InteractivePreviewPanel";

export interface Segment {
  text: string;
  flag: Flag | null; // the innermost flag covering it
  flags: Flag[]; // every flag covering it, outermost first (an unsent link inside a flagged sentence: T18)
  cite: Citation | null;
}

/** The answer cut at every citation and flag boundary, each piece with the flags and citation covering it. */
export function segments(text: string, check: Check | null | undefined, citations: Citation[] | undefined): Segment[] {
  if (!check?.flags.length && !citations?.length) return text ? [{ text, flag: null, flags: [], cite: null }] : [];
  // Python spans count Unicode code points; slice and the Markdown parser use UTF-16 offsets.
  const offsets = [0];
  for (const point of text) offsets.push(offsets[offsets.length - 1] + point.length);
  const utf16 = <T extends { start: number; end: number }>(span: T): T => ({
    ...span, start: offsets[span.start] ?? -1, end: offsets[span.end] ?? -1,
  });
  const flags = (check?.flags ?? [])
    .filter((f) => f.kind !== "unknown_citation")
    .map(utf16)
    .sort((x, y) => x.start - y.start || y.end - x.end); // outer before inner
  const cites = (citations ?? []).map(utf16);
  const cuts = new Set([0, text.length]);
  for (const x of [...flags, ...cites]) {
    cuts.add(x.start);
    cuts.add(x.end);
  }
  const points = [...cuts].filter((p) => p >= 0 && p <= text.length).sort((a, b) => a - b);
  const out: Segment[] = [];
  for (let i = 0; i + 1 < points.length; i++) {
    const a = points[i];
    const b = points[i + 1];
    const covering = flags.filter((f) => f.start <= a && b <= f.end);
    out.push({
      text: text.slice(a, b),
      flag: covering[covering.length - 1] ?? null,
      flags: covering,
      cite: cites.find((c) => c.start <= a && b <= c.end) ?? null,
    });
  }
  return out;
}

export const cardId = (turnSeq: number, alias: string) => `source-t${turnSeq}-${alias}`;

function CiteNode({ cite, lit, children }: { cite: Citation; lit?: boolean; children: ReactNode }) {
  if (cite.status === "unknown") {
    return (
      <span className="cite unknown" title="not a source that was sent">
        {children}
      </span>
    );
  }
  const title = (cite.title ?? cite.url ?? "") + (cite.status === "earlier" ? ` (turn ${cite.turn}'s source)` : "");
  return (
    <a className={`cite${lit ? " cite-lit" : ""}`} href={`#${cardId(cite.turn, cite.alias)}`} title={title}>
      {children}
    </a>
  );
}

/** A stretch of shown characters with one segment and one set of inline marks. */
interface Run {
  start: number;
  end: number;
  seg: number;
}

function sameMarks(m: Marks, a: number, b: number): boolean {
  return m.bold[a] === m.bold[b] && m.italic[a] === m.italic[b] && m.code[a] === m.code[b] && m.link[a] === m.link[b];
}

const HEADINGS = ["h3", "h3", "h4", "h5", "h6", "h6"] as const;

/** Memoized: while an answer streams, the stored answers above it keep their props, so they are not parsed again. */
export const Answer = memo(function Answer({
  text,
  check,
  citations,
  className = "msg assistant",
  children,
  sentences,
  sourced = false,
  litCite = null,
  activeSentence = null,
  answerId,
  turnId,
  previewOffered = false,
  paused = false,
  archived = false,
  onPromoteBlock,
  onPrefillComposer,
}: {
  text: string;
  /** The stored answer's message id (T51a): each fenced block gets Save, named by it. Absent while it streams. */
  answerId?: string;
  /** The stored turn's id: with `answerId`, it names a block for the preview routes. */
  turnId?: string;
  /** The settings say the preview is offered (T51a): an `html` block of a stored answer gets Preview. */
  previewOffered?: boolean;
  paused?: boolean;
  archived?: boolean;
  check?: Check | null;
  citations?: Citation[];
  /** The answer's sentences and what each cites (the proof view). Each shown run carries its sentence. */
  sentences?: Sentence[];
  /** The turn sent sources: only then does a sentence without a citation stand out from one with. */
  sourced?: boolean;
  /** Bidirectional source highlight: when a source card is hovered in the Turn tab, matching sentences illuminate. */
  litCite?: { seq: number; alias: string } | null;
  /** Keyboard sentence navigation (`[` / `]`): the sentence currently stepped to. */
  activeSentence?: number | null;
  className?: string;
  children?: ReactNode;
  onPromoteBlock?: (turnId: string, answerId: string, n: number) => void;
  onPrefillComposer?: (text: string) => void;
}) {
  const segs = segments(text, check, citations);
  const segAt = new Int32Array(text.length);
  segs.reduce((at, s, k) => (segAt.fill(k, at, at + s.text.length), at + s.text.length), 0);
  const { blocks, marks } = parse(text);
  const fenced = new Map<Block, number>(); // a code block's index among the fenced blocks, from zero
  for (const b of blocks) if (b.kind === "code") fenced.set(b, fenced.size);
  // The blocks whose preview is open, by fenced index; for this answer only, so a kept retry starts closed.
  const [previews, setPreviews] = useState<{ answer?: string; open: ReadonlySet<number> }>({ open: new Set() });
  const [interactives, setInteractives] = useState<{ answer?: string; open: ReadonlySet<number> }>({ open: new Set() });
  const open = previews.answer === answerId ? previews.open : new Set<number>();
  const interactiveOpen = interactives.answer === answerId ? interactives.open : new Set<number>();
  const toggle = (n: number) => {
    const next = new Set(open);
    if (!next.delete(n)) { next.add(n); setInteractives({ answer: answerId, open: new Set() }); }
    setPreviews({ answer: answerId, open: next });
  };
  const toggleInteractive = (n: number) => {
    const next = new Set(interactiveOpen);
    if (!next.delete(n)) { next.add(n); setPreviews({ answer: answerId, open: new Set() }); }
    setInteractives({ answer: answerId, open: next });
  };

  // Proof view: for each character, the sentence it belongs to (-1: none). Python offsets are code points.
  const sentenceAt = new Int32Array(text.length).fill(-1);
  if (sentences?.length) {
    const offsets = [0];
    for (const point of text) offsets.push(offsets[offsets.length - 1] + point.length);
    sentences.forEach((s, k) => {
      const [a, b] = [offsets[s.start], offsets[s.end]];
      if (a !== undefined && b !== undefined) sentenceAt.fill(k, a, b);
    });
  }

  // Code colour: for each character of a block whose fence names a known language, an index into `shades`.
  const shades: string[] = [""];
  const shadeAt = new Uint16Array(text.length);
  for (const b of blocks) {
    if (b.kind !== "code" || !knows(b.lang) || b.lines.length === 0) continue;
    const starts: number[] = []; // each line's offset in the block's own text
    let code = "";
    for (const l of b.lines) {
      starts.push(code.length);
      code += text.slice(l.start, l.end) + "\n";
    }
    let lineIdx = 0;
    for (const token of tokens(b.lang, code.slice(0, -1))) {
      let shade = shades.indexOf(token.className);
      if (shade < 0) shade = shades.push(token.className) - 1;
      while (lineIdx < b.lines.length && starts[lineIdx] + (b.lines[lineIdx].end - b.lines[lineIdx].start) <= token.start) {
        lineIdx++;
      }
      for (let k = lineIdx; k < b.lines.length && starts[k] < token.end; k++) { // a token may run over several lines
        const from = Math.max(token.start, starts[k]);
        const to = Math.min(token.end, starts[k] + (b.lines[k].end - b.lines[k].start));
        if (from < to) shadeAt.fill(shade, b.lines[k].start + from - starts[k], b.lines[k].start + to - starts[k]);
      }
    }
  }

  const runCache = new Map<Span, Run[]>();
  const runs = (span: Span): Run[] => {
    const cached = runCache.get(span);
    if (cached) return cached;
    const out: Run[] = [];
    for (let i = span.start; i < span.end; ) {
      if (marks.hidden[i]) {
        i++;
        continue;
      }
      let j = i + 1;
      while (j < span.end && !marks.hidden[j] && segAt[j] === segAt[i] && shadeAt[j] === shadeAt[i]
        && sentenceAt[j] === sentenceAt[i] && sameMarks(marks, i, j)) j++;
      out.push({ start: i, end: j, seg: segAt[i] });
      i = j;
    }
    runCache.set(span, out);
    return out;
  };

  // Every shown range, in order; a flag's label goes after the last range that shows part of it.
  const spans: Span[] = blocks.flatMap((b) =>
    b.kind === "code" ? b.lines : b.kind === "patch" ? [...b.search, ...b.replace]
      : b.kind === "table" ? b.rows.flat() : b.kind === "hr" ? [] : [b.span],
  );
  const lastSpan = new Map<Flag, Span>();
  for (const s of spans) for (const r of runs(s)) for (const f of segs[r.seg].flags) lastSpan.set(f, s);

  const runNode = (r: Run): ReactNode => {
    let node: ReactNode = text.slice(r.start, r.end);
    if (shadeAt[r.start]) node = <span className={shades[shadeAt[r.start]]}>{node}</span>;
    if (marks.code[r.start]) node = <code>{node}</code>;
    if (marks.italic[r.start]) node = <em>{node}</em>;
    if (marks.bold[r.start]) node = <strong>{node}</strong>;
    const cite = segs[r.seg].cite;
    const link = marks.link[r.start];
    const citeMatches = Boolean(cite && litCite && cite.turn === litCite.seq && cite.alias === litCite.alias);
    if (cite) node = <CiteNode cite={cite} lit={citeMatches}>{node}</CiteNode>;
    else if (link) {
      node = (
        <a href={link} target="_blank" rel="noopener noreferrer" title={link}>
          {node}
        </a>
      );
    }
    const k = sentenceAt[r.start];
    if (k < 0) return <span key={`run-${r.start}`}>{node}</span>;
    const sentence = sentences![k];
    const lit = Boolean(litCite && sentence.cites.some((c) => c.turn === litCite.seq && c.alias === litCite.alias));
    const stepped = activeSentence === k;
    const cls = `s-${sentence.support}${lit ? " s-lit" : ""}${stepped ? " s-focus" : ""}`;
    return <span key={`run-${r.start}`} data-s={k} className={cls}>{node}</span>;
  };

  /** One range's runs; consecutive runs under one flag share one mark, and a flag inside another (an unsent
   * link in a flagged sentence) is a mark inside its mark. */
  const inline = (span: Span): ReactNode[] => {
    const all = runs(span);
    const nest = (rs: Run[], depth: number, offset: number): ReactNode[] => {
      const out: ReactNode[] = [];
      for (let k = 0; k < rs.length; ) {
        const flag = segs[rs[k].seg].flags[depth] ?? null;
        let m = k + 1;
        while (m < rs.length && (segs[rs[m].seg].flags[depth] ?? null) === flag) m++;
        const key = offset + k;
        if (flag) {
          out.push(
            <mark key={key} className={`flag ${flag.kind}`} title={`${flag.kind}: ${flag.detail}`}>
              {nest(rs.slice(k, m), depth + 1, key)}
            </mark>,
          );
          const later = all.slice(all.indexOf(rs[m - 1]) + 1);
          if (lastSpan.get(flag) === span && !later.some((r) => segs[r.seg].flags.includes(flag))) {
            out.push(<span key={`${key} label`} className="flag-label">[{flag.kind}]</span>);
          }
        } else out.push(...rs.slice(k, m).map(runNode));
        k = m;
      }
      return out;
    };
    return nest(all, 0, 0);
  };

  const block = (b: Block, key: number): ReactNode => {
    const gap = b.gap ? " gap" : "";
    switch (b.kind) {
      case "h": {
        const Tag = HEADINGS[b.level - 1];
        return <Tag key={key} className={`md-h md-h${b.level}${gap}`}>{inline(b.span)}</Tag>;
      }
      case "li":
        return (
          <div key={key} className={`md-li${gap}`} style={{ paddingLeft: `${1.4 + b.depth * 1.3}em` }}>
            <span className="md-marker" aria-hidden="true">{b.marker}</span>
            {inline(b.span)}
          </div>
        );
      case "quote":
        return <blockquote key={key} className={`md-quote${gap}`}>{inline(b.span)}</blockquote>;
      case "code": {
        const n = fenced.get(b)!;
        const previewable = previewOffered && b.lang === "html" && answerId !== undefined && turnId !== undefined;
        const codeblock = (
          <div key={key} className={`md-codeblock${gap}`} data-lang={b.lang}>
            <pre className="md-code">
              <code>
                {b.lines.map((l, i) => (
                  <span key={i}>
                    {inline(l)}
                    {i + 1 < b.lines.length ? "\n" : ""}
                  </span>
                ))}
              </code>
            </pre>
            {/* After the code in the document, so the block's text still starts with its first line. */}
            <span className="md-tools">
              {onPromoteBlock && b.lang === "html" && answerId !== undefined && turnId !== undefined && !archived && (
                <button type="button" className="md-edit-file" title="Save as this conversation's active file for iterative edits"
                  onClick={(e) => {
                    e.stopPropagation();
                    onPromoteBlock(turnId, answerId, n);
                  }}>
                  Edit as file
                </button>
              )}
              {answerId !== undefined && (
                <button type="button" className="md-save" title="Save this block as a file"
                  onClick={(e) => {
                    e.stopPropagation(); // saving is not focusing the turn
                    saveBlob(new Blob([codeBody(text, b.lines)], { type: "text/plain; charset=utf-8" }),
                      `answer-${answerId}-block-${n}.${extensionOf(b.lang)}`);
                  }}>
                  Save
                </button>
              )}
              <CopyButton className="md-copy" title="Copy this block" text={codeBody(text, b.lines)} />
              {previewable && !archived && (
                <button type="button" className="md-interactive" title="Run this HTML block in an isolated interactive sandbox"
                  aria-expanded={interactiveOpen.has(n)}
                  onClick={(e) => {
                    e.stopPropagation();
                    toggleInteractive(n);
                  }}>
                  Run interactive
                </button>
              )}
              {previewable && (
                <button type="button" className="md-preview" title="Draw a cleaned copy of this page"
                  aria-expanded={open.has(n)}
                  onClick={(e) => {
                    e.stopPropagation(); // previewing is not focusing the turn
                    toggle(n);
                  }}>
                  Preview
                </button>
              )}
            </span>
          </div>
        );
        if (!previewable) return codeblock;
        return ( // the panel goes under its block, inside the answer
          <Fragment key={key}>
            {codeblock}
            {open.has(n) && <PreviewPanel turnId={turnId} answerId={answerId} n={n} onClose={() => toggle(n)} />}
            {!archived && interactiveOpen.has(n) && <InteractivePreviewPanel target={{ kind: "block", turnId, answerId, n }} paused={paused} onClose={() => toggleInteractive(n)} onFixError={onPrefillComposer} />}
          </Fragment>
        );
      }
      case "patch":
        return (
          <details key={key} className={`md-patch${gap}`} open={!b.closed}>
            <summary className="md-patch-head">
              <span>{b.closed ? "Code patch" : "Code patch (incomplete)"}</span>
              <span className="md-patch-count">−{b.search.length} / +{b.replace.length} lines</span>
              <CopyButton className="md-copy" title="Copy replacement code"
                text={codeBody(text, b.replace.length ? b.replace : b.search)} />
            </summary>
            <pre className="md-patch-body"><code>
              {b.search.map((l, i) => <span key={`s-${i}`} className="md-patch-del">{inline(l)}{"\n"}</span>)}
              {b.replace.map((l, i) => <span key={`r-${i}`} className="md-patch-add">{inline(l)}{i + 1 < b.replace.length ? "\n" : ""}</span>)}
            </code></pre>
          </details>
        );
      case "hr":
        return <hr key={key} className={`md-hr${gap}`} />;
      case "table":
        return (
          <div key={key} className={`md-table${gap}`}>
            <table>
              <thead>
                <tr>{b.rows[0].map((c, i) => <th key={i}>{inline(c)}</th>)}</tr>
              </thead>
              <tbody>
                {b.rows.slice(1).map((row, r) => (
                  <tr key={r}>{row.map((c, i) => <td key={i}>{inline(c)}</td>)}</tr>
                ))}
              </tbody>
            </table>
          </div>
        );
      default:
        return <p key={key} className={`md-p${gap}`}>{inline(b.span)}</p>;
    }
  };

  return (
    <div className={`${className} md`} data-sourced={sourced || undefined}>
      {blocks.map(block)}
      {children}
    </div>
  );
});
