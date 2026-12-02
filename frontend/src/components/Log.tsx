import { useEffect, useLayoutEffect, useRef, useState, type FocusEvent, type KeyboardEvent, type MouseEvent } from "react";
import { createPortal } from "react-dom";
import { get, path } from "../api";
import { shared } from "../lens";
import { hasTruncatedCodeBlock } from "../markdown";
import { seconds, speed, stretches, summary, watched, type Mark, type Phase } from "../trace";
import type { AttachmentRecord, Binding, Check, Conversation, EndEvent, HarnessSettings, MemoryItem, PinUsage, Ref,
  SourceView, SourceWithPassages, StageEvent, Turn, TurnEvent, UsageEvent, WebPack, WebRecord, WorkspaceUpdate } from "../types";
import { Answer } from "./Answer";
import { CombinedFiles, type FileOpenRequest } from "./CombinedFiles";
import { Frontispiece, type NextOptions } from "./Chrome";
import { CopyButton } from "./Copy";
import { FeedbackActions } from "./Feedback";
import { IconArrowDown } from "./Icons";
import { flaggedCount } from "./Minimap";
import { sizeText } from "./ModelsPanel";
import { SaveAnswer, usePrintTarget } from "./SaveAnswer";

/** What a hovered citation or cited sentence tells the Turn tab: all cited aliases in that sentence, plus its text. */
export interface CiteHover {
  seq: number;
  alias: string;
  aliases?: string[];
  sentence?: string;
}

/** A turn being streamed, or the last one streamed, until a later send replaces it. */
export interface Live {
  conversationId: string;
  userText: string;
  continuing?: Turn;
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

const LEDGER_LABELS: Record<Phase, string> = {
  preparing: "Routing",
  library: "Local library",
  searching: "Searching web",
  searching_again: "Second search",
  reading: "Reading pages",
  fitting: "Fitting context",
  waiting: "Waiting for model",
  model: "Reading prompt",
  thinking: "Thinking",
  writing: "Writing answer",
};

/** Collapsible Live Research Ledger: shows each real observed stage and its elapsed time while streaming,
 * with a calm kinetic hairline sweep (never a fake progress percentage). */
export function ResearchLedger({ marks, live = false }: { marks: Mark[]; live?: boolean }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!live) return;
    const timer = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(timer);
  }, [live]);
  const { parts } = stretches(marks, live ? now : marks[marks.length - 1]?.at ?? now);
  if (parts.length < 2) return null;
  return (
    <div className={`ledger-wrap${live ? " is-live" : ""}`}>
      <ol className="research-ledger" aria-label="Turn stages">
        {parts.map((p, i) => {
          const active = live && i === parts.length - 1;
          return (
            <li key={`${p.kind}-${i}`} className={`rl-step${active ? " active" : " done"}`}>
              <span className="rl-dot" aria-hidden="true" />
              <span className="rl-name">{LEDGER_LABELS[p.kind] ?? p.kind}</span>
              {p.ms >= 50 && <span className="rl-time">{seconds(p.ms)}</span>}
            </li>
          );
        })}
      </ol>
      {live && <div className="rl-sweep" aria-hidden="true" />}
    </div>
  );
}

/** The stage and the seconds since the message was sent, by this browser's clock (labelled so). */
export function LiveStatus({ live }: { live: Live }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const secs = live.sentAt == null ? null : Math.max(0, Math.round((now - live.sentAt) / 1000));
  const stage = liveStage(live);
  const rate = live.marks ? speed(live.marks, live.text.length, now) : null;
  return (
    <div className="meta live-status" role="status">
      {/* Keyed by the stage's kind, so a new stage slides in while a growing count does not. */}
      <span className="stage" key={stage.split(/[:\d]/)[0]}>{stage}</span>
      {rate != null && <span title="Characters of answer per second since its first text, by this browser's clock"> · {rate} chars/s</span>}
      {secs != null && <span title="Seconds since you sent the message, by this browser's clock"> · {secs} s (this browser's clock)</span>}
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
      {parts.map((p, i) => (
        <span key={i} className={`tr tr-${p.kind}`} style={{ flexGrow: Math.max(p.ms, 1) }}
          title={`${LEDGER_LABELS[p.kind] ?? p.kind}: ${seconds(p.ms)}`} />
      ))}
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
    return (
      <span className="sites-line seal warn" title="Every passage sent came from this one origin">
        <span className="origin-dots single" aria-hidden="true"><i /></span>
        one source only: {sites[0].replace(" = ", ", ")}
      </span>
    );
  }
  const dots = Math.min(sites.length, 4);
  return (
    <span className="sites-line seal" title={sites.join("; ")}>
      <span className="origin-dots" aria-hidden="true">{Array.from({ length: dots }, (_, i) => <i key={i} />)}</span>
      {sites.length} separate sites
    </span>
  );
}

function sourceHost(url: string): string {
  if (url.startsWith("library:") || url.startsWith("attached:")) return url;
  try {
    return new URL(url).host.replace(/^www\./, "") || url;
  } catch {
    return url;
  }
}

/** Compact Evidence Ribbon between the question and answer: each source sent, clickable to open its passage. */
export function EvidenceRibbon({
  seq,
  sources,
  litCite,
  onCite,
  onHoverSource,
}: {
  seq: number;
  sources: SourceView[];
  litCite?: { seq: number; alias: string } | null;
  onCite?: (cite: { seq: number; alias: string }) => void;
  onHoverSource?: (cite: { seq: number; alias: string } | null) => void;
}) {
  if (!sources.length) return null;
  return (
    <div className="evidence-ribbon" aria-label="Sources sent">
      <span className="ev-kicker" aria-hidden="true">Sources</span>
      {sources.map((s) => {
        const alias = s.aliases[0];
        const local = s.url.startsWith("library:") || s.url.startsWith("attached:");
        const lit = Boolean(litCite && litCite.seq === seq && s.aliases.includes(litCite.alias));
        return (
          <button key={`${s.url}-${s.snippet}`} type="button"
            className={`ev-chip${local ? " local" : ""}${lit ? " lit" : ""}`}
            title={`${s.aliases.join(", ")} · ${s.title ?? s.url} · ${s.dates}`}
            onClick={(e) => {
              e.stopPropagation();
              onCite?.({ seq, alias });
            }}
            onMouseEnter={() => onHoverSource?.({ seq, alias })}
            onMouseLeave={() => onHoverSource?.(null)}>
            <span className="ev-alias">{s.aliases.join(",")}</span>
            <span className="ev-host">{sourceHost(s.url)}</span>
          </button>
        );
      })}
    </div>
  );
}

/** Tufte floating marginalia beside a sourced turn on wide screens when the Inspector panel is closed. */
function TurnMarginalia({
  turn,
  hover,
  onCite,
  onHoverSource,
}: {
  turn: Turn;
  hover: CiteHover | null;
  onCite?: (cite: { seq: number; alias: string }) => void;
  onHoverSource?: (cite: { seq: number; alias: string } | null) => void;
}) {
  const [passages, setPassages] = useState<SourceWithPassages[] | null>(null);
  useEffect(() => {
    let active = true;
    passagesOf(turn.id).then((got) => {
      if (active) setPassages(got);
    });
    return () => {
      active = false;
    };
  }, [turn.id]);

  const sentence = hover?.seq === turn.seq ? hover.sentence ?? null : null;
  const markedAliases = hover?.seq === turn.seq
    ? new Set(hover.aliases?.length ? hover.aliases : [hover.alias])
    : null;

  return (
    <aside className="turn-marginalia" aria-label={`turn ${turn.seq} margin notes`}>
      {turn.sources.slice(0, 4).map((s) => {
        const alias = s.aliases[0];
        const lit = Boolean(markedAliases && s.aliases.some((a) => markedAliases.has(a)));
        const firstPassage = passages?.find((p) => p.url === s.url && p.snippet === s.snippet)?.passages[0]?.text ?? null;
        const pieces = firstPassage && lit && sentence ? shared(sentence, firstPassage) : null;
        return (
          <button key={`${s.url}-${s.snippet}`} type="button"
            className={`sidenote${lit ? " lit" : ""}`}
            data-margin-source={`t${turn.seq}-${alias}`}
            onClick={(e) => {
              e.stopPropagation();
              onCite?.({ seq: turn.seq, alias });
            }}
            onMouseEnter={() => onHoverSource?.({ seq: turn.seq, alias })}
            onMouseLeave={() => onHoverSource?.(null)}>
            <span className="sn-head">
              <span className="aliases">{s.aliases.join(", ")}</span>
              <span className="sn-host">{sourceHost(s.url)}</span>
            </span>
            <span className="sn-title">{s.title ?? s.url}</span>
            {firstPassage && (
              <span className="sn-body">
                {pieces
                  ? pieces.map((p, i) => (p.hit ? <mark key={i} className="lens-hit">{p.text}</mark> : <span key={i}>{p.text}</span>))
                  : firstPassage}
              </span>
            )}
          </button>
        );
      })}
    </aside>
  );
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
  const size = sizeText(a.bytes);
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
    return <span className="check-line seal warn" title={check.label}>check: {n} flagged</span>;
  }
  const scope = check.unsent_links == null ? "numbers only" : "numbers and links only";
  return <span className="check-line seal ok" title={check.label}>check: nothing flagged ({scope})</span>;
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
  isLast = false,
  streaming = false,
  litCite = null,
  activeSentence = null,
  marginalia = false,
  hover = null,
  onCite,
  onHoverSource,
  onFocus,
  onOpen,
  onFeedback,
  onRetry,
  onContinue,
  previewOffered = false,
  onPromoteBlock,
  onPrefillComposer,
  onOpenWorkspaceFile,
  onContinueCode,
}: TurnActions & {
  turn: Turn;
  ended?: Ended;
  conversation: Conversation;
  isLast?: boolean;
  streaming?: boolean;
  litCite?: { seq: number; alias: string } | null;
  activeSentence?: number | null;
  marginalia?: boolean;
  hover?: CiteHover | null;
  onCite?: (cite: { seq: number; alias: string }) => void;
  onHoverSource?: (cite: { seq: number; alias: string } | null) => void;
  onFeedback: () => void;
  onRetry?: () => void;
  onContinue?: (turn: Turn) => void;
  previewOffered?: boolean; // T51a: the settings say the preview is offered
  onPromoteBlock?: (turnId: string, answerId: string, blockIndex: number) => void;
  onPrefillComposer?: (text: string) => void;
  onOpenWorkspaceFile?: (fileId: string, runInteractive?: boolean) => void;
  onContinueCode?: (turn: Turn) => void;
}) {
  const last = turn.last_attempt_status === "completed" ? "completed with no answer text" : turn.last_attempt_status ?? "none";
  const state = turn.answer_text !== null ? "answered" : `unanswered (last attempt ${last})`;
  const trace = watched.get(turn.id); // only a turn this page watched has one
  const offerTurnRetry = Boolean(
    onRetry && isLast && !streaming && turn.attempts_used < turn.max_attempts &&
    (turn.answer_text === null || Boolean(turn.answered_by)),
  );
  const showMarginalia = marginalia && turn.sources.length > 0;
  const saved = turn.answer_text !== null && turn.answer_message_id !== null;
  const [printing, print] = usePrintTarget(saved ? turn.answer_message_id : null);
  const cutOff = turn.answer_text !== null && turn.answer_finish_reason === "length";
  const dateline = [
    turn.answered_by ? "computed" : turn.destination ?? turn.binding,
    turn.web ? `web ${turn.web.mode}` : null,
    turn.pinned_used?.length ? `${turn.pinned_used.length} pin${turn.pinned_used.length === 1 ? "" : "s"}` : null,
  ].filter(Boolean).join(" · ");
  const fr = turn.file_revision;
  const fileLine = fr ? fr.edit_kind === "created" ? `Saved file: ${fr.name} · rev ${fr.revision}`
    : fr.edit_kind === "ai_patch" ? `Patched file: ${fr.name} → rev ${fr.revision}`
    : fr.edit_kind === "ai_replace" ? `Updated file: ${fr.name} → rev ${fr.revision}`
    : `File: ${fr.name} · rev ${fr.revision}` : null;
  return (
    <section className={`turn${focused ? " focused" : ""}${trace ? " traced" : ""}${showMarginalia ? " with-margin" : ""}${printing ? " print-target" : ""}`}
      aria-label={`turn ${turn.seq}`} aria-current={focused || undefined}
      data-turn-id={turn.id} data-stepping={activeSentence !== null ? "on" : undefined}
      id={turn.answer_message_id ? `answer-${turn.answer_message_id}` : undefined} onClick={onFocus}>
      {trace && <Trace marks={trace.marks} chars={trace.chars} />}
      <div className="turn-dateline" aria-hidden="true"><span>{dateline}</span></div>
      <div className="msg user">{turn.user_text}</div>
      {turn.notices.map((n) => (
        <div key={n} className="meta warn">
          {n}
        </div>
      ))}
      <EvidenceRibbon seq={turn.seq} sources={turn.sources} litCite={litCite} onCite={onCite} onHoverSource={onHoverSource} />
      {turn.answer_text !== null ? (
        <Answer text={turn.answer_text} check={turn.check} citations={turn.citations} sentences={turn.sentences}
          sourced={turn.sources.length > 0} litCite={litCite} activeSentence={activeSentence}
          answerId={turn.answer_message_id ?? undefined} turnId={turn.id} previewOffered={previewOffered} paused={streaming} archived={Boolean(conversation.archived_at)}
          onPromoteBlock={onPromoteBlock} onPrefillComposer={onPrefillComposer} />
      ) : (
        <div className="meta warn">{state}</div>
      )}
      {fr && fileLine && (
        <div className="turn-file-badge">
          <span>{fileLine}</span>
          <button type="button" onClick={(e) => { e.stopPropagation(); onOpenWorkspaceFile?.(fr.file_id, false); }}>
            Open in File tab
          </button>
          {previewOffered && !conversation.archived_at && (
            <button type="button" onClick={(e) => { e.stopPropagation(); onOpenWorkspaceFile?.(fr.file_id, true); }}>
              Run interactive
            </button>
          )}
        </div>
      )}
      {cutOff && (
        <div className="meta warn cutoff">
          Stopped at the output limit
          {turn.max_output_tokens !== undefined && ` (configured limit: ${turn.max_output_tokens.toLocaleString("en-US")} tokens)`}
          {turn.can_continue && !streaming && onContinue && (
            <button type="button" className="link" onClick={() => onContinue(turn)}>Continue</button>
          )}
          {!turn.can_continue && !streaming && !conversation.archived_at && onContinueCode && turn.answer_text !== null &&
            (hasTruncatedCodeBlock(turn.answer_text) || Boolean(turn.file_revision)) && (
            <button type="button" className="link" onClick={(e) => { e.stopPropagation(); onContinueCode(turn); }}>Continue code</button>
          )}
        </div>
      )}
      {Boolean(turn.continued) && <div className="meta">Continued {turn.continued} {turn.continued === 1 ? "time" : "times"}</div>}
      {ended && ended.kind !== "completed" && <div className="meta bad">{ended.summary}</div>}
      {ended?.warnings.map((w) => (
        <div key={w} className="meta warn">
          warning: {w}
        </div>
      ))}
      <WebState web={turn.web} />
      <div className="foot">
        <div className="foot-seals">
          {turn.answer_text !== null && <CheckLine check={turn.check} />}
          {turn.answer_text !== null && <SitesLine web={turn.web} />}
          <span className="turn-line">
            {computedBy(turn.answered_by) ?? `${turn.binding} (${turn.model_id})`} · {state} · attempts {turn.attempts_used}/{turn.max_attempts}
          </span>
          <div className="foot-actions">
            {turn.sources.length > 0 && (
              <button type="button" className="link" onClick={onOpen}>
                Sources ({turn.sources.length})
              </button>
            )}
            <button type="button" className="link" onClick={onOpen}>
              Details
            </button>
            {offerTurnRetry && (
              <button type="button" className="link retry-inline" onClick={(e) => { e.stopPropagation(); onRetry!(); }}
                title={turn.answered_by ? "Ask the model instead of the harness computation" : "Run another attempt for this turn"}>
                {turn.answered_by ? "Ask model" : "Retry turn"}
              </button>
            )}
            {turn.answer_text !== null && (
              <CopyButton text={turn.answer_text} label="Copy answer" title="Copy the answer as it was written (Markdown)" />
            )}
            {saved && <SaveAnswer turnId={turn.id} answerId={turn.answer_message_id!} text={turn.answer_text!} onPrint={print} />}
            <FeedbackActions turn={turn} project={conversation.project} memoryEnabled={conversation.memory_enabled}
              onChanged={onFeedback} />
          </div>
        </div>
        <div className="foot-meta">
          <Where answer={turn.destination} web={turn.web} by={turn.answered_by} />
          {trace && <TraceLine marks={trace.marks} chars={trace.chars} />}
        </div>
      </div>
      {showMarginalia && (
        <TurnMarginalia turn={turn} hover={hover} onCite={onCite} onHoverSource={onHoverSource} />
      )}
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

/** Drop every passage this page has read: called when a conversation is deleted, so its text does not stay in
 * the page's memory until the tab is reloaded. */
export const forgetPassages = () => passageCache.clear();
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
  key: string; // which sentence of which turn, and which source: the card stays put while this does not change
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
  litCite = null,
  onFocus,
  onOpen,
  onRetry,
}: TurnActions & {
  live: Live;
  streaming?: boolean;
  litCite?: { seq: number; alias: string } | null;
  onRetry?: () => void;
}) {
  const t = live.turn;
  const end = live.end;
  const partial = (end !== null && end.kind !== "completed" && end.data.interrupted) ||
    (live.interrupted && ["failed", "cancelled", "abandoned"].includes(live.storedStatus ?? ""));
  const uncertain = live.interrupted && !partial;
  const displayedText = (live.continuing?.answer_text ?? "") + live.text;
  const noAnswer = end?.kind === "completed" && end.data.answer === false; // finished, wrote nothing (T14)
  const open = streaming && end === null && !live.interrupted; // the answer is still arriving: a cursor marks where
  const marks = live.marks?.length ? live.marks : null;
  const canRetryLive = Boolean(
    onRetry && !open && t && t.attempt < t.max_attempts &&
    (noAnswer || end?.kind === "failed" || end?.kind === "cancelled" || Boolean(t.answered_by)),
  );
  return (
    <section className={`turn live${focused ? " focused" : ""}${marks ? " traced" : ""}`} aria-label="current turn" aria-current={focused || undefined}
      data-turn-id={t?.turn_id} onClick={onFocus}>
      {marks && <Trace marks={marks} chars={live.text.length} live={open} />}
      {t && (
        <div className="turn-dateline" aria-hidden="true">
          <span>{[t.answered_by ? "computed" : t.destination, t.web ? `web ${t.web.mode}` : null, open ? "live" : null].filter(Boolean).join(" · ")}</span>
        </div>
      )}
      <div className="msg user">{live.userText}</div>
      {open && marks && <ResearchLedger marks={marks} live />}
      {t?.web && t.web.sources.length > 0 && (
        <EvidenceRibbon seq={0} sources={t.web.sources} />
      )}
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
      {!noAnswer && (displayedText || partial || uncertain) &&
        (end?.kind === "completed" ? (
          <Answer text={displayedText} check={end.data.check} citations={end.data.citations} sentences={end.data.sentences}
            sourced={(t?.web?.sources.length ?? 0) > 0} litCite={litCite} />
        ) : (
          <Answer text={displayedText} className={open ? "msg assistant streaming" : "msg assistant"}>
            {partial && <p className="partial gap">[partial: not kept as the answer]</p>}
            {uncertain && <p className="partial gap">[partial: completion not confirmed]</p>}
          </Answer>
        ))}
      {open && !displayedText && <div className="msg assistant streaming" aria-hidden="true" />}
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
          <div className="foot-seals">
            {end?.kind === "completed" && !noAnswer && <CheckLine check={end.data.check} />}
            {end?.kind === "completed" && !noAnswer && <SitesLine web={t.web} />}
            <span className="turn-line">
              {computedBy(t.answered_by) ?? `${t.binding}${t.model ? ` · ${t.model.file}` : ""}`} · attempt {t.attempt}/{t.max_attempts}
              {t.answered_by ? " · Retry asks the model" : ` · ${t.context ?? "context not admitted"}`}
            </span>
            <div className="foot-actions">
              {t.web && t.web.sources.length > 0 && (
                <button type="button" className="link" onClick={onOpen}>
                  Sources ({t.web.sources.length})
                </button>
              )}
              <button type="button" className="link" onClick={onOpen}>
                Details
              </button>
              {canRetryLive && (
                <button type="button" className="link retry-inline" onClick={(e) => { e.stopPropagation(); onRetry!(); }}>
                  {t.answered_by ? "Ask model" : "Retry turn"}
                </button>
              )}
              {end?.kind === "completed" && !noAnswer && live.text && (
                <CopyButton text={displayedText} label="Copy answer" title="Copy the answer as it was written (Markdown)" />
              )}
            </div>
          </div>
          <div className="foot-meta">
            <Where answer={t.destination} web={t.web} by={t.answered_by} />
            {end && marks && <TraceLine marks={marks} chars={live.text.length} />}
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
  litCite = null,
  activeSentence = null,
  activeBinding,
  settings,
  projects = [],
  next,
  onNext,
  onOpenRuntime,
  onRetry,
  onContinue,
  onContinueCode,
  onFocusTurn = () => {},
  onOpenTurn = () => {},
  onStep = () => {},
  onCite = () => {},
  onCiteHover = () => {},
  onSourceHover,
  onFeedback = () => {},
  proof = false,
  marginalia = false,
  hover = null,
  activePins = [],
  pinUsage = [],
  workspaceNotice = null,
  onOpenWorkspaceFile,
  onUndoWorkspaceFile,
  onPromoteBlock,
  onActiveFileChange,
  fileOpenRequest = null,
  onFileOpenHandled,
  onPrefillComposer,
}: {
  /** Proof view: sentences that cite a sent source in full ink, the rest lighter, and a lens on hover. */
  proof?: boolean;
  /** Tufte marginalia beside sourced turns on wide screens when the right Inspector panel is closed. */
  marginalia?: boolean;
  hover?: CiteHover | null;
  activePins?: MemoryItem[];
  pinUsage?: PinUsage[];
  conversation: Conversation | null;
  live: Live | null;
  ended: Map<string, Ended>;
  streaming?: boolean;
  focused?: string | null; // the turn in focus (T17)
  litCite?: { seq: number; alias: string } | null; // hovered source card in TurnPanel
  activeSentence?: { turnId: string; index: number } | null; // stepped sentence (`[` / `]`)
  activeBinding?: Binding;
  settings?: HarnessSettings | null;
  projects?: string[];
  next?: NextOptions;
  onNext?: (next: NextOptions) => void;
  onOpenRuntime?: () => void;
  onRetry?: () => void;
  onContinue?: (turn: Turn) => void;
  onContinueCode?: (turn: Turn) => void;
  onFocusTurn?: (id: string) => void;
  onOpenTurn?: (id: string) => void; // Sources (n) and Details: the Turn tab
  onStep?: (delta: 1 | -1) => void; // ↑/↓ while the thread has focus
  onCite?: (cite: { seq: number; alias: string }) => void;
  onCiteHover?: (cite: CiteHover | null) => void;
  onSourceHover?: (cite: { seq: number; alias: string } | null) => void;
  onFeedback?: () => void;
  workspaceNotice?: WorkspaceUpdate | null;
  onOpenWorkspaceFile?: (fileId: string, runInteractive?: boolean) => void;
  onUndoWorkspaceFile?: (fileId: string, revision: number) => void;
  onPromoteBlock?: (turnId: string, answerId: string, blockIndex: number) => void;
  onActiveFileChange?: () => void;
  fileOpenRequest?: FileOpenRequest | null;
  onFileOpenHandled?: () => void;
  onPrefillComposer?: (text: string) => void;
}) {
  const turns = conversation?.turns ?? [];
  const lastAnsweredIdx = turns.reduce((latest, t, i) => t.answer_text !== null ? i : latest, -1);
  const liveId = live?.turn?.turn_id ?? live?.continuing?.id;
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
  const sentenceDetails = (link: HTMLAnchorElement) => {
    const run = link.closest<HTMLElement>("[data-s]");
    const runs = run ? [...(run.closest(".msg")?.querySelectorAll<HTMLElement>(`[data-s="${run.dataset.s}"]`) ?? [])] : [];
    const citesInSentence = runs.flatMap((r) => [...r.querySelectorAll<HTMLAnchorElement>("a.cite")])
      .map((a) => citeOf({ target: a })).filter((c): c is NonNullable<typeof c> => c !== null);
    const aliases = [...new Set(citesInSentence.filter((c) => c.seq === (citesInSentence[0]?.seq ?? 0)).map((c) => c.alias))];
    const hrefs = new Set(citesInSentence.map((c) => `${c.seq}:${c.alias}`));
    return { run, sentence: runs.map((r) => r.textContent ?? "").join(""), aliases, more: Math.max(0, hrefs.size - 1) };
  };

  const showPreview = (cite: { seq: number; alias: string; link: HTMLAnchorElement }, anchor: HTMLElement = cite.link) => {
    const stored = turns.find((t) => t.seq === cite.seq);
    const sources: SourceView[] = stored?.sources ?? (live?.turn?.web?.sources ?? []);
    const rect = anchor.getBoundingClientRect();
    const low = rect.bottom > window.innerHeight - 280;
    const { run, sentence, aliases, more } = sentenceDetails(cite.link);
    const key = `${cite.link.closest<HTMLElement>(".turn")?.dataset.turnId ?? ""}:${run?.dataset.s ?? ""}:${cite.seq}:${cite.alias}`;
    setPreview((shown) => shown?.key === key ? shown : {
      key, alias: cite.alias, seq: cite.seq, turnId: stored?.id ?? null,
      sentence, more,
      source: sources.find((s) => s.aliases.includes(cite.alias)) ?? null,
      left: Math.max(12, Math.min(rect.left, window.innerWidth - 392)),
      top: low ? null : rect.bottom + 8, bottom: low ? window.innerHeight - rect.top + 8 : null,
    });
    return { sentence, aliases };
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

  const latestLabel = `↓ Latest${streaming ? " · the answer is still arriving" : ""}`;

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
          const { sentence } = showPreview(cite);
          onCiteHover({ seq: cite.seq, alias: cite.alias, aliases: [cite.alias], sentence });
          return;
        }
        if (!proof) return;
        // The lens: in proof view the whole cited sentence answers to the pointer, and highlights all its cited cards.
        const run = (e.target as HTMLElement).closest<HTMLElement>(".s-cited");
        const first = run?.closest(".msg")?.querySelector<HTMLAnchorElement>(`[data-s="${run.dataset.s}"] a.cite`);
        const found = first ? citeOf({ target: first }) : null;
        if (run && found) {
          const { sentence, aliases } = showPreview(found, run);
          onCiteHover({ seq: found.seq, alias: found.alias, aliases, sentence });
        }
      }}
      onMouseOut={(e) => {
        if (proof) { // still inside the same sentence: the card and panel highlight stay
          const from = (e.target as HTMLElement).closest<HTMLElement>("[data-s]");
          const into = (e.relatedTarget as HTMLElement | null)?.closest?.<HTMLElement>("[data-s]");
          if (from && into && from.dataset.s === into.dataset.s && from.closest(".msg") === into.closest(".msg")) return;
        }
        if (citeOf(e) || (proof && (e.target as HTMLElement).closest(".s-cited"))) {
          onCiteHover(null);
          setPreview(null);
        }
      }}
      onFocus={(e: FocusEvent<HTMLDivElement>) => {
        const cite = citeOf(e);
        if (cite) {
          const { sentence } = showPreview(cite);
          onCiteHover({ seq: cite.seq, alias: cite.alias, aliases: [cite.alias], sentence });
        }
      }}
      onBlur={(e: FocusEvent<HTMLDivElement>) => {
        if (citeOf(e)) {
          onCiteHover(null);
          setPreview(null);
        }
      }}>
      {proof && (
        <div className="proof-legend" role="note">
          <b>Proof view</b> <span className="s-cited">full ink: the sentence cites a source that was sent</span> ·{" "}
          <span className="s-plain">light: it cites none</span> · point at a cited sentence to see the passage.
          It shows what is cited, not what is true.
        </div>
      )}
      {conversation?.system_prompt && <div className="meta">system: {conversation.system_prompt}</div>}
      {conversation && <CombinedFiles key={conversation.id} conversation={conversation} previewOffered={settings?.preview?.offered ?? false} paused={streaming}
        activeFileId={conversation.active_file?.id ?? null} onActiveFileChange={onActiveFileChange}
        openRequest={fileOpenRequest} onOpenRequestHandled={onFileOpenHandled} onPrefillComposer={onPrefillComposer} />}
      {turns.map((t, idx) =>
        live && t.id === liveId && (live.continuing
          ? streaming && !live.interrupted && !live.errors.length && (!live.end || (live.end.kind === "completed" && live.end.data.answer))
          : t.answer_text === null || live.interrupted) ? (
          <LiveTurn key={t.id} live={live} streaming={streaming} litCite={litCite} onRetry={onRetry} {...liveActions(t.id)} />
        ) : (
          <StoredTurn key={t.id} turn={t} ended={ended.get(t.id)} conversation={conversation!} focused={focused === t.id}
            isLast={idx === turns.length - 1 && !live} streaming={streaming} litCite={litCite}
            activeSentence={activeSentence?.turnId === t.id ? activeSentence.index : null}
            marginalia={marginalia} hover={hover} onCite={onCite} onHoverSource={onSourceHover}
            onFocus={() => onFocusTurn(t.id)} onOpen={() => onOpenTurn(t.id)} onFeedback={onFeedback} onRetry={onRetry}
            onContinue={idx === turns.length - 1 ? onContinue : undefined}
            onContinueCode={idx === lastAnsweredIdx ? onContinueCode : undefined}
            previewOffered={settings?.preview?.offered ?? false} onPromoteBlock={!conversation?.archived_at ? onPromoteBlock : undefined}
            onPrefillComposer={onPrefillComposer} onOpenWorkspaceFile={onOpenWorkspaceFile} />
        ),
      )}
      {workspaceNotice && (
        <div className={`workspace-notice ${workspaceNotice.status}`} role="status">
          {workspaceNotice.status === "applied" && <>
            {workspaceNotice.mode === "continue" ? (
              <span>{workspaceNotice.complete === false
                ? `Continued ${workspaceNotice.file.name} → rev ${workspaceNotice.file.revision} (+${workspaceNotice.lines_added} lines) — still incomplete; click Continue code to finish`
                : `Completed ${workspaceNotice.file.name} → rev ${workspaceNotice.file.revision} (+${workspaceNotice.lines_added} lines)`}</span>
            ) : (
              <span>Updated {workspaceNotice.file.name} → rev {workspaceNotice.file.revision} ({
                workspaceNotice.mode === "patch"
                  ? `${workspaceNotice.blocks_applied} patch block${workspaceNotice.blocks_applied === 1 ? "" : "s"}`
                  : "full file"
              }, +{workspaceNotice.lines_added} / -{workspaceNotice.lines_removed} lines)</span>
            )}
            {workspaceNotice.mode === "continue" && workspaceNotice.complete === false && <button type="button" onClick={() => onOpenWorkspaceFile?.(workspaceNotice.file.id, false)}>Open</button>}
            {(settings?.preview?.offered ?? false) && workspaceNotice.complete !== false && <button type="button" onClick={() => onOpenWorkspaceFile?.(workspaceNotice.file.id, true)}>Run interactive</button>}
            {workspaceNotice.previous_revision && <button type="button" onClick={() => onUndoWorkspaceFile?.(workspaceNotice.file.id, workspaceNotice.previous_revision)}>Undo (rev {workspaceNotice.previous_revision})</button>}
            {workspaceNotice.diff && <details className="workspace-diff"><summary>View diff</summary><pre><code>{workspaceNotice.diff}</code></pre></details>}
          </>}
          {workspaceNotice.status === "created" && <>
            <span>{workspaceNotice.mode === "continue"
              ? workspaceNotice.complete === false
                ? `Continued ${workspaceNotice.file.name} (rev ${workspaceNotice.file.revision}) — still incomplete; click Continue code to finish`
                : `Completed ${workspaceNotice.file.name} · rev ${workspaceNotice.file.revision}${workspaceNotice.lines_added ? ` (+${workspaceNotice.lines_added} lines)` : ""} — follow-up messages will edit this file`
              : `Active file saved: ${workspaceNotice.file.name} (rev ${workspaceNotice.file.revision}) — follow-up messages will edit this file`}</span>
            {workspaceNotice.mode === "continue" && <button type="button" onClick={() => onOpenWorkspaceFile?.(workspaceNotice.file.id, false)}>Open</button>}
            {(settings?.preview?.offered ?? false) && workspaceNotice.complete !== false && <button type="button" onClick={() => onOpenWorkspaceFile?.(workspaceNotice.file.id, true)}>Run interactive</button>}
          </>}
          {workspaceNotice.status === "failed" && <>
            <span>Could not apply edit to {workspaceNotice.name ?? "active file"}: {workspaceNotice.error}</span>
            {onPrefillComposer && <button type="button" onClick={() => onPrefillComposer(`The previous patch did not match (${workspaceNotice.error}). Please reply with one complete \`\`\`html code block for ${workspaceNotice.name ?? "the active file"} incorporating the requested change.`)}>Retry as full file</button>}
          </>}
        </div>
      )}
      {live && !liveIsStored && <LiveTurn live={live} streaming={streaming} litCite={litCite} onRetry={onRetry} {...liveActions(liveId)} />}
      {!conversation && !live && (
        <Frontispiece binding={activeBinding} settings={settings} projects={projects} next={next} onNext={onNext}
          onOpenRuntime={onOpenRuntime} activePins={activePins} pinUsage={pinUsage} />
      )}
      {away && (conversation || live) && (
        <button type="button" className="to-latest" aria-label={latestLabel} onClick={() => {
          following.current = true;
          setAway(false);
          toEnd();
        }}>
          <IconArrowDown />
          <span>Latest{streaming ? " · the answer is still arriving" : ""}</span>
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
