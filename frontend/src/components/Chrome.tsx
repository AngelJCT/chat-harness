// The conversation list, the top bar, and the composer.

import { useState, type FormEvent, type KeyboardEvent, type ReactNode } from "react";
import type { Binding, Conversation, ConversationSummary, Verification, WebMode } from "../types";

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

export function Sidebar({
  conversations,
  current,
  options,
  onOptions,
  onOpen,
  onCreate,
}: {
  conversations: ConversationSummary[];
  current: string | null;
  options: NextOptions;
  onOptions: (options: NextOptions) => void;
  onOpen: (id: string) => void;
  onCreate: () => void;
}) {
  const { system, project, memory, web } = options;
  const set = (change: Partial<NextOptions>) => onOptions({ ...options, ...change });
  return (
    <aside className="sidebar">
      <header>
        <div className="brand">chat-harness</div>
        <button type="button" className="primary" aria-label="Start new conversation" onClick={onCreate}>
          New conversation
        </button>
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
      <ul className="conversations">
        {conversations.map((c) => (
          <li key={c.id} className={c.id === current ? "current" : ""}>
            <button type="button" onClick={() => onOpen(c.id)}>
              {c.title ?? "(untitled)"}
              <small>
                {c.answered}/{c.turns} answered · {c.updated_at.slice(0, 16).replace("T", " ")}
                {c.project ? ` · ${c.project}` : ""}
                {c.memory_enabled ? "" : " · memory off"}
              </small>
            </button>
          </li>
        ))}
      </ul>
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

export function Bar({
  bindings,
  binding,
  busy,
  conversation,
  onBinding,
  onMemory,
  onWeb,
  onVerify,
  onLoadModel,
  panelsOpen,
  onPanels,
  notices,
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
  panelsOpen?: boolean;
  onPanels?: () => void;
  notices?: ReactNode;
}) {
  const b = bindings.find((x) => x.name === binding);
  const grants = conversation?.grants.filter((g) => g.revoked_at === null) ?? [];
  // A detecting binding with nothing read has no model to chat with yet: point at the Models panel.
  const unloaded = bindings.some((x) => x.detects && !x.ready);
  return (
    <header className="bar">
      <div className="bar-row">
        <span className={`dot ${busy ? "busy" : b?.ready ? "on" : "off"}`} aria-hidden="true" />
        <label className="picker">
          <span className="label">Model</span>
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
        <div className="bar-end">
          {notices}
          {onPanels && (
            <button type="button" className="toggle" aria-pressed={panelsOpen} onClick={onPanels}
              title="Models, memory, suggested notes, maintenance, diagnostics">
              Panels
            </button>
          )}
        </div>
      </div>
      <div className="meta readout">{bindingText(b)}</div>
      {conversation && (
        <div className="bar-row settings">
          <label className="check">
            <input type="checkbox" checked={conversation.memory_enabled} onChange={(e) => onMemory(e.target.checked)} />
            Remember across chats
          </label>
          <span className="meta">scope: General{conversation.project ? ` + project ${conversation.project}` : ""}</span>
          <label className="picker">
            <span className="label">Web</span>
            <select aria-label="Web mode" value={conversation.web_mode} onChange={(e) => onWeb(e.target.value as WebMode)}>
              <option value="auto">Auto</option>
              <option value="on">On</option>
              <option value="off">Off</option>
            </select>
          </label>
          {grants.length > 0 && <span className="meta">granted: {grants.map((g) => g.host).join(", ")}</span>}
        </div>
      )}
      {conversation && !conversation.memory_enabled && <div className="meta warn">{MEMORY_OFF}</div>}
    </header>
  );
}

export function Composer({
  busy,
  onSend,
  onStop,
  onRetry,
  onReset,
}: {
  busy: boolean;
  onSend: (text: string) => void;
  onStop: () => void;
  onRetry: () => void;
  onReset: () => void;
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
        <textarea aria-label="Message" rows={2} placeholder="Message" value={text}
          onChange={(e) => setText(e.target.value)} onKeyDown={key} />
        <div className="composer-bar">
          <span className="hint">
            <kbd>Enter</kbd> send · <kbd>Shift</kbd>+<kbd>Enter</kbd> new line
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
