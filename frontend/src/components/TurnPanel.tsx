// The inspector's Turn tab (T17): for the turn in focus, its sources and passages, the memory it sent, its check, and
// its diagnostics. Everything comes from routes that existed before T17; nothing here is computed for display.

import { useEffect, useState } from "react";
import { get, path } from "../api";
import type {
  Binding, Conversation, Coverage, Passage, Ref, SourceWithPassages, TurnEvent, WebPack, WebRecord,
} from "../types";
import { cardId } from "./Answer";
import { CountText } from "./Count";
import { TurnDiagnostics } from "./Diagnostics";
import { memorySent, Where, type CiteHover, type Ended, type Live } from "./Log";
import { SourceList, sourceKey } from "./Sources";

/** A citation the user pointed at: the turn whose source it is, and the alias. `n` changes on every click. */
export interface CiteTarget {
  seq: number;
  alias: string;
  n: number;
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="tp-section">
      <h3>{title}</h3>
      {children}
    </section>
  );
}

/** Whether the turn did web work (searched or fetched a supplied URL): its record exists either way. */
function didWebWork(web: WebRecord | WebPack | null): boolean {
  return web !== null && web.from_sources !== null;
}

/** One line per anchor (quoted phrases, names, numbers), fewest hits first; words are not shown. */
function CoverageLines({ coverage }: { coverage: Coverage | null | undefined }) {
  if (coverage == null) return <div className="meta">not recorded</div>;
  const anchors = coverage.terms.filter((t) => t.kind !== "word").sort((a, b) => a.hits - b.hits);
  const fired = coverage.trigger;
  const how = fired?.form === "no_passages"
    ? `D9 trigger 2 (${fired.rule}) fired: ${fired.reason}; the ${coverage.passages} withheld, answer not from sources`
    : fired ? `D9 trigger 2 (${fired.rule}) fired: ${fired.reason}; passages sent with that stated` : null;
  if (anchors.length === 0) return <div className="meta">no key terms in the message</div>;
  return (
    <>
      {how && <div className="meta tp-fired">{how}</div>}
      {anchors.map((t, i) => (
        <div key={i} className="meta">
          {`'${t.text}' in ${t.hits} of ${coverage.passages} passages`}
        </div>
      ))}
    </>
  );
}

/** T44: the pinned notes a turn sent and what their block added to the request, or why none went. Nothing when
 * the scope had no pins, so a store without pins shows what it showed before. `refs`: as stored; `pack`: the
 * live turn's, which also has the count and the reason. */
export function PinnedSection({ refs, pack }: { refs: Ref[]; pack: TurnEvent["pinned"] | undefined }) {
  const sent = pack?.sent.length ? pack.sent : refs;
  const why = pack && !pack.sent.length ? pack.label : null;
  if (!sent.length && !why) return null;
  return (
    <Section title="Pinned">
      {sent.length ? (
        <div className="meta">
          sent: {sent.map((r) => r.label).join(", ")}
          {pack?.tokens && (
            <>
              {" "}· the block added <CountText count={pack.tokens} /> tokens
            </>
          )}
        </div>
      ) : (
        <div className="meta">none sent: {why}</div>
      )}
    </Section>
  );
}

export function TurnPanel({
  conversation,
  focused,
  live,
  ended,
  bindings,
  reloadKey,
  hover,
  target,
  onSourceHover,
}: {
  conversation: Conversation | null;
  focused: string | null;
  live: Live | null;
  ended: Map<string, Ended>;
  bindings: Binding[];
  reloadKey: number;
  hover: CiteHover | null;
  target: CiteTarget | null;
  onSourceHover?: (cite: { seq: number; alias: string } | null) => void;
}) {
  const stored = conversation?.turns.find((t) => t.id === focused) ?? null;
  const streaming = live?.turn && live.turn.turn_id === focused && live.end === null && !live.interrupted ? live : null;
  const unstored = live?.turn && live.turn.turn_id === focused && !stored ? live : null;
  const [passages, setPassages] = useState<Map<string, Passage[]> | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const storedId = stored?.id ?? null;
  const hasSources = (stored?.sources.length ?? 0) > 0;

  useEffect(() => {
    setPassages(null);
    setProblem(null);
    if (!storedId || !hasSources) return;
    let current = true;
    get<{ sources: SourceWithPassages[] }>(path.sources(storedId)).then((r) => {
      if (!current) return;
      if (r.ok) setPassages(new Map(r.data.sources.map((s) => [sourceKey(s), s.passages])));
      else setProblem(r.error.message);
    });
    return () => {
      current = false;
    };
  }, [storedId, hasSources, reloadKey]);

  const seq = stored?.seq ?? (unstored ? (conversation?.turns.length ?? 0) + 1 : null);
  useEffect(() => {
    if (!target || target.seq !== seq) return;
    document.getElementById(cardId(target.seq, target.alias))?.scrollIntoView?.({ block: "nearest" });
  }, [target, seq, passages]);

  if (!conversation && !unstored) {
    return <div className="meta">Open a conversation to see a turn's sources, memory, check, and diagnostics.</div>;
  }
  if (!stored && !unstored) {
    return (
      <div className="meta">
        {conversation?.turns.length
          ? "Choose a turn to see its sources, memory, check, and diagnostics."
          : "This conversation has no turns yet."}
      </div>
    );
  }
  const marked = hover?.seq === seq ? hover.alias : target?.seq === seq ? target.alias : null;
  const markedAliases = hover?.seq === seq && hover.aliases?.length
    ? new Set(hover.aliases)
    : marked ? new Set([marked]) : undefined;
  const activeSentence = hover?.seq === seq ? (hover.sentence ?? null) : null;
  const hoverSource = seq != null && onSourceHover
    ? (alias: string | null) => onSourceHover(alias ? { seq, alias } : null)
    : undefined;

  if (stored) {
    const end = ended.get(stored.id);
    const sent = memorySent(stored.memory_used).replace(/^ · /, "");
    return (
      <div className="turn-panel" aria-label={`turn ${stored.seq} in focus`}>
        <div className="tp-head">
          <span className="tp-seq">Turn {String(stored.seq).padStart(2, "0")}</span>
          <span className="meta">{stored.answer_text !== null ? "answered" : "unanswered"}</span>
        </div>
        <div className="tp-user">{stored.user_text}</div>
        <Where answer={stored.destination} web={stored.web} by={stored.answered_by} />
        <Section title={`Sources (${stored.sources.length})`}>
          {problem && <div className="meta bad">{problem}</div>}
          {stored.sources.length ? (
            <SourceList turnSeq={stored.seq} sources={stored.sources} passages={passages} marked={marked}
              markedAliases={markedAliases} activeSentence={activeSentence} onHoverAlias={hoverSource} />
          ) : (
            <div className="meta">no sources sent</div>
          )}
        </Section>
        {didWebWork(stored.web) && (
          <Section title="Coverage">
            <CoverageLines coverage={stored.web?.coverage} />
          </Section>
        )}
        <PinnedSection refs={stored.pinned_used ?? []}
          pack={live?.turn && live.turn.turn_id === stored.id ? live.turn.pinned : undefined} />
        <Section title="Memory">
          <div className="meta">{sent}</div>
        </Section>
        <Section title="Check">
          {stored.check ? (
            <>
              <div className="meta">{stored.check.label}</div>
              {stored.check.flags.map((f, i) => (
                <div key={i} className="meta warn">
                  {f.kind}: {f.detail}
                </div>
              ))}
            </>
          ) : (
            <div className="meta">no check recorded</div>
          )}
          {end?.kind === "completed" && <div className="meta">{end.summary}</div>}
        </Section>
        <Section title="Diagnostics">
          <TurnDiagnostics turnId={stored.id} bindings={bindings} liveTurn={streaming?.turn ?? null}
            liveUsage={streaming?.usage ?? null} reloadKey={reloadKey} />
        </Section>
      </div>
    );
  }

  const t = unstored!.turn!;
  return (
    <div className="turn-panel" aria-label={`turn ${seq} in focus`}>
      <div className="tp-head">
        <span className="tp-seq">Turn {String(seq).padStart(2, "0")}</span>
        <span className="meta">{unstored!.end ? unstored!.end.kind : "streaming"}</span>
      </div>
      <div className="tp-user">{unstored!.userText}</div>
      <Where answer={t.destination} web={t.web} by={t.answered_by} />
      <Section title={`Sources (${t.web?.sources.length ?? 0})`}>
        {t.web?.sources.length ? (
          <SourceList turnSeq={seq!} sources={t.web.sources} passages={null} marked={marked}
            markedAliases={markedAliases} activeSentence={activeSentence} onHoverAlias={hoverSource} />
        ) : (
          <div className="meta">no sources sent</div>
        )}
      </Section>
      {didWebWork(t.web ?? null) && (
        <Section title="Coverage">
          <CoverageLines coverage={t.web?.coverage} />
        </Section>
      )}
      <PinnedSection refs={[]} pack={t.pinned} />
      <Section title="Memory">
        <div className="meta">{t.memory?.label ?? "not recorded"}</div>
      </Section>
      {unstored!.end?.kind === "completed" && (
        <Section title="Check">
          <div className="meta">{unstored!.end.data.check?.label ?? "no check recorded"}</div>
          <div className="meta">{unstored!.end.data.summary}</div>
        </Section>
      )}
      <Section title="Diagnostics">
        <TurnDiagnostics turnId={null} bindings={bindings} liveTurn={t} liveUsage={unstored!.usage} reloadKey={reloadKey} />
      </Section>
    </div>
  );
}
