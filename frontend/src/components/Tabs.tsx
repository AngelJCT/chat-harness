import type { KeyboardEvent } from "react";

/** A tab strip. The arrow keys move to the next or previous tab and wrap; the selected tab is the only tab
 * stop. Each tab controls `tabpanel-<key>`; `badge` gives a count to show on a tab, 0 for none. */
export function Tabs<K extends string>({ tabs, value, onChange, idPrefix, label, className, badge }: {
  tabs: readonly (readonly [K, string])[];
  value: K;
  onChange: (tab: K) => void;
  idPrefix: string;
  label: string;
  className: string;
  badge?: (tab: K) => number;
}) {
  const keys = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    e.preventDefault();
    const at = tabs.findIndex(([k]) => k === value);
    const to = tabs[(at + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length][0];
    onChange(to);
    document.getElementById(`${idPrefix}${to}`)?.focus();
  };
  return (
    <div className={className} role="tablist" aria-label={label} onKeyDown={keys}>
      {tabs.map(([k, name]) => {
        const count = badge?.(k) ?? 0;
        return (
          <button key={k} type="button" role="tab" id={`${idPrefix}${k}`} aria-selected={value === k}
            aria-controls={`tabpanel-${k}`} tabIndex={value === k ? 0 : -1} onClick={() => onChange(k)}>
            {name}
            {count > 0 && <span className="tab-badge" aria-hidden="true">{count}</span>}
          </button>
        );
      })}
    </div>
  );
}
