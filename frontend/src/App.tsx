// The interface's state: what is open and what is streaming. Everything shown comes from the API.

import { useCallback, useEffect, useRef, useState } from "react";
import { get, path, post, request, stream } from "./api";
import { Bar, Composer, NEXT_DEFAULTS, Sidebar, newConversationForm, verificationLines, webText, type NewConversationForm,
  type NextOptions } from "./components/Chrome";
import { DiagnosticsPanel } from "./components/DiagnosticsPanel";
import { Log, type Ended, type Live } from "./components/Log";
import { MaintenancePanel } from "./components/MaintenancePanel";
import { MemoryPanel, StatusLine, type Status } from "./components/MemoryPanel";
import { ModelsPanel } from "./components/ModelsPanel";
import { SuggestionsPanel } from "./components/SuggestionsPanel";
import type { Bindings, Conversation, ConversationSummary, Diagnostics, Maintenance, StreamEvent, VerifyResult, WebMode } from "./types";

export const POLL_MS = 5000;
const PANELS_KEY = "chat-harness.panels";

/** Whether the panel column starts open: the viewer's last choice, else open on a wide window. */
function panelsAtStart(): boolean {
  try {
    const saved = localStorage.getItem(PANELS_KEY);
    if (saved !== null) return saved === "open";
  } catch {
    // storage blocked: fall through to the window width
  }
  return typeof window.matchMedia !== "function" || window.matchMedia("(min-width: 1100px)").matches;
}

function advance(live: Live, e: StreamEvent): Live {
  switch (e.event) {
    case "turn":
      return { ...live, turn: e.data, text: "", usage: null, end: null };
    case "text_delta":
      return { ...live, text: live.text + e.data.text };
    case "usage":
      return { ...live, usage: e.data };
    case "completed":
    case "failed":
    case "cancelled":
      return { ...live, end: { kind: e.event, data: e.data } };
    case "error":
      return { ...live, errors: [...live.errors, e.data.message] };
    default:
      return live;
  }
}

export function App() {
  const [bindings, setBindings] = useState<Bindings | null>(null);
  const [binding, setBinding] = useState("");
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [conversation, setConversation] = useState<Conversation | null>(null);
  const [live, setLive] = useState<Live | null>(null);
  const [ended, setEnded] = useState<Map<string, Ended>>(new Map());
  const [busy, setBusy] = useState(false);
  const [notices, setNotices] = useState<Status[]>([]);
  const [memoryKey, setMemoryKey] = useState(0);
  const [maintenance, setMaintenance] = useState<Maintenance | null>(null);
  const [diagnosticsTurn, setDiagnosticsTurn] = useState<string | null>(null);
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(false);
  const [panelsOpen, setPanelsOpen] = useState(panelsAtStart);
  const [modelsOpen, setModelsOpen] = useState(false);
  const [next, setNext] = useState<NextOptions>(NEXT_DEFAULTS);
  const attempt = useRef<string | null>(null);
  const starting = useRef<Promise<Conversation | null> | null>(null);
  const selected = useRef<string | null>(null);
  const conversationRequest = useRef(0);
  const notesShown = useRef(new Set<string>());
  const lastJobs = useRef<string | undefined>(undefined);

  const notify = (text: string, tone: Status["tone"] = "ok") => setNotices((n) => [...n.slice(-4), { text, tone }]);
  const memoryChanged = () => setMemoryKey((k) => k + 1);

  const loadConversations = useCallback(async () => {
    const r = await get<{ conversations: ConversationSummary[] }>("/api/conversations");
    if (r.ok) setConversations(r.data.conversations);
  }, []);

  const loadMaintenance = useCallback(async () => {
    const r = await get<Maintenance>("/api/maintenance");
    if (!r.ok) return;
    setMaintenance(r.data);
    const jobs = `${r.data.last_committed?.id} ${r.data.extraction.last_committed?.id}`;
    if (lastJobs.current !== undefined && jobs !== lastJobs.current) setMemoryKey((k) => k + 1); // results arrived
    lastJobs.current = jobs;
  }, []);

  /** The bindings as the server sees them now; a detecting binding's loaded model is read again (T13a). */
  const loadBindings = useCallback(async (pick?: string) => {
    const r = await get<Bindings>("/api/bindings");
    if (!r.ok) return;
    setBindings(r.data);
    setBinding((chosen) => {
      if (pick && r.data.bindings.some((b) => b.name === pick && b.ready)) return pick; // a model was just loaded for it
      if (chosen && r.data.bindings.some((b) => b.name === chosen)) return chosen;
      const ready = r.data.bindings.filter((b) => b.ready);
      return (ready.find((b) => b.name === r.data.default) ?? ready[0] ?? r.data.bindings[0])?.name ?? "";
    });
  }, []);

  const showPanels = (open: boolean) => {
    setPanelsOpen(open);
    try {
      localStorage.setItem(PANELS_KEY, open ? "open" : "closed");
    } catch {
      // storage blocked: the choice lasts for this page only
    }
  };

  /** "Load a model": the panel column opens on the Models panel. */
  const openModels = () => {
    showPanels(true);
    setModelsOpen(true);
    requestAnimationFrame(() => document.getElementById("models-panel")?.scrollIntoView?.({ block: "start" }));
  };

  useEffect(() => {
    loadBindings();
    loadConversations();
    loadMaintenance();
    const timer = setInterval(loadMaintenance, POLL_MS);
    return () => clearInterval(timer);
  }, [loadBindings, loadConversations, loadMaintenance]);

  /** Only the latest request for the selected chat can change the visible conversation. */
  const open = async (id: string, refresh = false): Promise<Conversation | null> => {
    if (!refresh) {
      selected.current = id;
      setLive((l) => l?.end || l?.interrupted ? null : l);
    }
    const version = selected.current === id ? ++conversationRequest.current : null;
    const r = await get<Conversation>(path.conversation(id));
    if (!r.ok) {
      if (selected.current === id) notify(r.error.message, "bad");
      return null;
    }
    if (version === conversationRequest.current && selected.current === id) setConversation(r.data);
    else if (!refresh) return null;
    return r.data;
  };

  const create = (form: Partial<NewConversationForm>): Promise<Conversation | null> => {
    const version = ++conversationRequest.current;
    const previous = selected.current;
    selected.current = null;
    const started = (async () => {
      const r = await post<Conversation>("/api/conversations", form);
      if (!r.ok) {
        if (version === conversationRequest.current) selected.current = previous;
        notify(r.error.message, "bad");
        return null;
      }
      if (version === conversationRequest.current) {
        selected.current = r.data.id;
        setLive((l) => l?.end || l?.interrupted ? null : l);
        setConversation(r.data);
      }
      return r.data;
    })();
    starting.current = started;
    started.then(async () => {
      if (starting.current === started) starting.current = null;
      await loadConversations();
      memoryChanged();
    });
    return started;
  };

  const run = async (url: string, body: unknown, userText: string, conversationId: string): Promise<void> => {
    setBusy(true);
    let current: Live = { conversationId, userText, turn: null, text: "", usage: null, end: null, errors: [] };
    setLive(current);
    let retryWithGrant: string | null = null;
    try {
      const result = await stream(url, body, (e) => {
        if (e.event === "turn") {
          attempt.current = e.data.attempt_id;
          if (!notesShown.current.has(e.data.binding)) {
            notesShown.current.add(e.data.binding); // a binding's startup notes, once per page
            for (const note of e.data.notes ?? []) notify(note, note.startsWith("warning") ? "warn" : "ok");
          }
        }
        current = advance(current, e);
        setLive(current);
      });
      if (!result.ok) {
        if (result.error.code === "destination_not_granted" && result.error.host) retryWithGrant = result.error.host;
        else {
          const interrupted = result.error.code === "stream_interrupted";
          current = { ...current, interrupted, errors: [...current.errors,
            interrupted ? result.error.message : `not sent: ${result.error.message}`] };
          setLive(current);
        }
      }
      if (retryWithGrant) {
        const host = retryWithGrant;
        const ok = window.confirm(`This conversation has turns that were not sent to ${host}.\n\nSend its history to ${host}?`);
        if (!ok) {
          setLive({ ...current, errors: [`not sent: ${host} is not granted for this conversation`] });
          return;
        }
        const granted = await post(path.grants(conversationId), { host });
        if (!granted.ok) {
          setLive({ ...current, errors: [`not sent: ${granted.error.message}`] });
          return;
        }
        return await run(url, body, userText, conversationId);
      }
      const end = current.end;
      if (end && current.turn) {
        const id = current.turn.turn_id;
        setEnded((m) => new Map(m).set(id, { kind: end.kind, summary: end.data.summary, warnings: end.data.warnings }));
        if (selected.current === conversationId) setDiagnosticsTurn(id);
      }
      if (current.interrupted && current.turn) {
        const diagnostics = await get<Diagnostics>(path.diagnostics(current.turn.turn_id));
        if (diagnostics.ok) {
          const attemptId = current.turn.attempt_id;
          current = { ...current, storedStatus: diagnostics.data.attempts.find((a) => a.id === attemptId)?.status };
        }
        setLive(current);
      }
      const saved = await open(conversationId, true);
      if (current.storedStatus === "completed" && saved?.turns.some((t) =>
        t.id === current.turn?.turn_id && t.answer_text !== null)) setLive(null);
      await Promise.all([loadConversations(), loadBindings()]);
      memoryChanged();
    } finally {
      attempt.current = null;
      setBusy(false);
    }
  };

  /** Verify counting (T13a): the result is shown from the record the server stored, never before. */
  const verify = async () => {
    setBusy(true);
    try {
      const r = await post<VerifyResult>(path.verifyCounting(binding));
      if (!r.ok) {
        notify(`Verify counting: ${r.error.message}`, "bad");
        return;
      }
      const tone = r.data.verification.outcome === "exact" ? "ok" : "warn";
      verificationLines(r.data.verification).forEach((l) => notify(l, tone));
    } finally {
      setBusy(false);
      await loadBindings();
    }
  };

  /** New conversation, or a first Send from the empty view: both take the sidebar's options once, then reset them. */
  const startNew = (): Promise<Conversation | null> => {
    const form = newConversationForm(next);
    setNext(NEXT_DEFAULTS);
    return create(form);
  };

  const send = async (text: string) => {
    // A message typed while a start is in flight belongs to the new conversation, not the one still on screen.
    const target = starting.current ? await starting.current : (conversation ?? (await startNew()));
    if (!target) return;
    await run(path.messages(target.id), { text, binding }, text, target.id);
  };

  const retry = async () => {
    if (!conversation) return;
    const last = conversation.turns[conversation.turns.length - 1];
    if (!last) return;
    await run(path.retry(conversation.id), {}, last.user_text, conversation.id);
  };

  const stop = () => {
    if (attempt.current) post(path.cancel(attempt.current));
  };

  const reset = async () => {
    const r = await post<{ lines: string[] }>(path.resetCache(binding));
    if (!r.ok) notify(r.error.message, "bad");
    else r.data.lines.forEach((l) => notify(l));
  };

  const setMemory = async (enabled: boolean) => {
    if (!conversation) return;
    const r = await request<Conversation>("PATCH", path.conversation(conversation.id), { memory_enabled: enabled });
    if (!r.ok) {
      notify(r.error.message, "bad");
      return;
    }
    if (selected.current === r.data.id) setConversation(r.data);
    notify(
      enabled
        ? "Remember across chats is on for this conversation"
        : "Remember across chats is off for this conversation: it retrieves no memory and saves none; its own history " +
            "is still kept, and its pending suggested notes are withdrawn",
    );
    (r.data.lines ?? []).forEach((l) => notify(l));
    await loadConversations();
    memoryChanged();
  };

  const setWeb = async (mode: WebMode) => {
    if (!conversation) return;
    const r = await request<Conversation>("PATCH", path.conversation(conversation.id), { web_mode: mode });
    if (!r.ok) {
      notify(r.error.message, "bad");
      return;
    }
    if (selected.current === r.data.id) setConversation(r.data);
    notify(webText(mode));
  };

  /** After Correct or Mark good: the turn's feedback and the memory list come from the server again. */
  const feedbackSaved = async () => {
    if (conversation) await open(conversation.id, true);
    memoryChanged();
  };

  /** An exemplar's source answer: its conversation, scrolled to the turn. */
  const openAnswer = async (conversationId: string, messageId: string) => {
    if (!(await open(conversationId))) return;
    requestAnimationFrame(() => document.getElementById(`answer-${messageId}`)?.scrollIntoView?.({ block: "center" }));
  };

  const showDiagnostics = (turnId: string) => {
    setDiagnosticsTurn(turnId);
    setDiagnosticsOpen(true);
    showPanels(true);
  };

  // Notices wait, folded, in the bar; the summary takes the colour of the worst one.
  const worst = notices.some((n) => n.tone === "bad") ? "bad" : notices.some((n) => n.tone === "warn") ? "warn" : "";
  const noticeList = notices.length > 0 && (
    <details className="notices">
      <summary className={worst}>Notices ({notices.length})</summary>
      <div className="notices-list">
        {notices.map((n, i) => (
          <StatusLine key={i} status={n} />
        ))}
        <button type="button" className="link clear" onClick={() => setNotices([])}>
          Clear
        </button>
      </div>
    </details>
  );
  const visibleLive = live?.conversationId === conversation?.id ? live : null;

  return (
    <div className="app" data-panels={panelsOpen ? "open" : "closed"}>
      <Sidebar conversations={conversations} current={conversation?.id ?? null} options={next}
        onOptions={setNext} onOpen={(id) => open(id)} onCreate={startNew} />
      <main>
        <Bar bindings={bindings?.bindings ?? []} binding={binding} busy={busy} conversation={conversation}
          onBinding={setBinding} onMemory={setMemory} onWeb={setWeb} onVerify={verify} onLoadModel={openModels}
          panelsOpen={panelsOpen} onPanels={() => showPanels(!panelsOpen)} notices={noticeList} />
        <Log conversation={conversation} live={visibleLive} ended={ended} streaming={busy} onDiagnostics={showDiagnostics}
          onFeedback={feedbackSaved} />
        <Composer busy={busy} onSend={send} onStop={stop} onRetry={retry} onReset={reset} />
      </main>
      <div className="scrim" aria-hidden="true" onClick={() => showPanels(false)} />
      <aside className="inspector" aria-label="Panels" onKeyDown={(e) => e.key === "Escape" && showPanels(false)}>
        <header>
          <span>Panels</span>
          <button type="button" className="icon" aria-label="Close panels" onClick={() => showPanels(false)}>
            ×
          </button>
        </header>
        <div className="panels">
          <ModelsPanel busy={busy} reloadKey={memoryKey} onBusy={setBusy} onLoaded={loadBindings} notify={notify}
            open={modelsOpen} onToggle={setModelsOpen} />
          <MemoryPanel project={conversation?.project ?? null} conversationId={conversation?.id ?? null}
            reloadKey={memoryKey} onChanged={memoryChanged} onOpenAnswer={openAnswer} />
          <SuggestionsPanel conversationId={conversation?.id ?? null}
            extractionConfigured={maintenance?.extraction.configured ?? false} reloadKey={memoryKey}
            onChanged={() => { memoryChanged(); loadMaintenance(); }} />
          <MaintenancePanel status={maintenance} onChanged={loadMaintenance} />
          <DiagnosticsPanel turnId={diagnosticsTurn} bindings={bindings?.bindings ?? []} liveTurn={visibleLive?.turn ?? null}
            liveUsage={visibleLive?.usage ?? null} open={diagnosticsOpen} onToggle={setDiagnosticsOpen} reloadKey={memoryKey} />
        </div>
      </aside>
    </div>
  );
}
