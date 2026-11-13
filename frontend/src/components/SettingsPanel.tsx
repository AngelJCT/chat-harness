import { useState } from "react";
import { request } from "../api";
import type { HarnessSettings } from "../types";

type Web = NonNullable<HarnessSettings["web"]>;
type Change = { web?: Record<string, unknown>; computed?: string[]; context?: Record<string, unknown> };

const COMPUTED = ["arithmetic", "dates", "recall"] as const;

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

/** The switches of `PATCH /api/settings` (T31). Each change lasts until the app stops; the config file is not
 * written. Everything shown is what the server reported, never what was last clicked. */
export function SettingsPanel({ settings, busy, onChanged }: {
  settings: HarnessSettings | null; busy: boolean; onChanged: (s: HarnessSettings) => void;
}) {
  const [problem, setProblem] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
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
          <Setting label="Online" changed={changed.has("web.enabled")}
            note="Off: no search and no page fetch leave this machine; the local library is still read.">
            <Toggle label="Online" on={web.online} disabled={off} onChange={(v) => setWeb("enabled", v)} />
          </Setting>
          <Setting label="When the sources miss a key term" changed={changed.has("web.coverage_trigger")}
            note="no_passages: withhold the passages and say what none of them mentions. boundary: keep them and say so. off: send them as fitted.">
            <Choice label="When the sources miss a key term" value={web.coverage_trigger} options={["off", "no_passages", "boundary"]}
              disabled={off} onChange={(v) => setWeb("coverage_trigger", v)} />
          </Setting>
          <Setting label="Independent sources" changed={changed.has("web.corroboration")}
            note="check: flag a cited number only one site carries. instruct: also ask the model to say so. search: also search once more, without that site, when everything came from one.">
            <Choice label="Independent sources" value={web.corroboration} options={["off", "check", "instruct", "search"]}
              disabled={off} onChange={(v) => setWeb("corroboration", v)} />
          </Setting>
          <Setting label="Search query" changed={changed.has("web.query_form")}
            note="stripped: the query leaves out an opening greeting or request phrase. message: the message as written.">
            <Choice label="Search query" value={web.query_form} options={["message", "stripped"]} disabled={off}
              onChange={(v) => setWeb("query_form", v)} />
          </Setting>
          <Setting label="Pronoun follow-ups" changed={changed.has("web.pronoun_subject")}
            note={'On: "When was it released?" is searched with the name from your previous searched message in place of "it". Off: such a message is not searched.'}>
            <Toggle label="Pronoun follow-ups" on={web.pronoun_subject} disabled={off} onChange={(v) => setWeb("pronoun_subject", v)} />
          </Setting>
          <Setting label="Passage selection" changed={changed.has("web.selection")}
            note="anchors: passages with the message's names, numbers and quoted phrases first, and fewer of them. bm25: as before.">
            <Choice label="Passage selection" value={web.selection} options={["bm25", "anchors"]} disabled={off}
              onChange={(v) => setWeb("selection", v)} />
          </Setting>
          <Setting label="Shortest passage (words)" changed={changed.has("web.min_passage_words")}
            note="A passage with fewer distinct content words is dropped unless it is its source's only one. 0: off.">
            <Choice label="Shortest passage (words)" value={String(web.min_passage_words)}
              options={[...new Set(["0", "8", String(web.min_passage_words)])]} disabled={off}
              onChange={(v) => setWeb("min_passage_words", Number(v))} />
          </Setting>
          <Setting label="Names in the answer" changed={changed.has("web.entity_check")}
            note="On: after the answer, flag a name in a cited sentence that is in nothing the turn sent. The request is unchanged.">
            <Toggle label="Names in the answer" on={web.entity_check} disabled={off} onChange={(v) => setWeb("entity_check", v)} />
          </Setting>
          <Setting label="Free the model while searching" changed={changed.has("web.release_model")}
            note="On: another conversation can be answered while this one searches and reads pages. It does not make a single conversation faster.">
            <Toggle label="Free the model while searching" on={web.release_model} disabled={off} onChange={(v) => setWeb("release_model", v)} />
          </Setting>
        </>
      ) : <p className="meta">Web search is not configured (no [web] section).</p>}
      <h3 className="settings-group">Long conversations</h3>
      <Setting label="History window" changed={changed.has("context.history_window")}
        note={`stepped: once history is being left out, it starts at a multiple of ${context.history_step} exchanges, so the start of the request stays the same for several turns and the server can reuse it. Sends up to ${context.history_step - 1} fewer exchanges. fit: as many as fit.`}>
        <Choice label="History window" value={context.history_window} options={["fit", "stepped"]} disabled={off}
          onChange={(v) => setContext("history_window", v)} />
      </Setting>
      <Setting label="List earlier messages" changed={changed.has("context.history_digest")}
        note="On: when exchanges are left out, the request lists the opening words of your left-out messages. Written by the harness; no model is called.">
        <Toggle label="List earlier messages" on={context.history_digest} disabled={off} onChange={(v) => setContext("history_digest", v)} />
      </Setting>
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
