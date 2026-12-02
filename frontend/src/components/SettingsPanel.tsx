import { useRef, useState } from "react";
import { request } from "../api";
import type { HarnessSettings } from "../types";

type Web = NonNullable<HarnessSettings["web"]>;
type Context = HarnessSettings["context"];
type Change = { web?: Record<string, unknown>; computed?: string[]; context?: Record<string, unknown> };

const COMPUTED = ["arithmetic", "dates", "recall"] as const;

/** One switch of a section, by its name in `PATCH /api/settings`: a choice among `options`, or a checkbox,
 * which stands for the two values of `pair` when the setting is not a boolean. */
type Row<K extends string> = { name: K; label: string; note: string; options?: readonly string[]; pair?: readonly [on: string, off: string] };
type WebName = Exclude<keyof Web, "online" | "library"> | "enabled"; // the page reads `enabled` as `online`

const webRows = (web: Web, initialMinPassageWords: number | null): Row<WebName>[] => [
  { name: "enabled", label: "Online",
    note: "Off: no search and no page fetch leave this machine; the local library is still read." },
  { name: "coverage_trigger", label: "When the sources miss a key term", options: ["off", "no_passages", "boundary"],
    note: "no_passages: withhold the passages and say what none of them mentions. boundary: keep them and say so. off: send them as fitted." },
  { name: "corroboration", label: "Independent sources", options: ["off", "check", "instruct", "search"],
    note: "check: flag a cited number only one site carries. instruct: also ask the model to say so. search: also search once more, without that site, when everything came from one." },
  { name: "query_form", label: "Search query", options: ["message", "stripped"],
    note: "stripped: the query leaves out an opening greeting or request phrase. message: the message as written." },
  { name: "pronoun_subject", label: "Pronoun follow-ups",
    note: 'On: "When was it released?" is searched with the name from your previous searched message in place of "it". Off: such a message is not searched.' },
  { name: "library_cue", label: "Library for how-to requests", pair: ["procedural", "factual"],
    note: 'On: "How do I fix a leaking tap?" also reads your local library, with no web search for it. Off: the library is read only for the messages a web search would be made for.' },
  { name: "unread_page", label: "Replace a page that cannot be read", pair: ["next_result", "snippet"],
    note: "On: when a result's page fails to load or has no text, the next search result is read in its place, once. Off: only its search snippet is used." },
  { name: "fresh_pages", label: "Recheck pages for a question about now", pair: ["recheck", "cached"],
    note: 'On: for a message with a recency word ("latest", "current", "hoy"), a page read earlier in this run is rechecked before it is used again. Off: a copy up to its cache lifetime old is used as it is.' },
  { name: "result_dates", label: "Search provider's dates", pair: ["snippets", "off"],
    note: "On: the search asks for each result's date, and a result whose page was not read shows it, marked as the provider's. A page that was read shows only the dates it states. Off: the search request is unchanged." },
  { name: "selection", label: "Passage selection", options: ["bm25", "anchors"],
    note: "anchors: passages with the message's names, numbers and quoted phrases first, and fewer of them. bm25: as before." },
  { name: "min_passage_words", label: "Shortest passage (words)",
    options: [...new Set(["0", "8", ...(initialMinPassageWords !== null ? [String(initialMinPassageWords)] : []), String(web.min_passage_words)])],
    note: "A passage with fewer distinct content words is dropped unless it is its source's only one. 0: off." },
  { name: "entity_check", label: "Names in the answer",
    note: "On: after the answer, flag a name in a cited sentence that is in nothing the turn sent. The request is unchanged." },
  { name: "release_model", label: "Free the model while searching",
    note: "On: another conversation can be answered while this one searches and reads pages. It does not make a single conversation faster." },
];

const contextRows = (context: Context): Row<keyof Context>[] => [
  { name: "history_window", label: "History window", options: ["fit", "stepped"],
    note: `stepped: once history is being left out, it starts at a multiple of ${context.history_step} exchanges, so the start of the request stays the same for several turns and the server can reuse it. Sends up to ${context.history_step - 1} fewer exchanges. fit: as many as fit.` },
  { name: "history_digest", label: "List earlier messages",
    note: "On: when exchanges are left out, the request lists the opening words of your left-out messages. Written by the harness; no model is called." },
  { name: "evidence_fit", label: "Pass over a passage that does not fit", pair: ["pass_over", "stop"],
    note: "On: a source passage too large for the room left is passed over and the next one is tried. Off: the first passage that does not fit ends the selection, so nothing ranked after it is sent." },
];

/** One switch: its control, what it does, and whether it differs from what the process started with. */
function Setting({ label, note, changed, children }: { label: string; note: string; changed: boolean; children: React.ReactNode }) {
  return (
    <label className="setting">
      <span className="setting-head">
        <span className="setting-name">{label}</span>
        {children}
        {changed && <span className="setting-changed" title="Differs from the config file's value; lasts until the app stops">changed for this run</span>}
      </span>
      <span className="setting-note">{note}</span>
    </label>
  );
}

function Choice({ value, options, disabled, label, onChange }: {
  value: string; options: readonly string[]; disabled: boolean; label: string; onChange: (v: string) => void;
}) {
  return (
    <select aria-label={label} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
      {options.map((o) => <option key={o} value={o}>{o}</option>)}
    </select>
  );
}

function Toggle({ on, disabled, label, onChange }: { on: boolean; disabled: boolean; label: string; onChange: (v: boolean) => void }) {
  return <input type="checkbox" aria-label={label} checked={on} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />;
}

/** A section's rows. A number is sent as a number; a `pair` row sends the value its checkbox stands for. */
function Rows<K extends string>({ part, rows, values, changed, off, set }: {
  part: "web" | "context"; rows: Row<K>[]; values: Record<K, unknown>; changed: Set<string>; off: boolean;
  set: (name: string, value: unknown) => void;
}) {
  return (
    <>
      {rows.map(({ name, label, note, options, pair }) => {
        const value = values[name];
        return (
          <Setting key={name} label={label} note={note} changed={changed.has(`${part}.${name}`)}>
            {options ? (
              <Choice label={label} value={String(value)} options={options} disabled={off}
                onChange={(v) => set(name, typeof value === "number" ? Number(v) : v)} />
            ) : (
              <Toggle label={label} on={pair ? value === pair[0] : value === true} disabled={off}
                onChange={(v) => set(name, pair ? pair[v ? 0 : 1] : v)} />
            )}
          </Setting>
        );
      })}
    </>
  );
}

/** The switches of `PATCH /api/settings` (T31). Each change lasts until the app stops; the config file is not
 * written. Everything shown is what the server reported, never what was last clicked. */
export function SettingsPanel({ settings, busy, onChanged }: {
  settings: HarnessSettings | null; busy: boolean; onChanged: (s: HarnessSettings) => void;
}) {
  const [problem, setProblem] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const initialMinPassageWords = useRef<number | null>(null);
  if (initialMinPassageWords.current === null && settings?.web) {
    initialMinPassageWords.current = settings.web.min_passage_words;
  }
  if (!settings) return <div className="meta">Settings were not read.</div>;
  const off = busy || saving;
  const changed = new Set(settings.changed ?? []);
  const change = async (body: Change) => {
    setSaving(true);
    const r = await request<HarnessSettings>("PATCH", "/api/settings", body);
    setSaving(false);
    setProblem(r.ok ? null : r.error.message);
    if (r.ok) onChanged(r.data);
  };
  const web: Web | null = settings.web;
  const context = settings.context;
  const setWeb = (name: string, value: unknown) => void change({ web: { [name]: value } });
  const setContext = (name: string, value: unknown) => void change({ context: { [name]: value } });
  return (
    <section className="panel settings">
      <h2 className="panel-head">Settings for this run</h2>
      <p className="meta">
        A change here lasts until the app stops; the config file is not written. To keep one, set it in the config file.
        {busy && " Wait for the answer in progress to end before changing one."}
      </p>
      {problem && <div className="meta bad">{problem}</div>}
      {web ? (
        <>
          <h3 className="settings-group">Web and sources</h3>
          <Rows part="web" rows={webRows(web, initialMinPassageWords.current)} values={{ ...web, enabled: web.online }} changed={changed} off={off} set={setWeb} />
        </>
      ) : <p className="meta">Web search is not configured (no [web] section).</p>}
      <h3 className="settings-group">Long conversations</h3>
      <Rows part="context" rows={contextRows(context)} values={context} changed={changed} off={off} set={setContext} />
      <h3 className="settings-group">Answered without the model</h3>
      {COMPUTED.map((kind) => (
        <Setting key={kind} label={kind} changed={changed.has("computed")}
          note={{ arithmetic: "Plain arithmetic is computed.", dates: "Date questions (today, days until, weekday) are computed from this machine's clock.",
            recall: '"What did I say about X" quotes your earlier messages.' }[kind]}>
          <Toggle label={`Computed: ${kind}`} on={settings.computed.includes(kind)} disabled={off}
            onChange={(v) => void change({ computed: v ? [...settings.computed, kind] : settings.computed.filter((k) => k !== kind) })} />
        </Setting>
      ))}
    </section>
  );
}
