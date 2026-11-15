# Deep Codebase Analysis: `chat-harness`

2026-11-13. Analysis only — no application files, defaults, schemas, dependencies, or contracts were modified during this review. All automated suites were verified in their current state at `HEAD` (`854d870`):

- **Python strict suite** (`uv run pytest -q -p no:cacheprovider -W error`): **1,068 passed**
- **Frontend typecheck + unit suite** (`npm run typecheck && npm test` in `frontend/`): **183 passed** across 21 files
- **Phase 0 stdlib suite** (`uv run python -m unittest discover -s tools/phase0/tests`): **8 passed**

---

## 1. Project Context & Architectural Baseline

`chat-harness` is a local-first reliability harness designed around small local GGUF models served by `llama-server` (9B–27B across quantizations, per [docs/DECISIONS.md](DECISIONS.md) D26), with hosted OpenAI-compatible endpoints (`OpenAIChatAdapter`) acting strictly as a development convenience and evaluation judge (D1, D2).

### Core Architectural Strengths
1. **Single shared admission path (`Controller` -> `pack_context` -> `ConversationStore` -> `Turn` -> `AttemptStream`)**:
   CLI (`chat`), web server (`serve`), and harness evaluation arms (`evaluation run` / `row`) share [src/chat_harness/controller.py](../src/chat_harness/controller.py). Turn limits (`ExecutionBudget`, `ContextPolicy`), routing outcomes, and evidence snapshots are frozen at admission before any model dispatch occurs.
2. **Database-enforced invariants (SQLite v21)**:
   [src/chat_harness/storage/migrations.py](../src/chat_harness/storage/migrations.py) backs application rules with `BEGIN IMMEDIATE` transactions, `PRAGMA secure_delete = ON`, FTS5 `secure-delete`, write-once triggers, destination-grant triggers, memory revision/scope triggers, and D27 deletion redaction rules.
3. **Honest token & attempt accounting**:
   `TokenCount` carries explicit `Exactness` (`EXACT`, `ESTIMATE`, `UNAVAILABLE`) in [src/chat_harness/domain.py](../src/chat_harness/domain.py) (lines 23–52). `LlamaServerAdapter` labels `/apply-template` + `/tokenize` counts `exact` only when backed by a passing `count_verifications` record for `(model_path, file_size, file_mtime, build, template_sha256)` and demotes immediately upon runtime contradiction.
4. **Deterministic post-generation checks over self-review loops**:
   After extensive local experiments (`E3`–`E15`) showed that multi-pass same-model self-review hurts answer preservation and latency on small models, production keeps a single generation pass bounded by `max_attempts_per_turn = 2` plus deterministic D8 checks ([src/chat_harness/grounding.py](../src/chat_harness/grounding.py), [src/chat_harness/entities.py](../src/chat_harness/entities.py)) and D9/D29 controller-side lexical coverage gates ([src/chat_harness/search/coverage.py](../src/chat_harness/search/coverage.py)).
5. **Offset-preserving UI rendering**:
   [frontend/src/markdown.ts](../frontend/src/markdown.ts) and [frontend/src/components/Answer.tsx](../frontend/src/components/Answer.tsx) render Markdown and `lowlight` syntax highlighting as text spans while hiding syntax characters in-place rather than parsing HTML or mutating string indices, keeping citation and flag spans aligned.

### Qualification & Verification Gap (`STATUS.md`)
A large surface built between T18 and T31 (schema v15–v21 migrations on the real store, D29 `coverage_trigger = "no_passages"`, T21 library, T22 corroboration, T23 evidence quality, T24 entity check, T25 computed answers, T27 attachments, T28 `release_model`, T29 stepped window/digest, T30 pronoun subject, T31 live settings, and the recent Proof View / Source Lens / Live Margin UI) has **only been exercised against synthetic fixtures**, not yet qualified on live `llama-server` rows ([STATUS.md](../STATUS.md) lines 85–137).

---

## 2. Confirmed Bugs & Contract Violations

### 2.1 [High] SQLite trigger `memory_approval_unflagged` crashes "Mark good" (`HTTP 500` / CLI exit) when an answer has informational flags (`T22` / `T24`)
- **Where**: [src/chat_harness/storage/migrations.py](../src/chat_harness/storage/migrations.py) (lines 1157–1164) vs. [src/chat_harness/storage/feedback.py](../src/chat_harness/storage/feedback.py) (lines 225–235) and [src/chat_harness/grounding.py](../src/chat_harness/grounding.py) (lines 134–136).
- **Root cause**: T22 (`single_source`) and T24 (`unsupported_entity`) introduced `INFORMATION_KINDS`, explicitly documented as *"no bar to marking an answer good"*. `FeedbackStore._check()` filters out `INFORMATION_KINDS`, so `GET /api/conversations/{id}` returns `mark_good_refused: null` and the UI enables **Mark good**. However, the V10 SQLite trigger `memory_approval_unflagged` was never updated in V18+:
  ```sql
  WHEN NEW.outcome = 'approved' AND EXISTS (
      SELECT 1 FROM messages a JOIN answer_flags f ON f.attempt_id = a.attempt_id WHERE a.id = NEW.source_message_id
  )
  ```
  It rejects *any* row in `answer_flags` regardless of `f.kind`.
- **Why tests missed it**: [tests/test_entities.py](../tests/test_entities.py) (lines 108–110) only asserted `stored["feedback"]["mark_good_refused"] is None` without calling `approve()` or `POST /api/feedback`.
- **Impact**: Clicking **Mark good** on an answer with a `single_source` or `unsupported_entity` flag raises `sqlite3.IntegrityError` -> `StoreError` -> **HTTP 500 `store_error`** in `serve`, and **terminates the entire CLI `chat` process** (exit code 2) on `/good`.
- **Fix**: Add a migration updating `memory_approval_unflagged` to check mismatch counts on `answer_checks` (`unsupported + uncited + unknown_citations + COALESCE(unsent_links, 0) > 0`) rather than raw `answer_flags` existence so future informational flag kinds do not require trigger rewrites.

### 2.2 [High] D8 number check omits the temporal envelope (`today` and `time_line`) on attached-file turns (`T27`), causing false `unsupported` flags
- **Where**: [src/chat_harness/storage/store.py](../src/chat_harness/storage/store.py) (lines 1115–1126) vs. [src/chat_harness/search/pipeline.py](../src/chat_harness/search/pipeline.py) (lines 152–156 and 230–236).
- **Root cause**: On a turn with an attached file (`T27`), `_route` skips web search by default (`web.searched == False`, `web.urls_supplied == 0`) and `_library_for` is overridden to `"attached"` (`looked_up == False`). Yet `WebTurn.runs` is `True` and `WebTurn.block()` **does** send `self.envelope()` (`Current time: YYYY-MM-DD HH:MM ...`) to the model. When T27 was added, `store._check()` was not updated alongside T21:
  ```python
  looked_up = record.library is not None and record.library.searched  # T21: that block has the line too
  if web is not None and (web.searched or web.urls_supplied or looked_up):  # misses `or record.attachment is not None`
  ```
- **Impact**: Violates D14 on attached-file turns: if the model cites `[S1]` while mentioning today's date from `Current time:` or negating a year/number echoed from the time line, D8 falsely flags the sentence `unsupported`.

### 2.3 [High] Parenthesized URLs in Markdown links (e.g. Wikipedia) break link parsing and trigger false `unsent_link` D8 flags
- **Where**: [src/chat_harness/grounding.py](../src/chat_harness/grounding.py) (lines 398–440) and [frontend/src/markdown.ts](../frontend/src/markdown.ts) (lines 151–157).
- **Root cause**: Routing (`search/routing.py:96`) and bare-URL trimming (`grounding.py:408`) both preserve balanced parentheses in URLs such as `https://en.wikipedia.org/wiki/Python_(programming_language)`. In the prompt (`WebTurn.block`), source URLs appear as bare URLs (`URL: https://..._(programming_language)`), so `unsent_links` records the full URL with `)` in `known`. However, `_MARKDOWN_LINK` in `grounding.py` (`r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)"`) and the identical regex in `markdown.ts` stop at the **first** `)`:
  - Input: `[Python](https://en.wikipedia.org/wiki/Python_(programming_language))`
  - Extracted URL: `https://en.wikipedia.org/wiki/Python_(programming_language` (missing `)`)
- **Impact**:
  1. Every Markdown link to a parenthesized URL (standard on Wikipedia, Python/MSDN docs) is **falsely flagged as `unsent_link`** even when copied verbatim from `[S1]`, which also blocks **Mark good**.
  2. In the UI (`markdown.ts`), the rendered `<a>` gets a truncated, broken `href` and leaves a stray `)` in the visible text.

### 2.4 [High] D8 checks code blocks as prose: numbers and example URLs inside fenced code blocks trigger `uncited` / `unsent_link` flags and render `[uncited]` inside `<pre><code>`
- **Where**: [src/chat_harness/grounding.py](../src/chat_harness/grounding.py) (lines 208–228, 362–371, 420–440) and [frontend/src/components/Answer.tsx](../frontend/src/components/Answer.tsx) (lines 231–248).
- **Root cause**: Neither `grounding.sentences()` nor `grounding.links()` skips Markdown fenced code blocks (`` ``` `` / `~~~`) or inline code spans, and `Answer.tsx` runs `inline(l)` (which injects `<mark class="flag">` and `<span class="flag-label">[{flag.kind}]</span>`) inside `<pre class="md-code"><code>`.
- **Impact**:
  1. On any turn with sources, every code line containing a digit (`port = 8080`, `return 0`, `range(10)` — unless it happens to start with `# ` or end with `:`) is flagged `uncited`, and `[uncited]` is visually injected inside the code block lines.
  2. On *every* turn in `chat` or `serve` (`source_guards=True`), even with Web Off and no sources, any example URL in code (`curl http://127.0.0.1:8080/props`, `https://example.com`) is flagged `unsent_link` inside `<pre><code>`, and **Mark good** is refused.
  3. Array indexing like `arr[S1]` inside code is parsed as a source citation `Ref`.

### 2.5 [High] `evaluation row` run-reuse logic (`reusable()`) ignores context limits, `max_output_tokens`, sampling, library state, and web bounds
- **Where**: [src/chat_harness/evaluation/row.py](../src/chat_harness/evaluation/row.py) (lines 204–228).
- **Root cause**: `reusable()` checks `binding`, `model_key` (`/props` identity + server launch), `arm`, `question_set_sha256`, `source_guards`, `d8_rules`, `coverage_trigger`, `corroboration`, and the four `EVIDENCE_DEFAULTS` keys. It **does not check**:
  - `context_policy` (`evidence_limit_tokens`, `working_limit_tokens`, `soft_limit_tokens`, `safety_margin_tokens`) — even on `probe_run`
  - `max_output_tokens` or binding-level `sampling` (`temperature`, `top_p`)
  - `web` bounds (`max_results`, `max_pages`, `max_passages`, `passage_words`, `enabled`) or `library` header
- **Impact**: Directly hazards D12's single-variable testing rule (*"Variables are tested one at a time: evidence size, restating the question after the evidence, answer temperature"*). Changing `evidence_limit_tokens` or `max_passages` in `config.local.toml` and running `evaluation row` will silently reuse an earlier `.jsonl` from `evals/runs/` and write a new row file under the new run date.
- **Related (`evaluation judge`)**: [src/chat_harness/evaluation/__main__.py](../src/chat_harness/evaluation/__main__.py) (lines 345–355) only checks `records[0].get("record") != "run"`. Because `.judged.jsonl` files also have `"record": "run"` at `records[0]`, passing an already-judged file writes `<stem>.judged.judged.jsonl` and re-runs every judge call instead of refusing.

### 2.6 [Medium] Local library (`T21`) has three concrete index/config defects
- **Where**: [src/chat_harness/search/library.py](../src/chat_harness/search/library.py) (lines 250–374).
  1. **`meta.passage_words` is written on index build but never checked**: Line 320 stores `("passage_words", str(self.passage_words))` in `meta`, but neither `built_at()` (line 259) nor `index()` (line 287) reads it. Changing `[web] passage_words` and running `library index` skips every unchanged file (`kept += 1`), overwrites `meta.passage_words` with the new number, and silently serves chunks cut at the old word limit.
  2. **Removed `local_roots` remain searchable until manual re-indexing**: `lookup()` (lines 353–374) queries all rows in `library-index.db`. When `[web] local_roots` is narrowed (e.g. from `["manuals", "private"]` to `["manuals"]`), `_changed()` (line 344) only marks `library:private/...` as `stale=True` rather than excluding unconfigured roots from `lookup()`. (Also noted in [resilience-review-2026-11-12.md](resilience-review-2026-11-12.md).)
  3. **Symlink escape on `_changed()` and uncaught `OSError` / double read in `index()`**: `_changed()` (line 340) calls `(root / relative).stat()` without verifying `resolve().is_relative_to(root.resolve())`. In `index()`, `found.stat()` (line 285) and `found.read_bytes()` (line 299) sit outside `try ... except OSError`, so a concurrently deleted/unreadable file aborts the entire indexing run; line 299 also reads up to 256 MiB into RAM a second time to compute SHA-256 instead of streaming `hashlib.file_digest`.

### 2.7 [Medium] `computed.py` (`T25`) arithmetic precedence & date-offset parsing bugs
- **Where**: [src/chat_harness/computed.py](../src/chat_harness/computed.py) (lines 182–210 and 263–268).
  1. **Unary minus binds tighter than exponentiation (`-3^2 = 9`)**: `power()` calls `unary()` for its base before checking `pow`. Thus `"what is -3^2"` or `"-2**4"` computes `(-3)**2 = 9` and outputs `"-3^2 = 9"`, contradicting standard mathematical notation, Python semantics (`-9`), and D32's ambiguity rule (*"Anything that can be read two ways goes to the model"*).
  2. **Compound `% of` precedence (`200 / 50% of 10`)**: Putting `pct_of` in the same left-to-right `while` loop as `*` and `/` parses `"200 / 50% of 10"` as `((200 / 50) / 100) * 10 = 0.4` (`"200 ÷ 50% of 10 = 0.4"`) instead of `200 / (50% of 10) = 40` or deferring to the model.
  3. **Date offset grammar asymmetry & contradiction**: `_OFFSET` accepts contradictory English phrasing like `"what is the date in 5 days ago"` (silently computing 5 days *before* today), while rejecting natural past-tense English `"what was the date 5 days ago"` / `"what date was it 5 days ago"` because `"was"` is omitted (even though Spanish includes `"fue"`).

### 2.8 [Medium] Frontend attachment upload race, stale banner during streaming, and orphan conversation creation (`T27`)
- **Where**: [frontend/src/App.tsx](../frontend/src/App.tsx) (lines 413–447) and [frontend/src/components/Chrome.tsx](../frontend/src/components/Chrome.tsx) (lines 814–881).
  1. **Upload-vs-Send race**: `attach()` is `async` (`PUT /api/conversations/{id}/attachment` uploads up to 256 MiB and runs `pypdf` extraction on the server), yet `attach()` never sets `busy` or tracks an in-flight upload promise. If the user drops/picks a PDF and hits `Enter` to send their message before `PUT /attachment` returns, `send()` races ahead and sends the turn **without the file**, and the file then silently attaches to the *next* turn instead.
  2. **Stale banner throughout streaming**: Once `turn` SSE arrives, the backend has already consumed and deleted `_attachments[conversation_id]` ([src/chat_harness/controller.py](../src/chat_harness/controller.py) lines 517–519), but `App.tsx` does not clear `conversation.attachment` until `open(conversationId, true)` runs *after* generation finishes. For the entire 30–120s local generation, the composer still displays `"<file> · goes with your next message"` with an active `Remove` button.
  3. **Failed attachment on empty view creates an empty stored conversation**: Calling `startNew()` before validating/uploading the file means attaching an unsupported suffix or scanned PDF from the initial screen creates an empty conversation in SQLite and resets `next` (`system`, `project`, `web`, `memory`) to defaults even though nothing was attached.

### 2.9 [Medium] API pagination bypass on negative `limit`, unbounded stream read when `[web]` is absent, and `/thin` regressions
- **`GET /api/conversations?limit=-1` bypasses pagination**: [src/chat_harness/api.py](../src/chat_harness/api.py) (lines 369–377) guards `limit > 0` overflow (`min(limit + 1, 2**63 - 1)`), but passes negative `limit` directly to SQLite `LIMIT ?`. In SQLite, `LIMIT -1` means **unlimited**, returning the entire `conversations` table.
- **`PUT /api/conversations/{id}/attachment` buffers unbounded bytes when `controller.web is None`**: [src/chat_harness/api.py](../src/chat_harness/api.py) (lines 436–445) sets `limit = None` when `[web]` is absent, reading an arbitrarily large request body into `data = bytearray()` before `controller.read_file()` immediately refuses it with `AttachmentRefused`.
- **`/thin` fallback page ([src/chat_harness/web/index.html](../src/chat_harness/web/index.html)) has 4 concrete regressions**:
  1. Silently ignores `T17c` `event: refused` SSE events (lines 273–297), showing no error when a searched turn is refused during packing/preparation.
  2. Throws `TypeError: Cannot read properties of null (reading 'length')` on `c.source_text.length` (line 603) if a candidate's source conversation was deleted.
  3. Uses Python code-point offsets directly in JS UTF-16 `text.slice(a, b)` (lines 343–374), misaligning citations/flags after any non-BMP character, and flattens nested flags.
  4. Served without `_APP_HEADERS` (`Content-Security-Policy`, `X-Content-Type-Options`, `Referrer-Policy`) in [src/chat_harness/api.py](../src/chat_harness/api.py) (lines 317–320).

---

## 3. Robustness, Concurrency & Lifecycle Risks

### 3.1 CLI `run_chat` crashes out of the interactive session on `StoreError` / `ConversationDeleted`
- **Where**: [src/chat_harness/cli.py](../src/chat_harness/cli.py) (lines 526–528, 571–573, 616–619, 699–714).
- **Risk**: `_run_attempt` (line 769) catches `(Busy, StoreError)` and keeps the chat loop alive, whereas `_prepared`, `_memory_command`, `_candidate_command`, `_feedback_command`, and `_web_command` do **not** catch `StoreError` (which includes `ConversationDeleted` and SQLite busy/trigger errors). Any transient lock timeout or trigger refusal (such as Bug 2.1, or deleting the conversation in the browser while `chat` is open) kills the CLI process with exit code 2. Also, `/edit` (line 504) calls `memory.edit()` directly rather than `controller.edit()`.

### 3.2 Peak memory & CPU hazards on unified-memory Apple Silicon
- **Attachment & PDF extraction bounds**: `local_max_file_bytes` defaults to **256 MiB** ([src/chat_harness/config.py](../src/chat_harness/config.py) lines 312–313). In `api.py:439-444`, `data = bytearray()` + `bytes(data)` allocates up to **512 MiB** before `pypdf` parses every page without a page-count, extracted-character, or timeout cap ([src/chat_harness/search/library.py](../src/chat_harness/search/library.py) lines 173–190). Under unified memory alongside a 27B model, a large or pathological PDF can cause heavy swap pressure.
- **Lazy attachment expiry & browser-side caches after Delete**:
  - Server-side `Controller._attachments` ([src/chat_harness/controller.py](../src/chat_harness/controller.py) lines 440–450) only evicts expired attachments when `attachment(conversation_id)` is read for that same conversation; abandoned conversations retain extracted `Source` passages indefinitely until process exit.
  - Browser-side module globals `passageCache` ([frontend/src/components/Log.tsx](../frontend/src/components/Log.tsx) lines 280–289) and `watched` ([frontend/src/trace.ts](../frontend/src/trace.ts) lines 90–91), plus React state `ended` (`App.tsx:128`), are never cleared when conversations are deleted in `App.deleted(ids)` (`App.tsx:512-523`), leaving deleted conversations' passage text in JS heap until tab reload.

### 3.3 Minor UI / API consistency defects in recent (2026-11-12 / 2026-11-13) additions
- **Proof View sentence hover flicker & tooltip jump**: In [frontend/src/components/Log.tsx](../frontend/src/components/Log.tsx) (lines 545–562), `Answer.tsx` emits a separate `<span data-s={k} className="s-cited">` at every inline mark boundary (`<strong>`, `<em>`, `<code>`, `<a>`). Moving the pointer across a bold or code word inside the *same* cited sentence fires `onMouseOut` (`setPreview(null)`, unmounting `<CitePreview>` and resetting `text` to `undefined` -> `"reading the passage…"`) followed immediately by `onMouseOver` anchored to the narrow inline span's bounding rect. Keeping preview state keyed by `(turnId, seq, alias, sentenceIdx)` and checking `relatedTarget` prevents unmounting/jumping within the same sentence.
- **Live Margin citation-notch false positives**: [frontend/src/trace.ts](../frontend/src/trace.ts) (lines 15–16) uses `/\[(?:[^\]\n]*?\b)?(?:t\d+:)?S\d+[^\]\n]*\]/g`, which matches ordinary bracketed text or Markdown links containing `S<digits>` (e.g. `[AWS S3 bucket]`, `[See S3 docs](...)`) that `grounding.MARKER` rightly ignores.
- **SSE `error` event followed by false `stream_interrupted`**: When `recorder.attempt_finished` raises in `AttemptStream._set_result`, `_drive` records `running.error` without a terminal event, `_events` ([src/chat_harness/api.py](../src/chat_harness/api.py) lines 1063–1067) sends `event: error` and closes the stream, and `stream()` in [frontend/src/api.ts](../frontend/src/api.ts) (lines 121–133) then hits `done === true` and appends a second, misleading `"Connection lost before completion was confirmed"` error.
- **Thread-torn read in `_settings`**: [src/chat_harness/api.py](../src/chat_harness/api.py) (lines 321–333) runs `_settings(controller)` inside `asyncio.to_thread`, reading `controller.web.settings` twice (lines 727 and 735–739) off the event loop. Only the `library.built_at()` / `counts()` SQLite file check needs `to_thread`; reading controller state on the event loop avoids torn reads.
- **Retry of a `T27` whole-file turn loses `whole: true` during streaming**: In [src/chat_harness/controller.py](../src/chat_harness/controller.py) (lines 735–739), `_retried_web` reconstructs `WebTurn` with `attached=()`, so `pack.whole_file` is `False` during the streamed `turn` event (`"3 of its 3 passages sent"` instead of `"sent whole, 3 passages"`) until `open(id, true)` reloads `turn_attachments`.
- **`pronoun_subject` (`T30`) when `TAVILY_API_KEY` is unset + local library**: In [src/chat_harness/controller.py](../src/chat_harness/controller.py) (lines 653–657), clearing `search=False, query=None` when the API key is missing leaves `routed.subject` non-`None`; `_library_for` (line 674) then triggers a library lookup because `routed.subject` is set, but `WebSearch.run` (`pipeline.py:375`) falls back to the unresolved pronoun text because `route.query` is `None`.
- **`LocalModels` split GGUF & `ps` command matching**:
  - [src/chat_harness/local_models.py](../src/chat_harness/local_models.py) (lines 323–343) allows `load()` on a split GGUF where `parts_found < parts` (e.g. an incomplete download), stopping the running `llama-server` before failing to load the incomplete model.
  - `_runs()` ([src/chat_harness/local_models.py](../src/chat_harness/local_models.py) lines 206–213) compares `" ".join(record.argv)` literally with `ps -ww -o command=`. Flags like `--reasoning-budget-message` containing newlines, tabs, or consecutive spaces can cause `ps` output to diverge from `" ".join(argv)`, making a crashed `serve`'s orphaned `llama-server` appear as `"started_by": "you"` instead of `"earlier"`.

---

## 4. High-Leverage Improvements (Respecting Governance & Scope Rules)

Per [AGENTS.md](../AGENTS.md): items below that alter what a model is sent, external payloads, schema, or defaults require an explicit ticket brief / approval before implementation; pure bug fixes and performance/UI polish that preserve external payloads and prompt bytes need only a commit paragraph and `docs/status-history.md` entry.

1. **Fix silent correctness defects before running the overnight `evaluation row` baseline (No prompt/payload change)**:
   - Patch `evaluation/row.py:reusable()` to include `context_policy`, `max_output_tokens`, `sampling`, `library`, and `web` retrieval bounds so D12 single-variable runs can never reuse mismatched artifacts.
   - Fix `migrations.py` (`memory_approval_unflagged` trigger via v22 migration — *ask first: schema change*), `store.py:_check` (`record.attachment is not None`), `library.py` (`passage_words` meta check, configured-root filter in `lookup()`, symlink check in `_changed()`, single-pass `file_digest` + `OSError` guard in `index()`), and `grounding.py` / `markdown.ts` balanced-parenthesis Markdown link parsing.
   - Fix `App.tsx` attachment upload `busy`/pending lock and clear `conversation.attachment` once the `turn` SSE event arrives.
2. **Code-block awareness in `grounding.py` & `library.py` (Requires brief: changes D8 rules & library passage text)**:
   - Exclude fenced code blocks (`` ``` `` / `~~~`) and inline code spans from D8 prose sentence/number/link checks (or scope D8 rules 8 explicitly), and stop injecting `[uncited]` / `[unsent_link]` badges into `<pre><code>` in `Answer.tsx`.
   - Preserve fenced code blocks and indentation in `search/library.py:_markdown_page` and `passages.py:chunk` so technical manuals and code references survive indexing intact.
3. **Decouple deterministic operations from runtime availability (Requires decision per D32/D30)**:
   - `Controller.new_turn` ([src/chat_harness/controller.py](../src/chat_harness/controller.py) lines 484–491) currently calls `await self.prepare(binding.name)` *before* checking `_computed()`, so `2 + 2` or date/recall queries return HTTP 503 `runtime_unavailable` if `llama-server` is stopped. Moving computed answers (and direct library search) ahead of runtime preparation — and letting a retry of a computed turn run normal routing (`_web_for`) when it goes to the model — makes offline/degraded operation genuinely resilient.
   - Separate local library lookup routing (`Controller._library_for`) from D10's web factual-cue filter so `"How do I..."` / troubleshooting prompts consult indexed local manuals even when Web is Off or offline.
4. **Low-risk runtime & I/O optimizations (No prompt/payload change)**:
   - **Reuse SSL context in `PublicOnlyTransport`** ([src/chat_harness/search/fetch.py](../src/chat_harness/search/fetch.py) lines 96–105): `PublicOnlyTransport()` currently calls `super().__init__()` (creating a throwaway `AsyncConnectionPool` + `create_ssl_context()`) and immediately creates a *second* `create_ssl_context()` on the event loop on every searched turn. Sharing a module-level `ssl.SSLContext` and subclassing `httpx.AsyncBaseTransport` directly eliminates two synchronous system CA-bundle loads per turn.
   - **Enable HTTP revalidation across redirects in `Fetcher._get`** (`fetch.py:212-226`): attach `If-None-Match` / `If-Modified-Since` on the hop matching `old.url` rather than only when the initial unredirected URL equals `old.url`.
   - **Active attachment sweep + extracted-text cap**: prune expired entries in `Controller._attachments` on every `hold()`/`attachment()` call and enforce a page/character ceiling in `_pdf_page` so a compressed PDF cannot expand into gigabytes of in-memory passages.
