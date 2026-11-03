# Local reliability smoke — 2026-11-01

Run at Angel's request: “Run an end-to-end smoke test against the local
llama-server binding to verify the fixes.” This is a functional smoke test,
not a Phase 0 benchmark or model-quality qualification.

## Runtime and isolation

- Binding: `local` from `config.local.toml`, detecting the already-running
  llama-server at `http://127.0.0.1:8080`.
- Loaded file: `Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf`.
- llama.cpp build: `b11669-620d2225c`; one slot, capacity 32768 reported by
  the server. Counting remained labelled **estimate (not verified)**.
- Browser: headed Chromium through Playwright, using the packaged production
  frontend and real HTTP API on a temporary app at `127.0.0.1:8766`.
- All stores and prompts were synthetic. The app used a separate database;
  existing conversations and memory were not loaded. Its web client had no
  external search credentials. Malformed supplied URLs were refused before
  any page could be read. No hosted model was used.

## Results

| Check | Observed result |
| --- | --- |
| Cross-process attempt ceiling | Both live cases in `tests/test_retry_race.py` passed. At frozen limit 2, only one competing retry dispatched and the stored total remained 2. With frozen limit 3, the active process owner still excluded the other retry, leaving 2 attempts. The losing process made no provider call. |
| Ordinary send and persistence | Real streamed answers were saved and reloaded through the browser. |
| Conversation switching | Held real stream chunks after the first text event, selected another chat, then released the stream. No background text appeared in the selected chat; completion did not navigate back. The original chat's saved answer matched the actual streamed text. |
| Missing terminal SSE event | Removed only the terminal event from a real response. The app fetched the saved outcome and showed the completed answer without leaving an unconfirmed partial. |
| Stream read error | Injected a browser read error after real answer text. The app showed `[partial: completion not confirmed]`, reported the stored attempt as `dispatched`, and recovered the completed persisted answer on reopening the chat. |
| Malformed supplied URLs | `http://[broken` and `http://example.invalid:bad` in one turn both produced per-source `invalid HTTP URL` refusals. The API returned HTTP 200, the real model completed, and storage recorded `from_sources=false`, 2 supplied URLs and 0 pages read. |
| Unicode annotations | The real answer began with an emoji. The browser highlighted exactly `S1`, matching the persisted Python code-point span. |
| Feedback provenance | Saved approval and correction through the browser. Both rows named the completed answering attempt and its actual detected model name. |
| Persistence integrity | SQLite integrity and foreign-key checks passed on the browser store and both race-test stores. All attempt counts were within their frozen ceilings; none remained dispatched. |

The browser assertions numbered 7; feedback and database invariants were
checked separately. Its store ended with 7 attempts: 6 completed and 1
cancelled. The two race-test stores each contained 2 completed attempts.
All seven browser message requests returned HTTP 200; both feedback writes
returned HTTP 201.

One initial read-error probe asked for a longer story. It did not produce
visible answer text before cancellation, so it did not exercise that fault.
The cancellation persisted with `client_closed=true`, zero delivered
characters and unknown `remote_stopped`. A subsequent shorter copying
prompt exercised the read-error case successfully. No latency or quality
claim is made from either prompt. A navigation assertion initially assumed
verbatim copying; the model expanded the sentence. Verification instead
compared the actual streamed answer with the stored answer.

Transport faults were injected only in the isolated browser; model output
was never fabricated. The upstream stream was drained during the read-error
probe so server-side completion and later recovery could be observed.

## Follow-ups found during the smoke

1. **P2 — First send ignores the next-conversation options.** In the empty
   view, select Web Off under “Options for the next one,” then send without
   clicking “New conversation.” The created chat uses Auto. `App.tsx:251`
   calls `create({})`, bypassing the form state in `Chrome.tsx:24-29`.
   This can send a search despite the selected Off option when a key is
   configured. No external search occurred in this isolated run.
2. **P2 — Failed supplied URLs are labelled as read.** The malformed-URL
   answer correctly says “not from sources,” but its Search line says
   “a page you supplied was read,” despite `pages_read=0`. `Log.tsx:29`
   checks `urls_supplied`, not a successful read. Fix the provenance label.
3. **P3 — Select chevrons violate the app's CSP.** `styles.css:282` uses a
   data-URI SVG while `api.py:154` permits only same-origin images. Chromium
   blocked that image and logged one CSP error; select interactions worked.

These are recorded follow-ups, with no application changes in this session.

## Limits and evidence

- The loaded model is 9B **Q6_K**, not the ~9B Q4 acceptance target.
- A real model swap during retry and a real legacy-database upgrade were
  not exercised. The existing fixture regressions cover those cases; this
  smoke confirms feedback provenance for the currently loaded model only.
- Malformed search-result and redirect variants remain fixture-verified.
  No live external search, native-count verification, benchmark, extraction,
  maintenance or full quality evaluation ran.
- The temporary browser and app were closed. The original llama-server
  remained running with the same model and an idle slot.

Live race command (explicit opt-in):

```sh
.venv/bin/python -m pytest -q tests/test_retry_race.py \
  --binding=local --harness-config=config.local.toml \
  --basetemp=/private/tmp/chat-harness-live-race-20261101
```

Temporary evidence, retained outside the repository:

- `/private/tmp/chat-harness-live-smoke-20261101/browser-results.json`
- `/private/tmp/chat-harness-live-smoke-20261101/storage-checks.json`
- `/private/tmp/chat-harness-live-smoke-20261101/final-runtime.json`
- `/private/tmp/chat-harness-live-smoke-20261101/requests.txt`
- `/private/tmp/chat-harness-live-smoke-20261101/final.png`
- Synthetic databases and browser scripts under that directory and
  `/private/tmp/chat-harness-live-race-20261101/`.
