// Live SVG curved hairline linking a hovered citation (or cited sentence) directly across the gap
// to its matching source card in the Turn inspector or its Tufte sidenote in the margin.
// Pure decoration (aria-hidden); renders nothing when either anchor is offscreen or unmeasured.

import { useLayoutEffect, useState } from "react";
import { cardId } from "./Answer";

export interface ThreadAnchor {
  seq: number;
  alias: string;
  turnId?: string;
}

interface Curve {
  d: string;
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

function measure(anchor: ThreadAnchor | null): Curve | null {
  if (!anchor || typeof document === "undefined") return null;
  const href = `#${cardId(anchor.seq, anchor.alias)}`;
  const scope = anchor.turnId ? document.querySelector(`[data-turn-id="${anchor.turnId}"]`) : document;
  const cite =
    (scope?.querySelector<HTMLElement>(`a.cite[href="${href}"]:hover`) ??
      scope?.querySelector<HTMLElement>(`.s-cited:hover a.cite[href="${href}"]`) ??
      scope?.querySelector<HTMLElement>(`a.cite[href="${href}"]`)) ??
    document.querySelector<HTMLElement>(`a.cite[href="${href}"]`);
  const card = document.getElementById(cardId(anchor.seq, anchor.alias));
  const margin = document.querySelector<HTMLElement>(`[data-margin-source="t${anchor.seq}-${anchor.alias}"]`);
  const visible = (el: HTMLElement | null) => {
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return r.width > 8 && r.height > 8 && r.bottom > 0 && r.top < window.innerHeight ? r : null;
  };
  const a = visible(cite);
  const b = visible(card) ?? visible(margin);
  if (!a || !b) return null;
  const x1 = Math.min(a.right + 4, b.left - 18);
  const y1 = a.top + a.height / 2;
  const x2 = b.left - 3;
  const y2 = b.top + Math.min(26, b.height / 2);
  if (x2 <= x1 + 10) return null;
  const dx = Math.max(28, (x2 - x1) * 0.46);
  return { d: `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`, x1, y1, x2, y2 };
}

export function CitationThread({ anchor }: { anchor: ThreadAnchor | null }) {
  const [curve, setCurve] = useState<Curve | null>(null);
  useLayoutEffect(() => {
    if (!anchor) {
      setCurve(null);
      return;
    }
    const update = () => setCurve(measure(anchor));
    update();
    window.addEventListener("scroll", update, true);
    window.addEventListener("resize", update);
    return () => {
      window.removeEventListener("scroll", update, true);
      window.removeEventListener("resize", update);
    };
  }, [anchor]);

  if (!curve) return null;
  return (
    <svg className="cite-thread" aria-hidden="true" focusable="false">
      <path className="cite-thread-path" d={curve.d} />
      <circle className="cite-thread-dot" cx={curve.x1} cy={curve.y1} r="2.8" />
      <circle className="cite-thread-dot" cx={curve.x2} cy={curve.y2} r="2.8" />
    </svg>
  );
}
