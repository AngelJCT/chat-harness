import { useState } from "react";
import { post } from "../api";
import type { Maintenance } from "../types";

function age(seconds: number | null): string {
  if (seconds === null) return "";
  return seconds < 90 ? `, oldest ${Math.round(seconds)} s old` : `, oldest ${Math.round(seconds / 60)} min old`;
}

export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** The worker's state as the API reports it. Pending work is shown as pending, never as learned. */
export function maintenanceLines(s: Maintenance): string[] {
  const lines = [s.configured ? `${s.state} · binding ${s.binding} (${s.destination})` : s.state];
  if (s.problem) lines.push(`problem: ${s.problem}`);
  if (s.running) {
    const j = s.running.job;
    lines.push(
      s.running.kind === "extract_candidates"
        ? `running: suggestions on ${j.scope_key}, ${s.running.notes_done}/${s.running.notes} messages`
        : `running: note text on ${j.scope_key}, ${s.running.notes_done}/${s.running.notes} notes`,
    );
  }
  if (s.pending_events) {
    lines.push(`note text: ${plural(s.pending_events, "change")} pending${age(s.oldest_pending_age_s)}`);
    for (const scope of s.scopes) {
      lines.push(
        `  ${scope.scope_key}: ${plural(scope.pending_notes, "note")}` +
          (scope.waiting_for_change ? " · waiting for a change or Run now after a failed job" : ""),
      );
    }
  } else lines.push("note text: nothing pending");
  if (s.last_committed) lines.push(`last committed: ${s.last_committed.kind} on ${s.last_committed.scope_key} at ${s.last_committed.finished_at}`);
  if (s.last_failed) lines.push(`last failed: ${s.last_failed.scope_key} at ${s.last_failed.finished_at}: ${s.last_failed.error}`);
  if (s.last_error) lines.push(`last error in this process: ${s.last_error}`);
  if (s.last_results.length) {
    lines.push("last note-text job: " + s.last_results.map((r) => `${r.memory_id.slice(0, 12)} ${r.outcome}`).join(", "));
  }
  const x = s.extraction;
  if (!x.configured) lines.push("suggestions: not configured (no [maintenance.extraction] section)");
  else {
    lines.push(
      `suggestions: up to ${x.max_candidates_per_message} per message · ${x.pending_candidates} to review · ` +
        (x.pending_messages ? `${plural(x.pending_messages, "message")} queued, not read yet${age(x.oldest_pending_age_s)}` : "nothing queued"),
    );
    for (const scope of x.scopes) {
      lines.push(
        `  ${scope.scope_key}: ${plural(scope.pending_events, "message")} queued` +
          (scope.waiting_for_change ? " · waiting for a new message or Run now after a failed job" : ""),
      );
    }
    if (x.last_failed) lines.push(`  last failed: ${x.last_failed.scope_key} at ${x.last_failed.finished_at}: ${x.last_failed.error}`);
    if (x.last_results.length) {
      lines.push(
        "  last suggestions job: " +
          x.last_results
            .map(
              (r) =>
                `${r.message_id.slice(0, 12)} ${r.outcome}` +
                (r.outcome === "proposed"
                  ? ` (${r.stored} stored, ${r.duplicate} duplicate, ${r.suppressed} suppressed, ${r.ungrounded} ungrounded, ${r.over_limit} over limit)`
                  : ""),
            )
            .join(", "),
      );
    }
  }
  return lines;
}

export function MaintenancePanel({ status, onChanged }: { status: Maintenance | null; onChanged: () => void }) {
  const [problem, setProblem] = useState<string | null>(null);
  const act = async (action: "run" | "pause" | "resume") => {
    const r = await post<Maintenance>(`/api/maintenance/${action}`);
    setProblem(r.ok ? null : r.error.message);
    onChanged();
  };
  const s = status;
  const summary = s
    ? `Maintenance (${s.paused && s.state !== "paused" ? "paused, " : ""}${s.state}${s.pending_events ? `, ${s.pending_events} pending` : ""})`
    : "Maintenance";
  return (
    <section className="panel">
      <h2 className="panel-head">{summary}</h2>
      <div className="row">
        <button type="button" disabled={!s || Boolean(s.problem)} onClick={() => act("run")}
          title="One pass over every pending scope, even while paused">
          Run now
        </button>
        <button type="button" disabled={!s?.configured || s.paused} onClick={() => act("pause")}>
          Pause
        </button>
        <button type="button" disabled={!s?.configured || !s.paused} onClick={() => act("resume")}>
          Resume
        </button>
      </div>
      {problem && <div className="meta bad">{problem}</div>}
      {s && <pre className={s.problem || s.last_error ? "meta warn" : "meta"}>{maintenanceLines(s).join("\n")}</pre>}
    </section>
  );
}
