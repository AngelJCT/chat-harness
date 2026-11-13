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

/** The sources a turn sent, one card each, in the inspector's Turn tab (T17). Passages show once the store's copy is
 * read; a citation's alias marks its card while it is hovered. */
export function SourceList({
  turnSeq,
  sources,
  passages,
  marked,
}: {
  turnSeq: number;
  sources: SourceView[];
  passages: Map<string, Passage[]> | null;
  marked: string | null;
}) {
  return (
    <ul className="cards">
      {sources.map((s) => (
        <li key={sourceKey(s)} className={`card${marked && s.aliases.includes(marked) ? " marked" : ""}`}
          id={cardId(turnSeq, s.aliases[0])}>
          {s.aliases.slice(1).map((a) => (
            <span key={a} id={cardId(turnSeq, a)} />
          ))}
          <div>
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
          {passages?.get(sourceKey(s))?.map((p) => (
            <blockquote key={p.alias} className="passage">
              <span className="aliases">{p.alias}</span> {p.text}
              {p.truncated ? " [page cut at the byte cap]" : ""}
            </blockquote>
          ))}
        </li>
      ))}
    </ul>
  );
}
