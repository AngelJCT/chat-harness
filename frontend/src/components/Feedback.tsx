// Correct and Mark good on a stored answer (T12a). The API says which is offered; a write is reported from its reply.

import { useState, type FormEvent } from "react";
import { path, request } from "../api";
import type { FeedbackSaved, MemoryItem, Turn } from "../types";
import { KINDS, StatusLine, type Status } from "./MemoryPanel";

type Open = "correct" | "good" | null;

/** What the server saved, in its own words: id, kind, scope, revision, and an exemplar's phrase. */
export function savedText(verb: string, m: MemoryItem): string {
  const what = m.kind === "exemplar" ? `example ${m.short_id}` : `note ${m.short_id} (${m.kind})`;
  const phrase = m.kind === "exemplar" ? ` · used for requests containing: ${m.applicability}` : "";
  return `${verb} as ${what} · ${m.scope} · revision ${m.revision}${phrase}`;
}

function Given({ turn }: { turn: Turn }) {
  const given = turn.feedback?.given ?? [];
  if (!given.length) return null;
  return (
    <div className="meta">
      feedback given:{" "}
      {given
        .map((f) =>
          f.feedback_type === "approval" ? "marked good" : `corrected, saved as ${f.saved_as === "exemplar" ? "an example" : "a note"}`,
        )
        .join("; ")}
    </div>
  );
}

function Scope({ project, value, onChange }: { project: string | null; value: string; onChange: (v: string) => void }) {
  return (
    <label className="field">
      <span className="meta">Save in</span>
      <select aria-label="Save in" value={value} onChange={(e) => onChange(e.target.value)}>
        {project && <option value={project}>project {project}</option>}
        <option value="">General</option>
      </select>
    </label>
  );
}

function CorrectForm({ turn, project, onSaved, onCancel, onStatus }: FormProps) {
  const [text, setText] = useState("");
  const [saveAs, setSaveAs] = useState<"note" | "exemplar" | null>(null); // the user picks each time
  const [kind, setKind] = useState("note");
  const [requestText, setRequestText] = useState(turn.user_text);
  const [phrase, setPhrase] = useState(turn.user_text);
  const [scope, setScope] = useState(project ?? "");

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!saveAs || !text.trim()) return;
    const body =
      saveAs === "note"
        ? { message_id: turn.answer_message_id, type: "correction", save_as: "note", text, kind, project: scope || null }
        : { message_id: turn.answer_message_id, type: "correction", save_as: "exemplar", text, request: requestText,
            applicability: phrase, project: scope || null };
    const r = await request<FeedbackSaved>("POST", path.feedback, body);
    if (!r.ok) {
      onStatus({ text: r.error.message, tone: "bad" });
      return;
    }
    onSaved({ text: savedText("saved your correction", r.data.memory), tone: "ok" });
  };

  return (
    <form className="feedback-form" aria-label="Correct this answer" onSubmit={submit}>
      <textarea aria-label="Your correction" rows={3} value={text} onChange={(e) => setText(e.target.value)}
        placeholder="The answer as it should have been, or the fact it got wrong" />
      <fieldset>
        <legend className="meta">Save it as</legend>
        <label>
          <input type="radio" name="save-as" checked={saveAs === "note"} onChange={() => setSaveAs("note")} /> a note (a
          fact to remember)
        </label>
        <label>
          <input type="radio" name="save-as" checked={saveAs === "exemplar"} onChange={() => setSaveAs("exemplar")} /> an
          example (how to answer requests like this one)
        </label>
      </fieldset>
      {saveAs === "note" && (
        <select aria-label="Note kind" value={kind} onChange={(e) => setKind(e.target.value)}>
          {KINDS.map((k) => (
            <option key={k}>{k}</option>
          ))}
        </select>
      )}
      {saveAs === "exemplar" && (
        <>
          <label className="field">
            <span className="meta">Request it answers</span>
            <input aria-label="Request" value={requestText} onChange={(e) => setRequestText(e.target.value)} />
          </label>
          <label className="field">
            <span className="meta">Used for later requests containing every word of</span>
            <input aria-label="Applies to requests containing" value={phrase} onChange={(e) => setPhrase(e.target.value)} />
          </label>
        </>
      )}
      <Scope project={project} value={scope} onChange={setScope} />
      <div className="row">
        <button className="primary" type="submit" disabled={!saveAs || !text.trim()}>
          Save correction
        </button>
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function GoodForm({ turn, project, onSaved, onCancel, onStatus }: FormProps) {
  const [requestText, setRequestText] = useState(turn.user_text);
  const [phrase, setPhrase] = useState(turn.user_text);
  const [scope, setScope] = useState(project ?? "");

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const r = await request<FeedbackSaved>("POST", path.feedback, {
      message_id: turn.answer_message_id, type: "approval", request: requestText, applicability: phrase,
      project: scope || null,
    });
    if (!r.ok) {
      onStatus({ text: r.error.message, tone: "bad" });
      return;
    }
    onSaved({ text: savedText("marked good", r.data.memory), tone: "ok" });
  };

  return (
    <form className="feedback-form" aria-label="Mark this answer good" onSubmit={submit}>
      <div className="meta">Saved unchanged, as an example of how to answer requests like this one.</div>
      <label className="field">
            <span className="meta">Request it answers</span>
            <input aria-label="Request" value={requestText} onChange={(e) => setRequestText(e.target.value)} />
          </label>
      <label className="field">
            <span className="meta">Used for later requests containing every word of</span>
            <input aria-label="Applies to requests containing" value={phrase} onChange={(e) => setPhrase(e.target.value)} />
          </label>
      <Scope project={project} value={scope} onChange={setScope} />
      <div className="row">
        <button className="primary" type="submit">
          Save as example
        </button>
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

interface FormProps {
  turn: Turn;
  project: string | null;
  onSaved: (s: Status) => void;
  onCancel: () => void;
  onStatus: (s: Status) => void;
}

/** A stored answer's feedback controls. With Remember across chats off the API refuses both, and none is offered. */
export function FeedbackActions({
  turn,
  project,
  memoryEnabled,
  onChanged,
}: {
  turn: Turn;
  project: string | null;
  memoryEnabled: boolean;
  onChanged: () => void;
}) {
  const [open, setOpen] = useState<Open>(null);
  const [status, setStatus] = useState<Status | null>(null);
  const fb = turn.feedback;
  if (!fb || turn.answer_message_id === null || !memoryEnabled) return null;
  const saved = (s: Status) => {
    setOpen(null);
    setStatus(s);
    onChanged();
  };
  const props = { turn, project, onSaved: saved, onCancel: () => setOpen(null), onStatus: setStatus };
  return (
    <div className="feedback">
      <Given turn={turn} />
      <div className="row">
        {fb.correct_refused === null && (
          <button type="button" onClick={() => { setStatus(null); setOpen(open === "correct" ? null : "correct"); }}>
            Correct
          </button>
        )}
        {fb.mark_good_refused === null && (
          <button type="button" onClick={() => { setStatus(null); setOpen(open === "good" ? null : "good"); }}>
            Mark good
          </button>
        )}
      </div>
      {fb.correct_refused !== null && <div className="meta">Correct is not offered: {fb.correct_refused}</div>}
      {fb.mark_good_refused !== null && <div className="meta">Mark good is not offered: {fb.mark_good_refused}</div>}
      {open === "correct" && <CorrectForm {...props} />}
      {open === "good" && <GoodForm {...props} />}
      <StatusLine status={status} />
    </div>
  );
}
