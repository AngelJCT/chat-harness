// An answer with its citations and D8 flags, from the spans the API returns. The text is never parsed as HTML and
// never rewritten: its Markdown is shown as layout (markdown.ts), with the marks' characters hidden, so the
// citation and flag spans still cover the characters they name.

import { memo, type ReactNode } from "react";
import { parse, type Block, type Marks, type Span } from "../markdown";
import type { Check, Citation, Flag } from "../types";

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

function CiteNode({ cite, children }: { cite: Citation; children: ReactNode }) {
  if (cite.status === "unknown") {
    return (
      <span className="cite unknown" title="not a source that was sent">
        {children}
      </span>
    );
  }
  const title = (cite.title ?? cite.url ?? "") + (cite.status === "earlier" ? ` (turn ${cite.turn}'s source)` : "");
  return (
    <a className="cite" href={`#${cardId(cite.turn, cite.alias)}`} title={title}>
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
}: {
  text: string;
  check?: Check | null;
  citations?: Citation[];
  className?: string;
  children?: ReactNode;
}) {
  const segs = segments(text, check, citations);
  const segAt = new Int32Array(text.length);
  segs.reduce((at, s, k) => (segAt.fill(k, at, at + s.text.length), at + s.text.length), 0);
  const { blocks, marks } = parse(text);

  const runs = (span: Span): Run[] => {
    const out: Run[] = [];
    for (let i = span.start; i < span.end; ) {
      if (marks.hidden[i]) {
        i++;
        continue;
      }
      let j = i + 1;
      while (j < span.end && !marks.hidden[j] && segAt[j] === segAt[i] && sameMarks(marks, i, j)) j++;
      out.push({ start: i, end: j, seg: segAt[i] });
      i = j;
    }
    return out;
  };

  // Every shown range, in order; a flag's label goes after the last range that shows part of it.
  const spans: Span[] = blocks.flatMap((b) =>
    b.kind === "code" ? b.lines : b.kind === "table" ? b.rows.flat() : b.kind === "hr" ? [] : [b.span],
  );
  const lastSpan = new Map<Flag, Span>();
  for (const s of spans) for (const r of runs(s)) for (const f of segs[r.seg].flags) lastSpan.set(f, s);

  const runNode = (r: Run): ReactNode => {
    let node: ReactNode = text.slice(r.start, r.end);
    if (marks.code[r.start]) node = <code>{node}</code>;
    if (marks.italic[r.start]) node = <em>{node}</em>;
    if (marks.bold[r.start]) node = <strong>{node}</strong>;
    const cite = segs[r.seg].cite;
    const link = marks.link[r.start];
    if (cite) node = <CiteNode cite={cite}>{node}</CiteNode>;
    else if (link) {
      node = (
        <a href={link} target="_blank" rel="noopener noreferrer" title={link}>
          {node}
        </a>
      );
    }
    return <span key={`run-${r.start}`}>{node}</span>;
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
      case "code":
        return (
          <pre key={key} className={`md-code${gap}`}>
            <code>
              {b.lines.map((l, i) => (
                <span key={i}>
                  {inline(l)}
                  {i + 1 < b.lines.length ? "\n" : ""}
                </span>
              ))}
            </code>
          </pre>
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
    <div className={`${className} md`}>
      {blocks.map(block)}
      {children}
    </div>
  );
});
