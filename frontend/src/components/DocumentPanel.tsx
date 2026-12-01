import { useEffect, useRef, useState } from "react";
import { get, post, request, stream } from "../api";
import type { DocumentAction, DocumentJob } from "../types";
import { Answer } from "./Answer";
import { SaveAnswer, usePrintTarget } from "./SaveAnswer";

export function NewDocument({ binding, onOpen, onClose }: {
  binding: string; onOpen: (id: string) => void; onClose: () => void;
}) {
  const [task, setTask] = useState("");
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const active = useRef(true);
  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);
  return <form aria-label="New document" className="document-sheet" onSubmit={async e => {
    e.preventDefault();
    if (busy || !task.trim()) return;
    setBusy(true);
    const response = await post<DocumentJob>("/api/documents", { task, binding });
    if (!active.current) return; // closing the form must not open the job and start its outline later
    setBusy(false);
    if (response.ok) onOpen(response.data.id);
    else setProblem(response.error.message);
  }}>
    <h2>New document</h2>
    <label>Document brief<textarea autoFocus rows={5} value={task} onChange={e => setTask(e.target.value)} /></label>
    <button className="primary" disabled={busy || !task.trim()}>Create outline</button>
    <button type="button" onClick={() => { active.current = false; onClose(); }}>Cancel</button>
    {problem && <p role="alert">{problem}</p>}
  </form>;
}

export function DocumentPanel({ initial, begin, onStarted }: {
  initial: DocumentJob; begin: boolean; onStarted: () => void;
}) {
  const [doc, setDoc] = useState(initial);
  const [draft, setDraft] = useState(initial.draft);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const [live, setLive] = useState("");
  const active = useRef<AbortController | null>(null);
  const mounted = useRef(true);
  const [printing, print] = usePrintTarget(doc.state === "complete" ? doc.id : null);
  const url = "/api/documents/" + encodeURIComponent(doc.id);

  function show(next: DocumentJob) {
    setDoc(next);
    setDraft(next.draft);
  }

  async function refresh() {
    const result = await get<DocumentJob>(url);
    if (mounted.current && result.ok) show(result.data);
    return result;
  }

  async function write(start: DocumentJob, first: DocumentAction) {
    if (active.current) return;
    const abort = new AbortController();
    active.current = abort;
    setBusy(true);
    setProblem("");
    let next = start;
    let action = first;
    try {
      while (!abort.signal.aborted) {
        setLive(action === "continue" ? next.pending ?? "" : "");
        const result = await stream(url + "/step", { revision: next.revision, action }, event => {
          if (!abort.signal.aborted && event.event === "text_delta") setLive(t => t + event.data.text);
        }, abort.signal);
        if (abort.signal.aborted || !mounted.current) break;
        const saved = await refresh();
        if (!result.ok || !saved.ok) {
          setProblem(!result.ok ? result.error.message : !saved.ok ? saved.error.message : "");
          break;
        }
        next = saved.data;
        if (next.state !== "writing" || !next.actions.includes("resume")) break;
        action = "resume";
      }
    } finally {
      active.current = null;
      if (mounted.current) {
        if (abort.signal.aborted) await refresh();
        setBusy(false);
        setLive("");
      }
    }
  }

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; active.current?.abort(); };
  }, []);

  useEffect(() => {
    if (!begin || active.current) return;
    const timer = window.setTimeout(() => {
      onStarted();
      void write(initial, "resume");
    }, 0);
    return () => window.clearTimeout(timer);
  }, [begin]);

  useEffect(() => {
    if (!busy && initial.revision >= doc.revision) {
      setDoc(initial);
      if (initial.revision > doc.revision) setDraft(initial.draft);
    }
  }, [initial]);

  useEffect(() => {
    if (busy || !doc.running) return;
    const timer = window.setTimeout(() => { void refresh(); }, 1000);
    return () => window.clearTimeout(timer);
  }, [busy, doc]);

  async function edit(approve: boolean) {
    const intent = new AbortController();
    active.current = intent;
    setBusy(true);
    const result = await request<DocumentJob>("PUT", url + "/outline", { revision: doc.revision, draft, approve });
    active.current = null;
    if (!mounted.current) return;
    setBusy(false);
    if (!result.ok) { setProblem(result.error.message); return; }
    show(result.data);
    setProblem("");
    if (approve && !intent.signal.aborted && result.data.actions.includes("resume")) await write(result.data, "resume");
  }

  return <div className="log document-sheet" aria-label="Document">
    <header><h2>{doc.state === "complete" ? "Completed document" : "Document draft"}</h2>
      <p>{doc.task}</p><small>{doc.used} of {doc.ceiling} attempts used</small></header>
    {doc.state === "outline" && <div>
      <label>Outline <small>One title | purpose per line</small>
        <textarea rows={6} value={draft} disabled={busy || doc.running} onChange={e => setDraft(e.target.value)} /></label>
      <button disabled={busy || doc.running || !doc.used} onClick={() => edit(false)}>Save outline</button>
      <button className="primary" disabled={busy || doc.running || !doc.used} onClick={() => edit(true)}>Approve and write</button>
    </div>}
    {doc.state === "writing" && <ol>{doc.sections.map(s =>
      <li key={s.position}>{s.title} · {s.body !== null ? "Written" : s.position === doc.position ? "Current" : "Pending"}</li>)}</ol>}
    {doc.markdown && <article className={printing ? "turn print-target" : "turn"}><Answer text={doc.markdown} /></article>}
    {doc.state === "complete" && <SaveAnswer answerId={doc.id} text={doc.markdown} onPrint={print}
      exportUrl={url + "/export/" + doc.revision} filename={`document-${doc.id}-r${doc.revision}`} />}
    {doc.state !== "complete" && <div>
      {doc.blocked && <p>{doc.blocked}</p>}
      {doc.last_outcome && <p>Last attempt · {doc.last_outcome}</p>}
      {doc.problem && <p role="status">{doc.problem}</p>}
      {doc.state === "writing" && doc.pending && <details open><summary>Unaccepted section</summary><Answer text={doc.pending} /></details>}
      {live && <Answer text={live} />}
      {!busy && doc.actions.map(a => <button key={a} type="button" onClick={() => write(doc, a)}>
        {{ resume: "Resume", retry: "Retry", continue: "Continue" }[a]}</button>)}
      {busy && <button type="button" onClick={() => active.current?.abort()}>Stop writing</button>}
      {!busy && <button type="button" onClick={() => { void refresh(); }}>Refresh</button>}
    </div>}
    {problem && <p role="alert">{problem}</p>}
  </div>;
}
