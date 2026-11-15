// The command palette (T17): one search index over actions, conversations (with their Sigil marks), and saved notes.
// Shortcut hints render via CSS data-shortcut so option.textContent remains pure group + label.

import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Sigil } from "./Sigil";

export interface Command {
  id: string;
  label: string;
  group: string;
  run: () => void;
  stayOpen?: boolean;
  disabled?: boolean;
  /** Conversation id for rendering its Sigil mark beside the title. */
  sigilId?: string;
  /** Optional keyboard hint rendered via CSS ::after so textContent is unchanged. */
  shortcut?: string;
  /** Additional searchable terms (e.g. project or memory kind) that do not clutter the label. */
  keywords?: string;
}

/** Commands whose group, label, or keywords contain the query, ignoring case; an empty query keeps them all. */
export function matching(commands: Command[], query: string): Command[] {
  const q = query.trim().toLowerCase();
  if (!q) return commands;
  return commands.filter((c) => `${c.group} ${c.label} ${c.keywords ?? ""}`.toLowerCase().includes(q));
}

/** Highlights the first case-insensitive occurrence of `query` inside `text` without altering character sequence. */
function highlightLabel(text: string, query: string): ReactNode {
  const q = query.trim();
  if (!q) return text;
  const idx = text.toLowerCase().indexOf(q.toLowerCase());
  if (idx < 0) return text;
  return (
    <>
      {text.slice(0, idx)}
      <mark className="pal-hit">{text.slice(idx, idx + q.length)}</mark>
      {text.slice(idx + q.length)}
    </>
  );
}

export function Palette({ commands, onClose, loadOlder, problem }: {
  commands: Command[];
  onClose: () => void;
  loadOlder?: Command;
  problem?: string | null;
}) {
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const matches = matching(commands, query);
  // An older match may be on the next page even when the loaded titles give no results.
  const shown = loadOlder ? [...matches, loadOlder] : matches;
  const at = Math.min(active, Math.max(0, shown.length - 1));
  const activeId = shown[at]?.id;

  useEffect(() => {
    const back = document.activeElement as HTMLElement | null; // focus returns here when the palette closes
    input.current?.focus();
    return () => back?.focus?.();
  }, []);

  useEffect(() => {
    list.current?.querySelector<HTMLElement>(`[data-index="${at}"]`)?.scrollIntoView?.({ block: "nearest" });
  }, [at, activeId]);

  const run = (c: Command | undefined) => {
    if (!c || c.disabled) return;
    if (c.stayOpen) {
      setActive(0);
      input.current?.focus();
    } else {
      onClose();
    }
    c.run();
  };

  const key = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (shown.length) setActive((at + (e.key === "ArrowDown" ? 1 : shown.length - 1)) % shown.length);
    } else if (e.key === "Enter") {
      e.preventDefault();
      run(shown[at]);
    } else if (e.key === "Escape") {
      e.preventDefault();
      onClose();
    }
  };

  return createPortal(
    <div className="dialog-scrim palette-scrim" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="palette" role="dialog" aria-modal="true" aria-label="Command palette">
        <input ref={input} role="combobox" aria-label="Search conversations and actions" aria-expanded="true"
          aria-controls="palette-list" aria-activedescendant={shown.length ? `palette-${at}` : undefined}
          placeholder="Search conversations, notes, and actions" value={query} onKeyDown={key}
          onChange={(e) => {
            setQuery(e.target.value);
            setActive(0);
          }} />
        <ul id="palette-list" role="listbox" ref={list} aria-label="Commands">
          {matches.length === 0 && <li className="meta palette-none">No conversation or action matches</li>}
          {shown.map((c, i) => (
            <li key={c.id} id={`palette-${i}`} data-index={i} role="option" aria-selected={i === at}
              aria-disabled={c.disabled || undefined}
              onMouseMove={() => i !== at && setActive(i)} onClick={() => run(c)}>
              <span className="palette-group">{c.group}</span>
              <span className="palette-label">
                {c.sigilId && <Sigil id={c.sigilId} size={15} />}
                <span>{highlightLabel(c.label, query)}</span>
              </span>
              {c.shortcut && <span className="palette-shortcut" data-shortcut={c.shortcut} aria-hidden="true" />}
            </li>
          ))}
        </ul>
        {problem && <div role="status" className="meta bad palette-none">{problem}</div>}
      </div>
    </div>,
    document.body,
  );
}
