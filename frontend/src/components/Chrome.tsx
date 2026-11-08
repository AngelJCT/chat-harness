// The conversation list (with archive and delete, T16), the top bar, and the composer.

import { useEffect, useImperativeHandle, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode,
  type Ref } from "react";
import { createPortal } from "react-dom";
import { get, path, request } from "../api";
import type { Binding, Conversation, ConversationSummary, DeletionPreview, DeletionResult, Diagnostics, Verification,
  WebMode } from "../types";
import { MOD } from "./Log";
import { StatusLine, type Status } from "./MemoryPanel";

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
const count = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

/** What the delete confirmation says, from the store's own counts (T16). Optional lines are null when they do not apply. */
export function deletionText(targets: Target[], previews: DeletionPreview[]) {
  const one = targets.length === 1;
  const notes = previews.reduce((n, p) => n + p.notes, 0);
  const examples = previews.reduce((n, p) => n + p.examples, 0);
  const hosts = [...new Set(previews.flatMap((p) => p.hosts))];
  const learned = [notes > 0 && count(notes, "note"), examples > 0 && count(examples, "example")].filter(Boolean).join(" and ");
  return {
    heading: one ? `Delete "${targets[0].title}"?` : `Delete ${targets.length} conversations?`,
    gone: `${one ? "Its" : "Their"} messages, answers, search queries and sources are removed from this app's database ` +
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
          »
        </button>
        <button type="button" className="primary square" aria-label="Start new conversation" title="New conversation"
          onClick={onCreate}>
          +
        </button>
        {onSearch && (
          <button type="button" className="square" aria-label="Search conversations and actions"
            title={`Command palette (${MOD}+K)`} onClick={onSearch}>
            ⌕
          </button>
        )}
        {open && (
          <span className="rail-mark" title={titleOf(open)} aria-label={`Open: ${titleOf(open)}`}>
            {titleOf(open).trim().charAt(0).toUpperCase() || "·"}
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
            ⋯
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
            «
          </button>
        </div>
        <div className="new-row">
          <button type="button" className="primary" aria-label="Start new conversation" onClick={onCreate}>
            New conversation
          </button>
          {onSearch && (
            <button type="button" className="square" aria-label="Search conversations and actions"
              title={`Command palette (${MOD}+K)`} onClick={onSearch}>
              ⌕
            </button>
          )}
        </div>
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
  off: "Web is off for this conversation: nothing is searched or fetched",
  auto: "Web is Auto: factual-looking messages are searched (D10 rules); each turn says why or why not",
  on: "Web is On: every message is searched as written",
};
export const webText = (mode: WebMode) => WEB_TEXT[mode];

export const MEMORY_OFF =
  "Remember across chats is off for this conversation: it retrieves no memory and saves none, and it is not read " +
  "for suggested notes; its own history is still kept";

/** The picker's entry: a detecting binding names the file llama-server has loaded (T13a). */
export function bindingLabel(x: Binding): string {
  const where = x.detects ? (x.model?.file ?? "model not read") : (x.destination ?? "?");
  return `${x.name} · ${where}${x.ready ? "" : " (not ready)"}`;
}

/** What the binding will do now, from the server's view of it. */
export function bindingText(b: Binding | undefined): string {
  if (!b) return "no binding is ready to chat";
  if (!b.ready || !b.context) return b.problem ?? "not ready";
  const c = b.context;
  const allowance = `input allowance ${c.input_allowance} of working ${c.working}`;
  if (!b.detects || !b.model) {
    return `${b.model_id} · answers generated: ${b.destination} · counting ${b.input_counting} · ${allowance}`;
  }
  const cut = c.cut ? ` (cut from ${c.profile_working})` : "";
  return (
    `${b.model.file} · answers generated: ${b.destination} · capacity ${c.capacity}, read from llama-server ` +
    `${c.capacity_read_at} · ${allowance}${cut} · counting ${b.input_counting} (${b.counting_basis})`
  );
}

/** A Verify counting record, as the server stored it. */
export function verificationLines(v: Verification): string[] {
  return [
    `Verify counting on ${v.binding_name}: ${v.model_file} · ${v.outcome} (${v.basis}) · ${v.dispatches} dispatches`,
    ...v.probes.map(
      (p, i) =>
        `probe ${i + 1}: native ${p.native} · prompt_n ${p.prompt_n} + cache_n ${p.cache_n} = ` +
        `${p.prompt_n + p.cache_n} · ${p.matches ? "match" : "MISMATCH"}`,
    ),
  ];
}

/** The top bar (T17): the conversation's title, the status dot, the binding readout, Notices and Panels. */
export function Bar({
  bindings,
  binding,
  busy,
  conversation,
  panelsOpen,
  onPanels,
  onPalette,
  notices,
}: {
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
        <h1 className="title">{conversation ? (conversation.title ?? "(untitled)") : "No conversation open"}</h1>
        <div className="bar-end">
          {onPalette && (
            <button type="button" className="keys" aria-label="Command palette" title={`Command palette (${MOD}+K)`}
              onClick={onPalette}>
              <kbd>{MOD}</kbd>
              <kbd>K</kbd>
            </button>
          )}
          {notices}
          {onPanels && (
            <button type="button" className="toggle" aria-pressed={panelsOpen} onClick={onPanels}
              title="The turn in focus, memory, suggested notes, models, maintenance">
              Panels
            </button>
          )}
        </div>
      </div>
      <div className="meta readout">{bindingText(b)}</div>
    </header>
  );
}

/** The command bar's chips (T17): the model, and the open conversation's web mode, memory switch, scope and grants. */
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
}: {
  bindings: Binding[];
  binding: string;
  busy: boolean;
  conversation: Conversation | null;
  onBinding: (name: string) => void;
  onMemory: (enabled: boolean) => void;
  onWeb: (mode: WebMode) => void;
  onVerify: () => void;
  onLoadModel?: () => void;
}) {
  const b = bindings.find((x) => x.name === binding);
  const grants = conversation?.grants.filter((g) => g.revoked_at === null) ?? [];
  // A detecting binding with nothing read has no model to chat with yet: point at the Models tab.
  const unloaded = bindings.some((x) => x.detects && !x.ready);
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
        {b?.detects && b.ready && (
          <button type="button" disabled={busy} onClick={onVerify}
            title="Compare llama-server's own count with what it processes, on the loaded model (two short requests)">
            Verify counting
          </button>
        )}
        {conversation && (
          <>
            <label className="chip">
              <span className="chip-label">Web</span>
              <select aria-label="Web mode" value={conversation.web_mode} onChange={(e) => onWeb(e.target.value as WebMode)}>
                <option value="auto">Auto</option>
                <option value="on">On</option>
                <option value="off">Off</option>
              </select>
            </label>
            <label className="chip check">
              <input type="checkbox" checked={conversation.memory_enabled} onChange={(e) => onMemory(e.target.checked)} />
              Remember across chats
            </label>
            <span className="chip static">scope: General{conversation.project ? ` + project ${conversation.project}` : ""}</span>
            {grants.length > 0 && <span className="chip static">granted: {grants.map((g) => g.host).join(", ")}</span>}
          </>
        )}
      </div>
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
        <span className="meter-fill" style={{ width: `${(share * 100).toFixed(1)}%` }} />
      </span>
      <span className={`count ${admitted.exactness}`} data-exactness={admitted.exactness}>
        {admitted.value} / {allowance} ({admitted.method}, {admitted.exactness})
      </span>
    </span>
  );
}

export function Composer({
  busy,
  onSend,
  onStop,
  onRetry,
  onReset,
  chips,
  meter,
}: {
  busy: boolean;
  onSend: (text: string) => void;
  onStop: () => void;
  onRetry: () => void;
  onReset: () => void;
  chips?: ReactNode;
  meter?: ReactNode;
}) {
  const [text, setText] = useState("");
  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    if (!text.trim() || busy) return;
    onSend(text);
    setText("");
  };
  const key = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  };
  return (
    <form className="composer" onSubmit={submit}>
      <div className="composer-box">
        {chips}
        <textarea aria-label="Message" rows={2} placeholder="Message" value={text}
          onChange={(e) => setText(e.target.value)} onKeyDown={key} />
        <div className="composer-bar">
          <span className="composer-status">
            {meter}
            <span className="hint">
              <kbd>Enter</kbd> send · <kbd>Shift</kbd>+<kbd>Enter</kbd> new line · <kbd>{MOD}</kbd>+<kbd>K</kbd> commands
            </span>
          </span>
          <button type="button" onClick={onReset} title="Erase llama-server's slot cache">
            Reset cache
          </button>
          <button type="button" disabled={busy} onClick={onRetry}>
            Retry
          </button>
          <button type="button" disabled={!busy} onClick={onStop}>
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
