import { useState } from "react";
import { shared } from "../lens";
import type { Passage, SourceView } from "../types";
import { cardId } from "./Answer";

const isWeb = (url: string) => /^https?:\/\//i.test(url);

function host(url: string): string {
  try {
    return new URL(url).host || url; // a file on this machine has no host: its own name
  } catch {
    return url;
  }
}

export const sourceKey = (s: { url: string; snippet: boolean }) => `${s.url} ${s.snippet}`;

function PassageBody({ text, sentence, lens }: { text: string; sentence?: string | null; lens: boolean }) {
  if (!lens || !sentence) return <>{text}</>;
  const pieces = shared(sentence, text);
  return (
    <>
      {pieces.map((p, i) => (
        p.hit ? <mark key={i} className="lens-hit">{p.text}</mark> : <span key={i}>{p.text}</span>
      ))}
    </>
  );
}

/** The sources a turn sent, one card each, in the inspector's Turn tab (T17). Passages show once the store's copy is
 * read; hovering a citation or sentence marks its card(s), and hovering a card illuminates its sentences in the thread. */
export function SourceList({
  turnSeq,
  sources,
  passages,
  marked,
  markedAliases,
  activeSentence,
  onHoverAlias,
}: {
  turnSeq: number;
  sources: SourceView[];
  passages: Map<string, Passage[]> | null;
  marked: string | null;
  markedAliases?: ReadonlySet<string>;
  activeSentence?: string | null;
  onHoverAlias?: (alias: string | null) => void;
}) {
  const [lens, setLens] = useState(true);
  const isMarked = (aliases: string[]) =>
    aliases.some((a) => a === marked || Boolean(markedAliases?.has(a)));

  return (
    <div className="source-folio">
      {activeSentence && passages && (
        <div className="folio-bar">
          <span className="meta">Shared words marked (not proof)</span>
          <button type="button" className="link folio-toggle" aria-pressed={lens} onClick={() => setLens((v) => !v)}>
            {lens ? "Hide lens" : "Show lens"}
          </button>
        </div>
      )}
      <ul className="cards">
        {sources.map((s) => {
          const lit = isMarked(s.aliases);
          const list = passages?.get(sourceKey(s));
          return (
            <li key={sourceKey(s)} className={`card${lit ? " marked" : ""}`}
              id={cardId(turnSeq, s.aliases[0])}
              onMouseEnter={() => onHoverAlias?.(s.aliases[0])}
              onMouseLeave={() => onHoverAlias?.(null)}>
              {s.aliases.slice(1).map((a) => (
                <span key={a} id={cardId(turnSeq, a)} />
              ))}
              <div className="card-head">
                <span className="aliases">{s.aliases.join(", ")}</span>{" "}
                {isWeb(s.url) ? (
                  <a href={s.url} target="_blank" rel="noopener noreferrer">
                    {s.title ?? s.url}
                  </a>
                ) : (
                  <span>{s.title ?? s.url}</span>
                )}
              </div>
              <div className="meta">
                {host(s.url)} · {s.dates}
                {s.snippet ? " · search snippet" : ""}
                {s.stale ? " · stale copy (its recheck failed)" : ""}
              </div>
              {list?.map((p) => (
                <blockquote key={p.alias} className="passage">
                  <span className="aliases">{p.alias}</span>{" "}
                  <PassageBody text={p.text} sentence={lit ? activeSentence : null} lens={lens} />
                  {p.truncated ? " [page cut at the byte cap]" : ""}
                </blockquote>
              ))}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
