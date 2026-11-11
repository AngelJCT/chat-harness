import type { KeyboardEvent, MouseEvent } from "react";
import type { Check, Conversation, EndEvent, Ref, Turn, TurnEvent, UsageEvent, WebPack, WebRecord } from "../types";
import { Answer } from "./Answer";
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
export function Where({ answer, web }: { answer: string | null; web: WebRecord | WebPack | null }) {
  return (
    <div className="where">
      <span>
        <b>Answer generated:</b> {answer ?? "not recorded"}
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
    </>
  );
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
  return (
    <section className={`turn${focused ? " focused" : ""}`} aria-label={`turn ${turn.seq}`} aria-current={focused || undefined}
      data-turn-id={turn.id} id={turn.answer_message_id ? `answer-${turn.answer_message_id}` : undefined} onClick={onFocus}>
      <div className="msg user">{turn.user_text}</div>
      {turn.notices.map((n) => (
        <div key={n} className="meta warn">
          {n}
        </div>
      ))}
      {turn.answer_text !== null ? (
        <Answer text={turn.answer_text} check={turn.check} citations={turn.citations} />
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
        <Where answer={turn.destination} web={turn.web} />
        <div className="foot-row">
          <span className="turn-line">
            {computedBy(turn.answered_by) ?? `${turn.binding} (${turn.model_id})`} · {state} · attempts {turn.attempts_used}/{turn.max_attempts}
          </span>
          {turn.answer_text !== null && <CheckLine check={turn.check} />}
          {turn.sources.length > 0 && (
            <button type="button" className="link" onClick={onOpen}>
              Sources ({turn.sources.length})
            </button>
          )}
          <button type="button" className="link" onClick={onOpen}>
            Details
          </button>
          <FeedbackActions turn={turn} project={conversation.project} memoryEnabled={conversation.memory_enabled}
            onChanged={onFeedback} />
        </div>
      </div>
    </section>
  );
}

/** A citation's href names the turn whose source it is and the alias: `#source-t<seq>-<alias>`. */
function citeOf(event: MouseEvent<HTMLDivElement>): { seq: number; alias: string } | null {
  const link = (event.target as HTMLElement).closest<HTMLAnchorElement>("a.cite");
  const m = /^#source-t(\d+)-(.+)$/.exec(link?.getAttribute("href") ?? "");
  return m ? { seq: Number(m[1]), alias: m[2] } : null;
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
  return (
    <section className={`turn live${focused ? " focused" : ""}`} aria-label="current turn" aria-current={focused || undefined}
      data-turn-id={t?.turn_id} onClick={onFocus}>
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
          <Answer text={live.text} check={end.data.check} citations={end.data.citations} />
        ) : (
          <Answer text={live.text} className={open ? "msg assistant streaming" : "msg assistant"}>
            {partial && <p className="partial gap">[partial: not kept as the answer]</p>}
            {uncertain && <p className="partial gap">[partial: completion not confirmed]</p>}
          </Answer>
        ))}
      {open && !live.text && <div className="msg assistant streaming" aria-hidden="true" />}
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
          <Where answer={t.destination} web={t.web} />
          <div className="foot-row">
            <span className="turn-line">
              {computedBy(t.answered_by) ?? `${t.binding}${t.model ? ` · ${t.model.file}` : ""}`} · attempt {t.attempt}/{t.max_attempts}
              {t.answered_by ? " · Retry asks the model" : ` · ${t.context ?? "context not admitted"}`}
            </span>
            {end?.kind === "completed" && !noAnswer && <CheckLine check={end.data.check} />}
            {t.web && t.web.sources.length > 0 && (
              <button type="button" className="link" onClick={onOpen}>
                Sources ({t.web.sources.length})
              </button>
            )}
            <button type="button" className="link" onClick={onOpen}>
              Details
            </button>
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
}: {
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
  const liveActions = (id: string | undefined): TurnActions =>
    id ? { focused: focused === id, onFocus: () => onFocusTurn(id), onOpen: () => onOpenTurn(id) } : {};

  const click = (event: MouseEvent<HTMLDivElement>) => {
    const cite = citeOf(event);
    if (!cite) return;
    event.preventDefault();
    onCite(cite);
  };
  const key = (event: KeyboardEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement;
    if (target.closest("input, textarea, select, [contenteditable='true']")) return;
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    onStep(event.key === "ArrowDown" ? 1 : -1);
  };

  return (
    <div className="log" aria-live="polite" aria-label="Thread" tabIndex={0} onClickCapture={click} onKeyDown={key}
      onMouseOver={(e) => {
        const cite = citeOf(e);
        if (cite) onCiteHover(cite);
      }}
      onMouseOut={(e) => {
        if (citeOf(e)) onCiteHover(null);
      }}>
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
    </div>
  );
}

/** The palette's modifier key as this platform names it. */
export const IS_MAC = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.userAgent);
export const MOD = IS_MAC ? "⌘" : "Ctrl";
