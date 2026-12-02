import { useEffect, useRef, useState, type FormEvent } from "react";
import { get, path, request } from "../api";
import type { MemoryDetail, MemoryItem, MemoryList, PinUsage, PinUsageList } from "../types";

export const KINDS = ["note", "preference", "environment_fact", "decision", "constraint", "terminology"];

export interface Status {
  text: string;
  tone: "ok" | "warn" | "bad";
}

/** A status line. Writes set it only from the server's reply, so it never reports a change that did not happen. */
export function StatusLine({ status }: { status: Status | null }) {
  if (!status) return null;
  return (
    <div role="status" className={status.tone === "ok" ? "meta" : `meta ${status.tone}`}>
      {status.text}
    </div>
  );
}

function Revisions({ id }: { id: string }) {
  const [detail, setDetail] = useState<MemoryDetail | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    get<MemoryDetail>(path.memory(id)).then((r) => {
      if (!live) return;
      if (r.ok) setDetail(r.data);
      else setProblem(r.error.message);
    });
    return () => { live = false; };
  }, [id]);
  if (problem) return <div className="meta bad">{problem}</div>;
  if (!detail) return <div className="meta">loading revisions…</div>;
  return (
    <ol className="revisions">
      {detail.revisions.map((r) => (
        <li key={r.revision} className="meta">
          r{r.revision} · {r.reason} by {r.source}
          {r.restores ? ` (restores r${r.restores})` : ""} · {r.created_at.slice(0, 16).replace("T", " ")}
          {r.payload && typeof r.payload.original_text === "string" ? ` · ${r.payload.original_text}` : ""}
        </li>
      ))}
    </ol>
  );
}

type OpenAnswer = (conversationId: string, messageId: string) => void;

/** T44: a scope's pinned characters against its limit, as the server counted them. Characters, never tokens. */
export function pinUsageText(u: PinUsage): string {
  const n = (v: number) => v.toLocaleString("en-US");
  return `Pinned in ${u.scope}: ${n(u.used)} of ${n(u.limit)} characters`;
}

/** An exemplar's request, answer, and phrase, and where it came from. */
function ExemplarText({ item, onOpenAnswer }: { item: MemoryItem; onOpenAnswer: OpenAnswer }) {
  const conversation = item.source_conversation_id;
  const message = item.source_message_id;
  return (
    <div className="item-text">
      <div>Request: {item.request_text}</div>
      <div>Answer{item.outcome === "approved" ? " (the model's, marked good)" : " (your correction)"}: {item.original_text}</div>
      <div>Used for requests containing: {item.applicability}</div>
      {item.source_deleted ? (
        <div className="meta">from a deleted conversation</div>
      ) : (
        conversation && message && (
          <button type="button" className="link" onClick={() => onOpenAnswer(conversation, message)}>
            Open the source answer
          </button>
        )
      )}
    </div>
  );
}

function Item({
  item,
  onChanged,
  onStatus,
  onOpenAnswer,
  onPinned,
}: {
  item: MemoryItem;
  onChanged: () => void;
  onStatus: (s: Status) => void;
  onOpenAnswer: OpenAnswer;
  onPinned: (item: MemoryItem) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(item.original_text ?? "");
  const [requestText, setRequestText] = useState(item.request_text ?? "");
  const [phrase, setPhrase] = useState(item.applicability ?? "");
  const [history, setHistory] = useState(false);
  const [pinProblem, setPinProblem] = useState<string | null>(null);
  const [acting, setActing] = useState(false);
  const actingRef = useRef(false);
  const forgotten = item.status !== "active";
  const exemplar = item.kind === "exemplar";
  const pinned = item.pinned === true;

  const runAction = async (work: () => Promise<void>) => {
    if (actingRef.current) return;
    actingRef.current = true;
    setActing(true);
    try { await work(); } finally {
      actingRef.current = false;
      setActing(false);
    }
  };

  const edit = () => {
    setText(item.original_text ?? "");
    setRequestText(item.request_text ?? "");
    setPhrase(item.applicability ?? "");
    setEditing(true);
  };

  const save = () => runAction(async () => {
    // An approved answer's text is fixed (the server refuses a change); only a correction's answer is editable.
    const change = !exemplar
      ? { revision: item.revision, text }
      : { revision: item.revision, request: requestText, applicability: phrase,
          ...(item.outcome === "corrected" ? { text } : {}) };
    const r = await request<MemoryItem>("PATCH", path.memory(item.id), change);
    if (!r.ok) {
      onStatus({ text: r.error.message, tone: "bad" });
      return;
    }
    const cleared = (item.canonical_text_en || item.aliases.length) && !(r.data.canonical_text_en || r.data.aliases.length);
    onStatus({
      text:
        r.data.revision === item.revision
          ? `${r.data.short_id} unchanged`
          : `${r.data.short_id} is now revision ${r.data.revision}` +
            (cleared ? "; its English text and aliases were cleared (they belonged to the old text)" : ""),
      tone: "ok",
    });
    setEditing(false);
    onChanged();
  });

  const forget = () => {
    if (actingRef.current) return;
    const ok = window.confirm(
      exemplar
        ? `Forget this example?\n\nRequest: ${item.request_text}\nAnswer: ${item.original_text}\n\nIts request, ` +
            "answer, and phrase are removed from the memory store and its revisions. The conversation it came from " +
            "is not changed."
        : `Forget this note?\n\n${item.original_text}\n\nIts text is removed from the memory store, its revisions, ` +
            "and the search index. Messages you typed in conversations are not changed.",
    );
    if (!ok) return;
    return runAction(async () => {
      const r = await request<MemoryItem>("DELETE", path.memory(item.id));
      if (!r.ok) {
        onStatus({ text: r.error.message, tone: "bad" });
        return;
      }
      onStatus({ text: (r.data.lines ?? []).join("\n"), tone: "ok" });
      onChanged();
    });
  };

  // T44: only the user pins. A refusal is shown beside the note and changes nothing.
  const togglePin = () => runAction(async () => {
    const r = await request<MemoryItem>("POST", path.pin(item.id, !pinned));
    if (!r.ok) {
      setPinProblem(r.error.message);
      return;
    }
    setPinProblem(null);
    onPinned(r.data);
    onStatus({ text: `${r.data.short_id} ${r.data.pinned ? "pinned" : "unpinned"} · ${r.data.scope}`, tone: "ok" });
  });

  const undo = () => runAction(async () => {
    const r = await request<MemoryItem>("POST", path.undo(item.id), { revision: item.revision });
    if (!r.ok) {
      onStatus({ text: r.error.message, tone: "bad" });
      return;
    }
    onStatus({ text: `${r.data.short_id} is now revision ${r.data.revision}: revision ${item.revision - 1} restored`, tone: "ok" });
    onChanged();
  });

  return (
    <li>
      <div className="meta">
        {item.short_id} r{item.revision} · {item.scope} · {exemplar ? `example (${item.outcome})` : item.kind}
        {item.original_language ? ` · ${item.original_language}` : ""} · updated {item.updated_at.slice(0, 10)}
        {forgotten ? " · forgotten" : ""}
        {pinned && !forgotten && " · Pinned"}
      </div>
      {editing && exemplar ? (
        <>
          <label className="field">
            <span className="meta">Request it answers</span>
            <input aria-label="Example request" value={requestText} onChange={(e) => setRequestText(e.target.value)} />
          </label>
          {item.outcome === "corrected" ? (
            <label className="field">
              <span className="meta">Answer (your correction)</span>
              <textarea aria-label="Example answer" rows={2} value={text} onChange={(e) => setText(e.target.value)} />
            </label>
          ) : (
            <div className="meta">Answer (kept as you marked it good): {item.original_text}</div>
          )}
          <label className="field">
            <span className="meta">Used for later requests containing every word of</span>
            <input aria-label="Example phrase" value={phrase} onChange={(e) => setPhrase(e.target.value)} />
          </label>
        </>
      ) : editing ? (
        <textarea aria-label="Corrected note" rows={2} value={text} onChange={(e) => setText(e.target.value)} />
      ) : forgotten ? (
        <div className="meta">text removed</div>
      ) : exemplar ? (
        <ExemplarText item={item} onOpenAnswer={onOpenAnswer} />
      ) : (
        <div className="item-text">
          {item.original_text}
          {item.canonical_text_en && (
            <div>
              English{item.canonical_derived ? " (machine translation)" : ""}: {item.canonical_text_en}
            </div>
          )}
          {item.aliases.length > 0 && (
            <div>
              Aliases{item.aliases_derived ? " (machine-made)" : ""}: {item.aliases.join(", ")}
            </div>
          )}
          {item.source_deleted && <div className="meta">from a deleted conversation</div>}
        </div>
      )}
      {!forgotten && (
        <div className="row">
          {editing ? (
            <>
              <button type="button" className="primary" disabled={acting} onClick={save}>
                Save correction
              </button>
              <button type="button" disabled={acting} onClick={() => setEditing(false)}>
                Cancel
              </button>
            </>
          ) : (
            <>
              <button type="button" disabled={acting} onClick={edit}>
                Edit
              </button>
              <button type="button" disabled={acting} onClick={forget}>
                Forget
              </button>
              {!exemplar && (
                <button type="button" disabled={acting} aria-pressed={pinned} title="Send this note with every turn in its scope"
                  onClick={togglePin}>
                  {pinned ? "Unpin" : "Pin"}
                </button>
              )}
              {item.undoable && (
                <button type="button" disabled={acting} title="Restore the revision before the maintenance job's" onClick={undo}>
                  Undo maintenance
                </button>
              )}
              <button type="button" onClick={() => setHistory(!history)}>
                {history ? "Hide revisions" : "Revisions"}
              </button>
            </>
          )}
        </div>
      )}
      {pinProblem && <div className="meta bad">{pinProblem}</div>}
      {history && <Revisions id={item.id} />}
    </li>
  );
}

export function MemoryPanel({
  project,
  conversationId,
  reloadKey,
  onChanged,
  onOpenAnswer = () => {},
  onPinsChanged,
}: {
  project: string | null;
  conversationId: string | null;
  reloadKey: number;
  onChanged: () => void;
  onOpenAnswer?: OpenAnswer;
  onPinsChanged?: () => void;
}) {
  const [list, setList] = useState<MemoryList | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [status, setStatus] = useState<Status | null>(null);
  const [scopeFilter, setScopeFilter] = useState("all");
  const [kindFilter, setKindFilter] = useState("all");
  const [showForgotten, setShowForgotten] = useState(false);
  const [pins, setPins] = useState<PinUsage[] | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const submitRef = useRef(false);
  const [form, setForm] = useState({ text: "", scope: project ?? "", kind: "note", language: "", english: "", aliases: "" });

  useEffect(() => setForm((f) => ({ ...f, scope: project ?? "" })), [project]);
  useEffect(() => {
    let live = true;
    get<MemoryList>(`/api/memory${showForgotten ? "?include_forgotten=true" : ""}`).then((r) => {
      if (!live) return;
      if (r.ok) {
        setList(r.data);
        setProblem(null);
      } else setProblem(r.error.message);
    });
    return () => { live = false; };
  }, [reloadKey, showForgotten]);
  useEffect(() => {
    let live = true;
    // T44: each scope's pinned characters and limit. Without them the panel shows no line, never a guessed one.
    get<PinUsageList>(path.pins).then((r) => {
      if (live) setPins(r.ok && Array.isArray(r.data.scopes) ? r.data.scopes : null);
    });
    return () => { live = false; };
  }, [reloadKey]);

  const pinChanged = (changed: MemoryItem) => {
    // The list keeps its order; only the note's mark and its scope's line change, from the server's reply.
    setList((l) => (l ? { ...l, memory: l.memory.map((m) => (m.id === changed.id ? { ...m, pinned: changed.pinned } : m)) } : l));
    const usage = changed.pin_usage;
    if (usage) {
      setPins((ps) => (ps?.some((u) => u.project === usage.project)
        ? ps.map((u) => (u.project === usage.project ? usage : u))
        : [...(ps ?? []), usage]));
    }
    onPinsChanged?.();
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!form.text.trim() || submitRef.current) return;
    submitRef.current = true;
    setSubmitting(true);
    try {
      const r = await request<MemoryItem>("POST", "/api/memory", {
        text: form.text,
        project: form.scope || null,
        kind: form.kind,
        language: form.language.trim() || null,
        canonical_en: form.english.trim() || null,
        aliases: form.aliases.split(",").map((a) => a.trim()).filter(Boolean),
        conversation_id: conversationId,
      });
      if (!r.ok) {
        setStatus({ text: r.error.message, tone: "bad" });
        return;
      }
      setForm({ ...form, text: "", language: "", english: "", aliases: "" });
      setStatus({ text: `remembered ${r.data.short_id} · ${r.data.scope} · revision ${r.data.revision}`, tone: "ok" });
      onChanged();
    } finally {
      submitRef.current = false;
      setSubmitting(false);
    }
  };

  const items = (list?.memory ?? [])
    .filter((m) => (scopeFilter === "all" ? true : scopeFilter === "general" ? m.project === null : m.project === scopeFilter))
    .filter((m) => (kindFilter === "all" ? true : kindFilter === "examples" ? m.kind === "exemplar" : m.kind !== "exemplar"));
  const projects = [...new Set((list?.memory ?? []).map((m) => m.project).filter((p): p is string => p !== null))];
  const active = (list?.memory ?? []).filter((m) => m.status === "active");
  const examples = active.filter((m) => m.kind === "exemplar").length;

  return (
    <section className="panel">
      <h2 className="panel-head">
        Memory ({active.length - examples} notes, {examples} examples)
      </h2>
      <form className="memory-form" onSubmit={submit}>
        <textarea
          aria-label="New note"
          rows={2}
          placeholder="A note to remember (saved as you type it; no model call)"
          value={form.text}
          onChange={(e) => setForm({ ...form, text: e.target.value })}
        />
        <select aria-label="Scope" value={form.scope} onChange={(e) => setForm({ ...form, scope: e.target.value })}>
          <option value="">General</option>
          {project && <option value={project}>project {project}</option>}
        </select>
        <select aria-label="Kind" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
          {KINDS.map((k) => (
            <option key={k}>{k}</option>
          ))}
        </select>
        <input aria-label="Language" placeholder="Language (en, es)" value={form.language}
          onChange={(e) => setForm({ ...form, language: e.target.value })} />
        <input aria-label="English text" placeholder="English text (optional)" value={form.english}
          onChange={(e) => setForm({ ...form, english: e.target.value })} />
        <input aria-label="Aliases" placeholder="Aliases, comma-separated (optional)" value={form.aliases}
          onChange={(e) => setForm({ ...form, aliases: e.target.value })} />
        <button className="primary" type="submit" disabled={submitting}>
          Save note
        </button>
      </form>
      {list?.synthetic && <div className="meta warn">synthetic store (fixtures only): its memory may go to hosted bindings</div>}
      {pins && pins.length > 0 && (
        <div className="pin-usage" aria-label="Pinned characters per scope">
          {pins.map((u) => (
            <div key={u.project ?? ""} className={u.used > u.limit ? "meta warn" : "meta"}>
              {pinUsageText(u)}
            </div>
          ))}
        </div>
      )}
      <StatusLine status={status} />
      {problem && <div className="meta bad">{problem}</div>}
      <div className="row">
        <label className="meta">
          Scope{" "}
          <select aria-label="Show scope" value={scopeFilter} onChange={(e) => setScopeFilter(e.target.value)}>
            <option value="all">all</option>
            <option value="general">General</option>
            {projects.map((p) => (
              <option key={p} value={p}>
                project {p}
              </option>
            ))}
          </select>
        </label>
        <label className="meta">
          Kind{" "}
          <select aria-label="Show kind" value={kindFilter} onChange={(e) => setKindFilter(e.target.value)}>
            <option value="all">all</option>
            <option value="notes">notes</option>
            <option value="examples">examples (from Correct and Mark good)</option>
          </select>
        </label>
        <label className="meta">
          <input type="checkbox" checked={showForgotten} onChange={(e) => setShowForgotten(e.target.checked)} /> Show
          forgotten
        </label>
      </div>
      <ul className="items">
        {items.map((m) => (
          <Item key={`${m.id} ${m.revision}`} item={m} onStatus={setStatus} onChanged={onChanged} onOpenAnswer={onOpenAnswer}
            onPinned={pinChanged} />
        ))}
        {list && !items.length && <li className="meta">Nothing in this view.</li>}
      </ul>
    </section>
  );
}
