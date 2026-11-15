// The live margin: what a turn spent its time on, as the page saw it happen. Every mark is stamped by this
// browser's clock when its event arrived, so it exists only for turns watched on this page since it loaded;
// nothing here is stored, and a turn opened later has no trace.

import type { StreamEvent } from "./types";

export type Phase = "preparing" | "library" | "searching" | "searching_again" | "reading" | "fitting" | "waiting"
  | "model" | "thinking" | "writing";

export interface Mark {
  kind: Phase | "cite" | "end";
  at: number; // ms, this browser's clock
}

// A citation marker as the answer check reads one (grounding.MARKER): `[S1]`, `[S1, S3]`, `[S2-S4]`, `[t2:S1]`,
// `[any of S1, S2]`. Bracketed prose that merely contains "S3" (`[AWS S3 bucket]`) is not one.
const REF = String.raw`(?:t\d+:)?S\d+`;
const ELEMENT = String.raw`${REF}(?:\s*[-–—]\s*${REF})?`;
const CITE = new RegExp(
  String.raw`\[\s*(?:(?:any of|cualquiera de|alguno de|algunos de)\s+)?${ELEMENT}\s*(?:[,;]\s*${ELEMENT}\s*)*\]`, "g");
const count = (text: string) => text.match(CITE)?.length ?? 0;
const has = (marks: Mark[], kind: Mark["kind"]) => marks.some((m) => m.kind === kind);

/** The marks after one more stream event. `before` and `after` are the answer text around a text delta. */
export function marked(marks: Mark[], event: StreamEvent, now: number, before = "", after = ""): Mark[] {
  switch (event.event) {
    case "stage":
      return [...marks, { kind: event.data.stage as Phase, at: now }];
    case "turn": // dispatched: until its first sign of life the model is reading the prompt
      return [...marks, { kind: "model", at: now }];
    case "progress":
      return has(marks, "thinking") || has(marks, "writing") ? marks : [...marks, { kind: "thinking", at: now }];
    case "text_delta": {
      const out = has(marks, "writing") ? [...marks] : [...marks, { kind: "writing" as const, at: now }];
      for (let n = count(after) - count(before); n > 0; n--) out.push({ kind: "cite", at: now });
      return out;
    }
    case "completed":
    case "failed":
    case "cancelled":
      return has(marks, "end") ? marks : [...marks, { kind: "end", at: now }];
    default:
      return marks;
  }
}

export interface Stretch {
  kind: Phase;
  ms: number;
}

/** The phases in order with how long each lasted, the last one up to `now` unless the turn has ended. */
export function stretches(marks: Mark[], now: number): { parts: Stretch[]; total: number; cites: number[] } {
  const phases = marks.filter((m) => m.kind !== "cite");
  if (phases.length === 0) return { parts: [], total: 0, cites: [] };
  const start = phases[0].at;
  const ended = phases.find((m) => m.kind === "end");
  const finish = Math.max(start, ended ? ended.at : now);
  const parts: Stretch[] = [];
  phases.forEach((m, i) => {
    if (m.kind === "end") return;
    const until = Math.min(finish, phases[i + 1]?.at ?? finish);
    parts.push({ kind: m.kind as Phase, ms: Math.max(0, until - m.at) });
  });
  const total = finish - start;
  // Where each citation arrived, as a share of the whole.
  const cites = total > 0 ? marks.filter((m) => m.kind === "cite").map((m) => Math.min(1, (m.at - start) / total)) : [];
  return { parts, total, cites };
}

const NAMES: Record<Phase, string> = {
  preparing: "preparing", library: "library", searching: "searching", searching_again: "searching again",
  reading: "reading pages", fitting: "fitting", waiting: "waiting for the model", model: "prompt",
  thinking: "thinking", writing: "writing",
};

export const seconds = (ms: number) => (ms < 9950 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms / 1000)} s`);

/** "preparing 0.4 s · searching 2.1 s · thinking 12 s · writing 20 s", phases of the same kind added up. */
export function summary(parts: Stretch[]): string {
  const sums = new Map<Phase, number>();
  for (const p of parts) sums.set(p.kind, (sums.get(p.kind) ?? 0) + p.ms);
  return [...sums].filter(([, ms]) => ms >= 50).map(([kind, ms]) => `${NAMES[kind]} ${seconds(ms)}`).join(" · ");
}

/** Characters per second while writing, once there is a second of it to divide by; null before that. */
export function speed(marks: Mark[], chars: number, now: number): number | null {
  const writing = marks.find((m) => m.kind === "writing");
  if (!writing) return null;
  const ended = marks.find((m) => m.kind === "end");
  const ms = (ended ? ended.at : now) - writing.at;
  return ms >= 1000 && chars > 0 ? Math.round(chars / (ms / 1000)) : null;
}

/** The traces of turns watched on this page, by turn id, until the page is reloaded. */
export const watched = new Map<string, { marks: Mark[]; chars: number }>();
