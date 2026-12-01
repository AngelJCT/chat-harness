// Builds the interface into the Python package (committed), so `serve` needs no Node.
// build-info.json records a digest of the sources; tests/test_ui_serving.py recomputes it
// with the same rule, so a source change that was not rebuilt fails the Python suite.
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

const root = fileURLToPath(new URL(".", import.meta.url));
const TOP = ["index.html", "package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml", "tsconfig.json", "vite.config.ts"];

// The rule: the files above, and every file under public/ and src/ except src/fixtures/, src/test/, and *.test.* files.
export function sourceFiles(): string[] {
  const out = [...TOP];
  const walk = (dir: string): void => {
    for (const name of readdirSync(join(root, dir))) {
      const path = join(dir, name);
      if (statSync(join(root, path)).isDirectory()) walk(path);
      else out.push(relative(".", path).split(sep).join("/"));
    }
  };
  walk("public");
  walk("src");
  return out
    .filter((p) => !p.startsWith("src/fixtures/") && !p.startsWith("src/test/") && !p.split("/").pop()!.includes(".test."))
    .sort();
}

// sha256 over "<path>\n<sha256 of the file>\n" for each file, in sorted path order.
export function sourcesDigest(): string {
  const digest = createHash("sha256");
  for (const path of sourceFiles()) {
    digest.update(`${path}\n${createHash("sha256").update(readFileSync(join(root, path))).digest("hex")}\n`);
  }
  return digest.digest("hex");
}

function buildInfo(): Plugin {
  return {
    name: "build-info",
    apply: "build",
    generateBundle() {
      const info = { sources_sha256: sourcesDigest(), files: sourceFiles().length };
      this.emitFile({ type: "asset", fileName: "build-info.json", source: JSON.stringify(info, null, 2) + "\n" });
    },
  };
}

export default defineConfig({
  root,
  plugins: [react(), buildInfo()],
  build: {
    outDir: "../src/chat_harness/web/app",
    emptyOutDir: true,
    modulePreload: { polyfill: false },
    sourcemap: false,
    rollupOptions: {
      output: {
        manualChunks(id: string) {
          if (/node_modules[\/](react|react-dom|scheduler)[\/]/.test(id)) return "react-vendor";
          const heavy = id.match(/src[\/]components[\/](CombinedFiles|DocumentPanel|RuntimeSheet|ModelsPanel|WorkspacePanel|InteractivePreviewPanel|MemoryPanel|SuggestionsPanel)\.tsx$/);
          if (heavy) return `panel-${heavy[1].toLowerCase()}`;
        },
      },
    },
  },
});
