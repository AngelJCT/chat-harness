// The preview of a stored answer's HTML block (T51a, DECISIONS D57). The page asks the check route for the cleaned
// copy, checks it with the browser's parser (previewCheck.ts), and only then points a frame with no sandbox
// allowance at the preview route. The frame is never handed the cleaned text: it loads the route itself.

import { useEffect, useState } from "react";
import { get, path } from "../api";
import { checkCleaned, type Allowed } from "../previewCheck";

interface Check {
  cleaned: string;
  removed: Record<string, number>;
  allowed: Allowed;
}

type State =
  | { kind: "checking" }
  | { kind: "refused"; message: string }
  | { kind: "withheld"; found: string }
  | { kind: "shown"; removed: Record<string, number> };

// Display text for the kinds the route counts; not a list of what is allowed.
const WORDS: Record<string, [string, string]> = {
  script: ["script", "scripts"],
  handler: ["event handler", "event handlers"],
  address: ["outside address", "outside addresses"],
  attribute: ["attribute", "attributes"],
  tag: ["tag not on the list", "tags not on the list"],
  style: ["style sheet holding markup", "style sheets holding markup"],
  meta: ["meta tag", "meta tags"],
  comment: ["comment", "comments"],
  iframe: ["frame", "frames"],
};

/** "Removed: 3 scripts, 2 outside addresses": largest count first, ties in the route's order. */
export function removedLine(removed: Record<string, number>): string {
  const kinds = Object.entries(removed).sort((a, b) => b[1] - a[1]); // a stable sort keeps the route's order
  if (kinds.length === 0) return "Nothing was removed.";
  return "Removed: " + kinds.map(([kind, n]) => {
    const [one, many] = WORDS[kind] ?? [`${kind} element`, `${kind} elements`];
    return `${n} ${n === 1 ? one : many}`;
  }).join(", ");
}

type PreviewTarget = {
  turnId: string;
  answerId: string;
  /** The block's index among all fenced blocks of the answer, from zero. */
  n: number;
  url?: never;
} | { url: string; turnId?: never; answerId?: never; n?: never };

export function PreviewPanel({ turnId, answerId, n, url, onClose }: PreviewTarget & {
  onClose: () => void;
}) {
  const previewUrl = url ?? path.preview(turnId!, answerId!, n!);
  const checkUrl = `${previewUrl}/check`;
  const [load, setLoad] = useState(0); // each Reload asks again and gives the frame a new element
  const [checked, setChecked] = useState<{ key: string; state: State } | null>(null);
  const checkKey = `${checkUrl}:${load}`;
  const state: State = checked?.key === checkKey ? checked.state : { kind: "checking" };

  useEffect(() => {
    let current = true; // a later Reload or Close makes this answer stale
    const setState = (state: State) => setChecked({ key: checkKey, state });
    void get<Check>(checkUrl).then((result) => {
      if (!current) return;
      if (!result.ok) return setState({ kind: "refused", message: result.error.message });
      const check = checkCleaned(result.data.cleaned, result.data.allowed);
      setState(check.ok ? { kind: "shown", removed: result.data.removed } : { kind: "withheld", found: check.found });
    });
    return () => {
      current = false;
    };
  }, [checkUrl, checkKey]);

  return (
    <div className="preview-panel" onClick={(e) => e.stopPropagation() /* previewing is not focusing the turn */}>
      <div className="preview-head">
        <span>Preview</span>
        <button type="button" className="link" onClick={() => setLoad((k) => k + 1)}>Reload</button>
        <button type="button" className="link" onClick={onClose}>Close</button>
      </div>
      <div className="meta preview-line">
        A cleaned copy: no scripts, and nothing loaded from outside this page. It can look different from the page
        as written.
      </div>
      {state.kind === "checking" && <div className="meta preview-status">Checking…</div>}
      {state.kind === "refused" && (
        <div className="meta warn preview-status" role="status">Preview refused: {state.message}</div>
      )}
      {state.kind === "withheld" && (
        <div className="meta warn preview-status" role="status">
          Preview withheld: the cleaned copy still holds {state.found}.
        </div>
      )}
      {state.kind === "shown" && (
        <>
          <div className="preview-frame">
            <iframe key={`${previewUrl}-${load}`} sandbox="" src={previewUrl}
              title={url ? "Static preview of saved HTML file" : `Preview of HTML block ${n! + 1}`} />
          </div>
          <div className="meta preview-removed">{removedLine(state.removed)}</div>
        </>
      )}
    </div>
  );
}
