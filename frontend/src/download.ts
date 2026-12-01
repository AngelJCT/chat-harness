// Saving a file the page made or fetched (T51a). Nothing leaves the browser: the bytes go to a temporary object URL
// and a temporary `<a download>`, which is clicked and removed; the URL is revoked once the click has started.

export function saveBlob(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.rel = "noopener";
  a.style.display = "none";
  document.body.appendChild(a);
  try {
    a.click();
  } finally {
    a.remove();
    // A revoke in the same task can cancel the download in some browsers; the next task is after it has started.
    window.setTimeout(() => URL.revokeObjectURL(url), 0);
  }
}

/** A code block's file extension, from its fence's language; anything not named here is plain text. */
const EXTENSIONS: Record<string, string> = {
  html: "html", htm: "html", css: "css", js: "js", javascript: "js", jsx: "jsx", ts: "ts", typescript: "ts",
  tsx: "tsx", json: "json", py: "py", python: "py", sh: "sh", bash: "sh", shell: "sh", zsh: "sh", md: "md",
  markdown: "md", sql: "sql", yaml: "yaml", yml: "yaml", toml: "toml", xml: "xml", svg: "svg", c: "c", cpp: "cpp",
  "c++": "cpp", java: "java", go: "go", rs: "rs", rust: "rs", rb: "rb", ruby: "rb", php: "php", swift: "swift",
  kt: "kt", kotlin: "kt", csv: "csv",
};

export const extensionOf = (lang: string | undefined): string =>
  (lang !== undefined && Object.hasOwn(EXTENSIONS, lang) ? EXTENSIONS[lang] : undefined) ?? "txt";
