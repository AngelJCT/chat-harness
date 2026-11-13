// The interface's state: what is open and what is streaming. Everything shown comes from the API.

import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { flushSync } from "react-dom";
import { NEW_DRAFT, removeDraft } from "./drafts";
import { marked } from "./trace";
import { get, path, post, request, stream, upload } from "./api";
import { Bar, Chips, Composer, ContextMeter, NEXT_DEFAULTS, Sidebar, bindingLabel, newConversationForm, verificationLines,
  webText, type NewConversationForm, type NextOptions, type SidebarHandle } from "./components/Chrome";
import { IS_MAC, Log, type Ended, type Live } from "./components/Log";
import { MaintenancePanel } from "./components/MaintenancePanel";
import { MemoryPanel, StatusLine, type Status } from "./components/MemoryPanel";
import { Minimap, tickState, type Tick } from "./components/Minimap";
import { ModelsPanel } from "./components/ModelsPanel";
import { Palette, type Command } from "./components/Palette";
import { SettingsPanel } from "./components/SettingsPanel";
import { SuggestionsPanel } from "./components/SuggestionsPanel";
import { TurnPanel, type CiteTarget } from "./components/TurnPanel";
import type { Bindings, Conversation, ConversationPage, Diagnostics, HarnessSettings, Maintenance, PendingAttachment, StreamEvent, VerifyResult, WebMode } from "./types";

export const POLL_MS = 5000;
const PANELS_KEY = "chat-harness.panels";
const PROOF_KEY = "chat-harness.proof";
const TAB_KEY = "chat-harness.tab";
const RAIL_KEY = "chat-harness.rail";
const EMPTY_PAGE: ConversationPage = { conversations: [], next_cursor: null };
const DEFAULT_PAGE_SIZE = 50;

/** The inspector's tabs (T17), in order. */
export const TABS = [
  ["turn", "Turn"],
  ["memory", "Memory"],
  ["suggestions", "Suggestions"],
  ["models", "Models"],
  ["maintenance", "Maintenance"],
  ["settings", "Settings"],
] as const;
export type Tab = (typeof TABS)[number][0];

/** A per-viewer layout choice from storage. Storage can be blocked, and then the default holds. */
function saved(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function save(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    // storage blocked: the choice lasts for this page only
  }
}

const tabAtStart = (): Tab => TABS.find(([k]) => k === saved(TAB_KEY))?.[0] ?? "turn";

/** The rail starts as the viewer left it; otherwise collapsed on a phone-sized window. */
function railAtStart(): boolean {
  const choice = saved(RAIL_KEY);
  if (choice !== null) return choice === "collapsed";
  return typeof window.matchMedia === "function" && window.matchMedia("(max-width: 720px)").matches;
}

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

const TITLE = "chat-harness";

/** Show another conversation inside a view transition, where the browser has them and motion is welcome:
 * the thread is swapped under the reader's eye instead of replaced at once. Elsewhere the update just happens. */
function seamless(update: () => void): void {
  const start = (document as Document & { startViewTransition?: (callback: () => void) => unknown }).startViewTransition;
  // A tab in the background draws nothing, so there the update must not wait on a transition.
  if (typeof start !== "function" || document.visibilityState !== "visible"
      || window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches) {
    update();
    return;
  }
  start.call(document, () => flushSync(update));
}

function advance(before: Live, e: StreamEvent): Live {
  // The live margin: stamp what this event begins, by this browser's clock.
  const after = e.event === "text_delta" ? before.text + e.data.text : before.text;
  const live = before.marks ? { ...before, marks: marked(before.marks, e, Date.now(), before.text, after) } : before;
  switch (e.event) {
    case "stage":
      return { ...live, stage: e.data };
    case "turn":
      return { ...live, turn: e.data, text: "", usage: null, end: null, reasoningChars: null, stage: null };
    case "text_delta":
      return { ...live, text: live.text + e.data.text };
    case "usage":
      return { ...live, usage: e.data };
    case "progress":
      return { ...live, reasoningChars: e.data.reasoning_chars };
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
  const [settings, setSettings] = useState<HarnessSettings | null>(null);
  const [binding, setBinding] = useState("");
  const [{ conversations, next_cursor: nextCursor }, setConversationPage] = useState(EMPTY_PAGE);
  const [archivedList, setArchivedList] = useState(false);
  const [listLoading, setListLoading] = useState(false);
  const [listProblem, setListProblem] = useState<string | null>(null);
  const [conversation, setConversation] = useState<Conversation | null>(null);
  const [live, setLive] = useState<Live | null>(null);
  const [ended, setEnded] = useState<Map<string, Ended>>(new Map());
  const [busy, setBusy] = useState(false);
  const [notices, setNotices] = useState<Status[]>([]);
  const [memoryKey, setMemoryKey] = useState(0);
  const [maintenance, setMaintenance] = useState<Maintenance | null>(null);
  const [focused, setFocused] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>(tabAtStart);
  const [panelsOpen, setPanelsOpen] = useState(panelsAtStart);
  const [railCollapsed, setRailCollapsed] = useState(railAtStart);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [proof, setProof] = useState(() => saved(PROOF_KEY) === "on");
  const showProof = (on: boolean) => {
    setProof(on);
    save(PROOF_KEY, on ? "on" : "off");
  };
  const [hover, setHover] = useState<{ seq: number; alias: string } | null>(null);
  const [target, setTarget] = useState<CiteTarget | null>(null);
  const [meter, setMeter] = useState<{ turn: string; diagnostics: Diagnostics | null; problem: boolean } | null>(null);
  const [next, setNext] = useState<NextOptions>(NEXT_DEFAULTS);
  const attempt = useRef<string | null>(null);
  const starting = useRef<Promise<Conversation | null> | null>(null);
  const selected = useRef<string | null>(null);
  const conversationRequest = useRef(0);
  const notesShown = useRef(new Set<string>());
  const lastJobs = useRef<string | undefined>(undefined);
  const listArchived = useRef(false);
  const listRequest = useRef(0);
  const listedCount = useRef(0);
  const sidebar = useRef<SidebarHandle>(null);

  const notify = (text: string, tone: Status["tone"] = "ok") => setNotices((n) => [...n.slice(-4), { text, tone }]);
  const memoryChanged = () => setMemoryKey((k) => k + 1);

  /** The sidebar and palette share this list. Refresh the loaded range after edits, or append one older page. */
  const loadConversations = useCallback(async (cursor?: string) => {
    const version = ++listRequest.current;
    const archived = listArchived.current;
    const limit = !cursor && listedCount.current > DEFAULT_PAGE_SIZE ? listedCount.current : undefined;
    setListLoading(true);
    setListProblem(null);
    const r = await get<ConversationPage>(path.conversations(archived, cursor, limit));
    if (version !== listRequest.current) return;
    setListLoading(false);
    if (!r.ok) {
      setListProblem(r.error.message);
      return;
    }
    listedCount.current = (cursor ? listedCount.current : 0) + r.data.conversations.length;
    setConversationPage((previous) => {
      if (!cursor) return r.data;
      const rows = new Map(previous.conversations.map((c) => [c.id, c]));
      for (const c of r.data.conversations) rows.set(c.id, c);
      return { conversations: [...rows.values()], next_cursor: r.data.next_cursor };
    });
  }, []);

  const showList = (archived: boolean) => {
    if (listArchived.current !== archived) {
      listArchived.current = archived;
      listedCount.current = 0;
      setArchivedList(archived);
      setConversationPage(EMPTY_PAGE);
    }
    loadConversations();
  };

  const loadOlder = nextCursor ? () => void loadConversations(nextCursor) : undefined;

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
    get<HarnessSettings>("/api/settings").then((got) => got.ok && setSettings(got.data));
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
    save(PANELS_KEY, open ? "open" : "closed");
  };

  const chooseTab = (next: Tab) => {
    setTab(next);
    save(TAB_KEY, next);
  };

  /** Opens the inspector on a tab. */
  const showTab = (next: Tab) => {
    chooseTab(next);
    showPanels(true);
  };

  const collapseRail = (collapsed: boolean) => {
    setRailCollapsed(collapsed);
    save(RAIL_KEY, collapsed ? "collapsed" : "expanded");
  };

  /** On a phone-sized window the rail is a drawer: picking from it closes it, without changing the saved choice. */
  const fromRail = () => {
    if (typeof window.matchMedia === "function" && window.matchMedia("(max-width: 720px)").matches) setRailCollapsed(true);
  };

  /** "Load a model": the inspector opens on the Models tab. */
  const openModels = () => showTab("models");

  useEffect(() => {
    loadBindings();
    loadConversations();
    loadMaintenance();
    const timer = setInterval(loadMaintenance, POLL_MS);
    return () => clearInterval(timer);
  }, [loadBindings, loadConversations, loadMaintenance]);

  // The command palette: ⌘K on macOS, Ctrl+K elsewhere.
  useEffect(() => {
    const key = (e: globalThis.KeyboardEvent) => {
      if ((IS_MAC ? e.metaKey : e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((o) => !o);
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);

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
    if (version === conversationRequest.current && selected.current === id) {
      if (refresh) setConversation(r.data);
      else seamless(() => {
        setConversation(r.data);
        setFocused(r.data.turns.at(-1)?.id ?? null); // a conversation opens on its last turn
      });
    } else if (!refresh) return null;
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
        setFocused(null);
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
    const sentAt = Date.now();
    let current: Live = { conversationId, userText, turn: null, text: "", usage: null, end: null, errors: [],
      sentAt, marks: [{ kind: "preparing", at: sentAt }] };
    setLive(current);
    let retryWithGrant: string | null = null;
    try {
      const result = await stream(url, body, (e) => {
        if (e.event === "turn") {
          attempt.current = e.data.attempt_id;
          if (selected.current === conversationId) setFocused(e.data.turn_id);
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
      // The answer ended while this tab was in the background: say so in its title until the tab is looked at.
      if (end && document.hidden) {
        document.title = `${end.kind === "completed" ? "● Answer ready" : `● Answer ${end.kind}`} · ${TITLE}`;
      }
      if (end && current.turn) {
        const id = current.turn.turn_id;
        setEnded((m) => new Map(m).set(id, { kind: end.kind, summary: end.data.summary, warnings: end.data.warnings }));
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

  useEffect(() => {
    const seen = () => {
      if (!document.hidden) document.title = TITLE;
    };
    document.addEventListener("visibilitychange", seen);
    return () => document.removeEventListener("visibilitychange", seen);
  }, []);

  /** T27: read a file for the next message. A conversation is started first when none is open. */
  const attach = async (file: File, others = 0) => {
    if (others > 0) notify(`one file goes with a message: ${file.name} was taken, ${others} other${others === 1 ? " was" : "s were"} left out`, "warn");
    const target = starting.current ? await starting.current : (conversation ?? (await startNew()));
    if (!target) return;
    const r = await upload<{ attachment: PendingAttachment }>(path.attachment(target.id), file);
    if (!r.ok) {
      notify(`not attached: ${r.error.message}`, "bad");
      return;
    }
    setConversation((c) => (c && c.id === target.id ? { ...c, attachment: r.data.attachment } : c));
  };

  const detach = async () => {
    if (!conversation) return;
    const id = conversation.id;
    const r = await request<{ attachment: null }>("DELETE", path.attachment(id));
    if (!r.ok) notify(r.error.message, "bad");
    else setConversation((c) => (c && c.id === id ? { ...c, attachment: null } : c));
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

  /** An exemplar's source answer: its conversation, scrolled to the turn, which takes the focus. */
  const openAnswer = async (conversationId: string, messageId: string) => {
    const opened = await open(conversationId);
    if (!opened) return;
    const turn = opened.turns.find((t) => t.answer_message_id === messageId);
    if (turn) setFocused(turn.id);
    requestAnimationFrame(() => document.getElementById(`answer-${messageId}`)?.scrollIntoView?.({ block: "center" }));
  };

  /** Deleting the open conversation returns to the empty view (T16). */
  const deleted = (ids: string[]) => {
    ids.forEach(removeDraft); // an unsent message for a deleted conversation is its text too
    if (selected.current !== null && ids.includes(selected.current)) {
      selected.current = null;
      conversationRequest.current++;
      setConversation(null);
      setLive((l) => (l && ids.includes(l.conversationId) ? null : l));
      setFocused(null);
    }
    loadConversations();
    memoryChanged();
  };

  // The thread's turns in order, with a streamed turn the store does not list yet (focus, ↑/↓ and the minimap).
  const visibleLive = live?.conversationId === conversation?.id ? live : null;
  const liveTurn = visibleLive?.turn ?? null;
  const unlisted = liveTurn && !conversation?.turns.some((t) => t.id === liveTurn.turn_id) ? liveTurn : null;
  const turnIds = [...(conversation?.turns.map((t) => t.id) ?? []), ...(unlisted ? [unlisted.turn_id] : [])];

  const scrollToTurn = (id: string, block: ScrollLogicalPosition = "nearest") =>
    requestAnimationFrame(() => document.querySelector(`[data-turn-id="${id}"]`)?.scrollIntoView?.({ block }));

  /** "Sources (n)" and "Details": the turn takes the focus and the inspector opens on the Turn tab. */
  const openTurn = (id: string) => {
    setFocused(id);
    showTab("turn");
  };

  const step = (delta: 1 | -1) => {
    if (!turnIds.length) return;
    const at = focused ? turnIds.indexOf(focused) : -1;
    const to = turnIds[at < 0 ? turnIds.length - 1 : Math.max(0, Math.min(turnIds.length - 1, at + delta))];
    setFocused(to);
    scrollToTurn(to);
  };

  const jump = (id: string) => {
    setFocused(id);
    scrollToTurn(id, "start");
  };

  /** A citation: its turn takes the focus, and the Turn tab opens at the cited source. */
  const cite = ({ seq, alias }: { seq: number; alias: string }) => {
    const stored = conversation?.turns.find((t) => t.seq === seq)?.id;
    const id = stored ?? (unlisted && seq === (conversation?.turns.length ?? 0) + 1 ? unlisted.turn_id : null);
    if (!id) return;
    setFocused(id);
    setTarget((t) => ({ seq, alias, n: (t?.n ?? 0) + 1 }));
    showTab("turn");
  };

  // The context meter reads the last stored turn's diagnostics as stored. Before the first turn there is nothing to read.
  const lastTurn = conversation?.turns.at(-1)?.id ?? null;
  useEffect(() => {
    if (!lastTurn) return;
    let current = true;
    get<Diagnostics>(path.diagnostics(lastTurn)).then((r) => {
      if (current) setMeter({ turn: lastTurn, diagnostics: r.ok ? r.data : null, problem: !r.ok });
    });
    return () => {
      current = false;
    };
  }, [lastTurn, memoryKey]);

  /** The palette's commands: each runs the same function as its button. */
  const commands = (): Command[] => {
    const out: Command[] = [
      { id: "new", group: "Conversation", label: "New conversation", run: () => void startNew() },
      { id: "settings", group: "App", label: "Settings for this run", run: () => showTab("settings") },
      { id: "proof", group: "App", label: proof ? "Proof view: turn off" : "Proof view: turn on", run: () => showProof(!proof) },
      { id: "list", group: "Conversation list", label: archivedList ? "Show active conversations" : "Show archived conversations",
        stayOpen: true, run: () => sidebar.current?.showList(!archivedList) },
    ];
    for (const c of conversations) {
      out.push({ id: `open ${c.id}`, group: "Open", label: c.title ?? "(untitled)", run: () => void open(c.id) });
    }
    if (conversation) {
      const here = { id: conversation.id, title: conversation.title ?? "(untitled)" };
      const isArchived = Boolean(conversation.archived_at);
      for (const [mode, name] of [["off", "Off"], ["auto", "Auto"], ["on", "On"]] as const) {
        if (mode !== conversation.web_mode) out.push({ id: `web ${mode}`, group: "Web", label: name, run: () => void setWeb(mode) });
      }
      out.push({ id: "memory", group: "Remember across chats", label: conversation.memory_enabled ? "Turn off" : "Turn on",
        run: () => void setMemory(!conversation.memory_enabled) });
      out.push({ id: "archive", group: "This conversation", label: isArchived ? "Unarchive" : "Archive",
        run: () => sidebar.current?.archive([here], !isArchived) });
      out.push({ id: "export", group: "This conversation", label: "Export as Markdown",
        run: () => window.location.assign(path.export(conversation.id)) });
      out.push({ id: "delete", group: "This conversation", label: "Delete…", run: () => sidebar.current?.askDelete([here]) });
    }
    if (!busy) {
      for (const x of bindings?.bindings ?? []) {
        if (x.ready && x.name !== binding) {
          out.push({ id: `model ${x.name}`, group: "Model", label: bindingLabel(x), run: () => setBinding(x.name) });
        }
      }
    }
    for (const [k, name] of TABS) out.push({ id: `tab ${k}`, group: "Show", label: name, run: () => showTab(k) });
    out.push({ id: "rail", group: "Layout", label: railCollapsed ? "Expand conversation list" : "Collapse conversation list",
      run: () => collapseRail(!railCollapsed) });
    return out;
  };

  const tabKeys = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    e.preventDefault();
    const at = TABS.findIndex(([k]) => k === tab);
    const to = TABS[(at + (e.key === "ArrowRight" ? 1 : TABS.length - 1)) % TABS.length][0];
    chooseTab(to);
    document.getElementById(`tab-${to}`)?.focus();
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
  const ticks: Tick[] = [
    ...(conversation?.turns ?? []).map((t) => ({
      id: t.id, seq: t.seq, state: busy && liveTurn?.turn_id === t.id ? ("streaming" as const) : tickState(t),
    })),
    ...(unlisted
      ? [{ id: unlisted.turn_id, seq: (conversation?.turns.length ?? 0) + 1, state: busy ? ("streaming" as const) : ("unanswered" as const) }]
      : []),
  ];
  const list = bindings?.bindings ?? [];

  return (
    <div className="app" data-panels={panelsOpen ? "open" : "closed"} data-rail={railCollapsed ? "collapsed" : "expanded"}>
      <Sidebar ref={sidebar} conversations={conversations} current={conversation?.id ?? null} archived={archivedList}
        onArchived={showList} onLoadOlder={loadOlder} listLoading={listLoading} listProblem={listProblem}
        options={next} onOptions={setNext}
        onOpen={(id) => {
          fromRail();
          open(id);
        }}
        onCreate={() => {
          fromRail();
          startNew();
        }}
        onChanged={() => {
          loadConversations();
          if (selected.current) open(selected.current, true);
        }}
        onDeleted={deleted} notify={notify} collapsed={railCollapsed} onCollapsed={collapseRail}
        onSearch={() => setPaletteOpen(true)} />
      <main>
        <Bar bindings={list} binding={binding} busy={busy} conversation={conversation} panelsOpen={panelsOpen}
          onPanels={() => showPanels(!panelsOpen)} onPalette={() => setPaletteOpen(true)} notices={noticeList}
          proof={proof} onProof={() => showProof(!proof)} />
        <div className="thread">
          <Log conversation={conversation} live={visibleLive} ended={ended} streaming={busy} focused={focused}
            onFocusTurn={setFocused} onOpenTurn={openTurn} onStep={step} onCite={cite} onCiteHover={setHover}
            onFeedback={feedbackSaved} proof={proof} />
          <Minimap ticks={ticks} focused={focused} onJump={jump} />
        </div>
        <Composer busy={busy} onSend={send} onStop={stop} onRetry={retry} onReset={reset}
          attachment={conversation?.attachment ?? null} onAttach={attach} onDetach={detach}
          draft={conversation?.id ?? NEW_DRAFT}
          chips={<Chips bindings={list} binding={binding} busy={busy} conversation={conversation} onBinding={setBinding}
            onMemory={setMemory} onWeb={setWeb} onVerify={verify} onLoadModel={openModels} settings={settings}
            next={next} onNext={setNext} />}
          meter={lastTurn && meter?.turn === lastTurn
            ? <ContextMeter diagnostics={meter.diagnostics} problem={meter.problem} />
            : null} />
      </main>
      <div className="scrim" aria-hidden="true" onClick={() => showPanels(false)} />
      <aside className="inspector" aria-label="Panels" onKeyDown={(e) => e.key === "Escape" && showPanels(false)}>
        <header>
          <div className="tabs" role="tablist" aria-label="Panel tabs" onKeyDown={tabKeys}>
            {TABS.map(([k, name]) => (
              <button key={k} type="button" role="tab" id={`tab-${k}`} aria-selected={tab === k} aria-controls={`tabpanel-${k}`}
                tabIndex={tab === k ? 0 : -1} onClick={() => chooseTab(k)}>
                {name}
              </button>
            ))}
          </div>
          <button type="button" className="icon" aria-label="Close panels" onClick={() => showPanels(false)}>
            ×
          </button>
        </header>
        <div className="panels">
          <div role="tabpanel" id="tabpanel-turn" aria-labelledby="tab-turn" hidden={tab !== "turn"}>
            {panelsOpen && tab === "turn" && ( // read only while it is shown
              <TurnPanel conversation={conversation} focused={focused} live={visibleLive} ended={ended} bindings={list}
                reloadKey={memoryKey} hover={hover} target={target} />
            )}
          </div>
          <div role="tabpanel" id="tabpanel-memory" aria-labelledby="tab-memory" hidden={tab !== "memory"}>
            <MemoryPanel project={conversation?.project ?? null} conversationId={conversation?.id ?? null}
              reloadKey={memoryKey} onChanged={memoryChanged} onOpenAnswer={openAnswer} />
          </div>
          <div role="tabpanel" id="tabpanel-suggestions" aria-labelledby="tab-suggestions" hidden={tab !== "suggestions"}>
            <SuggestionsPanel conversationId={conversation?.id ?? null}
              extractionConfigured={maintenance?.extraction.configured ?? false} reloadKey={memoryKey}
              onChanged={() => { memoryChanged(); loadMaintenance(); }} />
          </div>
          <div role="tabpanel" id="tabpanel-models" aria-labelledby="tab-models" hidden={tab !== "models"}>
            <ModelsPanel busy={busy} reloadKey={memoryKey} onBusy={setBusy} onLoaded={loadBindings} notify={notify} />
          </div>
          <div role="tabpanel" id="tabpanel-maintenance" aria-labelledby="tab-maintenance" hidden={tab !== "maintenance"}>
            <MaintenancePanel status={maintenance} onChanged={loadMaintenance} />
          </div>
          <div role="tabpanel" id="tabpanel-settings" aria-labelledby="tab-settings" hidden={tab !== "settings"}>
            <SettingsPanel settings={settings} busy={busy} onChanged={setSettings} />
          </div>
        </div>
      </aside>
      {paletteOpen && <Palette commands={commands()} onClose={() => setPaletteOpen(false)} problem={listProblem}
        loadOlder={loadOlder && { id: "older", group: "Conversation list",
          label: listLoading ? "Loading conversations…" : "Load older conversations",
          stayOpen: true, disabled: listLoading, run: loadOlder }} />}
    </div>
  );
}
