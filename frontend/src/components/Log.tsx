import { useEffect, useLayoutEffect, useRef, useState, type FocusEvent, type KeyboardEvent, type MouseEvent } from "react";
import { createPortal } from "react-dom";
import { get, path } from "../api";
import { shared } from "../lens";
import { seconds, speed, stretches, summary, watched, type Mark } from "../trace";
import type { Check, Conversation, EndEvent, Ref, SourceView, SourceWithPassages, Turn, TurnEvent, UsageEvent, WebPack, WebRecord, StageEvent, AttachmentRecord } from "../types";
import { Answer } from "./Answer";
import { CopyButton } from "./Copy";
import { FeedbackActions } from "./Feedback";
import { flaggedCount } from "./Minimap";

/** A turn being streamed, or the last one streamed, until a later send replaces it. */
export interface Live {
  conversationId: string;
  userText: string;
  turn: TurnEvent | null;
  text: string;
  usage: UsageEvent | null;
  end: { kind: "completed" | "failed" | "cancelled"; data: EndEvent } | null;
  errors: string[];
  interrupted?: boolean;
  storedStatus?: string;
  sentAt?: number; // this browser's clock when the message was sent (T17b)
  reasoningChars?: number | null; // separate reasoning text so far, as the stream reported it (T17b)
  stage?: StageEvent | null; // what the turn is doing before the model is called (T17c); null once `turn` arrives
  marks?: Mark[]; // when each phase began, by this browser's clock (the live margin)
}

/** A stage before the model is called (T17c), as the server named it. */
export function stageText(s: StageEvent): string {
  switch (s.stage) {
    case "library": return "reading the local library";
    case "searching": return `searching on ${s.host ?? "the search provider"}`;
    case "searching_again": return `searching once more on ${s.host ?? "the search provider"}, without the one site found`;
    case "reading": return `reading ${s.pages ?? "the"} page${s.pages === 1 ? "" : "s"}`;
    case "waiting": return "waiting for the model: another answer is running";
    case "fitting": return "fitting the sources to the context";
    default: return s.stage;
  }
}

/** What a turn that has not ended is doing (T17b): from the events the stream has sent, nothing estimated. */
export function liveStage(live: Live): string {
  const t = live.turn;
  if (!t && live.stage) return stageText(live.stage);
  if (!t) return "preparing: routing, and search and reading when the message calls for them";
  if (t.answered_by) return "computing";
  const thought = live.reasoningChars ? `${live.reasoningChars.toLocaleString("en-US")} characters of reasoning` : null;
  if (live.text) return `answering: ${live.text.length.toLocaleString("en-US")} characters` + (thought ? `, after ${thought}` : "");
  if (thought) return `thinking: ${thought} so far`;
  return "waiting for the model's first text";
}

/** The stage and the seconds since the message was sent, by this browser's clock (labelled so). */
export function LiveStatus({ live }: { live: Live }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const seconds = live.sentAt == null ? null : Math.max(0, Math.round((now - live.sentAt) / 1000));
  const stage = liveStage(live);
  const rate = live.marks ? speed(live.marks, live.text.length, now) : null;
  return (
    <div className="meta live-status" role="status">
      {/* Keyed by the stage's kind, so a new stage slides in while a growing count does not. */}
      <span className="stage" key={stage.split(/[:\d]/)[0]}>{stage}</span>
      {rate != null && <span title="Characters of answer per second since its first text, by this browser's clock"> · {rate} chars/s</span>}
      {seconds != null && <span title="Seconds since you sent the message, by this browser's clock"> · {seconds} s (this browser's clock)</span>}
    </div>
  );
}

/** The live margin: the turn's time drawn down its margin, one stretch per phase, a notch where each citation
 * arrived. From this page's own clock, for turns it watched; `now` moves it while the turn is running. */
export function Trace({ marks, chars, live = false }: { marks: Mark[]; chars: number; live?: boolean }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!live) return;
    const timer = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(timer);
  }, [live]);
  const { parts, total, cites } = stretches(marks, live ? now : marks[marks.length - 1]?.at ?? now);
  if (parts.length === 0) return null;
  const rate = speed(marks, chars, now);
  const label = `Watched on this page, by this browser's clock: ${summary(parts) || "just started"}` +
    (rate != null ? ` · ${rate} chars/s` : "") + ` · ${seconds(total)} in all`;
  return (
    <div className="trace" role="img" aria-label={label} title={label}>
      {parts.map((p, i) => <span key={i} className={`tr tr-${p.kind}`} style={{ flexGrow: Math.max(p.ms, 1) }} />)}
      {cites.map((at, i) => <span key={`c${i}`} className="tr-cite" style={{ top: `${(at * 100).toFixed(2)}%` }} />)}
    </div>
  );
}

/** The same times in words, under the answer. */
function TraceLine({ marks, chars }: { marks: Mark[]; chars: number }) {
  const { parts, total } = stretches(marks, marks[marks.length - 1]?.at ?? 0);
  const text = summary(parts);
  if (!text) return null;
  const rate = speed(marks, chars, marks[marks.length - 1]?.at ?? 0);
  return (
    <span className="trace-line" title="Timed by this browser's clock while this page watched the turn; not stored">
      watched: {text}{rate != null ? ` · ${rate} chars/s` : ""} · {seconds(total)} in all
    </span>
  );
}

/** How many separate sites the passages a turn sent came from (T22's record), under its answer. */
export function SitesLine({ web }: { web: WebRecord | WebPack | null }) {
  const sites = web?.coverage?.sites;
  if (!sites || sites.length === 0) return null;
  if (sites.length === 1) {
    return <span className="sites-line warn" title="Every passage sent came from this one origin">one source only: {sites[0].replace(" = ", ", ")}</span>;
  }
  return <span className="sites-line" title={sites.join("; ")}>{sites.length} separate sites</span>;
}

export interface Ended {
  kind: string;
  summary: string;
  warnings: string[];
}

function searchText(web: WebRecord | WebPack | null): string {
  if (!web) return "not recorded";
  if (web.searched) return `${web.provider_host ?? "the search provider"} (query sent off this machine)`;
  if ("urls_supplied" in web && web.urls_supplied) {
    return web.pages_read
      ? `not searched; pages you supplied read: ${web.pages_read} of ${web.urls_supplied}`
      : "not searched; no page you supplied could be read";
  }
  return `not searched: ${web.reason}`;
}

/** Where the answer was generated and where search went, side by side: a local answer can use external search. */
export function Where({ answer, web, by }: { answer: string | null; web: WebRecord | WebPack | null; by?: string | null }) {
  return (
    <div className="where">
      <span>
        <b>Answer generated:</b> {by ? "on this machine, by the harness (no model called)" : answer ?? "not recorded"}
      </span>
      <span>
        <b>Search:</b> {searchText(web)}
      </span>
    </div>
  );
}

function WebState({ web, note }: { web: WebRecord | WebPack | null; note?: string | null }) {
  if (!web) return null;
  return (
    <>
      {web.search_status === "failed" && <div className="meta bad">search failed: {web.search_error ?? "no detail"}</div>}
      {web.from_sources === false && (
        <div className="meta warn">not from sources: {web.no_source_reason ?? "no usable passage"}</div>
      )}
      {note && <div className="meta warn">{note}</div>}
      {web.attachment && <div className="meta file-line">{attachedText(web.attachment)}</div>}
    </>
  );
}

/** The file a turn's message was sent with (T27), and how much of it was sent. */
export function attachedText(a: AttachmentRecord): string {
  const name = a.name ?? "(name cleared)";
  const size = `${a.bytes.toLocaleString("en-US")} bytes`;
  if (a.whole) return `file attached: ${name} (${size}) · sent whole, ${a.passages_sent} passage${a.passages_sent === 1 ? "" : "s"}`;
  return `file attached: ${name} (${size}) · ${a.passages_sent} of its ${a.passages} passages sent`;
}

/** What a turn's attempt sent from memory: its notes, then its examples (exemplars) when it sent any. */
export function memorySent(refs: Ref[]): string {
  const labels = (rs: Ref[]) => rs.map((r) => r.label).join(", ");
  const notes = refs.filter((r) => r.kind !== "exemplar");
  const examples = refs.filter((r) => r.kind === "exemplar");
  return ` · memory sent: ${notes.length ? labels(notes) : "none"}` + (examples.length ? ` · examples sent: ${labels(examples)}` : "");
}

/** Under an answer that has a D8 check, one line from its stored counts (T18); the full label is its title and is
 * in the Turn tab. A check stored before T18 was not run on links, so its line does not say it was. */
export function CheckLine({ check }: { check: Check | null | undefined }) {
  if (!check) return null;
  const n = flaggedCount(check);
  if (n > 0) {
    return <span className="check-line warn" title={check.label}>check: {n} flagged</span>;
  }
  const scope = check.unsent_links == null ? "numbers only" : "numbers and links only";
  return <span className="check-line" title={check.label}>check: nothing flagged ({scope})</span>;
}

/** "controller:arithmetic" as words (T25): the harness computed the answer and called no model. */
export function computedBy(by: string | null | undefined): string | null {
  return by ? `computed by the harness (${by.split(":")[1] ?? by}); no model was called` : null;
}

/** What the thread does with a turn (T17): focus it, open it in the inspector's Turn tab. */
interface TurnActions {
  focused?: boolean;
  onFocus?: () => void;
  onOpen?: () => void;
}

function StoredTurn({
  turn,
  ended,
  conversation,
  focused = false,
  onFocus,
  onOpen,
  onFeedback,
}: TurnActions & {
  turn: Turn;
  ended?: Ended;
  conversation: Conversation;
  onFeedback: () => void;
}) {
  const last = turn.last_attempt_status === "completed" ? "completed with no answer text" : turn.last_attempt_status ?? "none";
  const state = turn.answer_text !== null ? "answered" : `unanswered (last attempt ${last})`;
  const trace = watched.get(turn.id); // only a turn this page watched has one
  return (
    <section className={`turn${focused ? " focused" : ""}${trace ? " traced" : ""}`} aria-label={`turn ${turn.seq}`} aria-current={focused || undefined}
      data-turn-id={turn.id} id={turn.answer_message_id ? `answer-${turn.answer_message_id}` : undefined} onClick={onFocus}>
      {trace && <Trace marks={trace.marks} chars={trace.chars} />}
      <div className="msg user">{turn.user_text}</div>
      {turn.notices.map((n) => (
        <div key={n} className="meta warn">
          {n}
        </div>
      ))}
      {turn.answer_text !== null ? (
        <Answer text={turn.answer_text} check={turn.check} citations={turn.citations} sentences={turn.sentences}
          sourced={turn.sources.length > 0} />
      ) : (
        <div className="meta warn">{state}</div>
      )}
      {ended && ended.kind !== "completed" && <div className="meta bad">{ended.summary}</div>}
      {ended?.warnings.map((w) => (
        <div key={w} className="meta warn">
          warning: {w}
        </div>
      ))}
      <WebState web={turn.web} />
      <div className="foot">
        <Where answer={turn.destination} web={turn.web} by={turn.answered_by} />
        <div className="foot-row">
          <span className="turn-line">
            {computedBy(turn.answered_by) ?? `${turn.binding} (${turn.model_id})`} · {state} · attempts {turn.attempts_used}/{turn.max_attempts}
          </span>
          {turn.answer_text !== null && <CheckLine check={turn.check} />}
          {turn.answer_text !== null && <SitesLine web={turn.web} />}
          {trace && <TraceLine marks={trace.marks} chars={trace.chars} />}
          {turn.sources.length > 0 && (
            <button type="button" className="link" onClick={onOpen}>
              Sources ({turn.sources.length})
            </button>
          )}
          <button type="button" className="link" onClick={onOpen}>
            Details
          </button>
          {turn.answer_text !== null && (
            <CopyButton text={turn.answer_text} label="Copy answer" title="Copy the answer as it was written (Markdown)" />
          )}
          <FeedbackActions turn={turn} project={conversation.project} memoryEnabled={conversation.memory_enabled}
            onChanged={onFeedback} />
        </div>
      </div>
    </section>
  );
}

/** A citation's href names the turn whose source it is and the alias: `#source-t<seq>-<alias>`. */
function citeOf(event: { target: EventTarget }): { seq: number; alias: string; link: HTMLAnchorElement } | null {
  const link = (event.target as HTMLElement).closest<HTMLAnchorElement>("a.cite");
  const m = /^#source-t(\d+)-(.+)$/.exec(link?.getAttribute("href") ?? "");
  return m && link ? { seq: Number(m[1]), alias: m[2], link } : null;
}

/** A turn's sent passages, read once per turn: what a turn sent never changes after it is admitted. */
const passageCache = new Map<string, Promise<SourceWithPassages[] | null>>();
function passagesOf(turnId: string): Promise<SourceWithPassages[] | null> {
  let found = passageCache.get(turnId);
  if (!found) {
    found = get<{ sources: SourceWithPassages[] }>(path.sources(turnId)).then((r) => (r.ok ? r.data.sources : null));
    passageCache.set(turnId, found);
    found.then((sources) => sources === null && passageCache.delete(turnId)); // a failed read is tried again
  }
  return found;
}

interface Preview {
  alias: string;
  seq: number;
  turnId: string | null; // null: the turn is not stored yet, so only what the stream said of the source is shown
  source: SourceView | null;
  sentence: string; // the sentence the citation stands in, as shown; its words are looked for in the passage
  more: number; // other sources the same sentence cites
  left: number;
  top: number | null; // below the citation, or
  bottom: number | null; // above it, near the foot of the window
}

/** The passage a citation points at, beside the text (the Turn tab still holds every source). Shown on hover and
 * on keyboard focus; it takes no pointer events, so clicking the citation does what it did. */
function CitePreview({ preview }: { preview: Preview }) {
  const [text, setText] = useState<string | null | undefined>(undefined); // undefined: reading; null: not available
  useEffect(() => {
    let current = true;
    setText(undefined);
    if (!preview.turnId) setText(null);
    else {
      passagesOf(preview.turnId).then((sources) => {
        if (!current) return;
        const passage = sources?.flatMap((s) => s.passages).find((p) => p.alias === preview.alias);
        setText(passage?.text ?? null);
      });
    }
    return () => {
      current = false;
    };
  }, [preview.turnId, preview.alias]);
  const s = preview.source;
  const pieces = typeof text === "string" ? shared(preview.sentence, text) : [];
  const hits = pieces.filter((p) => p.hit).length;
  const body = useRef<HTMLParagraphElement>(null);
  useLayoutEffect(() => { // bring the first shared word into the card's few lines
    const first = body.current?.querySelector<HTMLElement>("mark");
    if (body.current && first) body.current.scrollTop = Math.max(0, first.offsetTop - 26);
  }, [text, preview.sentence]);
  return (
    <aside className="cite-preview" role="tooltip"
      style={{ left: preview.left, top: preview.top ?? undefined, bottom: preview.bottom ?? undefined }}>
      <div className="cp-head">
        <span className="aliases">{preview.alias}</span> {s?.title ?? s?.url ?? "source"}
      </div>
      {s && <div className="meta">{s.dates}</div>}
      {text === undefined ? <div className="meta">reading the passage…</div>
        : text === null ? <div className="meta">The passage is in the Turn tab once the turn is stored.</div>
        : (
          <>
            <p className="cp-text" ref={body}>
              {pieces.map((p, i) => (p.hit ? <mark key={i} className="lens-hit">{p.text}</mark> : <span key={i}>{p.text}</span>))}
            </p>
            <div className="meta cp-foot">
              {preview.sentence
                ? hits ? "Marked: words this sentence shares with the passage. Shared words are not proof."
                  : "This sentence shares no word with the passage."
                : ""}
              {preview.more > 0 && ` The sentence cites ${preview.more} more.`}
            </div>
          </>
        )}
    </aside>
  );
}

export function LiveTurn({
  live,
  streaming = false,
  focused = false,
  onFocus,
  onOpen,
}: TurnActions & { live: Live; streaming?: boolean }) {
  const t = live.turn;
  const end = live.end;
  const partial = (end !== null && end.kind !== "completed" && end.data.interrupted) ||
    (live.interrupted && ["failed", "cancelled", "abandoned"].includes(live.storedStatus ?? ""));
  const uncertain = live.interrupted && !partial;
  const noAnswer = end?.kind === "completed" && end.data.answer === false; // finished, wrote nothing (T14)
  const open = streaming && end === null && !live.interrupted; // the answer is still arriving: a cursor marks where
  const marks = live.marks?.length ? live.marks : null;
  return (
    <section className={`turn live${focused ? " focused" : ""}${marks ? " traced" : ""}`} aria-label="current turn" aria-current={focused || undefined}
      data-turn-id={t?.turn_id} onClick={onFocus}>
      {marks && <Trace marks={marks} chars={live.text.length} live={open} />}
      <div className="msg user">{live.userText}</div>
      {t?.notices?.map((n) => (
        <div key={n} className="meta warn">
          {n}
        </div>
      ))}
      {noAnswer && (
        <div className="meta warn">
          no answer text: the model finished without writing an answer (finish: {end.data.finish_reason ?? "not reported"}).
          The turn is unanswered; Retry runs it again.
        </div>
      )}
      {!noAnswer && (live.text || partial || uncertain) &&
        (end?.kind === "completed" ? (
          <Answer text={live.text} check={end.data.check} citations={end.data.citations} sentences={end.data.sentences}
            sourced={(t?.web?.sources.length ?? 0) > 0} />
        ) : (
          <Answer text={live.text} className={open ? "msg assistant streaming" : "msg assistant"}>
            {partial && <p className="partial gap">[partial: not kept as the answer]</p>}
            {uncertain && <p className="partial gap">[partial: completion not confirmed]</p>}
          </Answer>
        ))}
      {open && !live.text && <div className="msg assistant streaming" aria-hidden="true" />}
      {open && <LiveStatus live={live} />}
      {end && end.kind !== "completed" && <div className="meta bad">{end.data.summary}</div>}
      {live.storedStatus && <div className="meta">Stored attempt: {live.storedStatus}</div>}
      {end?.data.warnings.map((w) => (
        <div key={w} className="meta warn">
          warning: {w}
        </div>
      ))}
      {live.errors.map((e) => (
        <div key={e} className="meta bad">
          {e}
        </div>
      ))}
      {t?.web && <WebState web={t.web} note={t.web.note} />}
      {t && (
        <div className="foot">
          <Where answer={t.destination} web={t.web} by={t.answered_by} />
          <div className="foot-row">
            <span className="turn-line">
              {computedBy(t.answered_by) ?? `${t.binding}${t.model ? ` · ${t.model.file}` : ""}`} · attempt {t.attempt}/{t.max_attempts}
              {t.answered_by ? " · Retry asks the model" : ` · ${t.context ?? "context not admitted"}`}
            </span>
            {end?.kind === "completed" && !noAnswer && <CheckLine check={end.data.check} />}
            {end?.kind === "completed" && !noAnswer && <SitesLine web={t.web} />}
            {end && marks && <TraceLine marks={marks} chars={live.text.length} />}
            {t.web && t.web.sources.length > 0 && (
              <button type="button" className="link" onClick={onOpen}>
                Sources ({t.web.sources.length})
              </button>
            )}
            <button type="button" className="link" onClick={onOpen}>
              Details
            </button>
            {end?.kind === "completed" && !noAnswer && live.text && (
              <CopyButton text={live.text} label="Copy answer" title="Copy the answer as it was written (Markdown)" />
            )}
          </div>
        </div>
      )}
    </section>
  );
}

export function Log({
  conversation,
  live,
  ended,
  streaming = false,
  focused = null,
  onFocusTurn = () => {},
  onOpenTurn = () => {},
  onStep = () => {},
  onCite = () => {},
  onCiteHover = () => {},
  onFeedback = () => {},
  proof = false,
}: {
  /** Proof view: sentences that cite a sent source in full ink, the rest lighter, and a lens on hover. */
  proof?: boolean;
  conversation: Conversation | null;
  live: Live | null;
  ended: Map<string, Ended>;
  streaming?: boolean;
  focused?: string | null; // the turn in focus (T17)
  onFocusTurn?: (id: string) => void;
  onOpenTurn?: (id: string) => void; // Sources (n) and Details: the Turn tab
  onStep?: (delta: 1 | -1) => void; // ↑/↓ while the thread has focus
  onCite?: (cite: { seq: number; alias: string }) => void;
  onCiteHover?: (cite: { seq: number; alias: string } | null) => void;
  onFeedback?: () => void;
}) {
  const turns = conversation?.turns ?? [];
  const liveId = live?.turn?.turn_id;
  const liveIsStored = turns.some((t) => t.id === liveId);

  // Following: the thread stays at its end while an answer arrives, until the reader scrolls away from it.
  const box = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const [away, setAway] = useState(false);
  const toEnd = () => {
    const el = box.current;
    if (el) el.scrollTop = el.scrollHeight;
  };
  const scrolled = () => {
    const el = box.current;
    if (!el) return;
    const near = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
    following.current = near;
    setAway(!near);
  };
  useLayoutEffect(() => { // another conversation, or a message just sent: start from the end
    following.current = true;
    setAway(false);
    toEnd();
  }, [conversation?.id, live?.sentAt]);
  useLayoutEffect(() => {
    if (following.current) toEnd();
  }, [live?.text, live?.stage, live?.turn, live?.end, live?.reasoningChars, turns.length]);

  // A turn this page is watching leaves its trace for as long as the page stays open.
  useEffect(() => {
    if (live?.turn && live.marks?.length) watched.set(live.turn.turn_id, { marks: live.marks, chars: live.text.length });
  }, [live?.turn, live?.marks, live?.text]);

  const [preview, setPreview] = useState<Preview | null>(null);
  const showPreview = (cite: { seq: number; alias: string; link: HTMLAnchorElement }, anchor: HTMLElement = cite.link) => {
    const stored = turns.find((t) => t.seq === cite.seq);
    const sources: SourceView[] = stored?.sources ?? (live?.turn?.web?.sources ?? []);
    const rect = anchor.getBoundingClientRect();
    const low = rect.bottom > window.innerHeight - 280;
    // The sentence the citation stands in: every shown run of the answer that carries the same sentence.
    const run = cite.link.closest<HTMLElement>("[data-s]");
    const runs = run ? [...(run.closest(".msg")?.querySelectorAll<HTMLElement>(`[data-s="${run.dataset.s}"]`) ?? [])] : [];
    const others = new Set(runs.flatMap((r) => [...r.querySelectorAll("a.cite")].map((a) => a.getAttribute("href"))));
    setPreview({
      alias: cite.alias, seq: cite.seq, turnId: stored?.id ?? null,
      sentence: runs.map((r) => r.textContent ?? "").join(""), more: Math.max(0, others.size - 1),
      source: sources.find((s) => s.aliases.includes(cite.alias)) ?? null,
      left: Math.max(12, Math.min(rect.left, window.innerWidth - 392)),
      top: low ? null : rect.bottom + 8, bottom: low ? window.innerHeight - rect.top + 8 : null,
    });
  };
  const liveActions = (id: string | undefined): TurnActions =>
    id ? { focused: focused === id, onFocus: () => onFocusTurn(id), onOpen: () => onOpenTurn(id) } : {};

  const click = (event: MouseEvent<HTMLDivElement>) => {
    const cite = citeOf(event);
    if (!cite) return;
    event.preventDefault();
    onCite({ seq: cite.seq, alias: cite.alias });
  };
  const key = (event: KeyboardEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement;
    if (target.closest("input, textarea, select, [contenteditable='true']")) return;
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    onStep(event.key === "ArrowDown" ? 1 : -1);
  };

  return (
    <div className="log" ref={box} aria-live="polite" aria-label="Thread" tabIndex={0} onClickCapture={click} onKeyDown={key}
      onScroll={() => {
        scrolled();
        setPreview(null); // the citation moved away from where the card was placed
      }}
      data-proof={proof ? "on" : undefined}
      onMouseOver={(e) => {
        const cite = citeOf(e);
        if (cite) {
          onCiteHover({ seq: cite.seq, alias: cite.alias });
          showPreview(cite);
          return;
        }
        if (!proof) return;
        // The lens: in proof view the whole cited sentence answers to the pointer, not only its small marker.
        const run = (e.target as HTMLElement).closest<HTMLElement>(".s-cited");
        const first = run?.closest(".msg")?.querySelector<HTMLAnchorElement>(`[data-s="${run.dataset.s}"] a.cite`);
        const found = first ? citeOf({ target: first }) : null;
        if (run && found) showPreview(found, run);
      }}
      onMouseOut={(e) => {
        if (citeOf(e)) onCiteHover(null);
        if (citeOf(e) || (proof && (e.target as HTMLElement).closest(".s-cited"))) setPreview(null);
      }}
      onFocus={(e: FocusEvent<HTMLDivElement>) => {
        const cite = citeOf(e);
        if (cite) showPreview(cite);
      }}
      onBlur={(e: FocusEvent<HTMLDivElement>) => {
        if (citeOf(e)) setPreview(null);
      }}>
      {proof && (
        <div className="proof-legend" role="note">
          <b>Proof view</b> <span className="s-cited">full ink: the sentence cites a source that was sent</span> ·{" "}
          <span className="s-plain">light: it cites none</span> · point at a cited sentence to see the passage.
          It shows what is cited, not what is true.
        </div>
      )}
      {conversation?.system_prompt && <div className="meta">system: {conversation.system_prompt}</div>}
      {turns.map((t) =>
        live && t.id === liveId && (t.answer_text === null || live.interrupted) ? (
          <LiveTurn key={t.id} live={live} streaming={streaming} {...liveActions(t.id)} />
        ) : (
          <StoredTurn key={t.id} turn={t} ended={ended.get(t.id)} conversation={conversation!} focused={focused === t.id}
            onFocus={() => onFocusTurn(t.id)} onOpen={() => onOpenTurn(t.id)} onFeedback={onFeedback} />
        ),
      )}
      {live && !liveIsStored && <LiveTurn live={live} streaming={streaming} {...liveActions(liveId)} />}
      {!conversation && !live && (
        <div className="empty">
          <div className="empty-mark" aria-hidden="true" />
          <div>Open a conversation, or send a message to start one.</div>
          <div className="meta">
            Pick a model under the message box. Panels hold the turn in focus, Memory, Suggestions, Models, and
            Maintenance. <kbd>{MOD}</kbd>+<kbd>K</kbd> opens the command palette.
          </div>
        </div>
      )}
      {away && (conversation || live) && (
        <button type="button" className="to-latest" onClick={() => {
          following.current = true;
          setAway(false);
          toEnd();
        }}>
          ↓ Latest{streaming ? " · the answer is still arriving" : ""}
        </button>
      )}
      {/* On the body: the thread is its own containing block (its entrance and its view transition), and
          the card is placed in window coordinates. */}
      {preview && createPortal(<CitePreview preview={preview} />, document.body)}
    </div>
  );
}

/** The palette's modifier key as this platform names it. */
export const IS_MAC = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.userAgent);
export const MOD = IS_MAC ? "⌘" : "Ctrl";
