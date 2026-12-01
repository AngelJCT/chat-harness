// Browser-only regression: npm exec vite -- --host 127.0.0.1, then /src/test/layout.html.
// Synthetic content only. Actual Answer renderer and shipped CSS; no personal store or model calls.
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Answer } from "../components/Answer";
import "../styles.css";

const wide = "synthetic_".repeat(100);
const texts = [
  `Synthetic first part, ending mid-file.\n\n\`\`\`html\n<!doctype html>\n<script>\nconst data = "${wide}";\n/* unfinished`,
  `Synthetic follow-up.\n\n\`\`\`js\ncontinued comment */\nconst suffix = "${wide}";\n</script></html>\n\`\`\``,
  `Long prose: ${wide}\n\n` +
    `| ${Array.from({ length: 16 }, (_, i) => `Column ${i}`).join(" | ")} |\n` +
    `| ${Array(16).fill("---").join(" | ")} |\n` +
    `| ${Array(16).fill("Synthetic table cell").join(" | ")} |`,
];

function Fixture() {
  const [report, setReport] = useState<unknown>(null);
  useEffect(() => {
    let active = true;
    document.fonts.ready.then(() => requestAnimationFrame(() => {
      if (!active) return;
      const rows = [...document.querySelectorAll<HTMLElement>("[data-width]")].map(root => {
        const log = root.querySelector<HTMLElement>(".log")!;
        const boxes = [...log.querySelectorAll<HTMLElement>(".turn, .msg.assistant")];
        const codes = [...log.querySelectorAll<HTMLElement>(".md-code")];
        const tables = [...log.querySelectorAll<HTMLElement>(".md-table")];
        return {
          width: Number(root.dataset.width), log: log.clientWidth, logScroll: log.scrollWidth,
          answers: boxes.map(b => Math.round(b.getBoundingClientRect().width)),
          codeScrollsLocally: codes.length === 2 && codes.every(c => c.scrollWidth > c.clientWidth),
          tablesBounded: tables.length === 1 && tables.every(t => t.clientWidth <= log.clientWidth),
          bounded: log.scrollWidth <= log.clientWidth + 1 && boxes.every(b => b.getBoundingClientRect().right <= log.getBoundingClientRect().right + 1),
        };
      });
      setReport({ passed: rows.every(r => r.bounded && r.codeScrollsLocally && r.tablesBounded), rows });
    }));
    return () => { active = false; };
  }, []);
  return <main style={{ overflow: "auto", height: "100vh" }}>
    <h1>Synthetic answer layout regression</h1>
    <pre role="status" style={{ whiteSpace: "pre-wrap" }}>{JSON.stringify(report, null, 2)}</pre>
    {[1234, 400, 320].map(width => <section key={width} data-width={width} style={{ width }}>
      <h2>{width}px thread</h2>
      <div className="thread"><div className="log">
        {texts.map((text, i) => <article className="turn" key={i}><Answer text={text} answerId={`synthetic-${i}`} /></article>)}
      </div></div>
    </section>)}
  </main>;
}
createRoot(document.getElementById("fixture")!).render(<Fixture />);
