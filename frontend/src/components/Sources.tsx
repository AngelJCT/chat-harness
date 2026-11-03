import { useState } from "react";
import { get, path } from "../api";
import type { Passage, SourceView, SourceWithPassages } from "../types";
import { cardId } from "./Answer";

const isWeb = (url: string) => /^https?:\/\//i.test(url);

function host(url: string): string {
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}

/** The sources a turn sent, one card each, folded under the answer; a citation opens the fold (Log).
 * Passage text is read from the store when asked for. */
export function SourceCards({ turnId, turnSeq, sources }: { turnId: string | null; turnSeq: number; sources: SourceView[] }) {
  const [passages, setPassages] = useState<Map<string, Passage[]> | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  if (!sources.length) return null;

  const load = async () => {
    if (!turnId) return;
    const result = await get<{ sources: SourceWithPassages[] }>(path.sources(turnId));
    if (!result.ok) {
      setProblem(result.error.message);
      return;
    }
    setPassages(new Map(result.data.sources.map((s) => [`${s.url} ${s.snippet}`, s.passages])));
  };

  return (
    <details className="fold sources">
      <summary>Sources ({sources.length})</summary>
      {((turnId && passages === null) || problem) && (
        <div className="row">
          {turnId && passages === null && (
            <button type="button" onClick={load}>
              Show passages
            </button>
          )}
          {problem && <span className="meta bad">{problem}</span>}
        </div>
      )}
      <ul className="cards">
        {sources.map((s) => (
          <li key={`${s.url} ${s.snippet}`} className="card" id={cardId(turnSeq, s.aliases[0])}>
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
            {passages?.get(`${s.url} ${s.snippet}`)?.map((p) => (
              <blockquote key={p.alias} className="passage">
                <span className="aliases">{p.alias}</span> {p.text}
                {p.truncated ? " [page cut at the byte cap]" : ""}
              </blockquote>
            ))}
          </li>
        ))}
      </ul>
    </details>
  );
}
