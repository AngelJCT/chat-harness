// The interface's state: what is open and what is streaming. Everything shown comes from the API.

import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent as ReactPointerEvent } from "react";
import { flushSync } from "react-dom";
import { get, path, post, request, stream, upload } from "./api";
import { Bar, Chips, Composer, ContextMeter, NEXT_DEFAULTS, Sidebar, StatusFloor, bindingLabel, newConversationForm,
  verificationLines, webText, type DockGauge, type NewConversationForm, type NextOptions,
  type SidebarHandle } from "./components/Chrome";
import { CitationThread, type ThreadAnchor } from "./components/CitationThread";
import { IconClose } from "./components/Icons";
import { IS_MAC, Log, forgetPassages, type CiteHover, type Ended, type Live } from "./components/Log";
import { MemoryPanel, StatusLine, type Status } from "./components/MemoryPanel";
import { Minimap, tickState, type Tick } from "./components/Minimap";
import { Palette, type Command } from "./components/Palette";
import { DocumentPanel, NewDocument } from "./components/DocumentPanel";
import { RUNTIME_TABS, RuntimeSheet, type RuntimeTab } from "./components/RuntimeSheet";
import { SuggestionsPanel } from "./components/SuggestionsPanel";
import { Tabs } from "./components/Tabs";
import { TurnPanel, type CiteTarget } from "./components/TurnPanel";
import { WorkspacePanel } from "./components/WorkspacePanel";
import { activeFileUrl, fileFromBlockUrl, fileRestoreUrl } from "./combinedFiles";
import { NEW_DRAFT, readDraft, removeDraft, writeDraft } from "./drafts";
import { EDITION_LABELS, THEME_LABELS, applyEdition, applyTheme, nextEdition, nextTheme, readEdition, readTheme,
  writeEdition, writeTheme, type Edition, type Theme } from "./theme";
import { marked, watched } from "./trace";
import type { Bindings, Conversation, ConversationPage, Diagnostics, HarnessSettings, Maintenance, MemoryItem,
  MemoryList, PendingAttachment, PinUsage, PinUsageList, StreamEvent, Turn, VerifyResult, WebMode, WorkspaceUpdate } from "./types";

export const POLL_MS = 5000;
const PANELS_KEY = "chat-harness.panels";
const PANELS_WIDTH_KEY = "chat-harness.panelsWidth";
const PROOF_KEY = "chat-harness.proof";
const TAB_KEY = "chat-harness.tab";
const RAIL_KEY = "chat-harness.rail";
const EMPTY_PAGE: ConversationPage = { conversations: [], next_cursor: null };
const DEFAULT_PAGE_SIZE = 50;
const MIN_PANELS = 320;
const MAX_PANELS = 960;

function readPanelsWidth(): number | null {
  const raw = saved(PANELS_WIDTH_KEY);
  const n = raw ? Number.parseInt(raw, 10) : NaN;
  return Number.isFinite(n) && n >= MIN_PANELS && n <= MAX_PANELS ? n : null;
}

/** The right-hand reading inspector's tabs: Turn (sources, coverage, check, diagnostics) and Memory (notes, examples, suggestions). */
export const READING_TABS = [
  ["turn", "Turn"],
  ["memory", "Memory"],
] as const;
export type ReadingTab = (typeof READING_TABS)[number][0] | "workspace";

/** All inspector/runtime tab names accepted by commands. */
export const TABS = [...READING_TABS, ...RUNTIME_TABS] as const;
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

const tabAtStart = (): ReadingTab => READING_TABS.find(([k]) => k === saved(TAB_KEY))?.[0] ?? "turn";

/** The rail starts as the viewer left it; otherwise collapsed on a phone-sized window. */
function railAtStart(): boolean {
  const choice = saved(RAIL_KEY);
  if (choice !== null) return choice === "collapsed";
  return typeof window.matchMedia === "function" && window.matchMedia("(max-width: 720px)").matches;
}

/** Whether the panel column starts open: the viewer's last choice, else open on a wide window. */
function panelsAtStart(): boolean {
  try {
    const stored = localStorage.getItem(PANELS_KEY);
    if (stored !== null) return stored === "open";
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

/** How a file's upload ended, for a message that waited for it: `removed` when the conversation started for it went. */
interface Attached {
  id: string | null;
  name: string;
  refused: boolean;
  removed: boolean;
}

/** A file still being read: its upload, its name, and its conversation once the attach knows it. */
interface Reading {
  work: Promise<Attached>;
  name: string;
  id: string | null;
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
  const [newDocument, setNewDocument] = useState(false);
  const [startOutline, setStartOutline] = useState<string | null>(null);
  const [conversation, setConversation] = useState<Conversation | null>(null);
  const [workspaceNotice, setWorkspaceNotice] = useState<WorkspaceUpdate | null>(null);
  const [fileOpenRequest, setFileOpenRequest] = useState<{ fileId: string | null; runInteractive?: boolean; seq: number } | null>(null);
  const [workspaceMode, setWorkspaceMode] = useState<"interactive" | "code" | "history">("interactive");
  const [live, setLive] = useState<Live | null>(null);
  const [ended, setEnded] = useState<Map<string, Ended>>(new Map());
  const [busy, setBusy] = useState(false);
  const [docBusy, setDocBusy] = useState(false);
  const [notices, setNotices] = useState<Status[]>([]);
  const [memoryKey, setMemoryKey] = useState(0);
  const [indexedMemory, setIndexedMemory] = useState<MemoryItem[]>([]);
  const [maintenance, setMaintenance] = useState<Maintenance | null>(null);
  const [focused, setFocused] = useState<string | null>(null);
  const [tab, setTab] = useState<ReadingTab>(tabAtStart);
  const [panelsOpen, setPanelsOpen] = useState(panelsAtStart);
  const [runtimeOpen, setRuntimeOpen] = useState(false);
  const [runtimeTab, setRuntimeTab] = useState<RuntimeTab>("models");
  const [railCollapsed, setRailCollapsed] = useState(railAtStart);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [theme, setThemeState] = useState<Theme>(readTheme);
  const [edition, setEditionState] = useState<Edition>(readEdition);
  const [zen, setZen] = useState(false);
  const [panelsWidth, setPanelsWidth] = useState<number | null>(readPanelsWidth);
  const [resizing, setResizing] = useState(false);
  const [pinnedNotes, setPinnedNotes] = useState<MemoryItem[]>([]);
  const [pinScopes, setPinScopes] = useState<PinUsage[]>([]);
  const [proof, setProof] = useState(() => saved(PROOF_KEY) === "on");
  const showProof = (on: boolean) => {
    setProof(on);
    save(PROOF_KEY, on ? "on" : "off");
  };
  const setTheme = (next: Theme) => {
    setThemeState(next);
    writeTheme(next);
  };
  const setEdition = (next: Edition) => {
    setEditionState(next);
    writeEdition(next);
  };
  useEffect(() => applyTheme(theme), [theme]);
  useEffect(() => applyEdition(edition), [edition]);

  // Drag handle on the inspector border: resize the right drawer smoothly and remember its width.
  const resizeCleanupRef = useRef<(() => void) | null>(null);
  useEffect(() => () => resizeCleanupRef.current?.(), []);
  const startResize = (e: ReactPointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    resizeCleanupRef.current?.();
    const startX = e.clientX;
    const aside = e.currentTarget.parentElement;
    const startW = aside ? aside.getBoundingClientRect().width : (panelsWidth ?? 420);
    setResizing(true);
    let latest = startW;
    const onMove = (ev: PointerEvent) => {
      const clamped = Math.round(Math.max(MIN_PANELS, Math.min(MAX_PANELS, startW + (startX - ev.clientX))));
      latest = clamped;
      setPanelsWidth(clamped);
    };
    const cleanup = () => {
      resizeCleanupRef.current = null;
      setResizing(false);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
    const onUp = () => {
      cleanup();
      save(PANELS_WIDTH_KEY, String(latest));
    };
    resizeCleanupRef.current = cleanup;
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
  };
  const resetPanelsWidth = () => {
    setPanelsWidth(null);
    try {
      localStorage.removeItem(PANELS_WIDTH_KEY);
    } catch {
      // storage blocked
    }
  };

  const [hover, setHover] = useState<CiteHover | null>(null);
  const [sourceHover, setSourceHover] = useState<{ seq: number; alias: string } | null>(null);
  const [activeSentence, setActiveSentence] = useState<{ turnId: string; index: number } | null>(null);
  const [target, setTarget] = useState<CiteTarget | null>(null);
  const [meter, setMeter] = useState<{ turn: string; diagnostics: Diagnostics | null; problem: boolean } | null>(null);
  const [next, setNext] = useState<NextOptions>(NEXT_DEFAULTS);
  // A message given back to the box unsent (its file was refused): `n` tells one giving back from the next.
  const [givenBack, setGivenBack] = useState<{ text: string; draft: string; n: number } | null>(null);
  const attempt = useRef<string | null>(null);
  const streamAbort = useRef<AbortController | null>(null);
  const starting = useRef<Promise<Conversation | null> | null>(null);
  const selected = useRef<string | null>(null);
  const conversationRequest = useRef(0);
  const bindingsRequest = useRef(0);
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
    const version = ++bindingsRequest.current;
    get<HarnessSettings>("/api/settings").then((got) => {
      if (version === bindingsRequest.current && got.ok) setSettings(got.data);
    });
    const r = await get<Bindings>("/api/bindings");
    if (version !== bindingsRequest.current || !r.ok) return;
    setBindings(r.data);
    setBinding((chosen) => {
      if (pick && r.data.bindings.some((b) => b.name === pick && b.ready)) return pick; // a model was just loaded for it
      if (chosen && r.data.bindings.some((b) => b.name === chosen)) return chosen;
      const ready = r.data.bindings.filter((b) => b.ready);
      return (ready.find((b) => b.name === r.data.default) ?? ready[0] ?? r.data.bindings[0])?.name ?? "";
    });
  }, []);

  const pinsVersion = useRef(0);
  const refreshPins = useCallback(() => {
    const version = ++pinsVersion.current;
    get<PinUsageList>(path.pins).then((r) => {
      if (version !== pinsVersion.current || !r.ok || !Array.isArray(r.data.scopes)) return;
      setPinScopes(r.data.scopes);
      if (r.data.scopes.length === 0) {
        setPinnedNotes([]);
        return;
      }
      get<MemoryList>("/api/memory").then((m) => {
        if (version === pinsVersion.current && m.ok) {
          setPinnedNotes(m.data.memory.filter((x) => x.status === "active" && x.pinned));
        }
      });
    });
  }, []);

  // Keep active memory notes & pinned scope usage current for the running-head Pin Pill and Command Palette.
  useEffect(() => {
    refreshPins();
    return () => {
      pinsVersion.current += 1;
    };
  }, [memoryKey, refreshPins]);

  useEffect(() => {
    if (!paletteOpen) return;
    let active = true;
    get<MemoryList>("/api/memory").then((r) => {
      if (active && r.ok) setIndexedMemory(r.data.memory.filter((m) => m.status === "active"));
    });
    return () => {
      active = false;
    };
  }, [paletteOpen, memoryKey]);

  const showPanels = (open: boolean) => {
    setPanelsOpen(open);
    save(PANELS_KEY, open ? "open" : "closed");
  };

  const chooseReadingTab = (nextTab: ReadingTab) => {
    setTab(nextTab);
    save(TAB_KEY, nextTab);
  };

  /** Opens either a reading tab in the right-hand inspector or a runtime tab in the Runtime sheet. */
  const showTab = (nextTab: Tab) => {
    if (nextTab === "turn" || nextTab === "memory") {
      chooseReadingTab(nextTab);
      showPanels(true);
    } else {
      setRuntimeTab(nextTab);
      setRuntimeOpen(true);
    }
  };

  const collapseRail = (collapsed: boolean) => {
    setRailCollapsed(collapsed);
    save(RAIL_KEY, collapsed ? "collapsed" : "expanded");
  };

  /** On a phone-sized window the rail is a drawer: picking from it closes it, without changing the saved choice. */
  const fromRail = () => {
    if (typeof window.matchMedia === "function" && window.matchMedia("(max-width: 720px)").matches) setRailCollapsed(true);
  };

  /** "Load a model": opens the Runtime sheet on the Models tab. */
  const openModels = () => showTab("models");

  useEffect(() => {
    if (tab === "workspace" && !conversation?.active_file) setTab("turn");
  }, [tab, conversation?.active_file]);

  useEffect(() => {
    loadBindings();
    loadConversations();
    loadMaintenance();
    const timer = setInterval(loadMaintenance, POLL_MS);
    return () => clearInterval(timer);
  }, [loadBindings, loadConversations, loadMaintenance]);

  /** Only the latest request for the selected chat can change the visible conversation. */
  const open = async (id: string, refresh = false, focusMessageId?: string): Promise<Conversation | null> => {
    if (!refresh) {
      setNewDocument(false);
      setStartOutline(expected => expected === id ? expected : null);
      selected.current = id;
      setLive((l) => l?.end || l?.interrupted ? null : l);
      setActiveSentence(null);
      setWorkspaceNotice(null);
      setFileOpenRequest(null);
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
        const match = focusMessageId ? r.data.turns.find((t) => t.answer_message_id === focusMessageId) : undefined;
        setFocused(match?.id ?? r.data.turns.at(-1)?.id ?? null); // a conversation opens on its last turn (unless opening an exemplar answer)
      });
    } else if (!refresh) return null;
    return r.data;
  };

  const create = (form: Partial<NewConversationForm> & { attachment_upload?: string }): Promise<Conversation | null> => {
    setNewDocument(false);
    setStartOutline(null);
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
        setActiveSentence(null);
        setWorkspaceNotice(null);
        setFileOpenRequest(null);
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

  const run = async (url: string, body: unknown, userText: string, conversationId: string,
                     continuing?: Turn): Promise<void> => {
    setBusy(true);
    const abort = new AbortController();
    streamAbort.current = abort;
    const sentAt = Date.now();
    let current: Live = { conversationId, userText, continuing, turn: null, text: "", usage: null, end: null, errors: [],
      sentAt, marks: [{ kind: "preparing", at: sentAt }] };
    setLive(current);
    let retryWithGrant: string | null = null;
    try {
      const result = await stream(url, body, (e) => {
        if (e.event === "completed" && e.data.workspace_update && selected.current === conversationId) setWorkspaceNotice(e.data.workspace_update);
        if (e.event === "turn") {
          // A first attempt took the file that was waiting with it: the box must not go on offering it (T27).
          if (e.data.attempt === 1) {
            setConversation((c) => (c && c.id === conversationId && c.attachment ? { ...c, attachment: null } : c));
          }
          attempt.current = e.data.attempt_id;
          if (selected.current === conversationId) setFocused(e.data.turn_id);
          // null: the binding has not been prepared yet (T34: a computed turn asks the runtime nothing), so
          // its notes are still to come, with its first model turn.
          if (e.data.notes !== null && !notesShown.current.has(e.data.binding)) {
            notesShown.current.add(e.data.binding); // a binding's startup notes, once per page
            for (const note of e.data.notes ?? []) notify(note, note.startsWith("warning") ? "warn" : "ok");
          }
        }
        current = advance(current, e);
        setLive(current);
      }, abort.signal);
      if (!result.ok) {
        if (result.error.code === "aborted") {
          if (!current.turn) {
            notify("stopped before sending to the model", "warn");
            setLive(null);
            await open(conversationId, true);
            await loadConversations();
            return;
          }
        } else if (result.error.code === "destination_not_granted" && result.error.host) {
          retryWithGrant = result.error.host;
        } else {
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
      const savedConv = await open(conversationId, true);
      if (continuing && savedConv) {
        if (current.errors.length) notify(current.errors.join(" · "), "bad");
        if (end?.kind === "completed" && !end.data.answer) notify("No new answer text. The previous answer was kept.", "warn");
        setLive(null);
      }
      if ((end?.kind === "completed" || current.storedStatus === "completed")
          && savedConv?.turns.some((t) => t.id === current.turn?.turn_id && t.answer_text !== null)) setLive(null);
      await Promise.all([loadConversations(), loadBindings()]);
      memoryChanged();
    } finally {
      if (streamAbort.current === abort) streamAbort.current = null;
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
  const startNew = (uploadOwner?: string): Promise<Conversation | null> => {
    const form = newConversationForm(next);
    setNext(NEXT_DEFAULTS);
    return create(uploadOwner ? { ...form, attachment_upload: uploadOwner } : form);
  };

  const giveBack = useCallback((text: string, draft: string) => setGivenBack((g) => ({ text, draft, n: (g?.n ?? 0) + 1 })), []);
  const prefillComposer = useCallback((text: string) => {
    giveBack(text, selected.current ?? NEW_DRAFT);
  }, [giveBack]);

  // Stop, while a message waits for its file or its conversation and no attempt exists yet: what Stop calls.
  const halt = useRef<(() => void) | null>(null);

  const activeFileId = conversation?.active_file?.id ?? null;
  const openWorkspaceFile = useCallback((fileId: string, runInteractive = false) => {
    if (activeFileId === fileId) {
      setWorkspaceMode(runInteractive ? "interactive" : "code");
      chooseReadingTab("workspace");
      showPanels(true);
    } else {
      setFileOpenRequest({ fileId, runInteractive, seq: Date.now() });
    }
  }, [activeFileId]);

  const clearActiveFile = async () => {
    if (!conversation) return;
    const result = await request<{ active_file: unknown }>("PUT", activeFileUrl(conversation.id), { file_id: null });
    if (!result.ok) notify(result.error.message, "bad");
    setWorkspaceNotice(null);
    await open(conversation.id, true);
  };
  const restoreFileRevision = useCallback(async (fileId: string, revision: number) => {
    const cid = selected.current;
    if (!cid) return;
    const result = await post(fileRestoreUrl(cid, fileId), { revision });
    if (!result.ok) notify(result.error.message, "bad");
    else notify(`Restored revision ${revision}`, "ok");
    setWorkspaceNotice(null);
    await open(cid, true);
  }, []);
  const promoteHtmlBlock = useCallback(async (turnId: string, answerId: string, blockIndex: number) => {
    const cid = selected.current;
    if (!cid) return;
    const result = await post<{ id: string; name: string; revision: number; updated_at: string }>(fileFromBlockUrl(cid), {
      source: { turn_id: turnId, answer_message_id: answerId, block_index: blockIndex },
    });
    if (!result.ok) {
      notify(result.error.message, "bad");
      return;
    }
    setWorkspaceNotice({ status: "created", file: {
      id: result.data.id, name: result.data.name, revision: result.data.revision, updated_at: result.data.updated_at,
    }});
    await open(cid, true);
  }, []);

  const send = async (text: string) => {
    setWorkspaceNotice(null);
    // From the moment a message is accepted the page is busy: a second Enter is not taken while this one waits.
    setBusy(true);
    let stopped = () => {};
    const halted = new Promise<null>((r) => (stopped = () => r(null)));
    halt.current = stopped;
    try {
      // Its conversation is the one open, or being started, now: not what is opened while it waits. A message typed
      // while a start is in flight belongs to the new conversation, not the one still on screen.
      const target = starting.current ?? selected.current ?? startNew();
      // Where its text goes back if it is stopped: its own conversation, as soon as that is known.
      let known = typeof target === "string" ? target : null;
      if (typeof target !== "string") void target.then((c) => (known = c?.id ?? null));
      // A file still being read for its conversation goes with this message, not the next: wait for it (T27).
      // One whose conversation is not known yet may be for this one too: wait for that as well.
      const mine = readings.current.filter((r) => r.id === null || r.id === known);
      const waited = typeof target === "string" && mine.length === 0 ? { files: [], id: target }
        : await Promise.race([halted, (async () => {
          const files = await Promise.all(mine.map((r) => r.work));
          return { files, id: typeof target === "string" ? target : (await target)?.id };
        })()]);
      if (!waited) {
        // The file goes on being read and waits for the next message; this one is not sent, now or later.
        giveBack(text, known ?? shown.current.conversation?.id ?? NEW_DRAFT);
        notify("your message was not sent: you stopped it while it waited; its text is back in the box", "warn");
        return;
      }
      halt.current = null; // from here Stop is for the attempt
      const { files, id } = waited;
      if (!id) {
        giveBack(text, selected.current ?? NEW_DRAFT); // no conversation could be started, and the start said why
        return;
      }
      const file = [...files].reverse().find((f) => f.id === id);
      if (file?.refused) {
        // The file it waited for is not there: sent now, it would go without it.
        giveBack(text, file.removed ? NEW_DRAFT : id);
        notify(`your message was not sent: ${file.name} was not attached; its text is back in the box`, "bad");
        return;
      }
      const active = conversation?.id === id ? conversation.active_file : null;
      await run(path.messages(id), { text, binding, ...(active ? { edit_file_id: active.id } : {}) }, text, id);
    } finally {
      if (halt.current === stopped) halt.current = null;
      setBusy(false);
    }
  };

  useEffect(() => {
    const seen = () => {
      if (!document.hidden) document.title = TITLE;
    };
    document.addEventListener("visibilitychange", seen);
    return () => document.removeEventListener("visibilitychange", seen);
  }, []);

  // What the refusal below reads of the page as it is now, not as this closure saw it.
  const shown = useRef({ conversation, live });
  shown.current = { conversation, live };

  /** T27: read a file for the next message. A conversation is started first when none is open. */
  // Files still being read, each for one conversation: `id` is null until the attach knows which.
  const readings = useRef<Reading[]>([]);
  const removals = useRef(new Map<string, object>());
  const [reading, setReading] = useState<{ name: string; id: string | null }[]>([]);
  const mirror = () => setReading(readings.current.map(({ name, id }) => ({ name, id })));
  const attach = (file: File, others = 0): Promise<Attached> => {
    if (others > 0) notify(`one file goes with a message: ${file.name} was taken, ${others} other${others === 1 ? " was" : "s were"} left out`, "warn");
    // The server decides what it can read; this only spares starting a conversation for a kind it never reads.
    if (!/\.(md|txt|html?|pdf)$/i.test(file.name)) {
      notify(`not attached: ${file.name}: only .md, .txt, .html and .pdf files are read`, "bad");
      return Promise.resolve({ id: null, name: file.name, refused: true, removed: false });
    }
    // Listed before the work begins, so the work can say its conversation as soon as it knows it.
    const operation = crypto.randomUUID();
    const record = { name: file.name, id: null } as Reading;
    readings.current = [...readings.current, record];
    const known = (id: string) => {
      record.id = id;
      removals.current.delete(id);
      // A conversation's latest file is the one shown and waited for: an earlier one for it is let go.
      const latest = [...readings.current].reverse().find((r) => r.id === id);
      readings.current = readings.current.filter((r) => r.id !== id || r === latest);
      mirror();
    };
    const work = (async (): Promise<Attached> => {
      const started = starting.current ? await starting.current : null;
      let id = started?.id ?? selected.current;
      let options: NextOptions | null = null; // set when this attach starts the conversation: the options it took
      let created: Conversation | null = null;
      if (!id) {
        options = next;
        created = await startNew(operation);
        id = created?.id ?? null;
      }
      if (!id) return { id: null, name: file.name, refused: true, removed: false };
      known(id);
      if (!readings.current.includes(record)) return { id, name: file.name, refused: true, removed: false };
      const r = await upload<{ attachment: PendingAttachment }>(path.attachment(id), file, operation);
      if (!readings.current.includes(record)) return { id, name: file.name, refused: true, removed: false };
      if (!r.ok) {
        notify(`not attached: ${r.error.message}`, "bad");
        // A conversation started only to hold this file, still open and still empty, goes with it.
        // The page may not have drawn it yet: its turns are read from what the server gave, and from the page once shown.
        const now = shown.current;
        const empty = created?.turns.length === 0 && now.live?.conversationId !== id
          && (now.conversation?.id !== id || now.conversation.turns.length === 0);
        if (!options || selected.current !== id || !empty) return { id, name: file.name, refused: true, removed: false };
        const gone = await request("DELETE", path.conversation(id), { failed_upload: operation });
        if (!gone.ok) return { id, name: file.name, refused: true, removed: false }; // it stays, as it was
        const before = options;
        setNext((n) => (n === NEXT_DEFAULTS ? before : n)); // the options it took, unless others were picked since
        // What its box held (typed before it opened, given back, or typed since) goes back with the empty view.
        const held = readDraft(id);
        const there = readDraft(NEW_DRAFT);
        if (held) writeDraft(NEW_DRAFT, there.trim() ? `${held}\n${there}` : held);
        removeDraft(id);
        leave([id]);
        loadConversations();
        return { id, name: file.name, refused: true, removed: true };
      }
      setConversation((c) => (c && c.id === id ? { ...c, attachment: r.data.attachment } : c));
      return { id, name: file.name, refused: false, removed: false };
    })();
    record.work = work; // `send` waits for this, so a quick Enter cannot leave the file behind
    mirror();
    void work.finally(() => {
      readings.current = readings.current.filter((r) => r !== record);
      mirror();
    });
    return work;
  };

  const detach = async () => {
    if (!conversation) return;
    const id = conversation.id;
    const removal = {};
    removals.current.set(id, removal);
    readings.current = readings.current.filter((reading) => reading.id !== id);
    mirror();
    const r = await request<{ attachment: null }>("DELETE", path.attachment(id));
    if (removals.current.get(id) !== removal) return;
    removals.current.delete(id);
    if (!r.ok) notify(r.error.message, "bad");
    else setConversation((c) => (c && c.id === id ? { ...c, attachment: null } : c));
  };

  const retry = async () => {
    if (!conversation) return;
    const last = conversation.turns[conversation.turns.length - 1];
    if (!last) return;
    setWorkspaceNotice(null);
    await run(path.retry(conversation.id), {}, last.user_text, conversation.id);
  };

  const continueAnswer = async (turn: Turn) => {
    if (!conversation || busy || !turn.can_continue || !turn.answer_message_id || !turn.answer_attempt_id) return;
    setWorkspaceNotice(null);
    await run(path.continueAnswer(conversation.id), {
      answer_message_id: turn.answer_message_id, attempt_id: turn.answer_attempt_id,
    }, turn.user_text, conversation.id, turn);
  };

  const continueCode = async (turn: Turn) => {
    if (!conversation || busy || !turn.answer_message_id) return;
    setWorkspaceNotice(null);
    await run(path.continueCode(conversation.id), {
      turn_id: turn.id, answer_message_id: turn.answer_message_id, binding,
    }, "Continue truncated code block", conversation.id);
  };

  const stop = () => {
    if (attempt.current) post(path.cancel(attempt.current));
    else if (streamAbort.current) streamAbort.current.abort();
    else halt.current?.();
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
    const opened = await open(conversationId, false, messageId);
    if (!opened) return;
    requestAnimationFrame(() => document.getElementById(`answer-${messageId}`)?.scrollIntoView?.({ block: "center" }));
  };

  /** When the open conversation is among these, the empty view is shown in its place. */
  const leave = (ids: string[]) => {
    if (selected.current !== null && ids.includes(selected.current)) {
      selected.current = null;
      conversationRequest.current++;
      setConversation(null);
      setLive((l) => (l && ids.includes(l.conversationId) ? null : l));
      setFocused(null);
    }
  };

  /** Deleting the open conversation returns to the empty view (T16). */
  const deleted = (ids: string[]) => {
    ids.forEach(removeDraft); // an unsent message for a deleted conversation is its text too
    forgetPassages(); // and so are the passages, timings and summaries this page kept of its turns
    watched.clear();
    setEnded(new Map());
    setActiveSentence(null);
    leave(ids);
    loadConversations();
    memoryChanged();
  };

  // The thread's turns in order, with a streamed turn the store does not list yet (focus, ↑/↓ and the minimap).
  const visibleLive = live?.conversationId === conversation?.id ? live : null;
  const liveTurn = visibleLive?.turn ?? null;
  const unlisted = liveTurn && !conversation?.turns.some((t) => t.id === liveTurn.turn_id) ? liveTurn : null;
  const unlistedTurnId = unlisted?.turn_id ?? null;
  const turnIds = useMemo(
    () => [...(conversation?.turns.map((t) => t.id) ?? []), ...(unlistedTurnId ? [unlistedTurnId] : [])],
    [conversation?.turns, unlistedTurnId],
  );

  const scrollToTurn = (id: string, block: ScrollLogicalPosition = "nearest") =>
    requestAnimationFrame(() => document.querySelector(`[data-turn-id="${id}"]`)?.scrollIntoView?.({ block }));

  /** "Sources (n)" and "Details": the turn takes the focus and the inspector opens on the Turn tab. */
  const openTurn = useCallback((id: string) => {
    setFocused(id);
    showTab("turn");
  }, []);

  const step = useCallback((delta: 1 | -1) => {
    if (!turnIds.length) return;
    const at = focused ? turnIds.indexOf(focused) : -1;
    const to = turnIds[at < 0 ? turnIds.length - 1 : Math.max(0, Math.min(turnIds.length - 1, at + delta))];
    setFocused(to);
    setActiveSentence(null);
    scrollToTurn(to);
  }, [focused, turnIds]);

  /** Step through cited or flagged sentences inside the focused turn (`[` and `]`). */
  const stepSentence = useCallback((delta: 1 | -1) => {
    const turn = conversation?.turns.find((t) => t.id === focused) ?? conversation?.turns.at(-1);
    if (!turn || !turn.sentences?.length) return;
    const flags = turn.check?.flags ?? [];
    const notable = turn.sentences
      .map((s, idx) => ({ s, idx }))
      .filter(({ s }) => s.support === "cited" || flags.some((f) => f.start < s.end && f.end > s.start))
      .map(({ idx }) => idx);
    if (!notable.length) return;
    const cur = activeSentence?.turnId === turn.id ? notable.indexOf(activeSentence.index) : -1;
    const nextIdx = cur < 0
      ? (delta > 0 ? notable[0] : notable[notable.length - 1])
      : notable[(cur + delta + notable.length) % notable.length];
    setFocused(turn.id);
    setActiveSentence({ turnId: turn.id, index: nextIdx });
    const picked = turn.sentences[nextIdx];
    const firstCite = picked?.cites?.[0];
    if (firstCite) {
      const sentenceText = turn.answer_text ? [...turn.answer_text].slice(picked.start, picked.end).join("") : undefined;
      setHover({
        seq: firstCite.turn,
        alias: firstCite.alias,
        aliases: [...new Set(picked.cites.filter((c) => c.turn === firstCite.turn).map((c) => c.alias))],
        sentence: sentenceText,
      });
      setTarget((t) => ({ seq: firstCite.turn, alias: firstCite.alias, n: (t?.n ?? 0) + 1 }));
    } else {
      setHover(null);
    }
    requestAnimationFrame(() =>
      document.querySelector(`[data-turn-id="${turn.id}"] [data-s="${nextIdx}"]`)?.scrollIntoView?.({ block: "nearest" }),
    );
  }, [activeSentence, conversation, focused]);

  // Global keyboard shortcuts: ⌘K/Ctrl+K for palette, plus reading keys (j/k, p, i, z, [/]) outside inputs and dialogs.
  useEffect(() => {
    const key = (e: globalThis.KeyboardEvent) => {
      if ((IS_MAC ? e.metaKey : e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((o) => !o);
        return;
      }
      if (e.key === "Escape" && zen && !paletteOpen && !runtimeOpen) {
        e.preventDefault();
        setZen(false);
        return;
      }
      if (e.metaKey || e.ctrlKey || e.altKey || paletteOpen || runtimeOpen) return;
      if (document.querySelector(".dialog-scrim")) return;
      const el = e.target as HTMLElement | null;
      if (el?.closest?.("input, textarea, select, button, summary, a, [contenteditable='true'], [role='dialog'], [role='menu'], .interactive-preview-panel")) return;
      if (e.key === "j") {
        e.preventDefault();
        step(1);
      } else if (e.key === "k") {
        e.preventDefault();
        step(-1);
      } else if (e.key === "p") {
        e.preventDefault();
        showProof(!proof);
      } else if (e.key === "i") {
        e.preventDefault();
        showPanels(!panelsOpen);
      } else if (e.key === "z") {
        e.preventDefault();
        setZen((z) => !z);
      } else if (e.key === "]" || e.key === "[") {
        e.preventDefault();
        stepSentence(e.key === "]" ? 1 : -1);
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [paletteOpen, panelsOpen, proof, runtimeOpen, step, stepSentence, zen]);

  const jump = (id: string) => {
    setFocused(id);
    setActiveSentence(null);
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

  const list = bindings?.bindings ?? [];
  const activeBinding = list.find((b) => b.name === binding);

  /** The palette's commands: actions, conversations (with Sigil marks), and active saved notes/examples. */
  const commands = (): Command[] => {
    const out: Command[] = [
      { id: "new", group: "Conversation", label: "New conversation", run: () => void startNew() },
      { id: "runtime", group: "App", label: "Runtime, models, and settings", run: () => setRuntimeOpen(true) },
      { id: "settings", group: "App", label: "Settings for this run", run: () => showTab("settings") },
      { id: "proof", group: "App", label: proof ? "Proof view: turn off" : "Proof view: turn on", shortcut: "P",
        run: () => showProof(!proof) },
      { id: "theme", group: "App", label: `Theme: switch to ${THEME_LABELS[nextTheme(theme)]}`,
        keywords: "paper night light dark system appearance", run: () => setTheme(nextTheme(theme)) },
      { id: "edition", group: "App", label: `Ink edition: switch to ${EDITION_LABELS[nextEdition(edition)]}`,
        keywords: "cobalt vermilion copyedit brass obsidian accent edition", run: () => setEdition(nextEdition(edition)) },
      { id: "zen", group: "Layout", label: zen ? "Exit focus reading (Zen)" : "Focus reading (Zen)", shortcut: "Z",
        keywords: "broadsheet dossier distraction free", run: () => setZen((z) => !z) },
      { id: "list", group: "Conversation list", label: archivedList ? "Show active conversations" : "Show archived conversations",
        stayOpen: true, run: () => sidebar.current?.showList(!archivedList) },
    ];
    if (activeBinding?.documents_enabled && !busy) {
      out.push({ id: "document", group: "Conversation", label: "New document", run: () => setNewDocument(true) });
    }
    if (activeBinding?.destination === "local" && !busy) {
      out.push({ id: "reset-cache", group: "Runtime", label: `Reset llama-server slot cache (${activeBinding.name})`,
        run: () => void reset() });
    }
    for (const c of conversations) {
      out.push({
        id: `open ${c.id}`, group: "Open", label: c.title ?? "(untitled)", sigilId: c.id,
        keywords: c.project ?? undefined, run: () => void open(c.id),
      });
    }
    for (const m of indexedMemory) {
      const snippet = (m.kind === "exemplar" ? `${m.applicability ?? ""} — ${m.original_text ?? ""}` : m.original_text ?? "")
        .replace(/\s+/g, " ").trim();
      if (!snippet) continue;
      const clipped = snippet.length > 88 ? `${snippet.slice(0, 87)}…` : snippet;
      out.push({
        id: `note ${m.id}`, group: m.kind === "exemplar" ? "Saved example" : "Saved note",
        label: `${m.short_id} · ${clipped}`,
        keywords: [m.scope, m.canonical_text_en ?? "", ...m.aliases].join(" "),
        run: () => showTab("memory"),
      });
    }
    if (conversation) {
      const here = { id: conversation.id, title: conversation.title ?? "(untitled)" };
      const isArchived = Boolean(conversation.archived_at);
      if (!conversation.document) {
        for (const [mode, name] of [["off", "Off"], ["auto", "Auto"], ["on", "On"]] as const) {
          if (mode !== conversation.web_mode) out.push({ id: `web ${mode}`, group: "Web", label: name, run: () => void setWeb(mode) });
        }
        out.push({ id: "memory", group: "Remember across chats", label: conversation.memory_enabled ? "Turn off" : "Turn on",
          run: () => void setMemory(!conversation.memory_enabled) });
      }
      out.push({ id: "archive", group: "This conversation", label: isArchived ? "Unarchive" : "Archive",
        run: () => sidebar.current?.archive([here], !isArchived) });
      out.push({ id: "export", group: "This conversation", label: conversation.document ? "Export planning transcript as Markdown" : "Export as Markdown",
        run: () => window.location.assign(path.export(conversation.id)) });
      out.push({ id: "delete", group: "This conversation", label: "Delete…", run: () => sidebar.current?.askDelete([here]) });
    }
    if (!busy) {
      for (const x of list) {
        if (x.ready && x.name !== binding) {
          out.push({ id: `model ${x.name}`, group: "Model", label: bindingLabel(x), run: () => setBinding(x.name) });
        }
      }
    }
    for (const [k, name] of TABS) {
      out.push({
        id: `tab ${k}`, group: "Show", label: name,
        shortcut: k === "turn" ? "I" : undefined,
        run: () => showTab(k),
      });
    }
    out.push({ id: "rail", group: "Layout", label: railCollapsed ? "Expand conversation list" : "Collapse conversation list",
      run: () => collapseRail(!railCollapsed) });
    return out;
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
  const pendingCandidates = maintenance?.extraction.pending_candidates ?? 0;
  const showSuggestionsInMemory = Boolean(maintenance?.extraction.configured || pendingCandidates > 0);
  const projects = conversations.map((c) => c.project).filter((p): p is string => p !== null);
  const canRetry = Boolean((conversation?.turns.length ?? 0) > 0);
  // The file being read for the conversation on screen; the empty view shows one whose conversation is not known yet.
  const attachingName = [...reading].reverse().find((r) => r.id === (conversation?.id ?? null))?.name ?? null;
  // Pinned notes and character usage that apply to the open conversation's scope (General + its project, if any).
  const activeProject = conversation?.project ?? (next.project.trim() || null);
  const activePins = pinnedNotes.filter((m) => m.project === null || (activeProject !== null && m.project === activeProject));
  const activePinUsage = pinScopes.filter((u) => u.project === null || (activeProject !== null && u.project === activeProject));
  // Top-edge 2px Drafting Dock gauge from the last turn's admitted input vs. allowance (never invented).
  const dockGauge: DockGauge | null = (() => {
    if (!lastTurn || meter?.turn !== lastTurn || !meter.diagnostics) return null;
    const admitted = [...meter.diagnostics.attempts].reverse().find((a) => a.admitted_input)?.admitted_input;
    const allowance = meter.diagnostics.context?.input_allowance ?? 0;
    if (!admitted || allowance <= 0) return null;
    return {
      share: Math.min(1, admitted.value / allowance),
      exactness: admitted.exactness,
      label: `context ${admitted.value} / ${allowance} (${admitted.method}, ${admitted.exactness})`,
    };
  })();
  // Anchor for the live SVG curved citation thread connecting sentence/citation to its source card or Tufte sidenote.
  const threadAnchor: ThreadAnchor | null = useMemo(() => {
    const pick = hover ?? sourceHover;
    if (!pick) return null;
    const tId = conversation?.turns.find((t) => t.seq === pick.seq)?.id;
    return { seq: pick.seq, alias: pick.alias, turnId: tId };
  }, [conversation?.turns, hover, sourceHover]);
  const appStyle = panelsWidth !== null ? ({ "--panels": `${panelsWidth}px` } as CSSProperties) : undefined;
  const inspectorTabs = conversation?.active_file ? [...READING_TABS, ["workspace", "File"] as const] : READING_TABS;
  const anyBusy = busy || docBusy;

  return (
    <div className={`app${resizing ? " resizing" : ""}`} style={appStyle}
      data-panels={panelsOpen ? "open" : "closed"} data-rail={railCollapsed ? "collapsed" : "expanded"}
      data-zen={zen ? "on" : undefined}>
      <Sidebar ref={sidebar} conversations={conversations} current={conversation?.id ?? null} archived={archivedList}
        onArchived={showList} onLoadOlder={loadOlder} listLoading={listLoading} listProblem={listProblem}
        options={next} onOptions={setNext}
        onDocument={!anyBusy && activeBinding?.documents_enabled ? () => { fromRail(); setNewDocument(true); } : undefined}
        onOpen={(id) => {
          fromRail();
          open(id);
        }}
        onCreate={() => {
          fromRail();
          startNew();
        }}
        onChanged={() => {
          setWorkspaceNotice(null);
          loadConversations();
          if (selected.current) open(selected.current, true);
        }}
        onDeleted={deleted} notify={notify} collapsed={railCollapsed} onCollapsed={collapseRail}
        onSearch={() => setPaletteOpen(true)} />
      <main>
        <Bar bindings={list} binding={binding} busy={anyBusy} conversation={conversation} panelsOpen={panelsOpen}
          onPanels={() => showPanels(!panelsOpen)} onPalette={() => setPaletteOpen(true)} notices={noticeList}
          proof={proof} onProof={() => showProof(!proof)} runtimeOpen={runtimeOpen}
          onRuntime={() => setRuntimeOpen((o) => !o)} theme={theme} onTheme={() => setTheme(nextTheme(theme))}
          edition={edition} onEdition={() => setEdition(nextEdition(edition))} zen={zen} onZen={() => setZen((z) => !z)}
          activePins={activePins} pinUsage={activePinUsage} onOpenMemory={() => showTab("memory")}
          pendingCandidates={pendingCandidates} />
        <div className="thread">
          {newDocument ? <NewDocument binding={binding} onClose={() => setNewDocument(false)}
            onOpen={async id => { setStartOutline(id); await open(id); await loadConversations(); }} />
          : conversation?.document ? <DocumentPanel key={conversation.id} initial={conversation.document}
            begin={startOutline === conversation.id} onStarted={() => setStartOutline(null)} onBusy={setDocBusy} />
          : <><Log conversation={conversation} live={visibleLive} ended={ended} streaming={busy} focused={focused}
            litCite={sourceHover} activeSentence={activeSentence} activeBinding={activeBinding} settings={settings}
            projects={projects} next={next} onNext={setNext} onOpenRuntime={() => setRuntimeOpen(true)} onRetry={retry} onContinue={continueAnswer} onContinueCode={continueCode}
            onFocusTurn={setFocused} onOpenTurn={openTurn} onStep={step} onCite={cite} onCiteHover={setHover}
            onSourceHover={setSourceHover} onFeedback={feedbackSaved} proof={proof} marginalia={!panelsOpen && !zen}
            hover={hover} activePins={activePins} pinUsage={activePinUsage}
            workspaceNotice={workspaceNotice}
            onOpenWorkspaceFile={openWorkspaceFile}
            onUndoWorkspaceFile={restoreFileRevision}
            onPromoteBlock={promoteHtmlBlock}
            onActiveFileChange={() => { setWorkspaceNotice(null); if (conversation) void open(conversation.id, true); }}
            fileOpenRequest={fileOpenRequest}
            onFileOpenHandled={() => setFileOpenRequest(null)}
            onPrefillComposer={prefillComposer} />
          <Minimap ticks={ticks} focused={focused} onJump={jump} /></>}
        </div>
        {!newDocument && !conversation?.document && <Composer busy={anyBusy} onSend={send} onStop={stop} onRetry={retry} canRetry={canRetry}
          attachment={conversation?.attachment ?? null} onAttach={attach} onDetach={detach} attaching={attachingName}
          draft={conversation?.id ?? NEW_DRAFT} givenBack={givenBack} gauge={dockGauge}
          activeFile={conversation?.archived_at ? null : (conversation?.active_file ?? null)}
          onOpenActiveFile={() => conversation?.active_file && openWorkspaceFile(conversation.active_file.id, false)}
          onClearActiveFile={() => void clearActiveFile()}
          chips={<Chips bindings={list} binding={binding} busy={anyBusy} conversation={conversation} onBinding={setBinding}
            onMemory={setMemory} onWeb={setWeb} onVerify={verify} onLoadModel={openModels} settings={settings}
            next={next} onNext={setNext} showColophon={false} />}
          meter={lastTurn && meter?.turn === lastTurn
            ? <ContextMeter diagnostics={meter.diagnostics} problem={meter.problem} />
            : null} />}
        <StatusFloor conversation={conversation} settings={settings} activePins={activePins.length} />
      </main>
      <div className="scrim" aria-hidden="true" onClick={() => showPanels(false)} />
      <aside className="inspector" aria-label="Panels" onKeyDown={(e) => e.key === "Escape" && showPanels(false)}>
        <div className="split-handle" role="separator" aria-orientation="vertical" aria-label="Resize panels"
          title="Drag to resize panels (double-click to reset)" onPointerDown={startResize}
          onDoubleClick={resetPanelsWidth} />
        <header>
          <Tabs tabs={inspectorTabs} value={tab} onChange={chooseReadingTab} idPrefix="tab-" label="Panel tabs" className="tabs"
            badge={(k) => (k === "memory" ? pendingCandidates : 0)} />
          <button type="button" className="icon" aria-label="Close panels" onClick={() => showPanels(false)}>
            <IconClose />
          </button>
        </header>
        <div className="panels">
          <div role="tabpanel" id="tabpanel-turn" aria-labelledby="tab-turn" hidden={tab !== "turn"}>
            {panelsOpen && tab === "turn" && ( // read only while it is shown
              <TurnPanel conversation={conversation} focused={focused} live={visibleLive} ended={ended} bindings={list}
                reloadKey={memoryKey} hover={hover} target={target} onSourceHover={setSourceHover} />
            )}
          </div>
          <div role="tabpanel" id="tabpanel-workspace" aria-labelledby="tab-workspace" hidden={tab !== "workspace"}>
            {panelsOpen && tab === "workspace" && conversation?.active_file && (
              <WorkspacePanel key={`${conversation.id}:${conversation.active_file.id}`} conversation={conversation} activeFile={conversation.active_file}
                previewOffered={settings?.preview?.offered ?? false} streaming={busy} initialMode={workspaceMode}
                onActiveFileChange={() => { setWorkspaceNotice(null); void open(conversation.id, true); }}
                onOpenAllFiles={() => setFileOpenRequest({ fileId: null, seq: Date.now() })}
                onPrefillComposer={prefillComposer} />
            )}
          </div>
          <div role="tabpanel" id="tabpanel-memory" aria-labelledby="tab-memory" hidden={tab !== "memory"}>
            {panelsOpen && tab === "memory" && (
              <>
                {showSuggestionsInMemory && (
                  <details className="memory-suggestions" open={pendingCandidates > 0}>
                    <summary className="ms-summary">
                      <span>Suggested notes</span>
                      <span className={`meta${pendingCandidates > 0 ? " warn" : ""}`}>
                        {pendingCandidates > 0 ? `${pendingCandidates} to review` : "none pending"}
                      </span>
                    </summary>
                    <SuggestionsPanel conversationId={conversation?.id ?? null}
                      extractionConfigured={maintenance?.extraction.configured ?? false} reloadKey={memoryKey}
                      onChanged={() => { memoryChanged(); loadMaintenance(); }} />
                  </details>
                )}
                <MemoryPanel project={conversation?.project ?? null} conversationId={conversation?.id ?? null}
                  reloadKey={memoryKey} onChanged={memoryChanged} onOpenAnswer={openAnswer} onPinsChanged={refreshPins} />
              </>
            )}
          </div>
        </div>
      </aside>
      {zen && (
        <button type="button" className="zen-exit" onClick={() => setZen(false)}>
          Exit focus <kbd>Z</kbd>
        </button>
      )}
      <CitationThread anchor={threadAnchor} />
      <RuntimeSheet open={runtimeOpen} tab={runtimeTab} onTab={setRuntimeTab} onClose={() => setRuntimeOpen(false)}
        bindings={list} binding={binding} busy={anyBusy} reloadKey={memoryKey} onBusy={setBusy} onLoaded={async (name) => {
          await loadBindings(name);
          if (selected.current) await open(selected.current, true);
        }}
        onReset={reset} onVerify={verify} maintenance={maintenance} onMaintenanceChanged={loadMaintenance}
        settings={settings} onSettingsChanged={setSettings} notify={notify} />
      {paletteOpen && <Palette commands={commands()} onClose={() => setPaletteOpen(false)} problem={listProblem}
        loadOlder={loadOlder && { id: "older", group: "Conversation list",
          label: listLoading ? "Loading conversations…" : "Load older conversations",
          stayOpen: true, disabled: listLoading, run: loadOlder }} />}
    </div>
  );
}
