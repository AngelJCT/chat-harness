// The conversation list (with archive and delete, T16), the top bar, the frontispiece empty sheet, and the composer.

import { useEffect, useImperativeHandle, useRef, useState, type CSSProperties, type FormEvent, type KeyboardEvent,
  type ReactNode, type Ref } from "react";
import { createPortal } from "react-dom";
import { get, path, request } from "../api";
import { NEW_DRAFT, readDraft, removeDraft, writeDraft } from "../drafts";
import { EDITION_LABELS, THEME_LABELS, type Edition, type Theme } from "../theme";
import type { Binding, Conversation, ConversationSummary, DeletionPreview, DeletionResult, Diagnostics, Exactness,
  HarnessSettings, MemoryItem, PendingAttachment, PinUsage, Verification, WebMode, ActiveFileSummary } from "../types";
import { IconAttach, IconInk, IconMore, IconNight, IconPaper, IconPin, IconPlus, IconRailCollapse, IconRailExpand,
  IconSearch, IconSliders, IconSystemTheme, IconZen } from "./Icons";
import { MOD } from "./Log";
import { plural } from "./MaintenancePanel";
import { StatusLine, type Status } from "./MemoryPanel";
import { Sigil } from "./Sigil";

export interface NewConversationForm {
  system_prompt: string | null;
  project: string | null;
  memory_enabled: boolean;
  web_mode: WebMode;
}

/** The sidebar's options for the next conversation, as typed. New conversation and a first Send both start with them. */
export interface NextOptions {
  system: string;
  project: string;
  memory: boolean;
  web: WebMode;
}

export const NEXT_DEFAULTS: NextOptions = { system: "", project: "", memory: true, web: "auto" };

export const newConversationForm = (o: NextOptions): NewConversationForm =>
  ({ system_prompt: o.system.trim() || null, project: o.project.trim() || null, memory_enabled: o.memory, web_mode: o.web });

export interface Target {
  id: string;
  title: string;
}

/** What the command palette asks of the sidebar: the same archive and delete paths as its own buttons (T17). */
export interface SidebarHandle {
  showList: (archived: boolean) => void;
  archive: (targets: Target[], to: boolean) => void;
  askDelete: (targets: Target[]) => void;
}

const GROUPS_KEY = "chat-harness.groups";

/** The project groups this viewer folded; storage may be blocked, so a failure means none. */
function foldedAtStart(): Set<string> {
  try {
    const saved = JSON.parse(localStorage.getItem(GROUPS_KEY) ?? "[]");
    return new Set(Array.isArray(saved) ? saved.filter((x): x is string => typeof x === "string") : []);
  } catch {
    return new Set();
  }
}

/** General (no project) first, then each project by name; each keeps the server's order. */
function byProject(conversations: ConversationSummary[]): [string, ConversationSummary[]][] {
  const groups = new Map<string, ConversationSummary[]>();
  for (const c of conversations) groups.set(c.project ?? "", [...(groups.get(c.project ?? "") ?? []), c]);
  return [...groups.entries()].sort(([a], [b]) => (a === "" ? -1 : b === "" ? 1 : a.localeCompare(b)));
}

const titleOf = (c: ConversationSummary): string => c.title ?? "(untitled)";

/** What the delete confirmation says, from the store's own counts (T16). Optional lines are null when they do not apply. */
export function deletionText(targets: Target[], previews: DeletionPreview[]) {
  const one = targets.length === 1;
  const notes = previews.reduce((n, p) => n + p.notes, 0);
  const examples = previews.reduce((n, p) => n + p.examples, 0);
  const files = previews.reduce((n, p) => n + (p.combined_files ?? 0), 0);
  const hosts = [...new Set(previews.flatMap((p) => p.hosts))];
  const learned = [notes > 0 && plural(notes, "note"), examples > 0 && plural(examples, "example")].filter(Boolean).join(" and ");
  return {
    heading: one ? `Delete "${targets[0].title}"?` : `Delete ${targets.length} conversations?`,
    gone: `${one ? "Its" : "Their"} messages, answers, ${files > 0 ? plural(files, "combined file") : "combined files"}, search queries and sources are removed from this app's database ` +
      "and cannot be restored.",
    kept: notes + examples > 0
      ? `${learned} learned from ${one ? "it" : "them"} stay${notes + examples === 1 ? "s" : ""} in memory.` +
        (examples > 0 ? " Each example keeps a copy of one answer." : "")
      : null,
    outside: "Copies outside the app (backups, exports" +
      (hosts.length > 0 ? `, a hosted model that received a turn: ${hosts.join(", ")}` : "") + ") are not affected.",
  };
}

/** One status line for a loop over conversations: what was done, then each refusal and its reason. */
function outcome(verb: string, targets: Target[], done: number, refused: string[]): Status {
  if (refused.length === 0) {
    return { text: targets.length === 1 ? `${verb} "${targets[0].title}"` : `${verb} ${targets.length} conversations`, tone: "ok" };
  }
  const head = targets.length === 1 ? [] : [`${verb} ${done} of ${targets.length}`];
  return { text: [...head, ...refused].join("\n"), tone: done > 0 ? "warn" : "bad" };
}

function DeleteDialog({
  targets,
  previews,
  forget,
  onForget,
  onCancel,
  onConfirm,
}: {
  targets: Target[];
  previews: DeletionPreview[];
  forget: boolean;
  onForget: (forget: boolean) => void;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const cancel = useRef<HTMLButtonElement>(null);
  useEffect(() => cancel.current?.focus(), []);
  const text = deletionText(targets, previews);
  return createPortal(
    <div className="dialog-scrim" onMouseDown={(e) => e.target === e.currentTarget && onCancel()}>
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="delete-heading"
        onKeyDown={(e) => e.key === "Escape" && onCancel()}>
        <h2 id="delete-heading">{text.heading}</h2>
        {targets.length > 1 && (
          <ul className="dialog-list">
            {targets.map((t) => (
              <li key={t.id}>{t.title}</li>
            ))}
          </ul>
        )}
        <p>{text.gone}</p>
        {text.kept && (
          <>
            <p>{text.kept}</p>
            <label className="check">
              <input type="checkbox" checked={forget} onChange={(e) => onForget(e.target.checked)} /> Forget them too
            </label>
          </>
        )}
        <p>{text.outside}</p>
        <div className="dialog-actions">
          <button type="button" ref={cancel} onClick={onCancel}>
            Cancel
          </button>
          <button type="button" className="danger" onClick={onConfirm}>
            {targets.length === 1 ? "Delete" : `Delete ${targets.length}`}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}

export function Sidebar({
  conversations,
  current,
  archived = false,
  onArchived = () => {},
  onLoadOlder,
  listLoading = false,
  listProblem = null,
  options,
  onOptions,
  onOpen,
  onCreate,
  onDocument,
  onChanged = () => {},
  onDeleted = () => {},
  notify = () => {},
  collapsed = false,
  onCollapsed = () => {},
  onSearch,
  ref,
}: {
  conversations: ConversationSummary[];
  current: string | null;
  archived?: boolean; // the list shows archived conversations (T16)
  onArchived?: (archived: boolean) => void;
  onLoadOlder?: () => void;
  listLoading?: boolean;
  listProblem?: string | null;
  options: NextOptions;
  onOptions: (options: NextOptions) => void;
  onOpen: (id: string) => void;
  onCreate: () => void;
  onDocument?: () => void;
  onChanged?: () => void; // after archive or unarchive
  onDeleted?: (ids: string[]) => void;
  notify?: (text: string, tone?: Status["tone"]) => void;
  collapsed?: boolean; // the rail is a narrow strip (T17)
  onCollapsed?: (collapsed: boolean) => void;
  onSearch?: () => void; // opens the command palette
  ref?: Ref<SidebarHandle>;
}) {
  const { system, project, memory, web } = options;
  const set = (change: Partial<NextOptions>) => onOptions({ ...options, ...change });
  const [menu, setMenu] = useState<string | null>(null);
  const [selecting, setSelecting] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirming, setConfirming] = useState<{ targets: Target[]; previews: DeletionPreview[] } | null>(null);
  const [forget, setForget] = useState(false);
  const [working, setWorking] = useState(false);
  const [status, setStatus] = useState<Status | null>(null);
  const [folded, setFolded] = useState(foldedAtStart);
  const chosen: Target[] = conversations.filter((c) => selected.has(c.id)).map((c) => ({ id: c.id, title: titleOf(c) }));

  useEffect(() => {
    if (menu === null) return;
    const away = (e: MouseEvent) => {
      if (!(e.target instanceof Element && e.target.closest(".menu-root"))) setMenu(null);
    };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [menu]);

  /** The status line; while the rail is collapsed it has no room, so the result goes to Notices too. */
  const report = (st: Status) => {
    setStatus(st);
    if (collapsed) notify(st.text, st.tone);
  };

  const toggleGroup = (key: string) => {
    const next = new Set(folded);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    setFolded(next);
    try {
      localStorage.setItem(GROUPS_KEY, JSON.stringify([...next]));
    } catch {
      // storage blocked: the fold lasts for this page only
    }
  };

  const unselect = (ids: string[]) => setSelected((s) => new Set([...s].filter((id) => !ids.includes(id))));

  const showList = (wanted: boolean) => {
    setMenu(null);
    setSelected(new Set());
    setStatus(null);
    onArchived(wanted);
  };

  const toggleSelect = () => {
    setMenu(null);
    setSelected(new Set());
    setSelecting(!selecting);
  };

  /** Archive or Unarchive, one call per conversation; the list is read again from the server. */
  const archive = async (targets: Target[], to: boolean) => {
    setMenu(null);
    setWorking(true);
    const done: string[] = [];
    const refused: string[] = [];
    try {
      for (const t of targets) {
        const r = await request<Conversation>("PATCH", path.conversation(t.id), { archived: to });
        if (r.ok) done.push(t.id);
        else refused.push(`"${t.title}": ${r.error.message}`);
      }
    } finally {
      setWorking(false);
    }
    report(outcome(to ? "archived" : "unarchived", targets, done.length, refused));
    unselect(done);
    if (done.length > 0) onChanged();
  };

  /** The confirmation shows the store's counts, so they are read first. */
  const askDelete = async (targets: Target[]) => {
    setMenu(null);
    setWorking(true);
    const previews: DeletionPreview[] = [];
    try {
      for (const t of targets) {
        const r = await get<DeletionPreview>(path.deletion(t.id));
        if (!r.ok) {
          report({ text: `"${t.title}": ${r.error.message}`, tone: "bad" });
          return;
        }
        previews.push(r.data);
      }
    } finally {
      setWorking(false);
    }
    setForget(false);
    setConfirming({ targets, previews });
  };

  /** One confirmation, then one call per conversation in sequence (T16). */
  const runDelete = async () => {
    if (!confirming) return;
    const { targets } = confirming;
    setConfirming(null);
    setWorking(true);
    const done: string[] = [];
    const refused: string[] = [];
    try {
      for (const t of targets) {
        const r = await request<DeletionResult>("DELETE", path.conversation(t.id), forget ? { forget_memory: true } : undefined);
        if (r.ok) {
          done.push(t.id);
          r.data.lines.forEach((l) => notify(l, l.includes("not erased") ? "warn" : "ok"));
        } else refused.push(`"${t.title}": ${r.error.message}`);
      }
    } finally {
      setWorking(false);
    }
    report(outcome("deleted", targets, done.length, refused));
    unselect(done);
    if (done.length > 0) onDeleted(done);
  };

  useImperativeHandle(ref, () => ({ archive, askDelete, showList }));

  const dialog = confirming && (
    <DeleteDialog targets={confirming.targets} previews={confirming.previews} forget={forget} onForget={setForget}
      onCancel={() => setConfirming(null)} onConfirm={runDelete} />
  );

  if (collapsed) {
    const open = conversations.find((c) => c.id === current);
    return (
      <aside className="sidebar rail-strip" aria-label="Conversations">
        <button type="button" className="icon" aria-label="Expand conversation list" title="Expand conversation list"
          onClick={() => onCollapsed(false)}>
          <IconRailExpand />
        </button>
        <button type="button" className="primary square" aria-label="Start new conversation" title="New conversation"
          onClick={onCreate}>
          <IconPlus />
        </button>
        {onSearch && (
          <button type="button" className="square" aria-label="Search conversations and actions"
            title={`Command palette (${MOD}+K)`} onClick={onSearch}>
            <IconSearch />
          </button>
        )}
        {open && (
          <span className="rail-mark" title={titleOf(open)} aria-label={`Open: ${titleOf(open)}`}>
            <Sigil id={open.id} size={20} project={open.project} />
          </span>
        )}
        {dialog}
      </aside>
    );
  }

  const groups = byProject(conversations);
  const grouped = groups.length > 1;
  const row = (c: ConversationSummary) => {
    const target = { id: c.id, title: titleOf(c) };
    return (
      <li key={c.id} className={`${c.id === current ? "current" : ""}${menu === c.id ? " menu-root" : ""}`}>
        {selecting && (
          <input type="checkbox" aria-label={`Select ${target.title}`} checked={selected.has(c.id)}
            onChange={(e) => setSelected((s) => {
              const next = new Set(s);
              if (e.target.checked) next.add(c.id);
              else next.delete(c.id);
              return next;
            })} />
        )}
        <button type="button" className="open" onClick={() => onOpen(c.id)}>
          <Sigil id={c.id} project={c.project} />
          {target.title}
          <small>
            {c.answered}/{c.turns} answered · {c.updated_at.slice(0, 16).replace("T", " ")}
            {c.project ? ` · ${c.project}` : ""}
            {c.memory_enabled ? "" : " · memory off"}
          </small>
        </button>
        {!selecting && (
          <button type="button" className="more" aria-label="More actions" aria-haspopup="menu"
            aria-expanded={menu === c.id} disabled={working} onClick={() => setMenu(menu === c.id ? null : c.id)}>
            <IconMore />
          </button>
        )}
        {menu === c.id && (
          <div className="row-menu" role="menu" onKeyDown={(e) => e.key === "Escape" && setMenu(null)}>
            <button type="button" role="menuitem" autoFocus onClick={() => archive([target], !archived)}>
              {archived ? "Unarchive" : "Archive"}
            </button>
            <button type="button" role="menuitem" className="danger-quiet" onClick={() => askDelete([target])}>
              Delete
            </button>
          </div>
        )}
      </li>
    );
  };

  return (
    <aside className="sidebar" aria-label="Conversations">
      <header>
        <div className="brand-row">
          <div className="brand">chat-harness</div>
          <button type="button" className="icon" aria-label="Collapse conversation list" title="Collapse conversation list"
            onClick={() => onCollapsed(true)}>
            <IconRailCollapse />
          </button>
        </div>
        <div className="new-row">
          <button type="button" className="primary" aria-label="Start new conversation" onClick={onCreate}>
            New conversation
          </button>
          {onSearch && (
            <button type="button" className="square" aria-label="Search conversations and actions"
              title={`Command palette (${MOD}+K)`} onClick={onSearch}>
              <IconSearch />
            </button>
          )}
        </div>
        {onDocument && <button type="button" onClick={onDocument}>New document</button>}
        <details>
          <summary>Options for the next one</summary>
          <textarea aria-label="System prompt" rows={3} placeholder="System prompt (optional)" value={system}
            onChange={(e) => set({ system: e.target.value })} />
          <input aria-label="Project" placeholder="Project (optional; General otherwise)" value={project}
            onChange={(e) => set({ project: e.target.value })} />
          <label>
            <input type="checkbox" checked={memory} onChange={(e) => set({ memory: e.target.checked })} /> Remember across chats
          </label>
          <label>
            Web{" "}
            <select aria-label="Web for the new conversation" value={web} onChange={(e) => set({ web: e.target.value as WebMode })}>
              <option value="auto">Auto</option>
              <option value="on">On</option>
              <option value="off">Off</option>
            </select>
          </label>
        </details>
      </header>
      <div className="list-tools">
        <div className="segmented" role="group" aria-label="Which conversations">
          <button type="button" aria-pressed={!archived} onClick={() => showList(false)}>
            Conversations
          </button>
          <button type="button" aria-pressed={archived} onClick={() => showList(true)}>
            Archived
          </button>
        </div>
        <div className="selection">
          <button type="button" className="toggle" aria-pressed={selecting} onClick={toggleSelect}>
            Select
          </button>
          {selecting && (
            <>
              <span className="meta">{chosen.length} selected</span>
              <span className="selection-actions">
                <button type="button" aria-label={archived ? "Unarchive selected" : "Archive selected"}
                  disabled={chosen.length === 0 || working} onClick={() => archive(chosen, !archived)}>
                  {archived ? "Unarchive" : "Archive"}
                </button>
                <button type="button" className="danger-quiet" aria-label="Delete selected"
                  disabled={chosen.length === 0 || working} onClick={() => askDelete(chosen)}>
                  Delete
                </button>
              </span>
            </>
          )}
        </div>
      </div>
      <StatusLine status={status} />
      <div className="conv-scroll">
        {conversations.length === 0 && !listProblem && (archived || listLoading) && (
          <ul className="conversations">
            <li className="meta none">{listLoading ? "Loading conversations…" : "No archived conversations"}</li>
          </ul>
        )}
        {groups.map(([key, items]) => {
          const shut = grouped && folded.has(key);
          return (
            <div key={key} className="group">
              {grouped && (
                <button type="button" className="group-head" aria-expanded={!shut} onClick={() => toggleGroup(key)}>
                  <span>{key || "General"}</span>
                  <small>{items.length}</small>
                </button>
              )}
              {!shut && <ul className="conversations">{items.map(row)}</ul>}
            </div>
          );
        })}
      </div>
      {(onLoadOlder || listProblem) && (
        <div className="list-page">
          {listProblem && <StatusLine status={{ text: listProblem, tone: "bad" }} />}
          {onLoadOlder && (
            <button type="button" disabled={listLoading} onClick={onLoadOlder}>
              {listLoading ? "Loading conversations…" : "Load older conversations"}
            </button>
          )}
        </div>
      )}
      {dialog}
    </aside>
  );
}

const WEB_TEXT: Record<WebMode, string> = {
  off: "Web is off for this conversation: no search and no page fetch (a local library, when one is set, is still read)",
  auto: "Web is Auto: factual-looking messages are searched (D10 rules); each turn says why or why not",
  on: "Web is On: every message is searched as written",
};
export const webText = (mode: WebMode) => WEB_TEXT[mode];

export const MEMORY_OFF =
  "Remember across chats is off for this conversation: it retrieves no memory and saves none, and it is not read " +
  "for suggested notes; its own history is still kept";

/** The picker's entry: a detecting binding names the file llama-server has loaded (T13a), an MLX binding its
 * model folder (T47a). */
export function bindingLabel(x: Binding): string {
  const names = x.detects || x.runtime === "mlx" || x.runtime === "lamq";
  const where = names ? (x.model?.file ?? "model not read") : (x.destination ?? "?");
  return `${x.name} · ${where}${x.ready ? "" : " (not ready)"}`;
}

/** What the binding will do now, from the server's view of it. */
export function bindingText(b: Binding | undefined): string {
  if (!b) return "no binding is ready to chat";
  if (!b.ready || !b.context) return b.problem ?? "not ready";
  const c = b.context;
  const allowance = `input allowance ${c.input_allowance} of working ${c.working}`;
  if ((b.runtime === "mlx" || b.runtime === "lamq") && b.model) {
    const source = b.runtime === "lamq" ? "confirmed by lamq" : "from config";
    return (
      `${b.model.file} · answers generated: ${b.destination} · capacity ${c.capacity}, ${source} · ${allowance} · ` +
      `counting ${b.input_counting} (${b.counting_basis})`
    );
  }
  if (!b.detects || !b.model) {
    return `${b.model_id} · answers generated: ${b.destination} · counting ${b.input_counting} · ${allowance}`;
  }
  const cut = c.cut ? ` (cut from ${c.profile_working})` : "";
  return (
    `${b.model.file} · answers generated: ${b.destination} · capacity ${c.capacity}, read from llama-server ` +
    `${c.capacity_read_at} · ${allowance}${cut} · counting ${b.input_counting} (${b.counting_basis})`
  );
}

/** Verify counting is offered for a ready binding that detects its model, or a ready MLX binding (T47b). */
export function canVerify(b: Binding | undefined): boolean {
  return Boolean(b?.ready && (b.detects || b.runtime === "mlx" || b.runtime === "lamq"));
}

export function verifyTitle(b: Binding): string {
  if (b.runtime === "lamq") return "Compare lamq’s native token count with its reported input (two short requests)";
  return b.runtime === "mlx"
    ? "Compare the model folder's own count with the input the MLX server reports (two short requests)"
    : "Compare llama-server's own count with what it processes, on the loaded model (two short requests)";
}

/** A Verify counting record, as the server stored it. */
export function verificationLines(v: Verification): string[] {
  return [
    `Verify counting on ${v.binding_name}: ${v.model_file} · ${v.outcome} (${v.basis}) · ${v.dispatches} dispatches`,
    ...v.probes.map((p, i) => {
      const total = p.prompt_n + p.cache_n;
      const verdict = p.matches ? "match" : "MISMATCH";
      const probe = `probe ${i + 1}`;
      if (v.runtime === "mlx" || v.runtime === "lamq")
        return `${probe}: own count ${p.native} · server reported ${total} input tokens (${p.cache_n} reused) · ${verdict}`;
      if (v.runtime === "llama-server")
        return `${probe}: native ${p.native} · prompt_n ${p.prompt_n} + cache_n ${p.cache_n} = ${total} · ${verdict}`;
      return `${probe}: own count ${p.native} · recorded input total ${total} · runtime unrecorded · ${verdict}`;
    }),
  ];
}

function ThemeIcon({ theme }: { theme: Theme }) {
  if (theme === "light") return <IconPaper />;
  if (theme === "dark") return <IconNight />;
  return <IconSystemTheme />;
}

/** Active pinned notes pill in the running head (T44): shows when the open scope has pins. */
function PinsPill({
  pins,
  usage,
  onManage,
}: {
  pins: MemoryItem[];
  usage: PinUsage[];
  onManage?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => {
      if (!(e.target instanceof Node && root.current?.contains(e.target))) setOpen(false);
    };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);
  if (!pins.length) return null;
  const used = usage.reduce((sum, u) => sum + u.used, 0);
  const limit = usage.reduce((sum, u) => sum + u.limit, 0);
  return (
    <div className={`pin-pill${open ? " open" : ""}`} ref={root}>
      <button type="button" className="toggle pin-btn" aria-pressed={open}
        title="Pinned notes sent with every turn in this scope (click to inspect)"
        onClick={() => setOpen((o) => !o)}>
        <IconPin size={12} />
        <span>{pins.length} pin{pins.length === 1 ? "" : "s"}</span>
        {limit > 0 && <span className="pin-chars">{used.toLocaleString("en-US")}/{limit.toLocaleString("en-US")}</span>}
      </button>
      {open && (
        <div className="pin-pop" role="dialog" aria-label="Active pinned notes"
          onKeyDown={(e) => e.key === "Escape" && setOpen(false)}>
          <div className="pin-pop-head">
            <span>Active pins in scope</span>
            {limit > 0 && <span>{used.toLocaleString("en-US")} / {limit.toLocaleString("en-US")} chars</span>}
          </div>
          <div className="pin-pop-list">
            {pins.map((p) => (
              <div key={p.id} className="pin-pop-item">
                <div className="meta">{p.short_id} · {p.scope}</div>
                <div className="pin-pop-text">{p.original_text}</div>
              </div>
            ))}
          </div>
          {onManage && (
            <button type="button" className="link pin-pop-manage" onClick={() => { setOpen(false); onManage(); }}>
              Manage in Memory
            </button>
          )}
        </div>
      )}
    </div>
  );
}

/** The top bar (T17): the conversation's title, the status dot, the interactive runtime readout, theme, edition, Zen, Proof view, Notices and Panels. */
export function Bar({
  bindings,
  binding,
  busy,
  conversation,
  panelsOpen,
  onPanels,
  onPalette,
  notices,
  proof,
  onProof,
  runtimeOpen,
  onRuntime,
  theme = "system",
  onTheme,
  edition = "cobalt",
  onEdition,
  zen = false,
  onZen,
  activePins = [],
  pinUsage = [],
  onOpenMemory,
  pendingCandidates = 0,
}: {
  proof?: boolean;
  onProof?: () => void;
  runtimeOpen?: boolean;
  onRuntime?: () => void;
  theme?: Theme;
  onTheme?: () => void;
  edition?: Edition;
  onEdition?: () => void;
  zen?: boolean;
  onZen?: () => void;
  activePins?: MemoryItem[];
  pinUsage?: PinUsage[];
  onOpenMemory?: () => void;
  pendingCandidates?: number;
  bindings: Binding[];
  binding: string;
  busy: boolean;
  conversation: Conversation | null;
  panelsOpen?: boolean;
  onPanels?: () => void;
  onPalette?: () => void;
  notices?: ReactNode;
}) {
  const b = bindings.find((x) => x.name === binding);
  return (
    <header className="bar">
      <div className="bar-row">
        <span className={`dot ${busy ? "busy" : b?.ready ? "on" : "off"}`} aria-hidden="true" />
        {conversation && <Sigil id={conversation.id} size={20} project={conversation.project} />}
        <h1 className="title">{conversation ? (conversation.title ?? "(untitled)") : "No conversation open"}</h1>
        <div className="bar-end">
          {onPalette && (
            <button type="button" className="keys" aria-label="Command palette" title={`Command palette (${MOD}+K)`}
              onClick={onPalette}>
              <kbd>{MOD}</kbd>
              <kbd>K</kbd>
            </button>
          )}
          <PinsPill pins={activePins} usage={pinUsage} onManage={onOpenMemory} />
          {notices}
          {onTheme && (
            <button type="button" className="icon theme-btn" aria-label={`Theme: ${THEME_LABELS[theme]}`}
              title={`Theme: ${THEME_LABELS[theme]} (click to cycle System, Paper, Night)`} onClick={onTheme}>
              <ThemeIcon theme={theme} />
            </button>
          )}
          {onEdition && (
            <button type="button" className={`icon edition-btn ed-${edition}`} aria-label={`Ink edition: ${EDITION_LABELS[edition]}`}
              title={`Ink edition: ${EDITION_LABELS[edition]} (click to cycle Cobalt, Copyedit Vermilion, Studio Brass)`} onClick={onEdition}>
              <IconInk />
            </button>
          )}
          {onZen && (
            <button type="button" className="icon zen-btn" aria-pressed={zen} aria-label={zen ? "Exit focus reading" : "Focus reading"}
              title={zen ? "Exit focus reading (Z)" : "Focus reading dossier (Z)"} onClick={onZen}>
              <IconZen />
            </button>
          )}
          {onRuntime && (
            <button type="button" className="toggle runtime-btn" aria-pressed={Boolean(runtimeOpen)} onClick={onRuntime}
              title="Models, maintenance, settings for this run, and cache controls">
              <IconSliders size={13} />
              <span>Runtime</span>
            </button>
          )}
          {onProof && (
            <button type="button" className="toggle" aria-pressed={Boolean(proof)} onClick={onProof}
              title="Sentences that cite a sent source in full ink, the rest lighter. It shows what is cited, not what is true.">
              Proof view
            </button>
          )}
          {onPanels && (
            <button type="button" className="toggle" aria-pressed={panelsOpen} onClick={onPanels}
              title={pendingCandidates > 0 ? `The turn in focus, sources, and saved memory (${pendingCandidates} suggested to review)` : "The turn in focus, sources, and saved memory"}>
              Panels
              {pendingCandidates > 0 && <span className="tab-badge" aria-hidden="true">{pendingCandidates}</span>}
            </button>
          )}
        </div>
      </div>
      {onRuntime ? (
        <button type="button" className="meta readout readout-btn" onClick={onRuntime}
          title="Open Runtime: models, maintenance, and settings">
          {bindingText(b)}
        </button>
      ) : (
        <div className="meta readout">{bindingText(b)}</div>
      )}
    </header>
  );
}

/** Editorial Frontispiece shown when no conversation is open: monograph broadsheet cover with active binding specs, pins, inline project pills, and system prompt. */
export function Frontispiece({
  binding,
  settings,
  projects = [],
  next,
  onNext,
  onOpenRuntime,
  activePins = [],
  pinUsage = [],
}: {
  binding?: Binding;
  settings?: HarnessSettings | null;
  projects?: string[];
  next?: NextOptions;
  onNext?: (next: NextOptions) => void;
  onOpenRuntime?: () => void;
  activePins?: MemoryItem[];
  pinUsage?: PinUsage[];
}) {
  const [systemOpen, setSystemOpen] = useState(Boolean(next?.system));
  const library = settings?.web?.library ?? null;
  const knownProjects = [...new Set(projects.filter(Boolean))].sort((a, b) => a.localeCompare(b));
  const pinChars = pinUsage.reduce((n, u) => n + u.used, 0);
  const pinLimit = pinUsage.reduce((n, u) => n + u.limit, 0);

  return (
    <section className="frontispiece" aria-label="New conversation sheet">
      <div className="fp-eyebrow">
        <span>chat-harness · local folio</span>
        {binding?.destination && <span>{binding.destination}</span>}
      </div>
      <div className="fp-lead">
        <span className="fp-mark" aria-hidden="true">¶</span>
        <div className="fp-copy">
          <h2 className="fp-heading">Open a conversation, or send a message to start one.</h2>
          <p className="meta fp-sub">
            Every turn runs under frozen context limits. Citations, numbers, and links are checked deterministically;{" "}
            <kbd>{MOD}</kbd>+<kbd>K</kbd> opens the command index.
          </p>
        </div>
      </div>

      {binding && (
        <div className="fp-grid">
          <div className="fp-card fp-primary">
            <div className="fp-card-head">
              <span className="fp-kicker">Active binding</span>
              {binding.input_counting && (
                <span className={`fp-badge ${binding.input_counting === "exact" ? "exact" : "estimate"}`}>
                  counting: {binding.input_counting}
                </span>
              )}
              {onOpenRuntime && (
                <button type="button" className="link fp-link" onClick={onOpenRuntime}>
                  Configure runtime
                </button>
              )}
            </div>
            <div className="fp-model">{binding.detects ? (binding.model?.file ?? "no model loaded") : (binding.model_id ?? binding.name)}</div>
            <div className="fp-specs meta">
              <span>destination: {binding.destination ?? "not recorded"}</span>
              {binding.counting_basis && <span>{binding.counting_basis}</span>}
            </div>
          </div>

          {binding.context && (
            <div className="fp-card">
              <span className="fp-kicker">Frozen allowances</span>
              <div className="fp-model">{binding.context.input_allowance.toLocaleString("en-US")} input tokens</div>
              <div className="fp-specs meta">
                <span>working: {binding.context.working.toLocaleString("en-US")}</span>
                <span>reserve: {binding.context.output_reserve.toLocaleString("en-US")}</span>
                <span>margin: {binding.context.margin.toLocaleString("en-US")}</span>
              </div>
            </div>
          )}

          {library && (
            <div className="fp-card">
              <span className="fp-kicker">Local library</span>
              <div className="fp-model">
                library: {library.indexed ? `${library.files} file${library.files === 1 ? "" : "s"} (${library.passages} passages)` : "not indexed"}
              </div>
              <div className="fp-specs meta">
                <span>roots: {library.roots.join(", ")}</span>
                {library.file_code && <span>code: {library.file_code}</span>}
              </div>
            </div>
          )}

          {activePins.length > 0 && (
            <div className="fp-card">
              <span className="fp-kicker">Pinned in scope</span>
              <div className="fp-model">{activePins.length} note{activePins.length === 1 ? "" : "s"} pinned</div>
              <div className="fp-specs meta">
                {pinLimit > 0 && <span>{pinChars.toLocaleString("en-US")} of {pinLimit.toLocaleString("en-US")} characters</span>}
                <span>sent on every turn</span>
              </div>
            </div>
          )}
        </div>
      )}

      {next && onNext && (
        <div className="fp-options">
          <div className="fp-row">
            <span className="fp-kicker">Scope</span>
            <div className="fp-pills" role="group" aria-label="Project scope">
              <button type="button" className="fp-pill" aria-pressed={next.project.trim() === ""}
                onClick={() => onNext({ ...next, project: "" })}>
                General
              </button>
              {knownProjects.map((p) => (
                <button key={p} type="button" className="fp-pill" aria-pressed={next.project.trim() === p}
                  onClick={() => onNext({ ...next, project: p })}>
                  {p}
                </button>
              ))}
              <input className="fp-project-input" aria-label="New conversation project"
                placeholder="or type project…" value={next.project}
                onChange={(e) => onNext({ ...next, project: e.target.value })} />
            </div>
          </div>
          <div className="fp-row">
            <button type="button" className="link fp-sys-toggle" aria-expanded={systemOpen}
              onClick={() => setSystemOpen((o) => !o)}>
              {systemOpen || next.system.trim() ? "System instructions" : "+ Add system instructions"}
            </button>
            {(systemOpen || Boolean(next.system)) && (
              <textarea className="fp-sys-box" aria-label="New conversation system prompt" rows={2}
                placeholder="System instructions for this conversation (optional; counted as required input)"
                value={next.system} onChange={(e) => onNext({ ...next, system: e.target.value })} />
            )}
          </div>
        </div>
      )}
    </section>
  );
}

/** What the process runs under that changes what a turn does (T21, T25): offline, the library, computed answers.
 * Read from `GET /api/settings`; a chip appears only for something that is on or missing. */
export function SettingsChips({ settings }: { settings: HarnessSettings | null }) {
  if (!settings) return null;
  const web = settings.web;
  const library = web?.library ?? null;
  return (
    <>
      {web && !web.online && (
        <span className="chip static warn" title="[web] enabled = false: no search and no page fetch leave this machine">
          offline: local documents only
        </span>
      )}
      {library && (
        <span className={`chip static${library.indexed ? "" : " warn"}`}
          title={library.indexed
            ? `Folders: ${library.roots.join(", ")} · ${library.passages} passages · read by a local model only`
            : "Run: python -m chat_harness library index"}>
          {library.indexed
            ? `library: ${library.files} file${library.files === 1 ? "" : "s"}, indexed ${(library.built_at ?? "").slice(0, 10)}`
            : "library: not indexed yet"}
        </span>
      )}
      {library?.indexed && library.file_code !== library.file_code_wanted && (
        <span className="chip static warn"
          title={`The index was built with file_code = "${library.file_code}"; the config now says "${library.file_code_wanted}". Run: python -m chat_harness library index`}>
          library: code blocks {library.file_code} until reindexed
        </span>
      )}
      {settings.computed.length > 0 && (
        <span className="chip static" title="[computed] kinds: these are answered by the harness, with no model call">
          computed: {settings.computed.join(", ")}
        </span>
      )}
      {(settings.changed?.length ?? 0) > 0 && (
        <span className="chip static warn" title={`Changed in the Settings tab since the app started: ${settings.changed.join(", ")}. The config file is unchanged.`}>
          {settings.changed.length} setting{settings.changed.length === 1 ? "" : "s"} changed for this run
        </span>
      )}
    </>
  );
}

const WEB_MODES: readonly [WebMode, string][] = [
  ["off", "Off"],
  ["auto", "Auto"],
  ["on", "On"],
];

function WebSwitch({ value, disabled = false, onChange, title }: {
  value: WebMode; disabled?: boolean; onChange: (mode: WebMode) => void; title?: string;
}) {
  return (
    <span className="chip web-chip" title={title}>
      <span className="chip-label">Web</span>
      <span className="web-seg" role="group" aria-label="Web mode">
        {WEB_MODES.map(([mode, label]) => (
          <button key={mode} type="button" className="web-opt" aria-pressed={value === mode} disabled={disabled}
            onClick={() => mode !== value && onChange(mode)}>
            {label}
          </button>
        ))}
      </span>
    </span>
  );
}

/** The command bar's chips (T17): interactive controls in the primary strip, read-only ambient state in a quiet colophon. */
export function Chips({
  bindings,
  binding,
  busy,
  conversation,
  onBinding,
  onMemory,
  onWeb,
  onVerify,
  onLoadModel,
  settings,
  next,
  onNext,
  showColophon = true,
}: {
  settings?: HarnessSettings | null;
  /** With no conversation open: the options the first message's conversation starts with (the sidebar's too). */
  next?: NextOptions;
  onNext?: (options: NextOptions) => void;
  bindings: Binding[];
  binding: string;
  busy: boolean;
  conversation: Conversation | null;
  onBinding: (name: string) => void;
  onMemory: (enabled: boolean) => void;
  onWeb: (mode: WebMode) => void;
  onVerify: () => void;
  onLoadModel?: () => void;
  /** False when the app renders ambient state in the bottom StatusFloor instead of inside the composer. */
  showColophon?: boolean;
}) {
  const b = bindings.find((x) => x.name === binding);
  const grants = conversation?.grants.filter((g) => g.revoked_at === null) ?? [];
  // A detecting binding with nothing read has no model to chat with yet: point at the Models tab.
  const managed = bindings.filter((x) => x.detects || x.runtime === "mlx" || x.runtime === "lamq");
  const unloaded = managed.length > 0 && managed.every((x) => !x.ready);
  const hasSettingsColophon = Boolean(
    settings && (
      (settings.web && (!settings.web.online || settings.web.library !== null)) ||
      settings.computed.length > 0 ||
      (settings.changed?.length ?? 0) > 0
    ),
  );
  const hasColophon = showColophon && (Boolean(conversation) || hasSettingsColophon);

  return (
    <div className="chips-area">
      {conversation && !conversation.memory_enabled && <div className="meta warn">{MEMORY_OFF}</div>}
      <div className="chips">
        <label className="chip">
          <span className="chip-label">Model</span>
          <select aria-label="Model" value={binding} disabled={busy} onChange={(e) => onBinding(e.target.value)}>
            {bindings.map((x) => (
              <option key={x.name} value={x.name} disabled={!x.ready} title={x.problem ?? ""}>
                {bindingLabel(x)}
              </option>
            ))}
          </select>
        </label>
        {unloaded && onLoadModel && (
          <button type="button" className="cta" onClick={onLoadModel}>
            Load a model
          </button>
        )}
        {!unloaded && onLoadModel && bindings.some((x) => x.destination === "local") && (
          <button type="button" disabled={busy} onClick={onLoadModel} title="Switch, reload, or unload local models">Switch model</button>
        )}
        {canVerify(b) && (
          <button type="button" disabled={busy} onClick={onVerify} title={verifyTitle(b!)}>
            Verify counting
          </button>
        )}
        {!conversation && next && onNext && (
          <>
            <WebSwitch value={next.web} disabled={busy} title="For the conversation your first message starts"
              onChange={(mode) => onNext({ ...next, web: mode })} />
            <label className="chip check" title="For the conversation your first message starts">
              <input type="checkbox" checked={next.memory} onChange={(e) => onNext({ ...next, memory: e.target.checked })} />
              Remember across chats
            </label>
          </>
        )}
        {conversation && (
          <>
            <WebSwitch value={conversation.web_mode} disabled={busy} onChange={onWeb} />
            <label className="chip check">
              <input type="checkbox" checked={conversation.memory_enabled} onChange={(e) => onMemory(e.target.checked)} />
              Remember across chats
            </label>
          </>
        )}
      </div>
      {hasColophon && (
        <div className="colophon">
          {conversation && (
            <span className="chip static">scope: General{conversation.project ? ` + project ${conversation.project}` : ""}</span>
          )}
          {grants.length > 0 && <span className="chip static">granted: {grants.map((g) => g.host).join(", ")}</span>}
          <SettingsChips settings={settings ?? null} />
        </div>
      )}
    </div>
  );
}

/** The last stored turn's admitted input against its input allowance, as stored (T17). Never a prediction for the
 * draft: before a turn is stored there is nothing to show. */
export function ContextMeter({ diagnostics, problem = false }: { diagnostics: Diagnostics | null; problem?: boolean }) {
  const title = "The last stored turn's admitted input against its input allowance, as stored";
  const missing = (
    <span className="meter" title={title}>
      <span className="meter-label">context</span>
      <span className="count missing">not recorded</span>
    </span>
  );
  if (!diagnostics) return problem ? missing : null;
  const admitted = [...diagnostics.attempts].reverse().find((a) => a.admitted_input)?.admitted_input;
  const allowance = diagnostics.context?.input_allowance;
  if (!admitted || allowance === undefined || allowance === null) return missing;
  const share = allowance > 0 ? Math.min(1, admitted.value / allowance) : 1;
  return (
    <span className="meter" title={`${title} (turn ${diagnostics.seq})`}>
      <span className="meter-label">context</span>
      <span className="meter-track" aria-hidden="true">
        <span className="meter-fill" style={{ "--share": share.toFixed(4) } as CSSProperties} />
      </span>
      <span className={`count ${admitted.exactness}`} data-exactness={admitted.exactness}>
        {admitted.value} / {allowance} ({admitted.method}, {admitted.exactness})
      </span>
    </span>
  );
}

/** Razor-thin running footer colophon along the bottom edge of the workspace: ambient scope, grants, library, computed, and reading shortcuts. */
export function StatusFloor({
  conversation,
  settings,
  activePins = 0,
}: {
  conversation: Conversation | null;
  settings: HarnessSettings | null;
  activePins?: number;
}) {
  const grants = conversation?.grants.filter((g) => g.revoked_at === null) ?? [];
  const hasSettings = Boolean(
    settings && (
      (settings.web && (!settings.web.online || settings.web.library !== null)) ||
      settings.computed.length > 0 ||
      (settings.changed?.length ?? 0) > 0
    ),
  );
  if (!conversation && !hasSettings && activePins === 0) return null;
  return (
    <footer className="status-floor" aria-label="Workspace status">
      <div className="sf-left">
        {conversation && (
          <span className="chip static">scope: General{conversation.project ? ` + project ${conversation.project}` : ""}</span>
        )}
        {grants.length > 0 && <span className="chip static">granted: {grants.map((g) => g.host).join(", ")}</span>}
        {activePins > 0 && <span className="chip static">pinned: {activePins} active</span>}
        <SettingsChips settings={settings} />
      </div>
      <div className="sf-right" aria-hidden="true">
        <span>j/k turns</span>
        <span>[/] sentences</span>
        <span>p proof</span>
        <span>z focus</span>
        <span>{MOD}K index</span>
      </div>
    </footer>
  );
}

/** Living 2px hairline gauge integrated into the top border of the Drafting Dock. */
export interface DockGauge {
  share: number;
  exactness: Exactness;
  label: string;
}

export function Composer({
  busy,
  onSend,
  onStop,
  onRetry,
  canRetry,
  chips,
  meter,
  gauge,
  attachment,
  onAttach,
  onDetach,
  draft,
  givenBack,
  attaching,
  activeFile = null,
  onOpenActiveFile,
  onClearActiveFile,
}: {
  busy: boolean;
  attachment?: PendingAttachment | null; // T27: the file waiting for the next message, as the server holds it
  onAttach?: (file: File, others?: number) => void; // `others`: how many more files were offered and left out
  onDetach?: () => void;
  /** Whose unsent message this box holds (drafts.ts): a conversation's id, or NEW_DRAFT. Absent: nothing is kept. */
  draft?: string;
  /** A message handed back unsent, for the box whose draft key it names; a new object each time it is given back. */
  givenBack?: { text: string; draft: string } | null;
  /** The name of a file still being sent to the server and read (T27); a message sent meanwhile waits for it. */
  attaching?: string | null;
  /** Whether a turn exists to retry; undefined in standalone tests keeps Retry shown. */
  canRetry?: boolean;
  onSend: (text: string) => void;
  onStop: () => void;
  onRetry: () => void;
  chips?: ReactNode;
  meter?: ReactNode;
  gauge?: DockGauge | null;
  activeFile?: ActiveFileSummary | null;
  onOpenActiveFile?: () => void;
  onClearActiveFile?: () => void;
}) {
  const [text, setText] = useState(() => (draft ? readDraft(draft) : ""));
  const held = useRef(draft);
  useEffect(() => {
    const before = held.current;
    held.current = draft;
    if (before === draft || !draft) return;
    const stored = readDraft(draft);
    // What was typed before a conversation existed goes with the conversation that then opens.
    if (before === NEW_DRAFT && !stored) {
      setText((typed) => {
        writeDraft(draft, typed);
        removeDraft(NEW_DRAFT);
        return typed;
      });
    } else setText(stored);
  }, [draft]);
  useEffect(() => {
    if (!givenBack) return;
    // The message goes back in front of anything typed since; into this box when it is the message's, else its draft.
    const back = (typed: string) => (typed.trim() ? `${givenBack.text}\n${typed}` : givenBack.text);
    if (givenBack.draft === held.current) {
      setText((typed) => {
        const value = back(typed);
        writeDraft(givenBack.draft, value);
        return value;
      });
    } else writeDraft(givenBack.draft, back(readDraft(givenBack.draft)));
  }, [givenBack]);
  const type = (value: string) => {
    setText(value);
    if (draft) writeDraft(draft, value);
  };
  const picker = useRef<HTMLInputElement>(null);
  // T27: a file dropped on the message box, or pasted into it, is attached as the button attaches one.
  const [dropping, setDropping] = useState(false);
  const carriesFiles = (data: DataTransfer | null) => Boolean(data && [...data.types].includes("Files"));
  const take = (files: FileList | null | undefined) => {
    if (files && files.length > 0 && onAttach && !busy) onAttach(files[0], files.length - 1);
  };
  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    if (!text.trim() || busy) return;
    onSend(text);
    type("");
  };
  const key = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && event.keyCode !== 229) {
      event.preventDefault();
      submit();
    }
  };
  const showRetry = canRetry !== false;
  return (
    <form className="composer" onSubmit={submit}>
      <div className={`composer-box${dropping ? " dropping" : ""}`}
        onDragOver={(e) => {
          if (!onAttach || busy || !carriesFiles(e.dataTransfer)) return;
          e.preventDefault(); // allow the drop
          setDropping(true);
        }}
        onDragLeave={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDropping(false);
        }}
        onDrop={(e) => {
          if (!carriesFiles(e.dataTransfer)) return;
          e.preventDefault(); // never let the browser open the file in place of the app
          setDropping(false);
          take(e.dataTransfer.files);
        }}>
        {gauge && (
          <div className={`dock-gauge ${gauge.exactness}`} aria-hidden="true" title={gauge.label}>
            <span className="dock-gauge-fill" style={{ "--share": gauge.share.toFixed(4) } as CSSProperties} />
          </div>
        )}
        {activeFile && (
          <div className="workspace-chip" role="status">
            <span>Editing: {activeFile.name} · rev {activeFile.revision}</span>
            <button type="button" onClick={onOpenActiveFile}>Open</button>
            <button type="button" aria-label="Pause file editing" title="Pause editing this file in follow-up messages"
              onClick={onClearActiveFile}>×</button>
          </div>
        )}
        {chips}
        {attaching && (
          <div className="attached pending" role="status">
            <span className="attached-name">{attaching}</span>
            <span className="attached-note">reading the file… a message sent now waits for it</span>
          </div>
        )}
        {attachment && !attaching && (
          <div className="attached" role="status">
            <span className="attached-name">{attachment.name}</span>
            <span className="attached-note">
              {attachment.passages} passage{attachment.passages === 1 ? "" : "s"} · goes with your next message, to a local model only
            </span>
            <button type="button" className="link" onClick={onDetach} aria-label={`Remove ${attachment.name}`}>
              Remove
            </button>
          </div>
        )}
        <textarea aria-label="Message" rows={2} placeholder="Message" value={text}
          onChange={(e) => type(e.target.value)} onKeyDown={key}
          onPaste={(e) => {
            // Only a paste that is a file and nothing else: text copied from a document often carries a
            // picture of itself too, and that paste is text.
            const data = e.clipboardData;
            if (!onAttach || busy || data.files.length === 0 || data.getData("text/plain")) return;
            e.preventDefault();
            take(data.files);
          }} />
        <div className="composer-bar">
          <span className="composer-status">
            {meter}
            <span className="hint">
              <kbd>Enter</kbd> send · <kbd>Shift</kbd>+<kbd>Enter</kbd> new line · <kbd>{MOD}</kbd>+<kbd>K</kbd> commands
            </span>
          </span>
          {onAttach && (
            <>
              <input ref={picker} type="file" hidden aria-label="File to attach" accept=".md,.txt,.html,.htm,.pdf"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) onAttach(file);
                  e.target.value = ""; // the same file can be chosen again
                }} />
              <button type="button" className="attach-btn" disabled={busy} onClick={() => picker.current?.click()}
                aria-label="Attach file"
                title="Send one file (.md, .txt, .html, .pdf) with your next message. Its text goes to a local model only.">
                <IconAttach />
                <span>Attach file</span>
              </button>
            </>
          )}
          {showRetry && (
            <button type="button" disabled={busy} onClick={onRetry}>
              Retry
            </button>
          )}
          <button type="button" className="stop-btn" disabled={!busy} onClick={onStop}>
            Stop
          </button>
          <button className="primary" type="submit" disabled={busy}>
            Send
          </button>
        </div>
      </div>
    </form>
  );
}
