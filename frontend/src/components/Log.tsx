import type { MouseEvent } from "react";
import type { Conversation, EndEvent, Ref, Turn, TurnEvent, UsageEvent, WebPack, WebRecord } from "../types";
import { Answer } from "./Answer";
import { FeedbackActions } from "./Feedback";
import { SourceCards } from "./Sources";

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

function StoredTurn({
  turn,
  ended,
  conversation,
  onDiagnostics,
  onFeedback,
}: {
  turn: Turn;
  ended?: Ended;
  conversation: Conversation;
  onDiagnostics: (id: string) => void;
  onFeedback: () => void;
}) {
  const last = turn.last_attempt_status === "completed" ? "completed with no answer text" : turn.last_attempt_status ?? "none";
  const state = turn.answer_text !== null ? "answered" : `unanswered (last attempt ${last})`;
  return (
    <section className="turn" aria-label={`turn ${turn.seq}`} id={turn.answer_message_id ? `answer-${turn.answer_message_id}` : undefined}>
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
          <SourceCards turnId={turn.id} turnSeq={turn.seq} sources={turn.sources} />
          <details className="fold">
            <summary>Details</summary>
            <div className="meta">
              {turn.binding} ({turn.model_id}) · {state} · attempts {turn.attempts_used}/{turn.max_attempts}
              {memorySent(turn.memory_used)}
            </div>
            {ended?.kind === "completed" && <div className="meta">{ended.summary}</div>}
            {turn.check && <div className="meta">{turn.check.label}</div>}
          </details>
          <button type="button" className="link" onClick={() => onDiagnostics(turn.id)}>
            Diagnostics
          </button>
          <FeedbackActions turn={turn} project={conversation.project} memoryEnabled={conversation.memory_enabled}
            onChanged={onFeedback} />
        </div>
      </div>
    </section>
  );
}

/** A citation opens the folded source list that holds its card, so the jump lands on a visible card. */
function openCitedFold(event: MouseEvent<HTMLDivElement>) {
  const link = (event.target as HTMLElement).closest<HTMLAnchorElement>("a.cite");
  const id = link?.getAttribute("href")?.slice(1);
  const fold = id ? document.getElementById(id)?.closest("details") : null;
  if (fold) fold.open = true;
}

export function LiveTurn({ live, seq, streaming = false }: { live: Live; seq: number; streaming?: boolean }) {
  const t = live.turn;
  const end = live.end;
  const partial = (end !== null && end.kind !== "completed" && end.data.interrupted) ||
    (live.interrupted && ["failed", "cancelled", "abandoned"].includes(live.storedStatus ?? ""));
  const uncertain = live.interrupted && !partial;
  const noAnswer = end?.kind === "completed" && end.data.answer === false; // finished, wrote nothing (T14)
  const open = streaming && end === null && !live.interrupted; // the answer is still arriving: a cursor marks where
  return (
    <section className="turn live" aria-label="current turn">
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
            {t.web && <SourceCards turnId={null} turnSeq={seq} sources={t.web.sources} />}
            <details className="fold">
              <summary>Details</summary>
              <div className="meta">
                {t.binding}
                {t.model ? ` · ${t.model.file}` : ""} · attempt {t.attempt}/{t.max_attempts} · {t.context ?? "context not admitted"}
              </div>
              {end?.kind === "completed" && <div className="meta">{end.data.summary}</div>}
              {end?.data.check && <div className="meta">{end.data.check.label}</div>}
            </details>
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
  onDiagnostics,
  onFeedback = () => {},
}: {
  conversation: Conversation | null;
  live: Live | null;
  ended: Map<string, Ended>;
  streaming?: boolean;
  onDiagnostics: (id: string) => void;
  onFeedback?: () => void;
}) {
  const turns = conversation?.turns ?? [];
  const liveId = live?.turn?.turn_id;
  const liveIsStored = turns.some((t) => t.id === liveId);
  return (
    <div className="log" aria-live="polite" onClickCapture={openCitedFold}>
      {conversation?.system_prompt && <div className="meta">system: {conversation.system_prompt}</div>}
      {turns.map((t) =>
        live && t.id === liveId && (t.answer_text === null || live.interrupted) ? (
          <LiveTurn key={t.id} live={live} seq={t.seq} streaming={streaming} />
        ) : (
          <StoredTurn key={t.id} turn={t} ended={ended.get(t.id)} conversation={conversation!} onDiagnostics={onDiagnostics}
            onFeedback={onFeedback} />
        ),
      )}
      {live && !liveIsStored && <LiveTurn live={live} seq={turns.length + 1} streaming={streaming} />}
      {!conversation && !live && (
        <div className="empty">
          <div className="empty-mark" aria-hidden="true" />
          <div>Open a conversation, or send a message to start one.</div>
          <div className="meta">Pick a model at the top. Panels hold Models, Memory, Maintenance, and Diagnostics.</div>
        </div>
      )}
    </div>
  );
}
