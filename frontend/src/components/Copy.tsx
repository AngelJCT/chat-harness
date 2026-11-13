import { useEffect, useRef, useState, type MouseEvent } from "react";

/** Copies `text` to the clipboard and says so for a moment. Nothing leaves the browser. */
export function CopyButton({ text, label = "Copy", className = "link", title }: {
  text: string; label?: string; className?: string; title?: string;
}) {
  const [state, setState] = useState<"idle" | "done" | "failed">("idle");
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const copy = async (event: MouseEvent) => {
    event.stopPropagation(); // copying is not focusing the turn
    try {
      await navigator.clipboard.writeText(text);
      setState("done");
    } catch {
      setState("failed"); // the browser refused (no permission, or no clipboard here)
    }
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setState("idle"), 1600);
  };
  return (
    <button type="button" className={`${className}${state === "done" ? " copied" : ""}`} title={title} onClick={copy}>
      {state === "done" ? "Copied" : state === "failed" ? "Copy failed" : label}
    </button>
  );
}
