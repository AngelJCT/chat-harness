# tools/preview_interactive_step0: T59/D64 interactive preview Step 0

This tool verifies the production hardened interactive preview in real Google
Chrome. It is the interactive counterpart of `tools/preview_step0/` and covers
T59 as amended by D64. It uses the real FastAPI app, a synthetic fixture model
transport, a scratch SQLite store, a controlled loopback canary, and Chrome
driven through the Chrome DevTools Protocol.

## The command

From the repository root:

```bash
uv run python tools/preview_interactive_step0/run.py --out <path>
```

`--out` is required. The command refuses to overwrite an existing file. Use a
new path under `measurements/` only when Angel has explicitly instructed the
probe to be run and recorded.

## What it starts

- the real app on loopback with `ConversationStore.open(..., synthetic=True)`;
- a fixture OpenAI-compatible transport, never a real model process;
- a controlled loopback canary that records whether preview code reaches it;
- Chrome through `driver.mjs` and the Chrome DevTools Protocol;
- a temporary work folder containing its synthetic database and run metadata.

No personal store, personal browser profile, hosted provider, local model, or
third-party URL is used.

## What the checks cover

The driver creates a synthetic combined HTML file and starts real interactive
preview sessions through `/api/interactive-preview/sessions`. It checks, among
other things:

- opaque-origin iframe isolation from parent DOM, storage, cookies, and the app API;
- pre-run refusal of egress constructs such as remote imports, workers,
  WebSocket, beacon, fetch, and RTC;
- runtime CSP blocking of loopback egress, while a positive control proves
  the canary itself is reachable;
- offline Three.js r180 WebGL2 rendering with both bare `three` imports and
  official CDN-shaped import maps rewritten to vendored assets;
- offline rendering of Chart.js 4.4.7, Mermaid 11.4.1, KaTeX 0.16.21, and
  p5.js 1.11.3, including KaTeX fonts;
- absence of preview errors, missing vendor assets, and unexpected canary hits;
- mapping a runtime error back to the original HTML source line;
- pause/resume of preview animation frames;
- server-side revocation when a session is stopped.

The record reports the loopback canary hits at shutdown. The intended leak
count is zero apart from the explicit positive-control and inspection paths.

## Records

The JSON record is written byte-for-byte to the `--out` path with create-only
semantics. It is a browser/diagnostic record, not a model-quality measurement
and not a Phase 0A benchmark. Do not edit a record after it is written.

The production implementation being checked lives in
`src/chat_harness/interactive_preview.py`; the static preview Step 0 tool is
documented in [../preview_step0/README.md](../preview_step0/README.md).
