// Save for a stored answer (T51a): Markdown from the server, Word and print made here. Every item acts on the answer
// this view shows: the Markdown route names its id and refuses one no longer kept; Word and print use the shown text.

import { useEffect, useRef, useState, type MouseEvent } from "react";
import { fetchFile, path } from "../api";
import { saveBlob } from "../download";

const DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

type SaveTarget = { turnId: string; exportUrl?: never; filename?: never }
  | { exportUrl: string; filename: string; turnId?: never };

export function SaveAnswer({ turnId, answerId, text, onPrint, exportUrl, filename }: SaveTarget & {
  answerId: string;
  text: string;
  onPrint: () => void;
}) {
  const baseName = filename ?? `answer-${answerId}`;
  const [open, setOpen] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const root = useRef<HTMLSpanElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const away = (e: globalThis.MouseEvent) => {
      if (!(e.target instanceof Node && root.current?.contains(e.target))) setOpen(false);
    };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);

  const item = (act: () => void | Promise<void>) => (e: MouseEvent) => {
    e.stopPropagation(); // saving is not focusing the turn
    setOpen(false);
    setRefused(null);
    void act();
  };
  const markdown = async () => {
    const result = await fetchFile(exportUrl ?? path.answerExport(turnId, answerId));
    if (!result.ok) return setRefused(result.error.message);
    saveBlob(result.data, `${baseName}.md`);
  };

  return (
    <>
      <span className="save-answer menu-root" ref={root}>
        <button type="button" className="link" ref={trigger} aria-haspopup="menu" aria-expanded={open}
          title="Save this answer as a file" onClick={(e) => { e.stopPropagation(); setOpen((o) => !o); }}>
          Save
        </button>
        {open && (
          <div className="row-menu" role="menu" onClick={(e) => e.stopPropagation()} onKeyDown={(e) => {
            if (e.key !== "Escape") return;
            e.stopPropagation();
            setOpen(false);
            trigger.current?.focus();
          }}>
            <button type="button" role="menuitem" autoFocus onClick={item(markdown)}>Markdown (.md)</button>
            <button type="button" role="menuitem" onClick={item(onPrint)}>PDF (print)</button>
            <button type="button" role="menuitem"
              onClick={item(async () => {
                const { docx } = await import("../docx");
                saveBlob(new Blob([docx(text)], { type: DOCX }), `${baseName}.docx`);
              })}>
              Word (.docx)
            </button>
          </div>
        )}
      </span>
      {refused && <div className="meta warn save-refused" role="status">{refused}</div>}
    </>
  );
}

/** Print only this answer: mark it as the target, print once the page shows the mark, clear it after printing. */
export function usePrintTarget(answerId: string | null): [boolean, () => void] {
  const [target, setTarget] = useState<string | null>(null);
  const printing = target !== null && target === answerId;
  useEffect(() => {
    if (target === null) return;
    if (target !== answerId) {
      setTarget(null); // a replacement answer needs its own explicit Print action
      return;
    }
    const app = document.querySelector(".app");
    app?.setAttribute("data-print-answer", target);
    const done = () => setTarget(null);
    window.addEventListener("afterprint", done);
    const timer = window.setTimeout(() => window.print(), 0); // after this commit has reached the page
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("afterprint", done);
      if (app?.getAttribute("data-print-answer") === target) app.removeAttribute("data-print-answer");
    };
  }, [target, answerId]);
  return [printing, () => setTarget(answerId)];
}
