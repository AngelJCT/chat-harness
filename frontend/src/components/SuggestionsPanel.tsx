import { useEffect, useRef, useState } from "react";
import { get, path, post } from "../api";
import type { Candidate, MemoryItem } from "../types";
import { KINDS, StatusLine, type Status } from "./MemoryPanel";

function Pending({ c, onStatus, onChanged }: { c: Candidate; onStatus: (s: Status) => void; onChanged: () => void }) {
  const [text, setText] = useState(c.text ?? "");
  const [kind, setKind] = useState(c.kind);
  const [scope, setScope] = useState(c.project ?? "");
  const [acting, setActing] = useState(false);
  const actingRef = useRef(false);

  const accept = async () => {
    if (actingRef.current) return;
    actingRef.current = true;
    setActing(true);
    try {
      const r = await post<{ candidate: Candidate; memory: MemoryItem }>(path.candidate(c.id, "accept"), {
        text,
        kind,
        project: scope || null,
      });
      if (!r.ok) {
        onStatus({ text: r.error.message, tone: "bad" });
        return;
      }
      onStatus({ text: `saved ${r.data.memory.short_id} · ${r.data.memory.scope} · revision ${r.data.memory.revision}`, tone: "ok" });
      onChanged();
    } finally {
      actingRef.current = false;
      setActing(false);
    }
  };

  const reject = async () => {
    if (actingRef.current) return;
    actingRef.current = true;
    setActing(true);
    try {
      const r = await post<{ candidate: Candidate }>(path.candidate(c.id, "reject"));
      if (!r.ok) {
        onStatus({ text: r.error.message, tone: "bad" });
        return;
      }
      onStatus({ text: `rejected ${r.data.candidate.short_id}: the same text is not suggested again in ${c.scope}`, tone: "ok" });
      onChanged();
    } finally {
      actingRef.current = false;
      setActing(false);
    }
  };

  const source = c.source_text ?? "";
  return (
    <li>
      <div className="meta">
        {c.short_id} · {c.scope} · {c.label}
      </div>
      <div className="source">{source.length > 300 ? source.slice(0, 299) + "…" : source}</div>
      <textarea aria-label="Suggested note (edit before accepting)" rows={2} value={text} disabled={acting} onChange={(e) => setText(e.target.value)} />
      <div className="row">
        <select aria-label="Kind" value={kind} disabled={acting} onChange={(e) => setKind(e.target.value)}>
          {KINDS.map((k) => (
            <option key={k}>{k}</option>
          ))}
        </select>
        <select aria-label="Scope" value={scope} disabled={acting} onChange={(e) => setScope(e.target.value)}>
          <option value="">General</option>
          {c.project && <option value={c.project}>project {c.project}</option>}
        </select>
        <button type="button" className="primary" disabled={acting} onClick={accept}
          title="Save as your note (it then gets English text and aliases from maintenance)">
          Accept
        </button>
        <button type="button" disabled={acting} onClick={reject} title="Keep it from being suggested again in this scope">
          Reject
        </button>
      </div>
    </li>
  );
}

function Rejected({ c, onStatus, onChanged }: { c: Candidate; onStatus: (s: Status) => void; onChanged: () => void }) {
  const [acting, setActing] = useState(false);
  const actingRef = useRef(false);
  const erase = async () => {
    if (actingRef.current) return;
    if (!window.confirm(`Erase this rejected suggestion?\n\n${c.text}\n\nThe same text may be suggested again later.`)) return;
    actingRef.current = true;
    setActing(true);
    try {
      const r = await post<{ candidate: Candidate; lines: string[] }>(path.candidate(c.id, "erase"));
      if (!r.ok) {
        onStatus({ text: r.error.message, tone: "bad" });
        return;
      }
      onStatus({ text: r.data.lines.join("\n"), tone: "ok" });
      onChanged();
    } finally {
      actingRef.current = false;
      setActing(false);
    }
  };
  return (
    <li>
      <div className="meta">
        {c.short_id} · {c.scope} · rejected {c.decided_at?.slice(0, 10) ?? ""}
      </div>
      <div className="item-text">{c.text ?? "text erased"}</div>
      {c.text !== null && (
        <div className="row">
          <button type="button" disabled={acting} onClick={erase} title="Remove its text; the same text may then be suggested again">
            Erase
          </button>
        </div>
      )}
    </li>
  );
}

export function SuggestionsPanel({
  conversationId,
  extractionConfigured,
  reloadKey,
  onChanged,
}: {
  conversationId: string | null;
  extractionConfigured: boolean;
  reloadKey: number;
  onChanged: () => void;
}) {
  const [pending, setPending] = useState<Candidate[] | null>(null);
  const [rejected, setRejected] = useState<Candidate[] | null>(null);
  const [showRejected, setShowRejected] = useState(false);
  const [status, setStatus] = useState<Status | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const submitRef = useRef(false);

  useEffect(() => {
    let live = true;
    get<{ candidates: Candidate[] }>("/api/candidates").then((r) => live && r.ok && setPending(r.data.candidates));
    if (showRejected) {
      get<{ candidates: Candidate[] }>("/api/candidates?status=rejected").then((r) => live && r.ok && setRejected(r.data.candidates));
    }
    return () => { live = false; };
  }, [reloadKey, showRejected]);

  const suggest = async () => {
    if (!conversationId) {
      setStatus({ text: "open a conversation first", tone: "warn" });
      return;
    }
    if (submitRef.current) return;
    submitRef.current = true;
    setSubmitting(true);
    try {
      const r = await post<{ queued: number; maintenance: { extraction: { problem: string | null } } }>(path.suggest(conversationId));
      if (!r.ok) {
        setStatus({ text: r.error.message, tone: "bad" });
        return;
      }
      const problem = r.data.maintenance.extraction.problem;
      setStatus({
        text:
          `${r.data.queued} message${r.data.queued === 1 ? "" : "s"} queued` +
          (problem ? `; they wait: ${problem}` : "; they are pending until maintenance reads them"),
        tone: problem ? "warn" : "ok",
      });
      onChanged();
    } finally {
      submitRef.current = false;
      setSubmitting(false);
    }
  };

  return (
    <section className="panel">
      <h2 className="panel-head">Suggested notes ({pending?.length ?? 0} to review)</h2>
      <div className="row">
        <button type="button" onClick={suggest} disabled={!extractionConfigured || submitting}
          title="Queue this conversation's messages that are not queued yet">
          Suggest notes
        </button>
        <label className="meta">
          <input type="checkbox" checked={showRejected} onChange={(e) => setShowRejected(e.target.checked)} /> Show rejected
        </label>
      </div>
      <StatusLine status={status} />
      <ul className="items">
        {pending?.map((c) => (
          <Pending key={c.id} c={c} onStatus={setStatus} onChanged={onChanged} />
        ))}
        {pending && !pending.length && (
          <li className="meta">Nothing waiting for review. Notes are suggested only from your own messages.</li>
        )}
      </ul>
      {showRejected && (
        <ul className="items" aria-label="Rejected suggestions">
          {rejected?.map((c) => (
            <Rejected key={`${c.id} ${c.text === null}`} c={c} onStatus={setStatus} onChanged={onChanged} />
          ))}
          {rejected && !rejected.length && <li className="meta">No rejected suggestions.</li>}
        </ul>
      )}
    </section>
  );
}
