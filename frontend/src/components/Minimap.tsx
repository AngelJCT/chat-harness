// The turn minimap (T17): one tick per turn on the thread's edge, marked from stored turn state only.

import type { Check, Turn } from "../types";

export type TickState = "answered" | "flagged" | "unanswered" | "streaming";

const SAYS: Record<TickState, string> = {
  answered: "answered",
  flagged: "answered, flagged by the check",
  unanswered: "unanswered",
  streaming: "streaming",
};

/** How many flags a stored check holds: numbers, citations, unsent links, single-source and entity warnings. */
export function flaggedCount(c: Check): number {
  return c.unsupported + c.uncited + c.unknown_citations + (c.unsent_links ?? 0)
    + (c.single_source ?? 0) + (c.unsupported_entities ?? 0);
}

/** A stored turn's mark: unanswered (failed, cancelled, or no text), flagged by the D8 check, or answered. */
export function tickState(t: Turn): TickState {
  if (t.answer_text === null) return "unanswered";
  return t.check && flaggedCount(t.check) > 0 ? "flagged" : "answered";
}

export interface Tick {
  id: string;
  seq: number;
  state: TickState;
}

export function Minimap({ ticks, focused, onJump }: { ticks: Tick[]; focused: string | null; onJump: (id: string) => void }) {
  if (ticks.length < 2) return null;
  return (
    <nav className="minimap" aria-label="Turns">
      {ticks.map((t) => (
        <button key={t.id} type="button" className={`tick ${t.state}${t.id === focused ? " focused" : ""}`}
          aria-label={`Turn ${t.seq}: ${SAYS[t.state]}`} aria-current={t.id === focused || undefined} title={`Turn ${t.seq}: ${SAYS[t.state]}`}
          onClick={() => onJump(t.id)} />
      ))}
    </nav>
  );
}
