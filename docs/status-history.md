# Status history

Session entries, newest first. Until 2026-11-09 this was STATUS.md; that
text follows the entries added since, unchanged. STATUS.md is now one page
and changes only when a row in it moves (plan 2026-11-08, step 0.3).

## 2026-12-02 — Documentation alignment and stale-instruction cleanup

- **Agent guidance (`AGENTS.md`):** preserved the core non-negotiables while updating the read order for the new DECISIONS supersession index and `docs/README.md`; broadened the acceptance target across GGUF/NariQ/MLX/`lamq` local runtimes; clarified Angel-only benchmark/model-row ownership vs explicitly instructed diagnostic probes; pointed deferred work at the current index; documented the `pnpm` frontend/typecheck/test/build and UI-fixture regeneration workflow.
- **Normative index (`docs/DECISIONS.md`):** inserted **Current Effective Rules & Supersession Index** before D1 without rewriting any historical decision, including the current deferred list and amendment map for D3, D8, D9/D29, D10, D13, D15, D57, D63, and D65.
- **Live docs (`STATUS.md`, `README.md`, `docs/README.md`):** rewrote `STATUS.md` to 181 lines with current runtime/search/workspace/preview/memory/store/evaluation behavior, preserved the qualification table, added the known MLX maintenance-identity suite mismatch, refreshed exact `# UNVERIFIED:` paths/lines, rewrote `README.md` to 432 lines as the current setup/capability/architecture/testing guide, and added `docs/README.md` separating active, frozen, historical, archived, and superseded records.
- **Stale-record disambiguation:** added superseded/historical banners to `docs/plan-2026-11-08-optimization.md`, `tools/preview_cpu/README.md`, `docs/problem-ledger.md`, and `docs/local-runs-checklist.md`; created `tools/preview_interactive_step0/README.md` matching the real Chrome/CDP driver; corrected `evals/current/README.md` row status; clarified agent-vs-Angel measurement ownership and added the T59/D64 interactive-preview record section in `measurements/README.md`.
- **Config comments only (`config.example.toml`):** documented static+interactive preview gating, maintenance-only thinking-control absence, and D66 confirmation-gated external Stop server behavior. No uncommented TOML key/value or commented-out key name changed.
- **Verification:** focused strict suite `uv run pytest -q -p no:cacheprovider -W error tests/test_config.py tests/test_question_set_frozen.py tests/test_current_set.py tests/test_ui_serving.py` — **76 passed in 2.53s**; 37 internal Markdown links across `README.md`, `AGENTS.md`, `STATUS.md`, `docs/README.md`, and `tools/preview_interactive_step0/README.md` all resolve; `git diff --check` clean; frozen `docs/local-chat-harness-blueprint.md` and `evals/factual/questions.toml` untouched; no runtime code, schema, personal DB, or `config.local.toml` changes; no commit created.

## 2026-12-01 — Implemented T63 (D69): MLX local limits, 2D/3D/4D routing exclusion, and cross-runtime Continue code

- **MLX local config (`config.local.toml`, gitignored):** raised `[bindings.mlx]` from 4,096/1,024 to 16,384 context/working, 12,288 soft, 4,096 max output, 512 margin, 1,024 memory, and 4,096 evidence tokens (`config.example.toml` unchanged; verified via `load_config`).
- **D10 Web Auto dimension-token exclusion (`src/chat_harness/search/routing.py`):** added `_DIM_TOKEN` + `_number_cue()` so standalone `2D`/`3D`/`4D` do not trigger Web Auto's generic number cue while `3DMark`, `Llama 3`, years, prices, question words, entities, recency, and explicit searches stay unchanged.
- **Cross-runtime Continue code (`code_edit.py`, `context.py`, `storage/combined_files.py`, `turn.py`, `controller.py`, `api.py`, `markdown.ts`, `types.ts`, `api.ts`, `Log.tsx`, `App.tsx`):**
  - Added `truncated_code_block()` (inferring `html` on unlabeled truncated HTML fences), `code_continuation_block()`, `compact_truncated_history()`, `StitchOutcome`, and `stitch_code_continuation()` (exact/line/partial-line overlap deduplication, mid-expression join, complete-HTML replacement fallback, and restart-without-closing duplicate guard).
  - Added `CombinedFiles.create_from_text()`, `Controller.continue_code_turn()`, continuation-aware stitching in `_apply_workspace_after_turn()`, and `POST /api/conversations/{cid}/continue-code` (skipping web search, preserving schema v29 and D59 Form A `/continue`, keeping incomplete HTML progress inactive until `</html>` lands so multi-step continuations work cleanly).
  - Added `hasTruncatedCodeBlock()` in `markdown.ts`, conditional **Continue code** button on the latest answered cutoff turn in `Log.tsx` (hidden when archived, streaming, or D59 `can_continue` is active), and complete/incomplete continuation workspace banners; rebuilt `src/chat_harness/web/app/`.
- **Docs:** added `docs/tickets/T63.md`, appended `D69` to `docs/DECISIONS.md`, and added the T63 Pending entry to `STATUS.md`.
- **Verification:** `config.local.toml` validated (`16384 16384 4096 12288 512 1024 4096`); frontend `npm run typecheck && npm test && npm run build` — **450 passed across 35 files**, **0 Vite chunk warnings**; focused strict Python suite (`test_code_edit`, `test_search`, `test_combined_files`, `test_ui_fixtures`, `test_ui_serving`) — **147 passed** (plus **14/14** in `test_code_edit.py` after edge-case fixes); full strict Python suite (`uv run pytest -q -p no:cacheprovider -W error`) — **2,423 passed, 1 failed** on an unrelated pre-existing test (`tests/test_mlx_server.py::test_verify_counting_reset_cache_and_maintenance_treat_it_as_a_plain_binding`, caused by a pre-existing worktree change switching maintenance identity to `_record_identity`); `git diff --check` clean; personal DB untouched; no commit created.

## 2026-12-01 — Implemented T61 (D67) and T62 (D68): schema V29, D8 rules 11, coverage r6, workspace/maintenance/computed/library fixes

- **Approved & built T61 (`docs/tickets/T61.md`, D67):**
  - `search/pipeline.py`: `one_origin_domains()` filters out `is_file(p.url)` (`library:` / `attached:`) passages before deriving single-origin exclusion domains, returning `()` when no web candidates remain.
  - `extraction.py`, `storage/migrations.py`, `storage/store.py`, `storage/combined_files.py`, `api.py`: `extraction.parse()` returns a fixed unrecognized-tag error with no echoed model text; Schema **v29** updates `extraction_attempts_finished_are_final` and `extraction_results_written_once` so `delete_conversation()` NULLs `extraction_attempts.invalid_reason` and `extraction_results.detail` and scrubs already-deleted rows on upgrade; V29 adds `*_kept` and integrity triggers for `document_jobs`, `document_parts`, `combined_files`, `combined_file_revisions`, and `conversation_workspace`, plus `turns` workspace columns (`workspace_file_id`, `workspace_base_revision`, `workspace_auto_capture`, cleared on delete); `CombinedFiles.restore()` accepts optional `expected_revision` (wired in `api.py`); `retry_turn()` and Continue preserve active workspace files and base revisions.
  - `blocks.py`, `code_edit.py`, `controller.py`: added `FencedBlockInfo.closed`; fixed `has_closed_complete_html_block()`, D50 inline backticks in `_compact_html_fences()`, ESM vs classic `<script>` guidance, non-patch fence filtering + truncated-patch failure reporting, Tier-4 indentation adjustment, `_web_for()` pre-fit `workspace_file_block` probing, and `_route()` workspace-file wording.
  - `maintenance.py`, `storage/maintenance.py`, `storage/extraction.py`: enforced cumulative cross-job `max_attempts_per_note` caps on notes and extraction messages; fixed `_take_pool()`/`_prepare()` ordering; rejected empty `Language:`; checked `self._halt` in `run_pass()`; handled initial MLX/local-folder `build` discovery cleanly in `_same_model()`.
- **Approved & built T62 (`docs/tickets/T62.md`, D68):**
  - **Grounding (`grounding.py`, `entities.py`, `store.py`):** bumped D8 `RULES` `10` → `11`; added CommonMark multi-backtick `_inline_code_spans()`, `[S9-S9]` self-range dedup, and `sent_urls` numeric exclusion; updated `entities.py` to mask inline code spans, strip word-boundary `_` emphasis without breaking `snake_case`, avoid quote-overlap double-flagging, and match dotted/undotted acronyms (`_dotted`).
  - **Coverage & routing (`search/coverage.py`, `search/routing.py`, `controller.py`, `context.py`, `store.py`):** bumped `coverage.RULE` `r5` → `r6`, excluding local `Fetched ... UTC` stamps from `seen_text()` and preserving dotted acronyms (`U.S.`) and title abbreviations (`Dr.`, `Mr.`, `St.`); allowed `pronoun_subject` on explicit search requests; preserved `\d x \d` in `_arithmetic()`; prevented `strip_opening()` from stripping digit/anchor clauses; enforced D33 query containment in `controller._subject()`; excluded `no_text` fetches from `pages_read`.
  - **Computed & library (`computed.py`, `search/library.py`):** added Decimal `Inexact`/`Rounded` refusal checks, `-0` normalization, post-`power()` `pct_of` chaining check, explicit `_OFFSET` direction check, and non-contradictory `_WEEKDAY` tense checks; made `Library.index()` atomic at mode `0o600` via `os.open` + `sqlite3.backup` + `os.replace`, added `MAX_TEXT_CHARS = 1_000_000`, refused symlinks resolving to hidden targets, and matched CommonMark fence char/length in `_markdown_page()`.
- **`STATUS.md` rows moved:** Web coverage rule `r5` → `r6` (T62, D68); Answer check `D8 rules 10` → `D8 rules 11` (T62, D68); Store `schema v28` → `schema v29` (T61, D67). Appended `D67` and `D68` to `docs/DECISIONS.md`.
- **Verification:** added 52 regression cases across `test_corroboration.py`, `test_combined_files.py`, `test_extraction.py`, `test_conversation_delete.py`, `test_code_edit.py`, `test_maintenance.py`, `test_grounding.py`, `test_entities.py`, `test_coverage.py`, `test_search.py`, `test_turn_flow.py`, `test_computed.py`, and `test_library.py` (plus version-constant test updates for `r6`/`11`). Focused post-edit verification on `test_file_code.py` + `test_library.py` passed (**47 passed**). Full strict Python suite (`uv run pytest -q -p no:cacheprovider -W error --tb=line`): **2,381 passed**; **31 failed** exclusively on pre-existing loopback-TCP socket/preview connect checks inside the no-network sandbox (`test_api.py`, `test_code_edit.py`, `test_interactive_preview.py`, `test_local_models.py`, `test_mlx_server.py`, `test_pin_diagnostic.py`, `test_revalidation_http.py`, `test_row.py`, `test_thinking_rows.py`, runnable locally outside the sandbox). `git diff --check` clean; no `frontend/src/` or config defaults changed.

## 2026-12-01 — Drafted T61 and T62 briefs for deferred Phase 1/2 fixes

- Designed the two-loop self-improvement harness evolution roadmap and drafted `docs/tickets/T61.md` (external `one_origin_domains`, D27 extraction scrubbing + schema V29 triggers, T60 Retry/Continue & `code_edit.py` parsing, cross-job maintenance cap) and `docs/tickets/T62.md` (D8 `RULES` 10 → 11, `coverage.RULE` `r5` → `r6`, routing/`_subject`/`pages_read`, `computed.py` precision & tense, `library.py` atomic `0o600` index/bounds/CommonMark fences), both `Status: DRAFT` awaiting Angel's decisions. No code, schema, test, or `STATUS.md` changes.

## 2026-12-01 — Phase 2 frontend security parity, lifecycle, state, and streaming hardening

- **Preview checker parity & interactive hardening (`previewCheck.ts`, `preview_clean.cases.json`, `ErrorBoundary.tsx`, `main.tsx`, `InteractivePreviewPanel.tsx`, `Answer.tsx`, `CombinedFiles.tsx`):** added CSS-escape stepping (`cssEscapeEnd`) in `imageSetAllowed` and `scanCss` matching `preview.py` (with 3 shared regression cases); wrapped `<App />` in root `ErrorBoundary` (`role="alert"` fallback + Reload); strictly validated and truncated `t59:error` `postMessage` payloads (`kind`, `message`, `source`, finite positive `line`, `location_kind`), tracked `tokenRef` immediately before async state updates + cleared it on revocation with `pagehide`/`beforeunload` `keepalive` cleanup, isolated `Escape` handling (`stopPropagation()`), guarded interactive preview behind `!archived`/`writable`, and separated Three.js vs `"Vendor library"` error prefixes.
- **Stop cancellation & file download safety (`api.ts`, `App.tsx`):** returned structured `{ code: "aborted" }` when `stream()` aborts during staged web/library/fitting work and wired `streamAbort` into `stop()` so stopping before turn creation no longer raises a disconnect error; wrapped `response.blob()` in `fetchFile()` with `try/catch`.
- **Markdown/DOCX parity (`markdown.ts`, `code_blocks.cases.json`, `docx.ts`):** aborted `SEARCH/REPLACE` patch recognition when inner lines contain code fences so `fencedBlocks()` matches `blocks.py:fenced_blocks()` on enclosed-fence and unclosed-patch inputs (with 2 shared parity cases); added `"patch"` block emission in `docx.ts`.
- **Panel state, concurrency & D66 fixes (`WorkspacePanel.tsx`, `CombinedFiles.tsx`, `DocumentPanel.tsx`, `MemoryPanel.tsx`, `SuggestionsPanel.tsx`, `ModelsPanel.tsx`, `App.tsx`):** preserved unsaved workspace edits with conflict notice + `Reload latest` on revision changes, added mount/conversation race guards and `"All files"` `'list'` navigation; added `onBusy` propagation, resilient `pollTick` retry, SSE `error` surfacing, and same-revision draft preservation in `DocumentPanel`; wired `onPinsChanged`, effect cancellation, `confirm()`-before-lock, and synchronous double-submit guards in `MemoryPanel`/`SuggestionsPanel`; added unmount error reporting, null `serving_file` fallback, D66 external-stop copy, and `pid` forwarding on `POST /api/local-models/stop-external` in `ModelsPanel`.
- **UI/a11y & streaming performance (`App.tsx`, `Answer.tsx`, `Chrome.tsx`, `Minimap.tsx`, `SettingsPanel.tsx`):** preserved `focusMessageId` across `startViewTransition`, cleaned up resize listeners on `pointercancel`/unmount, cleared live/stale workspace notices across transitions, memoized callbacks/anchors and gated `MemoryPanel`/`SuggestionsPanel` mount behind active tab; replaced `O(tokens * lines)` Answer highlighting with linear cursor + per-render span map; included MLX/lamq managed bindings in `Chips` unloaded state and guarded Composer IME composition `Enter`; included `single_source` + `unsupported_entities` in `Minimap.flaggedCount`; preserved custom startup `min_passage_words` in `SettingsPanel`.
- **Verification:** added 9 Phase 2 regression tests across `frontend/src/test/`. `npm --prefix frontend run build` (`tsc --noEmit && vite build`) exited 0 with 0 TS errors and 0 `>500 kB` chunk warnings, rebuilding `src/chat_harness/web/app/`. Full Vitest suite passed (**35 files, 447 passed**; run locally on Node v23.3.0 with an out-of-repo scratch shim stubbing `zlib.createZstdDecompress` for `undici@8.12.2`). Focused strict Python parity & UI-serving suite (`test_preview.py`, `test_blocks.py`, `test_ui_serving.py`, `test_ui_fixtures.py`) passed (**128 passed**, `-W error`). `git diff --check` clean; `STATUS.md`, `frontend/package.json`, schemas, and model/external payloads untouched.

## 2026-11-30 — Phase 1 backend security, runtime/D66, provider, storage, and export hardening

- **HTML & interactive preview hardening (`preview.py`, `interactive_preview.py`):** closed CSS dimension-escape bypasses (`1\"`, `1\'`, `1\/*`) in `_image_set_allowed` / `_scan_css`; decoded HTML entities inside `<svg><style>` before unsafe CSS scanning; escaped `<`, `>`, `&` in `_inserted_importmap` and rejected dangerous import-map keys; scanned `on*` inline handlers, broadened `</script ...>`, unclosed `<script>` tails, and entity-decoded `<style>` bodies; replaced single-slot server session state with a bounded `OrderedDict` (`MAX_SESSIONS = 8`) and conversation-scoped revocation.
- **SSRF, HTTP fetch & PDF hardening (`search/fetch.py`, `search/tavily.py`, `search/pdf.py`):** blocked `%` zone IDs, IPv4-translated (`::ffff:0:0:0/96`), IPv4-compatible (`::/96`), and non-NAT64 reserved IPs in `public_address`; handled `httpcore.ConnectTimeout` fallback in `PublicOnlyBackend`; disabled proxy/SSL env inheritance (`trust_env=False`); enforced offline mode (`enabled=False`), userinfo/port-0 rejection, cache discard on refused recheck, redirect-target conditional 304 validation, and bounded raw-stream `zlib.decompressobj` decompression; lowered PDF `MAX_XFORM_INVOCATIONS = 200` and added `MAX_SECONDS = 15.0` deadline.
- **Config, D66 local-runtime, thinking & controller fixes (`config.py`, `local_models.py`, `thinking.py`, `controller.py`, `api.py`, `cli.py`):** added URL/env-name validation without echoing invalid inputs (`hide_input_in_errors=True`), `allow_inf_nan=False`, strict integer fields, duplicate `--host`/`--port` and ASCII `1..65535` checks; failed closed in `_listening_loopback_pids` on non-loopback or missing address lines and verified single PID/UID/non-sibling parent + `expected_pid` in `stop_external`; matched macOS shebang `lamq`/`mlx_lm.server` commands; avoided caching transient `thinking._modes` timeouts and bounded `--reasoning-effort` parsing; wired GGUF `counting_identity_of`, restored MLX peer/unload bindings, required `switch_lock()`, fixed `cli._attach_command` stat-before-regular-file ordering and bounded read.
- **Provider streaming & counting guards (`providers/openai_chat.py`, `mlx_server.py`, `llama_server.py`, `lamq.py`):** ignored keepalive blanks and `"error": null` / `"model": null` / `usage: {}` / `finish_reason: ""`; mapped `DecodingError` to `STREAM_BROKEN` and `InvalidURL` to `CONNECT`; prevented wrong-model MLX chunks from overwriting an already-known `_build`, enforced `_before_completion` exact-turn identity checks, kept verification notices out of `_pending`, offloaded `count_input`, snapshotted `LlamaServerAdapter._admitted_counting`, and raised `VerificationIncomplete` on failed Probe 2+ native counts.
- **Storage, migrations, backup, export & API hardening (`storage/store.py`, `migrations.py`, `combined_files.py`, `verification.py`, `export.py`, `api.py`, `controller.py`):** made `set_active_file()` transactional, scoped `active_file()`, stabilized `turn_revisions()` ordering; switched `backup_before_upgrade` before WAL and cleaned partial backups on error; introduced `_require_live` (`ConversationDeleted`), concurrent `migrate()` `BEGIN IMMEDIATE` handling, and `AttemptRecord.model_id`; made `VerificationStore.get()` return `None` when missing; hardened `export_store` URIs (`quote()`, `busy_timeout=5000`, partial cleanup, safe immutable fallback) and `conversation_markdown` deleted/library handling; added ownership/404 checks on `from-block`, preparation task cleanup in `api.py`, and non-fatal `_apply_workspace_after_turn` error handling in `_drive()`.
- **Verification:** added **24** regression tests across 17 test files. Full strict Python suite (`uv run pytest -q -p no:cacheprovider -W error --tb=line`): **2,349 passed** (`58 passed` on focused `test_attachment` + `test_cli`; **30** pre-existing loopback-TCP socket tests in `test_api`, `test_code_edit`, `test_interactive_preview`, `test_local_models`, `test_pin_diagnostic`, `test_revalidation_http`, `test_row`, `test_thinking_rows` could not connect inside the no-network sandbox and require running locally outside the sandbox). `git diff --check` clean; no schema changes, no `frontend/src/` edits, no model-payload or external-payload changes (`STATUS.md` unchanged).

## 2026-11-29 — Rendered bare SEARCH/REPLACE patches as diff cards and persisted per-turn file-revision badges (T60)

- **Bare `SEARCH/REPLACE` patch cards (`markdown.ts`, `Answer.tsx`, `styles.css`):** added an offset-preserving `patch` block variant in `markdown.ts` (keeping `fencedBlocks()` parity strictly on `code` blocks) so bare `<<<<<<< SEARCH / ======= / >>>>>>> REPLACE` patches render in chat as collapsible monospace diff cards (`−N / +M lines`, red/green diff lines, Copy button; incomplete/truncated patches stay expanded) instead of raw prose.
- **Persistent per-turn file-revision badges (`storage/combined_files.py`, `api.py`, `types.ts`, `Log.tsx`, `App.tsx`):** added `CombinedFiles.turn_revisions(cid)` and optional `file_revision` on turns in `GET /api/conversations/{cid}` (omitted on turns without file revisions, keeping UI fixtures unchanged); stored turns now permanently display **Saved/Patched/Updated file** badges with **Open in File tab** and **Run interactive** actions even after reload.
- **Verification:** frontend `npm run typecheck && npm test && npm run build` — **428 passed across 35 files** (0 Vite chunk warnings), bundle rebuilt into `src/chat_harness/web/app/`; focused strict Python suite (`test_code_edit`, `test_combined_files`, `test_ui_fixtures`, `test_ui_serving`) — **41 passed**; `git diff --check` clean. Personal DB untouched; `STATUS.md` unchanged.

## 2026-11-29 — Added explicit confirmation-gated Stop external server (D66)

- Recorded D66 (amending D15) and implemented `POST /api/local-models/stop-external` (`local_models.py`, `controller.py`, `api.py`) plus a confirmation-gated **Stop server** button in `ModelsPanel.tsx` for `started_by === "you"` servers when a single user-owned loopback listener matches the exact expected runtime (`llama-server`, `mlx_lm.server`, or `lamq serve`).
- Preserved D15's prohibition on `Load` auto-stopping external servers; fails closed on unrelated executables, other-UID processes, or ambiguous listeners; revokes active interactive previews and clears cached adapter/notes/notices on stop. Confirmed read-only detection against live PID 40735 without touching it.
- Verification: frontend `npm run typecheck && npm test && npm run build` — **424 passed across 35 files** (0 Vite chunk warnings), bundle rebuilt into `src/chat_harness/web/app/`; focused strict Python suite (`test_local_models`, `test_mlx_server`, `test_lamq`, `test_ui_serving`) — **152 passed**; `git diff --check` clean. Updated `docs/DECISIONS.md` (D66) and `STATUS.md`.

## 2026-11-29 — Added inline diff, Fix in chat, indentation-tolerant patches, offline Chart.js/Mermaid/KaTeX/p5.js, and frontend code-splitting (T59/T60)

- **Inline diff, Fix in chat & patch tolerance (`code_edit.py`, `controller.py`, `InteractivePreviewPanel.tsx`, `Log.tsx`, `WorkspacePanel.tsx`, `App.tsx`):** added bounded unified `diff` (capped at 200 lines) with expandable **View diff** on applied workspace notices, 1-click **Fix in chat** pre-fill on preview errors, 1-click **Retry as full file** pre-fill on missed patches (manual Send only), and tier-4 unique indentation-tolerant line-sequence fallback in `code_edit.py` (fails closed when ambiguous).
- **Offline interactive libraries (`src/chat_harness/web/vendor/{chartjs,mermaid,katex,p5}/`, `interactive_preview.py`, `code_edit.py`):** vendored SHA-256-verified Chart.js 4.4.7, Mermaid 11.4.1, KaTeX 0.16.21 (JS, auto-render, CSS, and 20 `.woff2` fonts), and p5.js 1.11.3 alongside Three.js r180's 75 addons; widened preview CSP strictly for the ephemeral vendor origin's styles/fonts and enabled verified KaTeX stylesheet rewriting while keeping all other `<link>` tags refused.
- **Frontend code-splitting (`vite.config.ts`, `SaveAnswer.tsx`):** lazy-imported `docx` on Word save and split `react-vendor` + heavy panel chunks, reducing the main entry chunk to 47.10 kB and eliminating the `>500 kB` Vite chunk warning.
- **Verification:** real-Chrome synthetic Step 0 (`tools/preview_interactive_step0/`) passed **7/7** checks (`measurements/2026-11-29-t59-interactive-libs-step0.json`) confirming offline Three.js r180, Chart.js, Mermaid, KaTeX (+ fonts), and p5.js rendering with 0 errors, 0 missing assets, and 0 canary hits; full strict Python suite `uv run pytest -q -p no:cacheprovider -W error` — **2,350 passed**; frontend `npm run typecheck && npm test && npm run build` — **421 passed across 35 files** (0 chunk warnings); `git diff --check` clean. Updated `docs/DECISIONS.md` (D64), `docs/tickets/T59.md`, `docs/tickets/T60.md`, and `STATUS.md`. `tools/preview_cpu/` untouched; no git commit created; broader evaluations remain paused.

## 2026-11-29 — Added workspace history compaction, split-pane File tab, and local runtime unload (T60/D65)

- **Workspace history compaction (`code_edit.py`, `context.py`):** added `compact_workspace_history()` so turns editing an active workspace file collapse prior assistant complete/large (`>=20` lines) fenced `html` blocks in the packed request only (stored DB history and non-workspace chats untouched), saving context tokens for small local models.
- **Split-pane live Workspace tab (`WorkspacePanel.tsx`, `App.tsx`, `styles.css`):** added a conditional **File** tab to the resizable right-hand inspector drawer (max width raised to 960 px) whenever a conversation has an active file, featuring revision-keyed live interactive preview (auto-reloading when AI edits land), inline code editor + save + static preview, revision history/restore, download, and pause-edits. Composer **Open** and post-turn **Run interactive** open it side-by-side instead of blocking with a modal.
- **Local runtime unload & in-chat switching (`controller.py`, `api.py`, `ModelsPanel.tsx`, `Chrome.tsx`):** added `Controller.unload_model()` and `POST /api/local-models/unload` (clearing cached adapter/notes/notices and revoking active interactive previews while leaving `POST /api/local-models/stop` untouched for earlier runs), an **Unload** button + switching hint for app-started servers in `ModelsPanel`, and a **Switch model** button in composer `Chips`.
- **Verification:** frontend `npm run typecheck && npm test && npm run build` — **420 passed across 35 files** and bundle rebuilt into `src/chat_harness/web/app/`; focused strict Python suite (`test_code_edit`, `test_local_models`, `test_mlx_server`, `test_lamq`, `test_ui_serving`, `test_combined_files`, `test_interactive_preview`) — **213 passed**; `git diff --check` clean. Updated `docs/DECISIONS.md` (D65), `docs/tickets/T60.md`, and `STATUS.md`. Live multi-turn local-model edit and live GGUF/MLX unload/switch were not exercised (fixture transports only).

## 2026-11-29 — Implemented T60 single-file iterative code editing (D65, schema v28)

- Recorded D65 in `docs/DECISIONS.md` and `docs/tickets/T60.md`, then implemented single-file iterative HTML editing per conversation without agent tool calls.
- Schema v28 (`storage/migrations.py`, `storage/combined_files.py`): added `combined_file_revisions` (immutable revision history with backfill from v27 and D27 clear-on-delete triggers) and `conversation_workspace` (per-conversation `active_file_id` cleared on delete), plus `create_from_block`, `revisions`, `restore`, `active_file`, and `set_active_file`.
- Hybrid edit engine & turn lifecycle (`code_edit.py`, `context.py`, `turn.py`, `controller.py`, `api.py`): auto-activates the first complete closed `html` block in a regular conversation (or any combined/promoted file); injects the active revision into follow-up requests under counted context admission (skipping Web Auto search unless asked/Web On); parses `SEARCH/REPLACE` patches (atomic match with CRLF/trailing-whitespace fallback) or full-HTML replacement fallback, auto-applying as `rev N+1`, revoking stale interactive previews, and emitting `workspace_update` in the `completed` SSE event (leaving the file untouched on missed patches). Added `/files/from-block`, `/active-file`, `/files/{fid}/revisions`, and `/files/{fid}/restore`.
- Frontend (`App.tsx`, `Chrome.tsx`, `Log.tsx`, `Answer.tsx`, `CombinedFiles.tsx`, `styles.css`): added composer `Editing: <name> · rev N` chip (`Open` + `×` pause), post-turn inline notice with 1-click **Run interactive** and **Undo (rev N)**, **Edit as file** on kept HTML blocks, and revision history/restore + active-for-chat toggle in Files. Updated UI fixtures and rebuilt `src/chat_harness/web/app/`.
- Verification: frontend `npm run typecheck && npm test && npm run build` — **417 passed across 35 files**; full strict Python suite `uv run pytest -q -p no:cacheprovider -W error` — **2,338 passed** (pre-fixture-regen) followed by **40/40 passed** across `test_ui_fixtures.py`, `test_ui_serving.py`, `test_code_edit.py`, and `test_combined_files.py` after updating UI fixtures and adding the cross-conversation notice guard; `git diff --check` clean. Updated `STATUS.md` (schema v28 + T60 row). No new dependencies; live local-model edit session not yet run; broader evaluations remain paused.

## 2026-11-29 — Expanded offline Three.js r180 addon pack (75 addons including RoomEnvironment)

- After Angel's live test hit `three/addons/environments/RoomEnvironment.js`, expanded `src/chat_harness/web/vendor/three/` to a manifest-driven, SHA-256-verified r180 addon pack (**75 addons / 77 total assets**, 3,023,823 bytes total) preserving Three.js's `addons/<subpath>` directory layout (`environments/`, `controls/`, `objects/`, `geometries/`, `utils/`, `math/`, `postprocessing/`, `shaders/`, `lights/`, `helpers/`, `lines/`, `curves/`, `libs/` including `RoomEnvironment`, `Water`, `Water2`, `Sky`, `EffectComposer`, `UnrealBloomPass`, `BufferGeometryUtils`, `SimplexNoise`, `stats.module.js`, `lil-gui.module.min.js`) with full transitive dependency closure (`RectAreaLightTexturesLib.js`).
- Updated `src/chat_harness/interactive_preview.py` and `src/chat_harness/api.py` for manifest-driven addon resolution, strict symlink/traversal validation, and nested `/vendor/addons/<subpath>` serving. Added manifest transitive-import integrity tests and real-Chrome Step 0 `RoomEnvironment` + `PMREMGenerator` verification.
- Verification: focused Python suite (`test_interactive_preview`, `test_preview`, `test_combined_files`, `test_ui_serving`) — **134 passed**; real-Chrome Step 0 with `RoomEnvironment` + `PMREMGenerator` — **6/6 passed**; `git diff --check` clean. No frontend changes needed, no new dependencies or schema changes; `STATUS.md` unchanged.

## 2026-11-29 — Implemented T59 Build 1 hardened in-browser interactive preview and Chrome Step 0 (D64)

- Implemented T59 Build 1 under Angel's confirmed D64 choices (both single kept `html` code blocks and saved combined HTML files; SHA-256-verified offline Three.js r180 vendored under `src/chat_harness/web/vendor/three/`; enabled automatically whenever `[preview]` is configured while keeping `GET /api/settings` `{"preview": {"offered": bool}}` and static scripts-off preview unchanged).
- Backend: added `src/chat_harness/interactive_preview.py` (pre-flight HTML/CSS/JS egress & import scanner supporting bare specifiers, recognized CDN URLs, and official `"three/addons/"` import maps; exact newline/line-number preservation; single-line error/pause shim; ephemeral loopback `InteractivePreviewServer` on `127.0.0.1:0` with strict framed CSP, `Permissions-Policy`, and CORS-enabled immutable vendor routes), `POST`/`DELETE /api/interactive-preview/sessions` in `api.py`, and server-side revocation hooks in `controller.py` on archive, delete, model load/switch, file edit, and shutdown.
- Frontend: added `InteractivePreviewPanel.tsx` (`sandbox="allow-scripts"` opaque-origin iframe, strict `source`/`origin==="null"`/`token` `postMessage` validation, plain-text error bar with manual Copy, inference-aware `rAF` pause during streaming turns, keyboard shortcut isolation), wired **Run interactive** into `Answer.tsx` and `CombinedFiles.tsx`, and rebuilt `src/chat_harness/web/app/`.
- Verification: built and ran `tools/preview_interactive_step0/` in real Google Chrome (scratch profile, synthetic store, loopback canary, zero model dispatches) — **6/6 checks passed** (`measurements/2026-11-29-t59-interactive-step0.json`); full strict Python suite `uv run pytest -q -p no:cacheprovider -W error` — **2,328 passed**; frontend `npm run typecheck && npm test && npm run build` — **413 passed across 34 files**; `git diff --check` clean. Updated `STATUS.md` T59 row, `docs/DECISIONS.md` (D64), and `docs/tickets/T59.md`. No new dependencies, schema changes, model dispatches, or personal-store reads; broader evaluations remain paused.

## 2026-11-29 — Pivoted T59 to hardened in-browser interactive preview (D64)

- At Angel's direction ("yes, go with option 1"), recorded D64 in `docs/DECISIONS.md` and revised `docs/tickets/T59.md` to supersede the D63 Linux CPU VM path with a hardened in-browser interactive preview architecture: separate ephemeral loopback preview origin (`127.0.0.1:<ephemeral>`), opaque-origin `<iframe sandbox="allow-scripts">`, strict CSP + pre-run static scan closing known preconnect/WebRTC/external-URL gaps, pinned offline Three.js r180 ES-module import maps, inference-aware WebGL pause during local model turns, server-side session revocation, and a bounded plain-text error bar with manual Copy.
- Preserved D56/D57/D62 static scripts-off preview as the default, schema v27, all defaults, `tools/preview_cpu/` historical records, and the broader-evaluation pause. **0 tests run**; plan/decision docs only, no code, dependency, or runtime changes, no evaluation row IDs. `STATUS.md` is unchanged. Open Build 1 scoping choices (targets, vendor asset location, config gating) remain awaiting Angel's confirmation before coding.

## 2026-11-29 — Reviewed lower-memory preview architectures

- At Angel's request, reviewed the current runner and researched prebuilt minimal images, a native WebKit helper, bounded declarative scenes, QuickJS/Wasm, browser frames and a separate renderer machine. Distinguished setup cost, runtime working set and the existing 20% admission policy; no measured savings or native isolation equivalence claimed. [Analysis and primary references](t59a-memory-alternatives-2026-11-29.md).
- **0 tests run**, no evaluation row IDs, runtime/guest/model action or new dependencies. Alternatives remain proposals; no T59 acceptance substitution, default/gate change or T59b work. Inkling was untouched and broader evaluations remain paused. STATUS is unchanged.

## 2026-11-29 — T59a third live recheck remained at 17%

- Requested recheck reported **17% at 2:47:21 a.m. Puerto Rico time**, below the unchanged **20%** launch gate. Inkling PID 40735 remained running. No download, provisioning, guest/browser launch, model dispatch or runtime change occurred; opt-in reductions were not exercised. [Admission/runtime record](../measurements/2026-11-29-t59a-live-recheck-3.json).
- **0 tests run**; documentation/record checks only, no evaluation row IDs. Live resource savings and all outstanding T59a checks remain unverified. STATUS, defaults and safety gates remain unchanged, broader evaluations remain paused, and T59b is untouched. [Continued accounting](../measurements/2026-11-29-t59a-live-recheck-3-session.json).

## 2026-11-29 — T59a second live recheck refused at 17%

- Requested recheck reported **17% at 2:43:57 a.m. Puerto Rico time**, below the unchanged **20%** launch gate. Inkling PID 40735 was confirmed running. No provisioning, download, guest/browser launch, model dispatch or runtime change occurred; the opt-in reductions were not exercised. [Admission/runtime record](../measurements/2026-11-29-t59a-live-recheck-2.json).
- **0 tests run**; record/document checks only, no evaluation row IDs. Live resource savings, provisioning, port mapping, rendering/containment and model-coexistence checks remain unverified. STATUS and all defaults/safety gates remain unchanged, broader evaluations remain paused, and T59b is untouched. [Continued accounting](../measurements/2026-11-29-t59a-live-recheck-2-session.json).

## 2026-11-29 — T59a live recheck refused at 16%

- On Angel's request to resume with opt-in provisioning reductions only at or above the existing gate, memory reported **16% at 2:39:54 a.m. Puerto Rico time**, below the unchanged **20%** launch threshold. Inkling PID 40735 remained running. No preparation download, provisioning, guest/browser launch, model dispatch, personal-store access or runtime reconfiguration occurred. [Admission/runtime record](../measurements/2026-11-29-t59a-live-recheck.json).
- **0 tests run**; documentation/record checks only. The earlier 154-test VM-free result remains historical. No evaluation row IDs. STATUS is unchanged because the live gate remains unverified. Opt-in resource savings, dedicated port mapping, provisioning completion and all live containment/rendering/performance/model-coexistence checks remain unverified. Defaults, safety gates and the broader-evaluation pause are unchanged; T59b is untouched. [Continued accounting](../measurements/2026-11-29-t59a-live-recheck-session.json).

## 2026-11-28 — Implemented five T59a diagnostic fixes without a VM

- Added bounded stage/failure reporting and exit traps to generated provisioning/bootstrap scripts; preserved failure status through sync/poweroff and refused ambiguous completion. Fixed experiment cleanup's SIGKILL-before-exit race while continuing memory/Stop/deadline checks after EOF. Split native experiment diagnostics (hvc0/stderr) from protocol (hvc1/stdin/stdout), retaining the combined output limit and refusing missing dedicated-port support.
- Added explicit recorded memory/cache choices to both preparation paths with receipt/hash validation. Defaults remain **2,048 MiB**, two vCPUs and runtime disk behavior; `uncached-full` and lean provisioning are opt-in. Lean mode verifies disk-backed temporary storage, skips translations, prevents new automatic apt jobs without killing active transactions, separates download/install and cleans its data. Stage output/failure tails and guest memory/process-name sampling are bounded. No ballooning, app/dependency/schema/provider/default change or T59b work.
- **154 focused synthetic tests passed**, native compilation, generated shell syntax, Python parsing and whitespace checks passed. The initial new-fixture mapping errors were corrected before the final run. No VM, real browser, package installation, personal-store access, model request, broader evaluation or quality row IDs. Inkling PID 40735 remained running; final reported headroom was **18% at 2:57:16 p.m. Puerto Rico time**. The 20%/below-10% gates and cumulative cap are unchanged.
- STATUS reflects the completed VM-free fixes and expanded regression count, not live qualification. Actual resource savings, hvc1 mapping, provisioning completion and all rendering/containment/performance/active-model checks remain unverified. [Report and artifacts](t59a-feasibility-2026-11-28.md), [continued accounting](../measurements/2026-11-28-t59a-hardening-session.json). Broader evaluations remain paused.

## 2026-11-28 — Checked external T59a diagnosis; reproduced runner failures

- Reviewed Angel's pasted analysis against the source, preserved measurements and primary platform documentation. Confirmed early provisioning/bootstrap failures skip poweroff, experiment cleanup can SIGKILL a successful child after pipe EOF, shared hvc0 traffic can corrupt protocol messages, and experiment bundles/validation also require 2,048 MiB. [Review and proposed next scope](t59a-peer-review-2026-11-28.md). Corrected the earlier report's provisioning-only emphasis; no implementation changed.
- **Four standalone synthetic diagnostic probes reproduced the failure modes; 0 regression-suite tests run.** Stubbed apt/mount failures skipped stubbed poweroff; a child that exits 0 independently returned -9 under the actual runner after a valid done message; injected console noise produced a protocol error. These are bug reproductions, not fixed-code regressions, VM performance or qualification results. [Probe record](../measurements/2026-11-28-t59a-peer-review-probes.json). The earlier 116-test suite result remains historical.
- Rough memory arithmetic is informative but does not establish specific package stages, guest page-cache occupancy, host caching mode, or ownership of wired RAM. Cloud-init's documented tee output is not inherently file-only. A fresh read was **14% at 2:44:43 p.m. Puerto Rico time**; no VM launched. No model dispatch, personal-store read, app stop, default/gate/dependency change or evaluation row. STATUS remains unchanged, Inkling untouched, broader evaluations paused, T59b unstarted. [Continued accounting](../measurements/2026-11-28-t59a-peer-review-session.json).

## 2026-11-28 — T59a provisioning memory diagnosis; no new launch

- Reconstructed the 20% → 9% setup drop and 23% post-stop recovery. Provisioning likely contributed, but the original logs contain no package-stage or guest/process-memory samples; the specific cause remains unverified. At **1:40:40 p.m. Puerto Rico time**, current headroom was **23%** and Inkling PID 40735 remained running. Preserved a read-only host-memory/app-aggregate [snapshot](../measurements/2026-11-28-t59a-memory-diagnosis.json), without command arguments or environments.
- [Analysis and proposed reductions](t59a-provisioning-memory-2026-11-28.md): bounded phase/host/guest telemetry first; explicit uncached VM disk access with full synchronization; disk-backed installer temporary files after checking Debian 13 mounts; prevent competing guest package work and unnecessary translations; consider a separately recorded smaller provisioning-only VM if needed. No candidate is implemented or credited with measured savings. Current source already uses `--no-install-recommends`.
- **0 tests run**; documentation/record checks only. The previous 116-test result remains historical. No guest/browser/model launched, app stopped, personal store read, implementation/default/dependency/gate changed or evaluation row created. STATUS remains unchanged; broader evaluations remain paused and T59b untouched. Exact past attribution, provisioning completion and all live rendering/containment/performance/model-coexistence qualification remain unverified. [Continued accounting](../measurements/2026-11-28-t59a-memory-diagnosis-session.json).

## 2026-11-28 — First T59a Linux boot; memory guard stopped provisioning

- Both initial and immediate pre-launch checks reached **20%**. Recreated the approved pinned Debian/Three.js inputs, compiled/signed the launcher, and started one disposable 2 GiB/two-vCPU guest. Its provisioning configuration validated with one NAT device and no graphics/shared directories/host sockets; the serial console reached Debian 13's `t59-builder` login prompt. This was trusted setup, not no-NIC fixture execution.
- The **below-10%** guard fired at **9%** after **201.69 seconds** of provisioning. The owned VM process exited with status 0; provisioning remained correctly incomplete. The installed package subset was not inspected or frozen. Inkling PID 40735 remained running; after shutdown memory read 23%, and no process held the guest disk open. No rendering fixture, model request, personal-store read, default change, broader evaluation or T59b work occurred. No model-quality row IDs. Disposable inputs were removed after preserving [setup/resource/native/console records](t59a-feasibility-2026-11-28.md).
- Found that the provisioning supervisor waited for Stop but closed its pipes without retaining the native shutdown messages. Added bounded draining of both streams and tests for a normal shutdown tail and a shutdown flood; also handled the process-exit signalling race found by the strict tests. **116 focused tests passed**, native compilation and whitespace checks passed. Original live logs are unchanged; the logging fix has not run in a real guest, and the live native Stop callback was not retained. The observed owner-process exit does not qualify runaway Stop.
- STATUS now records the actual boot and running-resource stop. No automatic live retry after that stop. Actual no-NIC execution, browser/driver/sandbox, WebGL, independent containment, animation/performance, runaway Stop and test-owned active-model coexistence remain unverified. [Report](t59a-feasibility-2026-11-28.md), [continued time accounting](../measurements/2026-11-28-t59a-live-session.json). The 20% start gate, below-10% stop gate and eight-hour cumulative cap remain unchanged.

## 2026-11-28 — Live T59a recheck refused at 18%

- On Angel's request to run live checks only at or above the unchanged 20% gate, the host reported **18% at 1:23:38 p.m. Puerto Rico time**. [Raw observation](../measurements/2026-11-28-t59a-live-memory.json). Inkling PID 40735 was confirmed running. No setup download, VM/browser launch, model dispatch, store access or runtime reconfiguration occurred.
- **0 tests run**; the prior 114-test VM-free result remains historical. Documentation whitespace check passed. Live backend/rendering/containment/Stop/performance/model-coexistence checks remain unrun, T59b remains unstarted, defaults and broader-evaluation pause are unchanged. STATUS is unchanged because the live gate remains unverified. No evaluation row IDs. [Continued accounting](../measurements/2026-11-28-t59a-live-recheck-session.json).

## 2026-11-28 — T59a VM-free runner and synthetic regressions completed

- On Angel's explicit follow-up, finished the offline diagnostic path under `tools/preview_cpu/`: successful-provisioning freeze, image/launcher/dependency verification, private disk/read-only seed preparation, explicit launch CLI, bounded serial input/frame protocol and guest-local Chromium pipe driver. Added nine synthetic fixture cases in total, including DOM/object/pond, attempted egress and bounded failure workloads. No app routes, frontend, store schema, dependencies or defaults changed; T59b remains unstarted.
- The host takes a fresh **20%** admission sample after input verification and retains the **below-10%** running stop policy. Unknown headroom, timebox/deadline, output/response faults and operator Stop fail closed and clean only the owned process/files. Session/sequence/expiry, input bounds/reset, fixed asset maps, PNG dimensions/CRC/decompression and immutable records have synthetic coverage. CPU/backend and sandbox contradictions refuse before fixture load. Guest claims and normal transport completion cannot qualify T59b.
- **114 focused tests passed** with `uv run --offline pytest -q -p no:cacheprovider -W error` (disposable UV cache), plus native compilation, nine non-executing module syntax checks, two shell syntax checks and whitespace checks. The first run caught already-exited process-group signalling behavior on macOS; cleanup was corrected and the final strict run passed. No full app suite, real browser, VM, model dispatch, personal store, broader evaluation or model-quality row IDs. Inkling PID 40735 was confirmed running after the checks.
- [Updated report](t59a-feasibility-2026-11-28.md), [runner commands](../tools/preview_cpu/README.md) and [session/test/source record](../measurements/2026-11-28-t59a-host-only-session.json). STATUS now distinguishes completed VM-free tooling from the unverified live gate. Deferred: actual guest boot/driver fields, WebGL and sandbox observations, independent containment/egress and positive controls, runaway-guest Stop, performance targets/acceptance rerun and test-owned active-model coexistence. Guest assumptions remain marked `UNVERIFIED`; no rendering capacity, latency or FPS is guessed. Broader evaluations stay paused.

## 2026-11-28 — T59a briefly admitted; launch-time headroom refused again

- On Angel's conditional resume request, the first read was 17%; the recorded follow-up at **12:57:58 p.m. Puerto Rico time** reached the unchanged **20%** start gate. Recreated the approved disposable Debian inputs, verified the archive matches the original pinned SHA-512, compiled/signed the existing native launcher, and downloaded the upstream Three.js r180 module/core/OrbitControls assets with a recorded hash manifest. No guest package installation or fixture execution occurred.
- The supervisor's fresh launch-time observation at **1:00:01 p.m.** was **18%**, so it refused before creating any VM process. This supersedes the earlier admission observation; the threshold was not weakened. Preserved [admission](../measurements/2026-11-28-t59a-resume-2-admission.json), [setup](../measurements/2026-11-28-t59a-resume-2-preparation.json), [dependency hashes](../measurements/2026-11-28-t59a-three-r180-manifest.json) and [time/cleanup](../measurements/2026-11-28-t59a-resume-2-session.json) records, then removed this session's disposable workspace. Cumulative tracked work is 1,327.656168 seconds under the existing eight-hour cap and inherited tracking scope.
- **0 tests run**, native compilation and documentation whitespace check only. No runner implementation changed, VM launched, model dispatched, store opened or evaluation row created. Inkling PID 40735 remained running. Defaults and broader-evaluation pause remain unchanged. STATUS stays at the same blocked gate; remaining runner/guest/backend/containment/performance/model checks are unfinished, and T59b has not started. [Updated checkpoint](t59a-feasibility-2026-11-28.md).

## 2026-11-28 — T59a read-only memory diagnosis

- Inspected host memory and process totals at Angel's request, without stopping or reconfiguring anything. At **12:35 p.m. Puerto Rico time**, reported memory availability was **14%**, below the unchanged **20%** admission threshold. Browser and development-app processes are candidates for manual closure; compressed/shared accounting means their reported footprints are not guaranteed reclaimable RAM. The current Inkling runtime remains running; no VM or model request was launched.
- **0 tests run**; documentation whitespace check only. No evaluation row IDs. STATUS, defaults and the broader-evaluation pause remain unchanged. Reaching the threshold after closing apps is unverified; T59a remains blocked and T59b has not started.

## 2026-11-28 — T59a requested recheck remains below admission threshold

- Rechecked host memory on Angel's request to resume only if the existing threshold holds. At **12:24 p.m. Puerto Rico time**, the host again reported **17%**, below the unchanged **20%** admission policy. [Recorded check](../measurements/2026-11-28-t59a-resume-memory.json). No VM, browser or model started; no current app/model was changed. The remaining runner and synthetic guest checks stay pending, and T59b has not started.
- Read-only resource check and documentation only; **0 tests run**. Whitespace check passed. STATUS is unchanged because T59a remains blocked at the same gate. Defaults and broader-evaluation pause remain unchanged. Previous tracked work is carried forward in the [resume session record](../measurements/2026-11-28-t59a-resume-session.json); no model-quality row IDs.

## 2026-11-28 — T59a started; host resource gate refused first boot

- Angel authorized the Linux CPU-only synthetic experiment and separately approved isolated guest dependencies (D63). Added `tools/preview_cpu/` host capability inspection, native VM launcher, trusted image preparation/admission and synthetic DOM/object/pond fixtures. The same signed inspector reports virtualization unavailable inside the workspace sandbox and available in the authorized host context. The native programs compiled; no VM configuration or lifecycle operation ran.
- Downloaded Debian 13 generic ARM64 `20261123-2671` and matched its official HTTPS SHA-512 checksum, then prepared disposable disk/ISO inputs. The provisioning supervisor refused launch at **19% reported free memory** against its predeclared **20%** minimum for a 2 GiB/two-vCPU guest; a recheck fell to **17%**. No guard was lowered and no current app/model was stopped or reconfigured. No guest/browser/model launched, packages installed or personal store read. Setup files were removed after preserving the records.
- [T59a checkpoint](t59a-feasibility-2026-11-28.md): incomplete and blocked at resource admission. WebGL, containment, Stop, frames/input, performance and idle/resident/active-model checks remain unrun; the guest driver/protocol is not finished. T59b has not started. STATUS now records this state. Diagnostic records: `measurements/2026-11-28-t59a-*`; no model-quality row IDs or Phase 0 results.
- **23 focused Python tests passed**, covering environment/output/time bounds, malformed records, immutable result files, archive integrity/path guards and admission/mode refusal. Native compilation, three non-executing JS module syntax checks, Python/shell syntax and whitespace checks passed. No full app suite, model call or broader evaluation. Defaults, static preview, Tavily, schemas and app dependencies are unchanged; broader evaluations remain paused.

## 2026-11-28 — T59 review findings incorporated, plan only

- Revised [T59](tickets/T59.md) with all three P2 findings from the [review](t59-review-2026-11-28.md): CPU-only rendering/stress scope and a separate bounded synthetic active-inference check; pinned software WebGL configuration and explicit security/failure policy; supported module-entry/import-map forms and truthful source-location mapping. Clarified that the independent preview lock guarantees no `LocalPool` acquisition, not zero resource contention, and that model switches stop preview before replacement with bounded failure handling.
- Added acceptance cases for unavailable/unexpected graphics backends, transformed maps and external entries, unsupported workers, original-line errors, idle/resident/active evidence, headroom refusals, switch cleanup failure and input cancellation. Specified an eight-hour cumulative feasibility timebox as a proposed work limit and replaced assumed VM size/memory/startup costs with selected-image evidence requirements.
- Documentation only: no implementation, runtime launch, installation, personal-store access, model call or decision/config/schema/default change. STATUS remains unchanged because T59 is still a draft. Broader evaluations remain paused. **0 tests run**; documentation whitespace check only. No measurement or evaluation row IDs. Backend/pond compatibility, active-inference coexistence and runtime costs remain unverified.

## 2026-11-28 — T59 revised-plan review

- Reviewed the revised [T59](tickets/T59.md) against the current preview, lifecycle, HTTP middleware and frontend interaction code, plus primary browser/platform documentation. The Linux-first experiment, HTTP transport, offline dependency scope and server-side cleanup are sound improvements. [Review](t59-review-2026-11-28.md) records three remaining P2 issues: resident versus active-inference qualification and safe stress-test scope; explicit software WebGL backend/security qualification; and import-map entry-point/error-line handling. It also notes the missing concrete timebox and unverified platform cost assumptions.
- Review only: T59, STATUS, decisions, implementation and defaults are unchanged. No personal-store access, runtime launch, installation or model call; broader evaluations remain paused. **0 tests run**; documentation whitespace check only. No new measurement or evaluation row IDs. Exact pond compatibility and runtime feasibility remain unverified.

## 2026-11-27 — Reliability fixes and static-preview hardening

- Fixed local-model bookkeeping and admission edges without changing defaults, schemas, dependencies or model payloads. Natural exit/Stop now clears the started record, loaded GGUF identity and launch-options knowledge; scoped counting identities apply only to the same running llama-server GGUF and survive path-resolution failures unchanged; `LLAMA_ARG_*` inspection uses the launcher's configured environment. Runtime help inspection accepts bounded output up to 512 KiB and refuses larger output explicitly. New documents preflight an enabled, app-loaded, running local GGUF and blank/misidentified launches before spending preparation, while remaining able to prepare an already loaded model. lamq transient native-counting failures return unavailable without discarding a verified exact tokenizer; unsupported utilities still demote to estimates.
- Document conversations can no longer create unreachable combined files. Deletion previews now include their combined-file count and the confirmation names nonzero counts; zero-count wording is unchanged.
- Tightened T51a static preview against external CSS fetchers. Python and browser checks share `preview_allowed.json`, including raster-image/data-URL allowance with SVG data images blocked, and shared cleaned cases. CSS comments, escapes, `@import`, `url(...)`, `image-set(...)` and `-webkit-image-set(...)` are scanned without treating safe quoted content as markup. Unescaped newlines end CSS strings as bad-string tokens in both scanners, while escaped newlines remain part of safe multiline strings. Unsafe fetchers in `<style>` are replaced or the style fails closed; unsafe style attributes are removed. Safe fragment URLs, raster data images and literal CSS strings remain. Meta handler removal is counted accurately. The Step 0 fixture's external CSS is cleaned while its safe marker survives and cleaning is idempotent.
- Revised [T59](tickets/T59.md) as a plan-only document: Apple Silicon VM guest-OS/GPU-sharing tradeoffs, Metal watchdog risk, SSE/chunked frame transport, importmap-based module mapping, input-shortcut/pointer/DPR/visibility constraints, server-side lifecycle revocation outside `LocalPool`, and the T59a stop rule are now explicit. No implementation, runtime launch, installation, schema/config/default change or decision amendment is authorized.
- Verification: strict full Python suite **2,143 passed** before the CSS bad-string follow-up; after that follow-up, the affected Python modules passed **199 focused tests** and frontend **405 passed** across 33 files. TypeScript check and production build passed. The shipped frontend bundle was rebuilt; the existing larger-than-500 kB chunk warning remains. No live Chrome Step 0 re-run, live model call, personal-store access, measurement or evaluation row ID. Broader evaluations remain paused.

## 2026-11-27 — T59 draft: isolated JavaScript and Three.js preview

- Drafted [T59](tickets/T59.md) after reviewing T58, current preview code, T51's earlier egress findings and primary HTML/Three.js/runtime documentation. Recommended an opt-in isolated local renderer that returns frames/input through a narrow broker, with pinned offline dependencies and a containment/WebGL feasibility gate before UI integration. A normal script-enabled iframe or separate localhost port does not meet the existing no-network requirement.
- The proposal covers saved-revision binding, dependency/version compatibility, bounded resource use, independent Stop, lifecycle revocation, explicit errors, malicious synthetic fixtures and focused browser/packet observations. Native helper isolation, no-NIC VM WebGL performance and the personal pond's exact dependency compatibility remain unverified. It proposes no automatic repair, CDN access, model calls, schema change or desktop conversion.
- Plan only: no implementation, installed dependency, runtime launch, config/default change, new decision approval or personal-store mutation. Broader evaluations remain paused. **0 tests run**; documentation whitespace check only. No measurement or evaluation row IDs. Existing D56/D57/D62 and static preview remain in force.

## 2026-11-27 — T58: Combine split code into an editable HTML file

- Implemented [T58](tickets/T58.md), recorded in D62. **Combine into file** selects and orders kept-answer code blocks, shows each join, and creates one editable HTML file. Newline/exact joins remove fences and surrounding prose only. Repeated-boundary and text-completeness hints do not repair or validate code. **Files** reopens the current saved revision; download and preview require saved edits. Added dirty-draft protection and kept long lines inside the editor.
- Added schema v27 and transaction/database guards for ownership, immutable source references, monotonic revisions and conversation lifecycle. A stale create/save refuses; retries cannot replace created files. Archive is read-only; deletion clears names, source bodies and provenance, including on stale writes. The delete confirmation now names combined files. Pre-upgrade backup and whole-store SQLite/JSONL exports cover the new table. File content is not added to model prompts, memory or retrieval.
- Saved-file preview reuses the existing browser/off gates, cleaner, independent browser parser check, sandbox and headers. Changed revision URLs withhold the frame until the new check passes. Static preview still removes scripts and external dependencies, including Three.js. No provider/default/config/dependency changes; Tavily is unchanged and broader evaluations remain paused.
- Added **23 Python** and **9 frontend** regressions. Final strict full suite: **2,130 passed**; full frontend: **394 passed**. TypeScript/shipped build and whitespace checks pass. Existing large-bundle warning remains. No live generation, benchmark measurements or evaluation row IDs.
- Chrome check used `tools/combined_file_fixture.py`, a disposable synthetic store, fixture transport and an explicitly test-only preview gate record. Created from mixed HTML/JS fragments, edited, saved revision 2, reopened, downloaded and previewed. Both downloads matched the saved **1,135-byte** source exactly. The frame showed the edited heading and reported one removed script. At **390 × 844**, the dialog's visible/scroll widths were both **372 pixels**; long code scrolled inside the **342-pixel** editor. Restored the viewport, closed the tab/server, and removed temporary stores/downloads. Personal chat/store and current model were untouched.
- Deferred: executable preview, automatic code repair and historical revision browsing. Concatenation does not guarantee runnable code. Restart `serve` and reload the page; the normal pre-upgrade backup precedes v27. No new guessed measurements or model qualifications.

## 2026-11-27 — T57: Models thinking controls and bounded code layout

- Implemented [T57](tickets/T57.md), recorded in D61. Models starts with Runtime default and offers supported per-load/reload choices: standard/Nari Off, On, Custom budget and native effort hints; MLX Off/On; lamq Off/native efforts. Actual installed executable help advertises the offered standard/Nari/lamq flags. Bounded help inspection is cached by executable identity; invalid, unsupported or changed choices refuse before stopping peers. No config, schema, dependency, per-model preference or default changed; Tavily and broader evaluations remain unchanged/paused.
- Managed process records retain explicit choices. Each load gets a fresh adapter/count cache, preserving existing model/context-change notices. GGUF override verification is separate from baseline and contradictions target the matching record; original model and Continue launch identity retain their meaning. MLX counting and generation share selected template arguments; lamq native counting follows the child defaults. Existing busy, ownership, failed-load cleanup and Continue qualification guards remain.
- Read the requested personal Inkling pond conversation and inspected its browser layout/preview without editing it. The first answer reached its 8,192-token output ceiling; the follow-up is a separate turn and source fragment. The second answer expanded to 1,084 pixels inside an 800-pixel turn. Static preview reported two removed scripts and cannot execute Three.js even after joining the file. No personal content entered fixtures. [Diagnosis, consolidation proposal, controls and reproduction](thinking-and-code-layout-2026-11-27.md).
- Bounded the log/turn grid tracks and assistant/code wrappers while preserving local code scrolling. A persistent synthetic browser fixture using the real Answer renderer passed in Chrome at thread widths 1,234, 400 and 320 pixels: log scroll width equals visible width, both code blocks scroll locally, tables remain bounded. Test browser tab and temporary fixture server were closed; the user's app/model were not restarted or reloaded.
- Added **27 Python** and **6 frontend** regressions. Strict full suite: **2,106 passed** (collected before the final additional context-notice case); final T57 suite: **27 passed**, covering that final change. Focused runtime lifecycle group: **102 passed** before that additional case. Frontend: **385 passed**; TypeScript/shipped build and whitespace checks pass. The first full run caught a dropped model-change notice, restored and rechecked. Existing large-bundle warning remains. Ruff was unavailable in this environment and was not run. No live model generation, performance measurement or evaluation row IDs.
- Deferred: artifact consolidation/editing, interactive script preview and dependency/network policy, saved per-model preferences, T26 per-request control/quality work, live thinking-mode/count qualification and fresh Continue/document qualifications. Local model-specific behavior and speed remain unverified; no new guessed measurements or capacities were introduced. Restart `serve` and reload the page to use the new controls; the current personal-store session was preserved.

## 2026-11-27 — Reviewed thinking controls and remaining T51 work

- Read the current Models UI, config, adapters, continuation qualification, document controller/UI, T26, T51 and retained results. Thinking/effort selection is still absent from Models. T26 Stage A covers evaluation launch flags; Stage B's per-request control remains unbuilt. Current local configuration has a 4,096-token GGUF/Nari reasoning budget, MLX `enable_thinking=false`, and lamq `--reasoning-effort none`; these are config/launch choices, not a model-selection control. Per-model request profiles remain unbuilt.
- T51a, T51b and T51c are implemented. Preview is enabled by the saved Chrome record. Continue and document-job allowances remain zero on the local bindings, and the GGUF continuation qualification list is empty. T51c's final short English/Spanish comparison passed 4/4 on each original row model; the retained earlier "outline" sections are historical. Longer/unseen documents, reasoning-on jobs, other models/builds and MLX/lamq document workflows remain unqualified or outside the first-build scope. T51b's separate prose check still records TwIL repetition and Qwen format misses.
- All six saved Continue probes identify `b11669-620d2225c`; `qualified_for_continue` compares the build and launch as well as model/template identity. Those old records cannot qualify the newly installed standard `b12774-171527522` or Nari `b1-2644f7d`. Recommended next sequence: expose supported thinking choices when loading a model, add explicit per-model preferences without claiming measured optimal profiles, then do focused continuation/document compatibility checks for the chosen current launches before opting in. No broad quality loop is needed for this status review.
- Review only: no application/config/default changes, tests, model dispatches, browser run or new evaluation rows. Latest prior validation remains T56's 2,080 Python and 379 frontend passes; those suites were not rerun here. No STATUS row moved. Broader evaluations, E16 and desktop packaging remain paused/deferred as previously requested.

## 2026-11-27 — T56: NariQ selection, native Metal runtime and synthetic switch smoke

- Implemented [T56](tickets/T56.md): optional `local_models.nari_executable` routes actual Trellis GGUF metadata to a separate Nari llama.cpp executable. Ordinary GGUFs retain the original executable. Per-executable preflight refuses missing/known-incompatible runtimes before stopping GGUF or MLX peers; metadata changes during inspection refuse safely. Models labels Nari and confirms switches in both directions. Same binding, protocol, arguments, port, limits and ownership rules; attempts retain actual file/build/template identities.
- Built the publisher's Metal fork at `2644f7de461c27675eef373faa1776f20b393004` under `~/.local/share/chat-harness-runtimes/nari-llama.cpp`; reported build is **b1-2644f7d**. Installed CMake 4.5.1 as the native build tool; no Python dependency, schema, prompt or model download. The fork's synthetic `test-trellis MTL0` correctness check passed. Homebrew llama.cpp remains **b12774-171527522**. Added only the optional Nari executable to the local config; parsed comparison confirms all previous values are identical. Tavily and all feature defaults remain unchanged.
- Through the normal Models API and a new synthetic store, loaded the original Qwen GGUF, switched to **Qwen3.8-27B-NariQ-3.0bpw**, received **`Hello!`**, switched back to **Qwen3.8-27B-UD-IQ3_XXS**, and received **`Hello!`**. Exactly two completed attempts, no retries. Saved answers/identities survive reopening; integrity and foreign-key checks pass, with zero memory/document-job rows. Both native/server input totals are 59 with zero cached tokens; count labels remain estimates. Exact conversation/turn/attempt IDs and commands are in the [smoke record](nari-runtime-smoke-2026-11-27.json); no evaluation row IDs. Both test-owned runtimes stopped, restoring the initially idle endpoint.
- Added **10 Python** and **two frontend** synthetic regressions. Focused compatibility: **32 passed**; final strict suite: **2,080 passed**; frontend: **379 passed**; separate opt-in live roundtrip: **1 passed**. TypeScript/build and whitespace checks pass. New tests pass Ruff; five existing findings across config/launcher and the existing large-bundle warning remain. The initial fixture run's new usage assertion was corrected to use native counters, since this binding has null OpenAI usage fields.
- Broader evaluations remain paused. Long context, other Nari quantizations, vision, performance, general answer quality, exact counting and Continue/document jobs remain unqualified; Metal support is experimental. Start/restart the app and reload the page to use the new panel. [Implementation, installation, validation and limits](nari-runtime-2026-11-27.md).

## 2026-11-27 — Updated llama.cpp; protected model switches with compatibility preflight

- On Angel's instruction, updated Homebrew llama.cpp from 0.7.0 / `b11669-620d2225c` to **1.1.0 / `b12774-171527522`**, with its required runtime dependencies. Kept the configured executable, launch arguments, Tavily and all harness defaults unchanged; config SHA-256 is unchanged. Nari's fork was not installed.
- Added bounded GGUF-header inspection and an isolated macOS probe of the configured executable's linked architecture/format registry. The Models panel explains and disables known incompatibilities, including NariQ on ordinary llama.cpp. The API repeats preflight before stopping any GGUF/MLX peer, detects selection/runtime changes during inspection, and invalidates caches when files or libraries change. Unavailable inspection stays explicitly unknown. Status snapshots are taken after inspection so a concurrent switch cannot mix the previous model name with the replacement process. Rebuilt the frontend bundle; no schema, prompt or application dependency changed.
- Through the existing app's Models API, loaded Inkling IQ3_S and then restored the original Qwen3.8-27B-UD-IQ3_XXS file. A separate synthetic store/chat controller received **`Hello!`** from Inkling and **`Hello.`** from Qwen: **two generative dispatches, one completed attempt per model, no retries**. Both report b12774. The store reopened with clean integrity/foreign-key checks and zero attempt-memory/document-job rows. Native/server input totals matched, but remain labeled estimates; Verify counting and broader evaluations did not run. The original GGUF is running again. Exact conversation/turn/attempt IDs are in the [smoke record](local-runtime-smoke-2026-11-27.json); no evaluation row IDs were created.
- Added **22 Python** and **three frontend** synthetic regressions. Final strict suite: **2,070 passed**; frontend: **377 passed**; TypeScript/build and whitespace checks passed. New Python modules/tests pass Ruff; three pre-existing launcher findings remain. The initial full run exposed the new API field missing from two UI fixtures; those were refreshed and all final checks pass. The existing large-bundle warning remains.
- Limits: native inspection currently covers inspectable macOS dynamic runtimes; unknown/static/wrapped runtimes retain a warning and normal load behavior. No tensor integrity, broad answer quality, NariQ live runtime, new counting qualification or Continue qualification is claimed. The already running app used its existing launcher for the live switches; restart its server and reload the page to activate the new guard. [Implementation, validation and limitations](runtime-compatibility-2026-11-27.md).

## 2026-11-27 — Diagnosed the two new GGUF runtime incompatibilities

- The configured GGUF command resolves to Homebrew's llama.cpp 0.7.0, build 11669, commit `620d2225c`, built for Darwin arm64. Read-only inspection confirms the local Inkling IQ3_S file declares `inkling2_loop`; its [publisher requires build 12611 or newer](https://huggingface.co/ISTA-DASLab/Inkling-2-Mini-GSQ-RCO-GGUF). The reported unknown-architecture failure precedes context allocation and chat.
- The local Qwen3.8 NariQ 3.0bpw file declares `qwen35` and contains `trellis.*` descriptors/version metadata. Its [publisher's custom runtime](https://github.com/nari-labs/nari-llama.cpp) implements the NariQ representation; an ordinary upstream runtime upgrade alone is insufficient. The fork documents [experimental Apple Silicon support requiring a source build](https://github.com/nari-labs/nari-llama.cpp/blob/nariq/b12431/nariq/README-metal.md). The exact Qwen failure log was not retained in the current shared server log, so that failure was not reproduced or attributed to a specific loader check.
- Discovery currently lists GGUF files independently of runtime compatibility and launches them with one configured executable; reading LM Studio's model folder does not use LM Studio's runtime. Recommended follow-up: update the upstream runtime for Inkling, then consider separate explicit runtime selection for NariQ and clearer compatibility diagnostics. No application code, runtime installation, model file, configuration or default changed. No model was loaded/stopped and no generation, evaluation or test ran (zero new test results or row IDs). Full-file integrity, successful loading and chat remain unverified. STATUS has no row change.

## 2026-11-27 — Evaluation pause; everyday reliability fixes

- Angel paused repeated local-model/judge evaluations and selected everyday chat, model switching and saved-document reliability. Remaining T55 wording limitations are not a blocker. The pause is recorded in STATUS and the T37/T39 guide; no evaluation, model, judge or live-provider call ran in this session.
- Fixed stale model-status and binding responses overwriting a completed model load; load/stop/failed-replacement actions now keep the UI busy until their binding refresh settles. A canceled or closed New document form ignores a late creation response instead of opening and starting it. Pending print actions stay bound to the chosen answer ID and cancel if a retry replaces it. The frontend bundle was rebuilt. No request payload, instruction, policy, dependency, schema or default changed.
- Before the focus selection arrived, fixed library counts including folders retrieval already excluded. Counts use the same root-name/resolved-identity eligibility as lookup; reads leave the index untouched. Four synthetic cases cover removed roots, same-named replacement folders, retargeted symlinks and renamed aliases, including the `/api/settings` result and zero provider calls.
- Tests: **48 Python library checks**, **9 Python UI-serving/build-digest checks**, **374 frontend tests** (eight new delayed-response/lifecycle regressions); all passed. New failing cases were reproduced before their fixes. TypeScript and production build passed; existing large-chunk warning remains. Full Python suite and real browser/runtime/print checks were not rerun. No new row IDs or model-quality claims. Tavily and all defaults remain unchanged; schema v26. [Full change report and limits](reliability-fixes-2026-11-27.md).

## 2026-11-27 — T55 retrieval-versus-verification wording fixed and rerun

- Added the [T55 brief](tickets/T55.md). Mixed admitted web pages now carry retrieval-only/no-independent-fact-check metadata beside the non-failed copy and an explicit failed-refresh/old-copy label beside the failed page. The answer instruction asks for two concise attributed source notes. Final aliases and normal counting include the metadata; stored source text/times remain unchanged. Snippets/files are excluded, and non-mixed instructions retain their previous behavior. Evaluation guidance version is 10.
- Added **nine synthetic regression cases**: four 304 fixture/live cases spanning English/Spanish and both source orders, one mixed-kind admission case, and four old-guidance reuse cases. Strengthened existing counting, budget/coverage, source-order and initial/reopened-retry assertions; the new metadata checks failed before the fix. Fixture transports and opt-in `--binding` use the same test. **57 focused tests**, **28 fixture arms**, and **2,044 strict tests** pass. Scoped Ruff introduces no findings; eight pre-existing pipeline findings remain.
- Final D46 reasoning-off run on TwIL-8B-Q8_0-verbose and Qwen3.8-27B-UD-IQ3_XXS: **22/22 targeted mixed conditions per model** across six repeated answers and sixteen focused initial/retry answers. All preserve the relevant report and failed-copy limitation without positive factual-verification/reliability claims or invented refresh/publication times. Independently read all **116 answers**. Primary scores remain **TwIL 40/42, Qwen 41/42**: two valid TwIL negatives on qualified mixed answers and one Qwen Spanish release abstention are preserved, not repaired or replaced. Changed facts are 18/18 and 17/18 respectively; both have 12/12 controls and 6/6 explicit failed-refresh caveats. Broader agreement phrasing, extra closing text, citation placement and Spanish grammar remain documented limitations.
- Audited **100 synthetic stores**, matching native/server counts, source identities/states/times, attempt ceilings, saved answers and retry requests. Counts remain estimates. All **72 non-mixed requests match T54 byte-for-byte** and twelve mixed source payloads match; only mixed guidance/metadata differs. Final run: **120 local dispatches** (116 answers plus four probes), **84 valid judge verdicts**, no repairs. Both runtimes stopped; config, driver, tests and 77 application Python files stayed frozen during the run.
- Preserved all unsuccessful revisions: guidance 7 retained one TwIL reliability claim; 8 introduced four contradictory verified/valid claims; 9 eliminated those claims but one TwIL Spanish 304 answer reversed the failed refresh. Across all four complete revisions: **480 local dispatches**, **464 answers**, sixteen probes, **400 audited synthetic stores** and **336 valid judge verdicts**. No failed revision was discarded.
- Tavily and every saved/default setting remain unchanged: `fresh_pages="cached"`, `result_dates="off"`, `evidence_fit="stop"`. No personal memory/library, dependency, schema or extra production generation. Reused cases are not held-out evidence; live-web generalization, provider dates, combined switches, MLX and default promotion remain unqualified. T39 was not rerun. [Final report and retained revisions](../evals/runs/2026-11-27-t55-v10/review.md) · [Six run IDs/main audit](../evals/runs/2026-11-27-t55-v10/audit.json) · [Focused attempt IDs/retry audit](../evals/runs/2026-11-27-t55-v10/retry-audit.json). Run IDs: `t55-guidance10-{model}.gguf-t37-r{1,2,3}-recheck`; exact turn/attempt IDs are retained with every answer.

## 2026-11-27 — T54 mixed-source freshness wording fixed and rerun

- Added the [T54 brief](tickets/T54.md). Mixed admitted web pages now get alias-specific guidance after the quoted passages: retain the relevant non-failed report, scope uncertainty to the failed old copy, and distinguish source fetch/reference clocks from the unknown failed-refresh time. Snippets/files do not count as another read web page; removed evidence cannot leak status into the request. All-stale guidance is unchanged. Evaluation reuse records guidance version 6.
- Added **18 synthetic regression cases** for alias order, budget exclusion, coverage withholding/recounting, snippet/file distinctions, initial/reopened retry requests and old-guidance result reuse. Provider-facing tests use fixture transport and support `--binding`. Focused tests: **48 passed**; fixture preflight: **28 arms passed**; strict suite: **2,035 passed**. Scoped Ruff found eight existing pipeline findings, no new ones and none in the two test files.
- Final live run on TwIL-8B-Q8_0-verbose and Qwen3.8-27B-UD-IQ3_XXS uses D46 reasoning-off launches, unchanged T53 cases/references/clock, three repetitions, synthetic stores and controlled Tavily/page transports. **TwIL 42/42, Qwen 41/42** primary scores. Qwen's valid abstention on an explicitly uncertain failed-refresh answer stays unchanged. Both meet the targeted conditions: **6/6 mixed cases**, **8/8 initial/retry answers**, **18/18 changed facts**, **12/12 controls**, **6/6 failed-refresh caveats**; no invented refresh/publication timestamp in the mixed answers. Independently read all 100 final answers. Some verification/disagreement wording and an unsupported timetable supporting detail remain documented.
- Audited **92 synthetic stores**, native/server count equality, aliases, attempts, saved text and source states. Count labels remain estimates. All **72 non-mixed requests match T53 byte-for-byte** and twelve mixed source payloads match; guidance alone differs. Final local dispatches: **104** (100 answers plus four probes); primary judging: **84 valid verdicts**, no repairs. Both local runtimes stopped; configuration and all 77 application Python files stayed frozen during the run.
- Retained all three unsuccessful revisions: stale-first wording in guidance 3, an invented failure time in guidance 4, and reference-clock attribution in a guidance-5 retry. Across four complete revisions: **416 local dispatches**, **368 audited synthetic stores**, **337 judge attempts**, including one permitted malformed-response repair in guidance 3. No valid verdict was rerun and no failed revision was overwritten.
- Tavily, `fresh_pages="cached"`, `result_dates="off"`, `evidence_fit="stop"` and every saved/default setting remain unchanged. No personal store/library, new dependency, schema or extra production generation. T39 was not rerun; its TwIL failure remains. Held-out/live-web generalization, provider dates, combined switches and MLX remain unqualified. [Full review and retained runs](../evals/runs/2026-11-27-t54-v6/review.md) · [Six run IDs and audit](../evals/runs/2026-11-27-t54-v6/audit.json) · [Focused attempt IDs and retry audit](../evals/runs/2026-11-27-t54-v6/retry-audit.json). Run IDs: `t54-guidance6-{model}.gguf-t37-r{1,2,3}-recheck`; exact turn/attempt IDs remain with each answer.

## 2026-11-26 — T53 repeated T37/T39 quality evaluation completed

- Ran the [T53 protocol](tickets/T53.md) on TwIL-8B-Q8_0-verbose and Qwen3.8-27B-UD-IQ3_XXS with their D46 reasoning-off launches: three repeats of both policies, 36 arms and **888 saved answers**. T39 contributes 720 answers on the approved T38 recording at its original time/gold, split between configured and 512-token pressure evidence allowances. T37 contributes 168 English/Spanish answers against controlled warm-cache sources. Four startup counting-probe generations bring local dispatches to 892. No local answer was regenerated.
- **T37 freshness:** recheck scores TwIL 37/42 and Qwen 42/42, against 12/42 cached each. Both pass all 18 changed facts, twelve unchanged/non-fresh controls and six failed-refresh caveats. TwIL fails mixed-source handling, including an explicit denial of a supplied fresh source; Qwen distinguishes fresh and failed copies in all six cases. Qwen passes the measured Stage A gate; TwIL does not. Provider-date accuracy remains unqualified.
- **T39:** at the configured allowance no candidate is skipped and paired admissions match. Under pressure TwIL pass_over scores 71/90 versus stop 73/90 and fails improvement; Qwen scores 73/90 versus 69/90 and passes. A documented Bank Rate source/reference conflict affects two Qwen gains; excluding that question from both arms still leaves 70/87 versus 68/87. Original verdicts are preserved. Shared defaults remain off; the positive recommendation is limited to isolated Qwen trials.
- The existing D12 judge received normal public/synthetic question/reference/answer payloads. Of 888 primary verdicts, three were malformed; one identical-payload repair each resolved one, leaving two TwIL GDP answers unscored and 891 total judge attempts. Independently read all temporal answers and reviewed T39 failures, citations and paired disagreements. No prompt or application tuning during the evaluation.
- The completed audit reopens **192 synthetic databases**, preserves attempt/identity/budget/source/count invariants, and verifies unchanged configuration and all 77 application Python files. Native/server counts match without upgrading estimate labels. All **28 T37 fixture arms** validate; strict Python suite **2,017 passed**. The obsolete fixed source-clock override was corrected and all fixtures revalidated before any T37 generation; both driver hashes are retained. The launched local model endpoint is closed.
- Tavily remains the provider; `fresh_pages = "cached"`, `result_dates = "off"` and `evidence_fit = "stop"` remain unchanged. No personal store/library, new dependency, schema, production code or default change. Combined switches, MLX, live-source variability and date accuracy remain unverified. [Full review, measured costs and limitations](../evals/runs/2026-11-26-t53/review.md) · [All 36 run IDs and audit](../evals/runs/2026-11-26-t53/audit.json) · [Per-arm scores and pairs](../evals/runs/2026-11-26-t53/summary.json). Raw question/turn/attempt IDs and answers remain in the model directories.

## 2026-11-25 — T52: bounded PDF ingestion and fixed stale-source answers

- Added the [T52 brief](tickets/T52.md). Attachments and library indexing share a PDF reader with page/text, stream and parsing bounds. Overflow or parser warnings refuse the whole file. Format 3 invalidates older library indexes until explicit rebuilding; refused replacements remove old passages, and refused uploads preserve the pending file without dispatch.
- Real HTTP regressions exercise gzip 200 replacement, ETag/Last-Modified 304 and failed-refresh stale fallback. Two live Tavily requests verified the existing date option; a public-site fetch/cache/recheck sequence worked. Tavily, fresh-pages/date/pass-over defaults and the saved configuration remain unchanged.
- The initial local failed-refresh check exposed missing caveats in three of four answers. Added conditional, counted stale-web guidance and a refinement preventing invented refresh timestamps. The final four recheck answers plus eight initial/retry answers on TwIL and Qwen disclose the failure and uncertain currency, with no invented refresh time. Evaluation headers version the instruction and reject reuse of earlier-policy harness answers.
- Both local models passed a synthetic PDF answer and the existing T37/T39 diagnostics. The two counting probes matched per model without upgrading estimate labels. The approved T38 recording replayed all 30 questions without misses; 180 native-count admissions across three arms retained answer literals for all 22 answerable items and produced identical requests per model. These are evidence-presence/admission results, not factual accuracy or a pass-over benefit.
- Strict Python suite: **2,017 passed**, including **29 new regressions**. Scoped Ruff and whitespace checks passed. Live PDF tests passed on both bindings, as did the final stale/retry test module. Across all initial, revision and final checks: 49 local generative dispatches per model (98 total), including Verify counting; admission-only audits generated nothing. All launched model processes stopped.
- Results and limitations: [T52 review](../evals/runs/2026-11-25-t52/review.md). Core diagnostic ids: `t37-t39_f6f58134d8c448129c169a544a5ab711` (TwIL) and `t37-t39_19fd77ba9619471ba236517e58dcc696` (Qwen); final stale checks are in each model's `stale-final/`. No personal store/library or hosted model was used. Broader repeated judged quality validation, OCR/layout reconstruction and hard PDF process resource isolation remain outside this work.

## 2026-11-25 — Reviewed the backlog after T51c's local pass

- Reviewed STATUS, current decisions, the T51 results and ticket inventory. T51 is the latest numbered brief. Remaining work includes Continue's prose quality, broader two-model web/evidence evaluations, MLX operating-limit validation and unfinished optional stages. E16 and desktop packaging remain deferred.
- Confirmed that the shared PDF reader still iterates every page and retains all extracted text without a page or text ceiling. No implementation or setting changed. No tests or model rows were run for this backlog review; the last strict suite result remains 1,988 passing tests. No STATUS row moved.

## 2026-11-25 — T51c scoped each section and removed inferred authorization checks

- Section requests put the approved purpose in the system instruction and restate it after the full reference. Unrelated synthetic examples demonstrate one section's scope, and a resource's name or location supplies no inferred permission rule. Explicit checks remain allowed. Prior ordinary and corrected cutoffs reconstruct their original counted requests. Five new synthetic cases bring the document suite to 40; the strict full suite passed 1,988 tests. Scoped Ruff checks passed.
- TwIL-8B and Qwen 27B each passed 4/4 in the final frozen English/Spanish comparison, without retries. No later-step repetition, invented authorization check or first-person Spanish recurred. Ordinary chat passed 0/4 and 2/4 respectively. A failed first revision is retained: moving the purpose only into the system instruction scored 1/4 on TwIL and 4/4 on Qwen. [Answers, costs and limitations](../evals/runs/2026-11-25-t51c/section-scope.md)
- All 83 attempts across 32 synthetic conversations matched server input counts and respected the frozen ceilings. All four stores reopened with accepted bodies and reconstructed job fingerprints intact, clean integrity and foreign-key checks, and no notes, pins, web evidence or maintenance calls. All 40 final attempts stopped normally. Both document defaults remain zero. The local runs used the chat API; no browser or Step 0 rerun. [Final conversation and attempt IDs](../evals/runs/2026-11-25-t51c/section-scope.jsonl)

## 2026-11-25 — T51c repetition and voice follow-up remains partial

- Section prompts distinguish the full-document reference from the current paragraph, request each action with its details once, and use reader-directed procedural language unless narration was explicitly requested. Colon and pipe title labels now pause the job for explicit Retry. Existing cutoff requests remain reconstructible. Eight synthetic cases cover both voices, four inline-label forms and two previous request shapes. The document suite has 35 cases; the strict full suite passed 1,983 tests. Scoped Ruff checks passed.
- Six paired comparisons used the frozen English/Spanish tasks and both D46 GGUFs. The final score is 3/4 for each model. First-person Spanish did not recur. TwIL repeated later actions in one Intake paragraph; Qwen added an authorization check in one Entrada paragraph. Ordinary chat passed 0/4 and 2/4 respectively. The original factual threshold is met, but the requested repetition fix is not complete. [Scored answers and all development results](../evals/runs/2026-11-25-t51c/section-prose.md)
- All 246 attempts across 96 synthetic conversations matched server input counts and respected the frozen budgets. Reopening all twelve stores preserved accepted sections and request fingerprints, with clean integrity and foreign-key checks and no notes, pins, web evidence or maintenance calls. All 40 final attempts stopped normally. Both document defaults remain zero. The live path was the chat API; there was no new browser or Step 0 run. [Final conversation and attempt IDs](../evals/runs/2026-11-25-t51c/section-prose.jsonl)

## 2026-11-25 — T51c kept later results out of intake checks

- Section instructions keep later actions and results in their assigned sections and allow a current check when the brief explicitly requests it there. Synthetic cases cover both forms of intake through counting, dispatch and reopen. Continue also reconstructs the prior ordinary and heading-retry requests. The document suite passed 27 tests and the strict full suite passed 1,975.
- TwIL and Qwen each passed 4/4 in the frozen English/Spanish comparison, with no recurrence of the early catalog check. Qwen recovered one rejected heading on explicit retry. Ordinary chat passed 0/4 and 1/4 respectively. TwIL repeated some wording and Qwen used first-person phrasing once. [Scored answers and costs](../evals/runs/2026-11-25-t51c/premature-check.md)
- Reopened both synthetic stores and verified every accepted section and request fingerprint. All 41 counts matched server input, every dispatch respected the frozen ceilings, and no notes, pins, web evidence or maintenance calls were sent. Both document defaults resolve to zero. [All 16 conversations and attempt IDs](../evals/runs/2026-11-25-t51c/premature-check.jsonl)

## 2026-11-25 — T51c kept recording fields scoped and recovered heading retries

- Section requests put earlier prose before the original brief, ask for the supplied recording value and destination, and carry the named recipient into the final handoff. An explicit retry after an outline heading receives counted formatting feedback. The rejected draft stays visible. Continue verifies the original base for corrected retries and cutoffs from both earlier prompt versions.
- In the final paired comparison, both TwIL Spanish guides entered only SALA-4 in Libro Nube before opening and handed the key to the coordinator. TwIL scored 3/4 because one English guide added a catalog check. Qwen scored 4/4. Ordinary chat scored 0/4 and 1/4 respectively. All 125 counts across the three paired comparisons matched server input. Both example and local document allowances resolve to zero. [Scored answers, costs and row IDs](../evals/runs/2026-11-25-t51c/entries-and-retries.md)
- Qwen recovered five natural heading rejections in the two development comparisons. A controlled final-version job, `conv_4b691f868aee4d62bf6288634a22a259`, preserved a deliberately elicited three-heading draft and accepted a clean paragraph on explicit Retry. All five counts matched. Eight additional synthetic cases brought the document suite to 23, and the full strict Python suite passed 1,971 tests. [Controlled job and attempts](../evals/runs/2026-11-25-t51c/qwen-heading-challenge.jsonl)

## 2026-11-25 — T51c passed the two-model section-order and handoff comparison

- The final writing instruction repeats the approved purpose after earlier excerpts, marks later sections, and limits the final action to the requested outcome. Continue can reconstruct a previous-version cutoff with the same admitted excerpts and original request fingerprint. Five new synthetic regression cases cover the reordered outline, both meanings of closure, and matching or unrecognized old requests. The strict Python suite passed 1,963 tests.
- In the final paired run TwIL and Qwen each passed three of four jobs, including both languages. TwIL put logging before opening both times. Qwen ended at the requested key handoff both times. TwIL added a visitor-name entry once and Qwen lost one English job to duplicated headings. Ordinary chat passed 0/4 on TwIL and 2/4 on Qwen. Both the local and example bindings resolve the document allowance to zero.
- Reopened the four synthetic stores from the intermediate and final runs. All 77 dispatches matched server input counts and respected frozen ceilings. The local comparison used the chat API. [Scores and costs](../evals/runs/2026-11-25-t51c/section-order.md) · [Intermediate row IDs](../evals/runs/2026-11-25-t51c/purpose.jsonl) · [Final row IDs](../evals/runs/2026-11-25-t51c/section-order.jsonl)

## 2026-11-25 — Implemented T51c and ran both local document rows

- D60 records Angel's approval. Schema v26 adds document jobs and sections, a frozen dispatch ceiling and accepted answer references. The page supports editable outlines, bounded sequential section writing, explicit recovery and revision-specific document export. Both the example and local binding have a zero document allowance.
- The agent ran the English and Spanish paired comparison on both D46 GGUF launches, twice per language and model. The first row exposed a heading conflict on Qwen. The revised section instruction yielded eight complete jobs. Qwen passed 3/4 and TwIL 2/4. Both TwIL Spanish answers instructed opening before recording. All 79 dispatch counts across both rows matched reported input. [Raw row IDs, costs and scored answers](../evals/runs/2026-11-25-t51c/review.md).
- Strict Python suite 1,958 passed. Frontend 366 passed, production build passed. An isolated Chrome session exercised creation, review, section writing, Markdown and Word downloads, print targeting and reopen on a synthetic fixture. Live model runs used separate synthetic stores. T51c's two-model quality gate remains open.

## 2026-11-25 — Checked T51b on prose and code and proposed the first T51c build

- Four synthetic chats ran through the chat API on the two D46 row launches. In the [raw record](../evals/runs/2026-11-25-t51b-prose-code.json), Qwen prose is `conv_5f367e090d8546c4808d6f369268f549` and code is `conv_a41d05f2765344949fe120ff33681342`. TwIL prose is `conv_424cf9bb1d6a480e8465ef93a6d0be45` and code is `conv_0188e786ad8d4238afdb9e4eb8af499b`.
- Verified all four saved joins on reopen and all eight input counts. Both Python blocks parsed. Qwen completed the prose with formatting and length errors. TwIL emitted a reasoning delimiter, restarted the prose and cut off again. Each task ran once per model. See the [answer review](tickets/T51.md#t51b-follow-up-on-prose-and-code).
- The [T51c proposal](tickets/T51.md#t51c-proposal-for-approval) specifies the editable outline, section requests, proposed v26 schema, frozen job budget, recovery, deletion, exports, and an English/Spanish local acceptance row. D56 leaves approval of these choices to Angel. The current schema remains v25.
- The focused continuation, probe, answer-save, backup and store-export suites passed 82 tests. The local model process stopped. The change consists of the synthetic run record and documentation.

## 2026-11-25 — Shipped T51b and exercised Continue on both local models

- Angel approved the post-probe scope and v25 migration in D59. The chat action uses Form A on a qualified app-launched llama-server. Its default allowance is zero. The dispatch transaction checks the kept parent, latest turn, base and producing GGUF fingerprints, both frozen ceilings and sent note revisions. The store preserves the parent and checks on an unsuccessful continuation.
- The [browser report](tickets/T51.md#t51b-implementation-and-browser-results-2026-11-25) identifies four synthetic conversations in Chrome 158. TwIL-8B and Qwen 27B each completed the exact sequence through 300 on both their row and configured launches. Reload preserved all four joins. All eight admission counts matched processed plus cached input. The earlier 400-token Qwen case kept a clean second cutoff through 227.
- The strict Python suite passed 1,948 tests, including 32 T51b regressions. The frontend passed 362 tests and built successfully. The native prefix-count regression also passed live on each configured GGUF. Both loopback ports were released. The operator's store and config were outside the test. T51c remains an outline.

## 2026-11-25 — Prepared T51b's implementation scope and migration for approval

- The [post-probe proposal](tickets/T51.md#post-probe-implementation-proposal) specifies how Continue identifies a qualified app-launched llama-server, counts the full Form A request, checks the displayed parent at dispatch, and publishes the joined answer and its grounding checks.
- Rechecked the six saved November 25 records for TwIL-8B and Qwen 27B. All 34 dispatch counts equal processed plus cached input. All 14 Form A joins passed. Both config-launch follow-ups reproduce the sequence through 300 from the model's own cutoff.
- Rehearsed the four proposed columns on a populated temporary synthetic v24 store. An old turn received a zero limit, SQLite rejected a missing parent, and the valid link survived reopen with a clean foreign-key check. The existing probe and store-backup tests passed, 43 in total. The migration and chat action await approval under D56. No new measurement row.

## 2026-11-25 — Fixed the T51 Step 0 review findings and checked completion on both models

- Preview config now requires the revised Chrome driver's full checklist and zero case errors. Only the DNS prefetch check may be unobserved. The approved Chrome 158 record still loads. The wheel and the driver share the checklist.
- The continuation probe refuses inline credentials before launch, uses the Models panel's switch lock and checks all configured local runtimes. Its extra native counts use the adapter's authenticated requests. A capped final line must match the beginning of the next expected number. The provider test requires count equality on its live and fixture paths.
- On the configured reasoning-on launches, the [TwIL-8B record](../measurements/2026-11-25-continue-probe-TwIL-8B-Q8_0-verbose-config-2.json) and [Qwen 27B record](../measurements/2026-11-25-continue-probe-Qwen3.8-27B-UD-IQ3_XXS-config-2.json) each contain three synthetic dispatches. All counts matched. Form A finished each model's own cutoff with the exact requested sequence through 300. Form B omitted the newline at each join. Both probe servers stopped.
- The strict Python suite passed 1,916 tests, including 128 focused preview and probe tests. The frontend passed 360 tests and typechecking. The wheel included the checklist and the browser driver's syntax checked cleanly. No new browser run. Continue's controller and schema are pending approval, and T51c remains an outline.

## 2026-11-25 — Reviewed the T51 Step 0 records and implementation

- Compared the four saved continuation records with the current probe. Its hash matches all four. The admission count equals processed plus cached input in all 28 dispatches. All 12 Form A joins preserve the requested sequence. On both reasoning-off launches the six continuations of actual cut-offs hit the cap again. On both config launches the six completions to 300 began with the fixed prefix. Neither model has the cut-off-to-completion example required for T51b's exit.
- Checked both preview records. Chrome 158 held 17 checks on the revised design, with DNS prefetch unobserved. The local config names that record. The config validator also accepts unrelated records with no failed line, including the TwIL continuation row. The ticket header and STATUS still describe earlier states as current.
- The continuation probe stores raw launch arguments, omits binding authentication in its extra native calls and starts llama-server without the app's cross-runtime switch guard. Its join scorer accepts an impossible last digit when the continuation hits the cap. The live provider test skips its count-equality assertion. These are review findings. The saved counts and Form A texts above were checked independently.
- The strict Python suite passed all 1,889 tests with loopback access for the fixture servers. All 360 frontend tests passed and TypeScript checked cleanly. Review only. No live model or browser run, new measurement row, or implementation change.

## 2026-11-25 — T51b Step 0: form A passed on both row models and both launches

- Angel: "You run Step 0 for T51b" (D58). `tools/continue_probe.py` and `tests/test_continue_probe.py` were built by the Opus 5.5 subagent from a written spec, without a server; read and rerun here. Suite: `uv run pytest -q -p no:cacheprovider -W error`: 1889 passed (1867 before). No other file changed; no page source changed.
- **Runs:** one dry run on TwIL-8B (record in the scratchpad; the tool needed no change), then four recorded runs on llama-server b11669-620d2225c: TwIL-8B-Q8_0-verbose and Qwen3.8-27B-UD-IQ3_XXS, each on the row launch (`--reasoning off`) and on the launch in `config.local.toml` (reasoning on). Records: `measurements/2026-11-25-continue-probe-{TwIL-8B-Q8_0-verbose,Qwen3.8-27B-UD-IQ3_XXS}-{row,config}.json`, written by the tool, not edited. The tool started and stopped its own server each time; nothing is left running.
- **A first attempt at the four runs did nothing:** my shell loop passed an empty `--launch`, and the tool refused all four before starting anything.
- **Count:** the harness's count equalled the server's input total in all 28 dispatches, with the adapter unchanged.
- **Form A** (the server goes on from a final assistant message): works on this build with no extra field; every join clean, including from a partial that stopped inside a number; no reasoning on either launch.
- **Form B** (a user message asking to continue): clean only on TwIL-8B's row launch, where the partial ended on a line. Elsewhere the number was started again or the next line begun, and on the config launch it reasons again.
- **With reasoning on,** the 64-token cut-off left no answer text on either model; those two runs used the tool's fixed partial for the forms.
- **`/props`** gives the same generation settings on both launches, so it does not show the reasoning mode. The template's rendering does.
- **Not established:** more than one prompt, more than three repetitions, form A from a real cut-off on the config launch, a continuation of a continuation, anything about speed.
- [T51](tickets/T51.md) has the run under T51b; STATUS row and `measurements/README.md` updated. T51b's in-scope list and schema change are not approved; nothing of T51b is built.

## 2026-11-25 — T51 decision 7 settled for T51b; D58 recorded

- Angel: "You run Step 0 for T51b". Recorded as D58 in `docs/DECISIONS.md` and under decision 7 in [T51](tickets/T51.md): the agent runs the continuation probe on the two row models, on the row launch and on the launch in Angel's config. T51c's row is still open.
- **What the run needs:** `tools/continue_probe.py`, which the brief names and which did not exist. It is being built by the Opus 5.5 subagent from a written spec, without a server.
- **Read for the spec:** both row model files are on this Mac; llama-server is build 11669 (620d2225c), the rows' build; the launch in `config.local.toml` has reasoning on (`--reasoning-budget 4096`), so it differs from the row launch and decision 13 asks for both. That is four runs: two models, two launches.

## 2026-11-25 — T51a: the preview is on in Angel's config

- Angel: "Turn it on", answering "Should I name the Step 0 record in your config.local.toml to turn the preview on?". A `[preview]` section naming `measurements/2026-11-24-t51a-step0-chrome-158-2.json` by its full path was appended to `config.local.toml` (ignored by git; no other line changed). The file loads, with every other section as before.
- No repository file changed but the STATUS row and [T51](tickets/T51.md)'s header; no suite was run. Nothing was listening on the `serve` port, so it takes effect at the next start.
- The gate is the browser's brand, not its version (D57): any Google Chrome is offered the preview, and the record is from 158.0.8127.37.

## 2026-11-25 — T51a: the Preview panel

- Angel: "Build the panel". Built by the Opus 5.5 subagent from a written spec; reviewed, rerun and looked at here.
- **New:** `frontend/src/components/PreviewPanel.tsx`, `frontend/src/test/preview.test.tsx`. **Changed:** `Answer.tsx` (the Preview action and the panel under its block), `Log.tsx`, `api.ts` (`path.preview`, `path.previewCheck`), `types.ts`, `styles.css`, `api.py` (`GET` and `PATCH /api/settings` carry `preview.offered`), `tests/test_preview.py` (the settings key; block parity of the preview body with LF and CRLF).
- **Suites:** `uv run pytest -q -p no:cacheprovider -W error`: 1867 passed (1863 before). `npm run typecheck` clean; `npm test`: 360 passed (351 before). Bundle rebuilt: `index-hIqIwmaR.js`, `index-D6Oi4Xl0.css`.
- **Seen in Chrome 158** (scratch check, a window with a new empty profile; not a Step 0 record), on the real page from a scratch config naming the real record: the action on `html` blocks only; a frame with an empty `sandbox` on the right block's route; the framed page styled, with no script and no `link`; the removed line; Reload, Close and two panels; a stale view refused after a retry with no frame left; no policy violation.
- **Not verified:** the withheld message in a real browser; the panel in print; the panel's own frame under Step 0 (the record's frame was inserted by the tool).
- `tests/test_pins.py::test_pins_take_no_room_from_the_evidence_or_memory_allowances` failed once in the subagent's first full run and passed in two full runs since. Its error was not kept; it does not touch the preview.
- README gained the preview paragraph and how to turn it on. [T51](tickets/T51.md) has "Built 2026-11-25: the Preview panel". STATUS row updated. The preview is off until config names the record. Scratch server and Chrome are stopped.

## 2026-11-24 — T51a Step 0 on the revised design: held in Chrome 158

- Angel: "Run it". The agent ran `tools/preview_step0/run.py` in the installed Chrome 158.0.8127.37, in a window with a new empty profile.
- **Dry run first** (about 26 minutes, record in the scratchpad): the tool ran end to end; one fault, in the tool: a control that opens a new tab on purpose read its own page as hidden afterwards. The Opus 5.5 subagent changed `driver.mjs` to count that control's reading before the press. Suite after the change: 1863 passed.
- **Record:** `measurements/2026-11-24-t51a-step0-chrome-158-2.json` (sha256 `9c392e54…2626`), written by the tool with `--record`, not edited. No case errored. 17 lines held; the `dns-prefetch` lookup is "not seen", as the brief expects without a capture.
- **Held:** cleaned copies of 27 blocks reached nothing (no request, datagram or connection) over 75 windows; all 18 blocks expected to reach as written did; the page's check, in Chrome, passed 27 cleaned copies and refused 23 blocks as written; `DOMParser` on a block as written reached nothing; the frame stayed in place; the page was visible in 208 readings; the first run's lines held again.
- **Not established:** eighteen probes no case showed reaching anything; Tab then Enter reached four elements; loopback addresses only; one Chrome version in an empty profile; the Preview panel, which is not built.
- **Seen in a browser for the first time:** the `style` inside SVG block does send its request as written in Chrome 158.
- [T51](tickets/T51.md) has the run ("Step 0 again, run 2026-11-24"); STATUS row and `measurements/README.md` updated. The preview is still off: no config names the record. Everything the runs started is stopped.

## 2026-11-24 — T51a: the Step 0 tool is in the repository, not yet run

- Decision 17a (D57). `tools/preview_step0/` (`run.py`, `harness.py`, `observer.py`, `fixture.py`, `driver.mjs`, `README.md`) and `tests/test_preview_step0_tool.py`, ported by the Opus 5.5 subagent from the scratch files and extended for "Step 0 again". No other file changed.
- **Never run.** The subagent may not start a browser or a server, and a run here waits for Angel's instruction. Read here; the type-stripping of `previewCheck.ts` was checked to parse; the driver passes `node --check`.
- **Suite:** `uv run pytest -q -p no:cacheprovider -W error`: 1863 passed (1832 before; 31 are the tool's). No page source changed, so the page suite and the bundle are as in the entry below.
- **What it is:** one command; a dry run unless `--record`; the real routes and the real page's check; 27 fixture blocks, 24 of them written against the cleaner; 18 lines by fixed rules. Details and its four differences from the brief are in [T51](tickets/T51.md), "Built 2026-11-24: `tools/preview_step0/`".
- `measurements/README.md` names the command as where later records come from.
- **Not known until it runs:** whether it starts, whether Chrome sends the brand header on both requests, whether focus shows inside the frame, how long a run takes.

## 2026-11-24 — T51a: the cleaner, the two routes and the page's check, off

- After D57. Built by the Opus 5.5 subagent from a written spec; reviewed, fuzzed and rerun here. The preview is off and has no interface.
- **New:** `src/chat_harness/preview_allowed.json` (the one list, written here), `src/chat_harness/preview.py` (the cleaner), `frontend/src/previewCheck.ts` (the page's check, not yet called), `tests/test_preview.py`, `frontend/src/test/previewCheck.test.ts`, and 20 shared cases in `frontend/src/test/preview_clean.cases.json` (written here).
- **Changed:** `api.py` (the preview route and the check route; refusals `preview_off`, `preview_browser`, `preview_refused`, `no_such_block`; the page's policy gains `frame-src 'self'`), `config.py` (`[preview] step0_record`, absent by default; loading fails on a missing record or one with a failed line), `cli.py` (`serve` passes the setting), `config.example.toml` (a commented-out section).
- **Suites:** `uv run pytest -q -p no:cacheprovider -W error`: 1832 passed (1788 before). `npm run typecheck` clean; `npm test`: 351 passed (318 before). Bundle rebuilt; its file names did not change.
- **Checked here beyond the suites:** 60,000 random blocks through the cleaner: none changed when cleaned again, none held a tag off the list. Seven blocks written against it (an address behind character references, a `data:text/html` link, a style inside SVG, an unclosed attribute, control characters) came out with no address.
- **Not verified:** anything in a browser. The page's check ran with jsdom's parser only. The `Sec-CH-UA` reading has not met real Chrome traffic.
- **Differs from the brief:** a self-closed `style`, `textarea` or `title` is written closed; a malformed reference is written as text; the record's path must be full; `create_app` takes the setting as an argument. All in [T51](tickets/T51.md), "Built 2026-11-24: the cleaner…".
- **Not built:** the Preview panel, `tools/preview_step0/`. Step 0 has not run on the revised design.

## 2026-11-24 — T51a's revised design approved; D57 recorded

- Angel: "Approve them", answering "Approve the proposals for decisions 14–17 and 10 as written?". Recorded as D57 in `docs/DECISIONS.md`; [T51](tickets/T51.md) marks 10 and 14–17 approved and the STATUS row is updated.
- **Decided:** the preview draws a cleaned copy (14a); the frame is `sandbox` only, so the previewed page scrolls and can be used (15a); the page checks the cleaned copy with the browser's own parser before showing it (16a); Step 0's tool moves to `tools/preview_step0/` and the agent runs it on Angel's instruction each time, never in Angel's own profile (17a); the preview is offered to Chrome on a named Step 0 record, off with none, and Step 0 is rerun when Angel asks (10).
- **Still open:** decision 7, who runs Step 0 of T51b and T51c's row.
- The preview stays off until Step 0 holds on the revised design.

## 2026-11-24 — T51a brief revised: the preview draws a cleaned copy (proposed)

- Angel: "Revise the brief". Documentation only: [T51](tickets/T51.md) and its STATUS row. No repository code changed and no suite was run. The revision is proposed; nothing in it is approved or built.
- **The design:** the preview route serves a cleaned copy of the block, written by the cleaner from what it parsed: elements and attributes from one allowed list, text escaped, `style` kept only without a `<`, an address only as `data:image/…` on an image or `#…` on a link. The page asks a new check route for the cleaned text, parses it with `DOMParser` and shows the frame only if nothing is outside the list. The policy, the frame check and the refusals are unchanged.
- **Why a list of what is allowed:** three blocks get past the probe's scratch cleaner, checked in Python only: a `style` inside SVG whose content a browser reads as markup, an address in an unlisted attribute, and an SVG `animate` that sets `href`. A scratch prototype of the revised rule stopped all three. None was shown in a browser.
- **New decisions, all open:** 14 what the preview draws (proposed: the cleaned copy), 15 whether the person can use the previewed page (proposed: `sandbox` only, so it scrolls; `inert` guards pressed links only), 16 a second check in the page (proposed: yes), 17 Step 0's tool in `tools/preview_step0/` and who runs it (proposed: the agent, on instruction each time). A proposal for decision 10 rides on 17: offer the preview to Chrome on a named Step 0 record, and rerun on request.
- **"Step 0 again"** is written: the page must be visible and say so, the fixture gains the probe's elements and blocks written against each rule, every block's control must show the cleaner did the silencing, and the second check has its own control.
- **Proposed D57** is in the brief and not in `docs/DECISIONS.md`. D56 is unchanged.
- Scratch copy of the brief before this revision: `T51.before-cleaned-block.md` in the session's scratchpad.

## 2026-11-24 — T51a: a scratch probe of a fix

- Angel: "Probe a fix". A scratch check in Chrome 158.0.8127.37, same setup as Step 0, one observer port per element, the page kept visible (`--disable-backgrounding-occluded-windows`; `visibilityState` read as `visible` in each case). Not a Step 0 record; nothing written to `measurements/` but two lines in its README. No repository code changed and no suite was run.
- **Which element reached its port** from the sandboxed frame under both policies: `rel=prerender` sent a request (`Sec-Purpose: prefetch`); `rel=preconnect`, `iframe src` and an `iframe srcdoc` holding a preconnect hint each opened a connection with nothing sent. Twenty-seven other elements and CSS forms were silent.
- **A cleaned block** (scratch cleaner on Python's `html.parser`: no `link`, `base`, `script`, `iframe`, `object`, `embed`, `meta http-equiv`; an address kept only as `data:image/…` or `#…`) reached nothing on load, its style applied, and its links did nothing.
- **The frame, on links as written:** `inert` stopped a press and the keyboard, and the wheel no longer scrolled; `pointer-events: none` stopped a press but Tab then Enter still followed the link.
- **Two limits of the Step 0 record** written into [T51](tickets/T51.md) and `measurements/README.md`: its fixture had no `rel=prerender`, and it does not say whether the page was visible. A covered Chrome window is hidden and is not laid out; the first two probe runs hit that and their link cases gave nothing, which is how it was found. Their on-load results matched the third run's.
- **Not shown:** that the cleaner survives a block written to defeat it; other elements; named or TLS destinations; Safari, Firefox.
- T51 gains "Seen in a scratch probe" and says what in the brief changes if Angel takes this direction. Nothing is built. Scratch servers and the scratch Chrome are stopped.

## 2026-11-24 — T51a Step 0 in Chrome 158: two lines failed

- Angel: "Run it". The agent ran T51a's Step 0 in the installed Chrome (158.0.8127.37), in a window with a new scratch profile, driven over its debugging port. Record: `measurements/2026-11-24-t51a-step0-chrome-158.json`, written by the scratch driver and not edited (sha256 `f8d323dd…1dd6`). `measurements/README.md` gained a section for it and names the exception.
- **Setup:** the real app on a synthetic store behind a stand-in for llama-server; the proposed route and the page's `frame-src 'self'` added in the scratchpad only. No repository code changed. The driver inserted `<iframe sandbox>` into the harness page, since the panel is not built. The observer listened on loopback ports, one per mechanism.
- **Held:** direct navigation refused; the inline style applied; no script form ran (all five ran with no policy); opaque origin (`Sec-Fetch-Site: cross-site` from the frame, `same-origin` from the control); no request and no datagram reached a destination, each one seen in the control; top window stayed; no state-changing request reached the harness; `Origin: null` refused with 403; no download and no change when the frame was sent to another harness address.
- **Failed, connections with nothing sent:** from the preview Chrome opened TCP connections to hosts the markup names: on load, one to the `preconnect` hint's port and one to the subresources' port; on a pressed link, two (same frame), one (`target=_blank`), one (`target=_top`). No request was sent on any. None on hover.
- **Failed, the frame stays in place:** a pressed link replaced the preview with Chrome's error page (another host; the app), an API route's JSON (the conversation list), or the route's refusal (another preview).
- **Not seen:** the `dns-prefetch` lookup; destinations by name or over TLS; Safari, Firefox; Angel's profile and extensions.
- **Also found:** Angel's open Chrome reported 154.0.8037.58 while the app on disk was 158.0.8127.37. The run used 158.
- Two dry runs to the scratchpad came first. The first read the frame's origin from a field that only repeats the URL, and its top-level control presses did not land after the control began three downloads; both were faults of the check and were fixed before the recorded run. Both dry runs showed the same two failures.
- [T51](tickets/T51.md) has the run and three ways forward for Angel (accept the egress, change the design and rerun, or leave the preview out). STATUS row updated. The preview is not built. Scratch servers and the scratch Chrome are stopped. No suite was run: no repository code changed.

## 2026-11-24 — T51 decision 10: Angel reads the harness in Chrome

- Angel: "Chrome", answering "Which browser do you read the harness in?". Recorded under decision 10 in [T51](tickets/T51.md) and in the STATUS row. Documentation only; no code changed and no suite was run.
- The Chrome installed on this Mac is 158.0.8127.37, read from the app bundle.
- **Decision 10 is still open:** who runs T51a's Step 0, what a version is, where passed versions are listed and where the Step 0 record is kept, and whether a per-version gate stays now that no script runs. The brief now names a third way to run the checks: the agent driving the installed Chrome in a scratch profile over its debugging port, as it did for the single-answer PDF (that run was headless; a Step 0 run would open a window). Not chosen.
- Step 0 has not been run. The preview is not built.

## 2026-11-24 — T51a: Angel opened the PDF

- Angel: "PDF is fine", answering "Does the PDF open and show only that one answer?", for the single-answer PDF made from a synthetic answer. Recorded in [T51](tickets/T51.md) ("Built 2026-11-24") and the STATUS row. Documentation only; no code changed and no suite was run.
- With the Word file opened in Pages (entry below), the exit lines for T51a's three built pieces hold. T51a is not done: the preview waits on decision 10 and its Step 0.
- **Not checked:** Word, LibreOffice, Safari, Firefox, and the print dialog itself. The four build choices are not yet confirmed. Decisions 7 and 10 are open.

## 2026-11-24 — T51a: the Word file opens in Pages

- Angel: "the world file open in pages", after being sent the Word file the page saved from a synthetic answer. Recorded in [T51](tickets/T51.md) ("Not known" and "Built 2026-11-24") and the STATUS row.
- The `UNVERIFIED:` note in `frontend/src/docx.ts` now names Word and LibreOffice only. A comment, so no behaviour changed; the bundle was rebuilt because its digest covers that file.
- **Still owed:** Angel's opening of a saved PDF. **Not checked:** Word, LibreOffice, Safari, Firefox. The four build choices are not yet confirmed.

## 2026-11-24 — T51a: block parsing, save, the cut-off notice

- Angel: "Start it", for the three pieces of T51a that wait on neither decision 10 nor Step 0. Built by the Opus 5.5 subagent from a written spec; reviewed, rerun and checked here. The preview is not built.
- **Block parsing:** the page reads CRLF as a line ending, so a CRLF answer's fences close where Python closes them. New `src/chat_harness/blocks.py` (`fenced_blocks`) follows the same rule; nothing calls it yet. Both are held to `frontend/src/test/code_blocks.cases.json`, 21 cases written here. `grounding.code_blocks` is unchanged.
- **Save:** `GET /api/turns/{turn}/answers/{answer}/export` returns the kept answer's stored text byte for byte, and answers 409 `answer_replaced` for an answer no longer kept. The page has Save under a stored answer (Markdown, PDF as a print of that answer alone, Word from `frontend/src/docx.ts` with its own zip writer) and on each code block.
- **Cut-off notice:** the turn view gains `answer_finish_reason` and `max_output_tokens`; the page shows "Stopped at the output limit (configured limit: N tokens)". Seven UI fixtures got the two keys by hand.
- **Suites:** `uv run pytest -q -p no:cacheprovider -W error`: 1788 passed (1740 before). `npm run typecheck` clean; `npm test`: 318 passed (263 before). Bundle rebuilt: `index-B_W4Qb66.js`, `index-poXU4Utk.css`.
- **Seen in a browser** against a scratch stand-in server and store (the app's pane, Chromium 156): a CRLF answer drew its two blocks and table; the notice showed; the saved Markdown kept its CRLF; block files held LF bodies; no policy violation was reported. After a retry replaced the answer, the stale view's Markdown save was refused and saved nothing, and its Word and block files held the answer it showed.
- **Files and PDF** (Chrome 158, headless, driven over its debugging port into the scratchpad): the three files were saved through the page's own actions. The Word file passed Python's `zipfile` test and macOS `textutil` read all of it. The single-answer PDF held the second answer's marker and none of the other three; the whole-conversation print held all four. `window.print` was replaced for this, so the print dialog was not driven.
- **Not verified:** the Word file in Word, Pages or LibreOffice, and Angel's own opening of a PDF (both owed by the exit condition); Safari and Firefox.
- **Choices to confirm:** US Letter for the Word page; the PDF keeps flag labels and the Word file has none; neither file says the answer was cut off; a saved `.html` block runs its scripts when opened in a browser.
- README gained a paragraph on Save. STATUS row updated. Scratch servers stopped; no measurement row.

## 2026-11-23 — T51 approved in part; D56 recorded

- Angel: "Approve them", answering "Approve the proposals for decisions 1–6, 9 and 13 as written?". Documentation only: [T51](tickets/T51.md), `docs/DECISIONS.md` and the STATUS row. No code changed and no suite was run.
- **Made:** 1 (preview in a frame in the page), 2 (no network), 3 (`html` blocks only), 4 (Word written by the page, no dependency), 5 (Continue off by default, counted under both frozen ceilings), 6 (T51c's direction only), 9 (qualification as config entries), 13 (Step 0 probes the row launch and the launch in Angel's config). With 8, 11 and 12 from earlier in the day, eleven of thirteen.
- **D56 recorded** for what is decided. It names as not decided: who runs Step 0 of T51b and T51c's row (decision 7), and which browsers the preview supports, what a version is and whether a per-version gate stays with scripts off (decision 10).
- **Not approved by this:** T51b's schema change. It comes with T51b's in-scope list after its Step 0.
- **What waits on what:** the preview waits on decision 10 and T51a's Step 0. T51b waits on decision 7 and its Step 0. T51a's save actions, block parsing and cut-off notice depend on neither. Nothing is built.

## 2026-11-23 — T51 decision 12: scripts off

- Angel: "Scripts off". Documentation only: [T51](tickets/T51.md) and its STATUS row. No code changed and no suite was run.
- **Revised to match, each line marked "decision 12a":** the preview policy is `sandbox` with no allowance and `script-src 'none'`; the frame is `<iframe sandbox>`; Step 0's separate WebRTC check and the WebRTC exit line are replaced by "no script runs", with a positive control; D56's first proposed bullet says the HTML is drawn and its scripts do not run; "Not in T51a" names running a page's scripts.
- **Scratch observation, not a Step 0 record:** under that policy an inline script, an `onerror` handler, an SVG `onload` handler and a script inside inline SVG did not run, the style applied, and 0 packets reached the listener. Served with no policy, all four ran and 40 packets arrived. Chromium 156.0.8078.100 in the Claude app's browser pane, top-level document; the frame was not seen. A clicked `javascript:` link did nothing under the policy; its control was not clicked.
- T51: decisions 8, 11 and 12 made, ten open. D56 not recorded. Not approved. Nothing is built. The scratch server is stopped and its launch file removed.

## 2026-11-23 — T51: five points added after the second review

- Angel: "Add them". Documentation only: [T51](tickets/T51.md) and its STATUS row. No code changed and no test was run. Each addition is marked "Added after the second review"; the reviewed text is otherwise unchanged.
- **Decision 12, scripts in a preview:** scripts off (proposed), scripts on with the WebRTC egress accepted, or the brief as it stood. D56's first bullet and T51a's WebRTC exit line depend on it.
- **Decision 13, which launch T51b's Step 0 qualifies:** the row launch and the launch in Angel's config (proposed), or the row launch only.
- **Decision 10 gained four open items:** who can run the frame checks (the app's pane refuses frames), which browser comes first, what a version is, and where passed versions are listed and what an update does.
- **Also added:** the scratch observation and what was read on the web, each labelled; the observer to name on each egress line; resource hints in the Step 0 fixture; that ordinary retry keeps the latest-turn gap and no ticket schedules its fix.
- T51 now has thirteen decisions: 8 and 11 made, eleven open. Not approved. Nothing is built.

## 2026-11-23 — T51 after the second review: checked, one scratch observation

- Angel: "t51 is revised, check it first". The brief was read against the store, the retry path and the launch code. T51 was not edited. No code changed and no suite was run.
- **Holds:** an attempt stores the model's file name, build and template hash only (`ModelOnRecord`), while `ModelIdentity` already carries path, size and modification time. `record_dispatch` checks the ceiling, deletion and another answer in flight, and has no latest-turn check. The reviewer's two-controller case was not rerun here.
- **Scratch observation, not a Step 0 record:** a page served with the brief's candidate preview headers ran its script with origin `null` and sent STUN binding requests to a loopback UDP listener (18 datagrams), as the control page without a policy did (10). Chromium 156.0.8078.100 in the Claude app's browser pane, as a top-level document. The pane refused the frame itself (`net::ERR_BLOCKED_BY_CLIENT`), so the framed case was not seen.
- **Open, reported to Angel:** the candidate policy does not stop WebRTC, so T51a's zero-packet line is unlikely to pass with scripts allowed; the app's pane cannot run the frame checks; what "browser version" means and who requalifies after an update; Step 0 probes the row launch (`--reasoning off`) while the app's own launch in the example config has no reasoning flag; the retry timing gap stays in ordinary retry and is not in the problem ledger.
- The scratch server is stopped and its launch file removed. No measurement row.

## 2026-11-23 — Revised T51 after the second review

- [T51a](tickets/T51.md#exit-condition-t51a) now requires a tested browser version for active preview and a separate WebRTC packet observation with a positive control.
- [T51b](tickets/T51.md#exit-condition-t51b) adds synthetic cases for packed messages across continuations and reopen, effective launch settings, a newer turn arriving before dispatch, and a model switch after the kept answer. Angel selected llama-server first and requires numerical equality with the server's input total.
- Documentation only. Tests run: 0. Both Step 0 checks are pending. No measurement rows. D56 remains proposed and T51c remains an outline.

## 2026-11-23 — Reviewed the additions to T51

- Checked decisions 8–11 and the proposed continuation request against the store, retry controller, model identity and row qualification code. The draft still needs a persisted comparison for the original packed messages across a chain, a launch-specific qualification, a rule for model switches, and an atomic check that the target is still the last turn. The preview decision leaves active HTML available on untested browsers.
- Eight existing fixture tests passed. Two controllers on a temporary synthetic store demonstrated the timing gap in the existing retry path. A retry prepared on turn 1 dispatched after turn 2 had completed. T51 remains a draft. Neither Step 0 ran and no measurement row was created.

## 2026-11-23 — T51: the revision checked, open points added

- Angel: "t51 is revised. check it first", then "Add them". Documentation only; no code changed and no test was run.
- **Checked and holds:** the CRLF finding reproduces (an answer with two HTML fences and CRLF gives two blocks from `grounding.code_blocks` and one from `markdown.ts`), and the invented-link finding agrees with `grounding.unsent_links`, which compares an answer with what the attempt sent.
- **Added to [T51](tickets/T51.md), each marked "added":**
  - Decision 5's consequence: at `max_attempts_per_turn = 2` a turn can be continued once, and not at all after a retry.
  - Decision 8: which runtimes get Continue (llama-server only proposed; it would be absent on Inkling and MLX).
  - Decision 9: how a binding carries its Continue qualification (config entries proposed; the app does not read `measurements/`).
  - Decision 10: which browsers the preview supports, and the candidate frame check (`Sec-Fetch-Dest: iframe`, `Sec-Fetch-Site: same-origin`).
  - Decision 11: whether a form must match the server's count exactly (proposed for the first build) or only not undercount.
  - T51b scope 6: Continue on the last turn only, packed as a retry is, refused if the request before the tail changed. A retry reads memory, examples and pinned notes again (`controller._pack`).
  - Smaller: a Step 0 line for the frame going to another harness address, how the PDF text check is done, and that the CRLF rule changes how stored answers with CRLF are drawn.
- STATUS row updated: eleven decisions, not approved. The version as revised by the review is unchanged apart from these additions.

## 2026-11-23 — Revised T51 acceptance criteria after review

- [T51a](tickets/T51.md#exit-condition-t51a) now covers frame-only preview, independent browser and API checks, exact block contents on LF and CRLF input, answer-version selection after a retry, and the contents of a single-answer PDF.
- [T51b](tickets/T51.md#exit-condition-t51b) now covers both frozen ceilings, competing requests, stale parents, preservation of grounding warnings across a join, and counting for the actual continuation form on each row model. T51c's job-wide budget remains an open outline question. D56 awaits approval.
- Documentation revision. Tests run: 0. Both Step 0 checks are pending. No evaluation or measurement rows.

## 2026-11-23 — Reviewed the T51 draft

- Reviewed the preview boundary, single-answer exports, continuation admission, answer versioning and grounding. The draft still awaits approval. Browser isolation and live model continuation remain open.
- Two synthetic checks found that a CRLF response containing two HTML fences yielded two Python blocks and one frontend block, and that an invented link lost its warning when the assistant prefix became part of the continuation request. Twenty existing grounding and code-block tests passed. No evaluation or measurement row.

## 2026-11-23 — T51 drafted: a preview, a file, a longer piece

- Angel asked for rendering model-written code, creating documents (md, pdf, word), and noted that long jobs would have to be made part by part; then "Write the brief". `docs/tickets/T51.md`, three parts. No code changed and no test was run.
- **What the reading found:** the first limit is the output cap (`execution.max_output_tokens`, 2,048 in the example), not the context. A cut-off answer is stored as an answer and the thread does not say so. The page's policy allows no frame. The API has no login, so model-written code must not run on the page's origin.
- **T51a:** a preview of an `html` block served from its own sandboxed route, saving an answer as Markdown, PDF or Word, and a line on a cut-off answer. Its Step 0 checks the sandbox in a browser before any interface.
- **T51b:** Continue for a cut-off answer, off unless a continuation ceiling is set; each continuation is a counted dispatch. Its Step 0 probes llama-server on the row models for the request form.
- **T51c:** a document job run by the controller, in outline. Its in-scope list comes back after T51a and T51b have records.
- Not approved: seven decisions are Angel's; D56 is proposed in the brief, not recorded. STATUS row added.

## 2026-11-23 — Focus reading fills the window again

- Angel: "Fix it". Built by the Opus 5.5 subagent, reviewed here. CSS only: three rules in `frontend/src/styles.css`, after the narrow-window blocks.
- **The defect:** focus reading (`Z`) showed an empty page. With the sidebar and inspector hidden, `main` was the only grid item and was placed in the first track, which is 0 wide. At 1100px and below the narrow-window rules gave it the rail's track, or an `auto` row it could not scroll in. With panels open at 1100px and below, the panels' blurred scrim also stayed over the page.
- **The fix:** in focus reading the app is one full-height row with `main` in the middle track, and the scrim is hidden. Nothing is set on `main` outside focus reading.
- Checks: `npm run typecheck` clean; `npm test` 263 passed. Bundle rebuilt (`index-DePcYisw.js`, `index-CdMjf-t7.css`); `uv run pytest -q -p no:cacheprovider -W error`: 1740 passed.
- Looked at in a browser against the scratch stand-in at 1500px, 1000px and 700px: the thread fills the window and scrolls, the composer and the Exit pill are in place, and leaving focus reading gives back the layout measured before it, at each width. With panels open at 1000px the page is readable and the panels and scrim return on leaving.
- Not looked at: the rail collapsed, and print.

## 2026-11-23 — Thread reading rhythm: a question slip, a stronger turn line, a plain sources row

- Angel: the chat area "may need improvement in the way it separates both messages and cleanliness for reading", "not too far from the current design". Designed here, built by an Opus 5.5 subagent, reviewed here. Presentational only: `frontend/src/styles.css` and `frontend/src/components/Log.tsx`. Every line a turn showed is still shown, with the same text.
- **The question is a slip:** `.msg.user` has a soft fill, a hairline border and its own width, so each question can be found by shape. The answer stays open serif text.
- **The line that opens a turn is the strongest one:** the dateline's rule no longer fades out, turns stand 56px apart (44px before), and the rule above the footer is gone. Before, the strongest line in a turn was the one above its footer.
- **The sources row lost its box:** the kicker and the chips stay; one fewer bordered block between question and answer.
- **One footer for stored and live turns:** seals on the first line, the turn line and the actions on the next, provenance below. `LiveTurn` now uses `StoredTurn`'s structure (`.foot-row`, which had no style rule, is gone); `StoredTurn`'s markup is unchanged.
- Checks: `npm run typecheck` clean; `npm test` 263 passed (the subagent saw one failure in its first run and did not capture which test; no later run here or there failed). Bundle rebuilt (`index-DyWnTCWT.js`, `index-CYwhsAKN.css`). `uv run pytest -q -p no:cacheprovider -W error`: 1740 passed.
- Looked at in a browser against a scratch stand-in (not a model) with a synthetic local library, on a six-turn conversation: dark and light, 1500px with margin notes, panels open, 700px, and a turn held open while it waited for its first text.
- Not looked at: print, Proof view, the Copyedit and Brass editions.
- **Found here, fixed in the entry above:** focus reading (`Z`) showed an empty page. `.app[data-zen="on"]` hides the sidebar, so `main` was placed in the first grid column, which is 0 wide.

## 2026-11-23 — Native counting for packed Inkling (T50)

- Inkling admission uses lamq’s rendered chat prompt and native token IDs. A matching verification qualifies the current managed load. The adapter demotes a contradictory count and preserves byte estimation for older servers without the utilities.
- The public Verify counting route matched **27/27** and **40/40** on the local 8.9 GB Inkling pack, with zero reported reuse on each probe. A separate synthetic chat returned `HARBOR` and matched **20/20** admitted and reported input tokens. Verification `verify_d3da30cd0a8144fca187f55c4bb92371` and attempt `att_68fe90c743604893a1d7883d480796ff` belong to the synthetic store. [Ticket and repeat command](tickets/T50.md)
- The managed fixtures cover exact admission, reloading, partial failures and demotion. The live runner attached to the existing model. All 1,740 Python tests and 263 frontend tests passed, along with TypeScript and the production build. No evaluation or measurement row.

## 2026-11-23 — Five-dimension UI/UX editorial polish on the React workbench

- Applied five UI/UX improvements to `frontend/src/` while keeping all API contracts, offset-preserving Markdown/citation spans, CSP policy (`default-src 'none'`), and zero-dependency self-hosted assets intact:
  1. Spatial layout: subtle sheet-on-desk framing, Tufte floating marginalia sidenotes beside sourced turns on wide viewports when Panels is closed, draggable inspector split-resize handle (persisted per browser), Zen focus mode (`Z`), bottom Status Floor colophon, and `@media print` dossier rules.
  2. Epistemic craft: ruled turn datelines, clickable Evidence Ribbon above sourced answers, live SVG curved citation threading (`CitationThread.tsx`), Colophon Seal turn footer with origin dots, interactive Live Margin phase tooltips, and a running-head Active Pins pill/popover backed by `GET /api/memory/pins`.
  3. Drafting Dock composer: 2px top-edge living hairline context gauge (solid exact vs. dashed estimate) and compacted single-row controls with ambient state moved to the bottom Status Floor.
  4. Typography & identity: monograph broadsheet Frontispiece, Booktabs Markdown tables, project-family outer framing on conversation `Sigil` marks, and Press Ink Editions (`Cobalt`, `Copyedit` vermilion, `Studio Brass`) alongside `System`/`Paper`/`Night` themes.
  5. Local latency & reading flow: animated hairline sweep in `ResearchLedger` while live (real observed stages only, no fake percentages), ink-settle reveal during streaming (honoring `prefers-reduced-motion`), and `[`/`]` spotlight sentence stepping synced with source highlighting.
- Verified live in headless Chrome against a synthetic store across Frontispiece, open/closed Panels, Tufte marginalia, SVG citation threading, and Press Editions.
- 1,726 Python tests and 262 frontend tests passed. TypeScript and the production build (`src/chat_harness/web/app`) passed. No backend, schema, model payload, evaluation, or measurement rows changed.

## 2026-11-23 — Loaded packed Inkling with lamq serve (T49)

- Enabled the optional local launcher in the workspace's private configuration and installed the publisher's pinned LookAtMyQuant 0.3.0 as a separate executable. The Models panel discovers complete Inkling packs and switches the existing conversation to the ready binding. The launcher and chat check the absolute model ID and enforced context. Admission uses a byte estimate.
- Live browser test in synthetic conversation `conv_29702cfc4dc94b44a25a0a0a9d5686cd`. TwIL returned `RIVER`, Inkling returned `HARBOR`, and TwIL returned `CEDAR` after switching back. Each had one completed attempt on the expected runtime. The opt-in API regression repeated the round trip in a second synthetic store. Both runs stopped their child servers. [Ticket and saved turn IDs](tickets/T49.md#implementation-and-live-check)
- 1,726 Python tests and 258 frontend tests passed. TypeScript and the production build passed. No evaluation or measurement row.

## 2026-11-23 — Explained packed model downloads in the Models panel (T47c)

- Reproduced the silent omission of the Inkling 8.9 GB LookAtMyQuant download in the configured LM Studio folder. The installed mlx-lm 0.32.2 loader rejected its packed NPZ weights. Discovery now names the affected folder and the weight layout the managed server requires.
- Verified the panel API on the actual directory using a synthetic store. It reported Inkling and continued to offer the three standard MLX folders. Synthetic regressions cover rescanning, the panel explanation and refusal to displace an active GGUF.
- 1,715 Python tests and 257 frontend tests passed. TypeScript and the production build passed. No generation, evaluation or measurement rows. [Ticket](tickets/T47.md#packed-lm-studio-download-2026-11-23)

## 2026-11-22 — Loaded GGUF and MLX from the Models panel (T47c)

- Added the opt-in `[mlx_models]` launcher and enabled it in the workspace's private config. **Runtime → Models** now discovers installed MLX folders, confirms a runtime switch and selects the ready binding. The launchers share the local pool, check ownership before stopping a child and keep separate logs. The MLX binding's 4,096-token working limit is a configured policy.
- Live browser check in one synthetic conversation on this Mac. TwIL-8B GGUF returned `RIVER`, Ornith 9B MLX returned `HARBOR`, and the original TwIL returned `CEDAR`. Each persisted attempt identified the selected model and runtime. The [ticket](tickets/T47.md#t47c-implementation-and-live-check-2026-11-22) records the three turn IDs. The other two installed MLX folders appeared in the panel.
- 1,714 Python tests and 256 frontend tests passed. TypeScript and the production bundle built. The opt-in switch-and-chat regression also passed against the real servers in a second synthetic store. No evaluation or measurement row.

## 2026-11-22 — Fixed the ten MLX and attachment review findings (T48)

- MLX admission counts full, unpadded input. Verification checks each probe's answering folder, build and cache breakdown, and a content fingerprint identifies the tokenizer files. Retry checks the resolved folder and current capacity before it spends an attempt.
- Superseded uploads cannot publish late results. Cleanup of a failed upload checks ownership and whether the conversation was used in the same transaction as deletion. Runtime provenance travels with the stored records, and deletion identifies an uncleared MLX prompt cache. Schema v24 preserves existing history. Older MLX verification records require a fresh check.
- 1,704 Python tests and 254 frontend tests passed. TypeScript and the production bundle built. With a synthetic tokenizer that saved a 128-token limit, the harness and the installed Transformers tokenizer both counted 7 and 5,006 tokens on the short and long inputs.
- Live on Ornith-1.5-9B-uncensored-MLX-8bit with thinking off and a temporary synthetic store. Both probes matched at 28 and 48 input tokens. A whole 19-passage attachment produced 2,391 admitted and server-reported tokens, 0 reused, and the correct cited answer. The temporary server stopped. No evaluation or measurement row. [Ticket](tickets/T48.md)

## 2026-11-22 — Reviewed MLX counting, runtime changes and shared chat paths
- [Review and proposed regressions](mlx-codebase-review-2026-11-22.md).
  Three P1s reproduced on fixtures: a late file refusal can delete a chat
  that has been used, saved tokenizer truncation can admit an oversized
  prompt as exact, and an MLX retry can dispatch past the replacement
  binding's capacity. Seven P2s cover identity, upload ordering and
  runtime or cache reporting.
- Python: 1,683 passed. Frontend: 250 passed; type checking passed.
  Additional scratch probes used synthetic data, including two component
  checks and an offline comparison with the installed Transformers tokenizer.
  No live model calls or measurement rows. Review only.

## 2026-11-22 — Timed 512 → 256 → 512 on fresh and cached synthetic chat turns
- Ran TwIL-8B and Qwen-27B on the M4 Pro, six matched evidence prompt
  pairs per block. The server confirmed each microbatch size, zero
  prompt reuse on every fresh turn and prefix reuse on every follow-up.
- Neither model cleared the predeclared comparison rule. The smallest
  27B cached-follow-up median was at 256 (0.873 s), 20 ms ahead of the
  faster control, with 39 ms between controls. Defaults stayed unchanged.
- [Run report and records](../evals/runs/2026-11-22-ubatch-visible/report.md).
  Run ID `2026-11-22-ubatch-visible`. 72 measured turns, 12 excluded
  warm-ups. An interrupted setup warm-up is recorded separately.
  Automated tests run: 0.

## 2026-11-22 — A llama-server binding named in config drops "(exact)" after a contradiction
- Angel: "Fix it". Built by the Opus 5.5 subagent, reviewed here. Read
  in the code while fixing the detecting binding's note; not seen on a
  server.
- **What changed:** a binding with its model in config and
  `input_counting = "exact"` kept the note "input counting:
  llama_server_tokenize (exact)" after an answer contradicted a count.
  From the next turn it now reads "(estimate, contradicted this
  session)". Without a contradiction the note is unchanged, and a
  configured estimate that undercounted keeps "(estimate)".
- **What did not:** the requests made (none added), what the model is
  sent, every count and label. `providers/llama_server.py` and
  `controller.py`.
- Tests: two added in `tests/test_detect.py`. `uv run pytest -q -p
  no:cacheprovider -W error`: 1683 passed (1681 before). 6 of 6
  changes broken on purpose fail a test.
- Checked in a browser against the scratch stand-in: after a
  contradicted turn and a page reload, the next turn's notice read
  "(estimate, contradicted this session)". Not run on a real
  llama-server.
- Known: `/api/bindings` `notes` for such a binding catches up at the
  next turn; the page does not show that field. Detail:
  `docs/tickets/T47.md`, "T47b live check".

## 2026-11-22 — A detecting llama-server binding's counting note follows its label
- Angel: "Fix it". Built by the Opus 5.5 subagent, reviewed here. The
  defect was read in the code while fixing the MLX one; it was not seen
  on a server.
- **What changed:** with `model.detect = true`, the "input counting:
  llama_server_tokenize (…)" line in the turn's notices and in
  `/api/bindings` now says the current label and basis after Verify
  counting, after a contradiction, and after another process stored a
  pass. Before, it kept what the first read wrote ("estimate, not
  verified", or "exact" after a contradiction).
- **What did not:** every other note line, the requests made before a
  turn (`/props` only), what the model is sent, and every count and
  label. `providers/llama_server.py` and `controller.py`.
- Tests: six added in `tests/test_detect.py`, one removed from
  `tests/test_mlx_server.py` (it pinned the stale behaviour). `uv run
  pytest -q -p no:cacheprovider -W error`: 1681 passed (1676 before).
  7 of 7 changes broken on purpose fail a test.
- Checked in a browser against a scratch stand-in built on the suite's
  synthetic llama-server: the notice read "exact, verified 2026-11-22"
  after a pass. Not run on a real llama-server.
- Left alone: a binding that names its model in config and is
  configured exact keeps its "(exact)" note after a contradiction
  (read in the code; a new test pins its notes as unchanged). Detail:
  `docs/tickets/T47.md`, "T47b live check".

## 2026-11-22 — T47b: the two wording defects from the live check fixed
- Angel: "Fix both". Built by the Opus 5.5 subagent, reviewed here.
  MLX only: `providers/mlx_server.py` and the MLX branches of
  `controller.py`. No page code changed; the bundle is the same.
- **The startup note follows the count's label.** After Verify
  counting, after the first answer makes the server's version known,
  and after a contradiction, the "input counting" note in the turn's
  notices and in `/api/bindings` says what the header says.
- **A `/health` 503 has its own refusal:** the server is running but
  can no longer generate; stop it and start it again, with the start
  command. Other failures keep "Start it first".
- Tests: six added and one edited in `tests/test_mlx_server.py` (68).
  `uv run pytest -q -p no:cacheprovider -W error`: 1676 passed (1670
  before). 6 of 7 changes broken on purpose fail a test; the other
  changes nothing that can be seen.
- Checked in a browser against the scratch stand-in (not MLX): the
  notice read "exact, verified 2026-11-22" after a pass, and a 503 gave
  the new refusal. Not looked at again on a real server.
- Left alone: a detecting llama-server binding's note goes stale the
  same way after Verify counting (read in the code; a new test pins
  today's behaviour). Detail: `docs/tickets/T47.md`, "T47b live check".

## 2026-11-22 — T47b live check: Verify counting passes on all three MLX folders
- Angel: "Run it". The agent's run, on mlx-lm 0.32.2, one folder at a
  time on `127.0.0.1:8081`, with scratch stores and configs. Every
  server was stopped afterwards; nothing under `evals/` or
  `measurements/` changed. No code changed: Python still 1670 passed.
- **Verify counting passed** on Ornith 9B, Huihui 9B and Qwen 27B, with
  thinking off and with the template's default: six records, both
  numbers reported for each probe (`verify-counting`, and the page's
  button once). The two live-capable tests passed on each folder.
- **Counts were exact after a pass.** Eight turns through the page on
  the three folders, with history, Spanish, code and an emoji: each
  admitted count equalled the input the server reported (22 to 274
  tokens). In a new process the first turn was labeled estimate and
  the next exact, as designed.
- **A mismatch was reported.** A server started with
  `--chat-template-args '{"enable_thinking":false}'` and a binding
  with no arguments: 26 against 28, counts stay estimate. A binding
  that sets the argument, either way, matched.
- **Long prompts, sent to the server directly:** the built counter
  equalled the server on a 9B at 1,134 to 5,624 tokens (4 of 4), and
  on the 27B at 1,136 and 1,172.
- **The 27B server ran out of GPU memory twice** (default flags): at
  5,624 input tokens on a fresh server, and at 1,136 on one that had
  answered ten requests. Generation stops for good, `/health` answers
  503, the process stays, and the harness refuses the next message
  without sending it.
- **Found, not fixed:** the startup note still said "estimate, not
  verified" on the first answer after Verify counting passed in the
  same process; and with `/health` at 503 the refusal says "Start it
  first".
- Not covered: web evidence, memory, an attached file, thinking on
  through the page, a real contradiction after a pass, any server flag
  for memory. Records are in scratch stores, so Angel's own store has
  none yet. Detail: `docs/tickets/T47.md`, "T47b live check". README
  ("MLX models") and the STATUS row updated.

## 2026-11-22 — T47b built: an MLX folder counts with its own tokenizer
- Angel: "Build T47b". Built by an Opus 5.5 subagent in five passes,
  reviewed here. Fixtures only: Verify counting has not been run on a
  real MLX server.
- **Dependencies** (D53): `tokenizers` 0.23.3 and `jinja2` 3.1.6. The
  lock gained those two and `markupsafe`. `tokenizers` lists
  `huggingface-hub` as a requirement, which would bring ten more
  packages; `pyproject.toml` excludes it, since the harness reads
  `tokenizer.json` from the folder only.
- **Counts:** the folder's template rendered with the messages and the
  binding's template arguments, tokenized with its `tokenizer.json`
  (`mlx_folder_tokenizer`, new `providers/mlx_counting.py`). A folder
  whose files cannot count falls back to `utf8_bytes` and says why.
- **Verify counting on an MLX binding:** the two fixed probes, each own
  count against the input total the server reports. Counts are `exact`
  only with a passing record for the folder, the template with its
  arguments and the server's version; a contradiction demotes them and
  marks the record. The first turn of a process is `estimate`, because
  the version is known only after an answer.
- **No schema change.** With template arguments set, the record's
  template hash covers the template and the arguments, so it is not the
  file's hash. A probe's "newly processed" count is the reported total
  minus the reused part; the page and the CLI word an MLX probe by
  what the server reported.
- **Four T47a tests were edited:** they asserted the byte-estimate note
  and the refusal of Verify counting on an MLX binding, which T47b
  replaces. No llama-server or hosted test changed.
- **Checks:** `uv run pytest -q -p no:cacheprovider -W error`: 1670
  passed (1644 before). `npm run typecheck` clean; `npm test`: 250
  passed (244 before). 26 of 27 changes broken on purpose fail a test.
  The bundle was rebuilt (`index-CdvrNNUC.js`).
- **Against the real server's records, with no server running:** the
  built counter gave the recorded `prompt_tokens` in 18 of 18 requests
  across the three folders.
- **In a browser against a scratch stand-in** that counts as the real
  server does: the button, a pass with the next count labeled exact, a
  contradiction, and a mismatch record. Found there and fixed: the
  probe lines showed the computed "prompt_n" as if the server had
  reported it.
- README ("MLX models") and the example config say how counts work
  now. Written into `docs/tickets/T47.md` ("T47b as built"); STATUS's
  T47 row follows.
- **Not done:** the live Verify counting; T47c. **Not known:** counts
  on real turns (long, non-English, with history or evidence); a server
  started with `--chat-template-args`.
- Not committed.

## 2026-11-22 — T47a live check: two turns on a real MLX folder
- Angel: "Run it", answering "Should I run the live check on a 9B MLX
  folder now?". The agent's run, on mlx-lm 0.32.2 with
  `junafinity/Ornith-1.5-9B-uncensored-MLX-8bit` on `127.0.0.1:8081`
  (`HF_HUB_OFFLINE=1`), a scratch store, and a scratch config made from
  the example's `mlx` block (thinking off, web off). The server is
  stopped, nothing is left listening, the scratch store is deleted.
- **The live half of T47a's exit holds.** The picker named the folder.
  Two turns answered through the page with counts labeled estimate.
  Stored: admitted 53 and 166 (`utf8_bytes`), reported input 22 and 61,
  output 13 and 327, reused 0 and 35; the version string NULL on the
  first attempt and the server's on the second. With the server
  stopped, the next message was refused with the start command and
  nothing was stored.
- **Also on the real server:** the provider test passed live
  (`--binding=mlx`, 1 passed). A binding naming the other 9B folder was
  refused, naming the folder the server was started with. `/health`
  answered 200 in 33 of 33 requests made while a stream was open.
- The byte estimate was 2.4 and 2.7 times the reported input on these
  two turns. Two readings, not a measurement.
- **Found and fixed:** Details labeled an MLX attempt's server counters
  "as llama-server reported them". `api.py` now gives "as the MLX
  server reported them" for a turn on an MLX binding; one test added.
  Built by the Opus 5.5 subagent, reviewed here. Shown by the test, not
  looked at again on the page.
- `uv run pytest -q -p no:cacheprovider -W error`: 1644 passed (1643
  before). No frontend source changed, so the bundle and its 244 tests
  stand.
- Written into `docs/tickets/T47.md` ("T47a live check"); STATUS's T47
  row follows.
- **Not covered:** a long conversation, web evidence, memory, the other
  9B and the 27B through the binding, thinking on, `chat` in the
  terminal, a changed version string on the real server.
- Not committed.

## 2026-11-22 — T47a built: an MLX binding that attaches and identifies
- Angel: "Build T47a". Built by an Opus 5.5 subagent in two passes,
  reviewed here. Fixtures only: no real MLX server was run for it.
- **What it does:** a `[bindings.<name>.mlx]` section names a model
  folder. Chat reaches an `mlx_lm.server` you started on loopback. It
  refuses a folder without `config.json`, `tokenizer.json` or a
  template, a server that does not answer, and a server started with
  another folder. The server is checked again before every turn.
- **What a turn records:** the folder's name, its template's hash, and
  the server's version string once an answer has reported it (NULL on
  the first attempt of a process), in T13a's columns. No schema change.
  Input, output and reused tokens as the server reports them.
- **What is sent:** `model` is the folder's path;
  `chat_template_kwargs` only when the binding sets template arguments.
  Nothing else differs from the plain adapter's request. Counts are
  byte estimates.
- **Unchanged:** the llama-server and hosted paths; every earlier test
  passes unmodified. An MLX binding is a plain binding for maintenance,
  Verify counting, `/reset-cache` and evaluation.
- **Differs from the brief** (listed in T47.md, "T47a as built"): the
  refusal of a server started with another folder; the check before
  every turn; a different answer warns on that attempt and notices on
  the next; reused tokens in `server_cached_tokens`; a `runtime` key on
  every `/api/bindings` entry, with three UI fixtures updated.
- **Checks:** `uv run pytest -q -p no:cacheprovider -W error`: 1643
  passed (1608 before). `npm run typecheck` clean; `npm test`: 244
  passed (239 before). 30 of 30 changes broken on purpose fail a test.
  The bundle was rebuilt (`index-B7IGY-4Z.js`). In a browser against a
  scratch stand-in server: turns, records, the refusal with the server
  stopped, and the changed-version notice.
- **Docs and config:** a commented `mlx` binding in
  `config.example.toml` (it loads when uncommented), "MLX models" in
  the README, STATUS's T47 row.
- **Not done:** the live check on a real MLX folder; T47b; T47c.
  **Not known:** a folder path that differs as a string from the one
  the server was started with; `/health` while the server generates.
- Not committed.

## 2026-11-22 — T47 Step 0 run: mlx_lm.server loads all three MLX folders
- Angel: "You run it", answering "Will you install mlx-lm and run the
  probe, or should I?". The agent installed and ran; an exception to
  measurements/README.md, noted there.
- **Installed** as a uv tool: mlx-lm 0.32.2, mlx 0.32.4, transformers
  5.24.0, tokenizers 0.23.3, jinja2 3.1.6. Nothing was added to the
  project.
- **Run** on the M4 Pro (24 GB), one folder at a time, the server on
  `127.0.0.1:8081` with `HF_HUB_OFFLINE=1`. LM Studio was open with no
  model loaded and was not touched. Each server was stopped; nothing is
  left listening.
- **Records**, written by the probe and not edited:
  `measurements/2026-11-22-mlx-probe-Ornith-1.5-9B-uncensored-MLX-8bit.json`,
  `…-Huihui-Ornith-1.5-9B-abliterated-mlx-8Bit.json`,
  `…-Qwen3.8-27B-mixed-3.5bpw-MLX.json`.
- **Result:** all three folders load and answer, so D53's choice of
  server stands. The documented shape holds: usage in a stream only
  when asked, reused tokens reported inside `prompt_tokens`, the model
  and one `system_fingerprint` named in every answer, reasoning in
  `reasoning`, and `enable_thinking` false removes it.
- **Not in the documentation:** thinking is on unless asked off;
  `/v1/models` lists the Hugging Face cache beside the folder, so it
  does not say what is loaded; the 27B's template adds a paragraph
  about reasoning effort to the system message while thinking is on
  (64 tokens against 28 for the same probe).
- **A count from the folder's own files matched** the server's
  `prompt_tokens` in 18 of 18 recorded requests, with the tool's jinja2
  and tokenizers and no model loaded. Short English prompts; not a
  verification.
- Single readings, not measurements: with the 27B loaded the server
  held 13,511,280 KB and 10 to 14% of memory was free.
- Written into `docs/tickets/T47.md` ("Step 0's record"); STATUS's T47
  row follows. No code changed since the entry below; tests not rerun
  (1608 passed stands).
- **Not done:** T47a. **Not known:** counts on real turns, the 27B with
  a useful context, whether `HF_HUB_OFFLINE=1` stops a download (no
  request reached it), any other mlx-lm version.
- Not committed.

## 2026-11-22 — T47 approved (D53); Step 0's probe built, not run
- Angel: "Approve as proposed", for T47's six decisions. Recorded as
  D53 in DECISIONS.md, which amends D13 and D15. The brief's status and
  STATUS's T47 row follow. D26 and AGENTS.md are unchanged: an MLX
  model is not an acceptance row.
- **Step 0's probe:** `tools/mlx_probe.py` and
  `tests/test_mlx_probe.py` (20 tests), built by an Opus 5.5 subagent,
  reviewed here. Ten fixed requests to an MLX server on loopback; it
  writes what the server answered to
  `measurements/<date>-mlx-probe-<folder>.json`, with no timings, and
  never overwrites a file. Angel runs it; it has not been run against
  an MLX server, and none is installed.
- **Differs from the brief's list:** the request naming a folder that
  does not exist is sent only with `--missing-model`, and the probe
  does not start the server. Written into the brief under "Step 0 as
  built", with the steps to run it.
- **Checks:** 20 of 20 changes broken on purpose fail a test (18 at
  first; two tests added). One run over a real loopback socket against
  a scratch stand-in server. `uv run pytest -q -p no:cacheprovider -W
  error`: 1608 passed (1588 before). Frontend untouched: 239 passed
  stands from the entry of the page's Stop fix.
- `measurements/README.md` gained a section naming the probe's file.
  No result file was created. No dependency was added: `tokenizers`
  and `jinja2` are approved for T47b only and come with it.
- **Not done:** no adapter code (T47a waits for the probe's record).
  **Not known:** whether `mlx_lm.server` loads any of the three
  folders; the command's name and flags are from its documentation.
- Not committed.

## 2026-11-22 — T47 drafted: MLX models through a second local runtime
- Angel asked whether MLX models can be loaded in the chat, then "Write
  the brief". `docs/tickets/T47.md` is a draft. Nothing is built,
  installed or run; no code, config, test or decision changed. Tests
  were not run: 1588 and 239 passed stand from the entry below.
- **Today's route**, untried: the plain OpenAI-shaped adapter can reach
  an MLX server on loopback. It gives byte estimates for counts, no
  record of which model answered, and no loading from the page.
- **Read on this Mac:** LM Studio 0.4.28+2 with three MLX folders in
  its models folder (a 27B and two 9B, all
  `Qwen3_5ForConditionalGeneration` with a `vision_config`). Each holds
  `tokenizer.json` and `chat_template.jinja`. No `mlx_lm` outside LM
  Studio.
- **Read in documentation only:** mlx-lm's server and LM Studio's. No
  call in either tokenizes or applies the template without generating.
  mlx-lm reports no context size. Part of mlx-lm's `server.py` reached
  me as a summary, and the brief marks those items.
- **The brief:** Step 0 is a probe Angel runs, before any adapter code.
  Then T47a (attach and identify), T47b (counts from the folder's own
  tokenizer, exact only with a Verify counting record), T47c (load from
  the page, in outline).
- **Angel's six decisions:** the server (`mlx_lm.server` proposed, LM
  Studio the other choice); an MLX model is usable but not an
  acceptance row; D13 amended (a proposed D53, not recorded);
  `tokenizers` and `jinja2` as new dependencies; template arguments
  sent with each request; a configured capacity and no downloads.
- **Not known:** whether `mlx_lm.server` loads any of the three
  folders, whether the 27B fits in memory with a useful context, and
  everything read in documentation until the probe runs.
- STATUS: one row added under Pending (T47 drafted). Not committed.

## 2026-11-22 — The page: Stop while a message waits, a file's line in its own conversation, unsent text kept
- Angel: "Yes, fix both". No brief: the page only; nothing a model is
  sent, no outside payload, no default, no server change (plan
  2026-11-08, step 0.4).
- Built by an Opus 5.5 subagent in three passes, reviewed here:
  `frontend/src/App.tsx` and `test/attachment.test.tsx`. The `Composer`
  was not changed by this.
- **Stop while a message waits** (for its file, or for its conversation
  to start). The message is not sent, then or when the file arrives.
  Its text is back at once in the conversation it was typed in, the
  page is free at once, and one notice says so. The file is not
  stopped: it is read, attached, and waits for the next message. With
  an attempt running, Stop cancels it as before.
- **A file being read is its conversation's.** Its "reading the file…"
  line shows only there (and in the empty view while the attach is
  still starting the conversation). Another conversation shows its own
  held file. A message sent from another conversation does not wait
  for it. Two files for two conversations are each shown and waited
  for by their own.
- **Corrects the entry below.** It said the page is busy while a file
  is read, so nothing could go wrong elsewhere. The page is busy only
  while a message waits. With only a file being read, the old code made
  a message from any other conversation wait for that file (one slot
  for the whole page). Read in the old code; with that one rule put
  back, the new test fails.
- **Unsent text is kept (a loss the fix of 2026-11-21 introduced).**
  When a refused file removes the conversation the attach had started,
  what its box held goes back to the empty view's box: text typed and
  not sent, a stopped message, text typed while a message waited. Since
  2026-11-21 it was deleted with the conversation. Found by the
  subagent while testing Stop.
- Choices made here, yours to undo: Stop leaves the file alone; the
  notice's wording; a message still waits for a file whose
  conversation is not known yet.
- Checks: 14 new tests and one extended. Run on the code before their
  fix, 9 new ones and the extended one failed, and 2 passed (they guard
  behavior that already held). The other 3 were written after, each
  seen to fail under its own breakage. 13 of 15 behaviors broken on
  purpose fail a test (those three had none at first). The two
  that fail none change nothing that can be reached: a refusal of
  another conversation's file among a message's own files, and Stop's
  wait handle after the message is posted.
- Frontend **239 passed** in 23 files (225 before), type check clean.
  **1588 passed** under the strict command. The committed bundle was
  rebuilt (`pnpm build`), its test passing.
- Seen in a browser, set up as in the entry below: Stop while a
  message waited; the line and the waiting staying with one
  conversation while a message in another went at once; unsent text
  kept after a refused file from the empty view, typed only and
  stopped.
- Seen and not changed, older than this: a click made right after
  switching conversations is ignored while the switch's transition
  runs. One Enter in the check was lost to it. In the pane the
  transition does not end until a frame is drawn; how long it lasts in
  an ordinary window was not measured.
- Not covered: Stop between a message's POST and the stream's first
  event still does nothing. While a message waits, Send is off in
  every conversation, and another conversation's box no longer says
  why. With browser storage blocked, drafts keep nothing, so the kept
  text is not kept either.
- A temporary `.claude/launch.json` served the check and was removed.
  `evals/`, `measurements/` and both configs unchanged by fingerprint.
  No row ids. Not committed.

## 2026-11-22 — The two attach fixes seen in a browser
- Angel: "Yes, check it". A check only: no file under `src/`,
  `frontend/` or `tests/` changed. Tests run: 0 (both suites as on
  2026-11-21: 1588 and 225 passed).
- **How.** `serve` with the rebuilt bundle, on a throwaway synthetic
  store and a scratch config with one binding, answered by
  `tests/fake_llama_server.py` on a scratch port. No llama-server, no
  hosted provider, web off. Driven in the app's browser pane with real
  keys and clicks. Two things were scripted in the page: the file was
  put into the page's own file input (the pane cannot use the system
  file dialog), and the attach request was held 12 to 15 s so there was
  time to act while it ran.
- **A message that waits for a file: holds.**
  - From the empty view: the first Enter emptied the box, the page went
    busy, and a second Enter kept its text. When the file arrived the
    message went with it ("file attached … sent whole, 1 passage").
  - With another conversation opened during the upload: the message
    went to the conversation it was typed in; the other was not
    touched, and the view stayed where it was.
- **A refused file: holds.** The file was an empty `.txt` (422).
  - From the empty view, with project "Boats" and web Off picked: the
    conversation was created, the file refused, the conversation
    deleted; the empty view came back with both options as picked. A
    message then sent from there started a conversation in Boats with
    web off.
  - The same with a message typed during the upload: not sent; its
    text was back in the empty view's box, with the notice.
  - In a conversation that was already open, and in one with a turn:
    the conversation stayed. A message that had waited came back in
    front of the text typed since, on its own line.
- Console: the four 422 responses of the refusals and nothing else.
- Seen and left as it is (not part of the fix, older than it): while
  one conversation's file is read, the "reading the file…" line shows
  in whichever conversation is open. The page is busy meanwhile, so
  nothing can be sent to the wrong one.
- Not covered: a real file picked through the system dialog, drag and
  drop, paste, a PDF, a real model, Angel's own store, and Stop while
  a message waits (still enabled, still does nothing).
- A temporary `.claude/launch.json` served the check and was removed;
  the fake server and `serve` were stopped. `evals/`, `measurements/`
  and both configs are unchanged by fingerprint. No row ids. Not
  committed.

## 2026-11-21 — Reviewed the inference optimisation skill for the M4 Pro
- Compared the upstream benchmark with the local launcher, Phase 0 probes and
  recorded 8B and 27B rows. With reasoning off, median time to first visible
  text closely tracked server prompt time on both models. Suggested a
  one-variable prefill comparison with fresh controls and recorded web evidence.
- The upstream timer includes reasoning, its retrieval check can credit hidden
  text, and its supplied memory probe targets Linux containers. Review only.
  Tests run: 0. Model calls: 0. New measurement rows: none.

## 2026-11-21 — The page: a message that waits for a file, and a refused file from the empty view
- Angel: "Yes, fix them". No brief: the page only; nothing a model is
  sent, no outside payload, no default, no server change (plan
  2026-11-08, step 0.4).
- Built by an Opus 5.5 subagent, reviewed here: `frontend/src/App.tsx`,
  the `Composer` in `components/Chrome.tsx`, and
  `test/attachment.test.tsx`.
- **A message accepted while a file is read.** The page is busy from the
  moment the message is accepted, so a second Enter is not taken and
  keeps its text. The message goes to the conversation it was typed in,
  whatever is opened while the file is read.
- **A file refused from the empty view.** The conversation the attach
  had started is deleted with the existing delete, the empty view comes
  back, and the new-conversation options return to what was picked. Not
  when a conversation was already open, when it has a turn, or when
  another was opened meanwhile; if the delete is refused it stays.
- Choices made here, yours to undo:
  - A message that waited for a file the server then refused is not
    sent. Its text goes back into the box, in front of anything typed
    since, with a notice. Before, it was sent without the file.
  - The page deletes that empty conversation on its own. The store's
    delete keeps the row (D27); it is not listed.
  - A message whose conversation could not be started is given back
    too. Before, it went to the conversation open before.
- The committed bundle was rebuilt (`pnpm build`).
- Checks: each new test for a changed behavior was seen to fail first;
  10 of 10 behaviors broken on purpose fail a test. Tested in jsdom,
  not seen in a browser.
- Not covered: Stop is enabled while a message waits for its file and
  does nothing until the attempt exists.
- Tests: frontend 225 passed (218 before), typecheck clean. Python 1588
  passed, two of two runs. Nothing under `evals/` or `measurements/`
  changed. Not committed.

## 2026-11-21 — The outside analysis's untested claims, run: 17 hold (most only under settings that are off), 2 do not
- Angel: "Yes, verify them". Read-only: nothing under `src/`, `tests/`,
  `docs/` or `evals/` changed while it ran. Four Opus 5.5 subagents
  wrote one script per claim, fixtures only; every script was run again
  here with the same result. No model was run.
- **Do not hold.** A store error in a slash command does not end `chat`:
  `run_chat` catches `StoreError` around all five handlers (exit code 0,
  the refusal printed). A gzip page cut at the size limit replays the
  same in 16 of 16 combinations.
- **Hold under the defaults.**
  - A message sent while a file is still being read: a second message
    can be sent and is lost, and switching conversation sends the
    message to one and the file to another (`App.tsx`).
  - A refused file attached from the empty view leaves an empty
    conversation in the list.
  - Nested fences in a local Markdown file split into code and prose
    pieces; an inner `#` line becomes a heading.
  - A PDF has no page, text or time cap (2,000 synthetic pages all
    read). It is read off the event loop.
  - The fetcher builds two SSL contexts per round of fetches, and sends
    no conditional request for a URL that redirects; the page is still
    downloaded again, so nothing is stale.
- **Hold only under settings that are off, or a narrower case.**
  - `history_window = "stepped"`: one computed turn raises the history
    floor for the rest of the conversation; and after a web turn the
    next turn can drop exchanges with no digest though one fits.
  - `[computed]` recall: a quoted link from a failed or left-out turn is
    flagged "unsent".
  - `selection = "anchors"`: `anchor_sets` is not rule r5.
    `coverage-report`'s summary counts rule r1.
  - `file_code = "kept"`: a lone fence piece, when a code line of 250
    words or more follows a blank line.
  - `unread_page = "next_result"` or `corroboration = "search"`: pages
    are extracted again each round, up to three times.
  - `[maintenance]` (not in `config.local.toml`): native calls go to
    llama-server while the pool is held, which no stated rule forbids;
    with the server down it asks `/props` every `poll_s` and marks
    nothing failed, against the module's own rule.
  - A launch flag holding a tab or a newline (two spaces are fine):
    after a restart the app no longer knows its own server and will
    neither stop it nor load another model.
  - The pin readout of a failed retry, only when that retry sent pins.
  - The stage race: 0 of 150 web and library streams lost a stage. It
    shows only on a turn with a file and no lookup, when counting
    returns within one loop pass (fixtures; not seen on a real server).
- One slip: a subagent's first Vitest run wrote 38 cache files into
  `frontend/node_modules/.vitest-cache/`, which git ignores. Left there.
- Scripts and their outputs are in the session scratchpad, under
  `verify/`; it is temporary.
- Tests: not rerun; no source or test changed. Not committed.

## 2026-11-21 — STATUS: two lines T46 left stale
- "Default behavior today" said D8 rules 9; it is 10 since T46 (D50).
  The T38 row in "Qualified on" keeps "rules 9": it was checked under 9.
- "Unverified assumptions" now lists `computed.py:411`, the marker T46
  added. No source or test changed. Not committed.

## 2026-11-21 — T38: "answer text sent" finds a string only whole; no stored verdict changes (D52)
- Angel: "Yes, fix and recount". Recorded as D52.
- The check, in `evaluation/sent.py`: a `must_contain` or gold string
  is found only with no letter or digit beside it, and a string with a
  digit at an end is not found where "." or ":" joins it to another
  digit there. Before, any substring counted: "1.9" in "11.95", "4%"
  in "2024", "Lula" in "célula".
- Two choices were not in the question asked: an underscore is not a
  letter (`_Title_` holds its title), and the digit rule. Yours to undo.
- Built by an Opus 5.5 subagent, reviewed here: `sent.py` and
  `tests/test_current_set.py`, 26 test cases added, 8 of 8 behaviors
  broken on purpose fail a test. One case I had specified was wrong
  ("hurricane" does not hold "kane"); the subagent said so and it was
  replaced with cases that do sit inside a longer word.
- Recount of the 23 stored runs from their databases, read only, by the
  code before and after: 453 of 466 counted answers found both times; no
  verdict changes in any run. The stored reports' counts stand.
- Read in the baseline run `2026-11-17-local-web_auto-59f6017f`: 39 of
  465 hits of a question's strings are inside a longer string, 31 of
  them the "4" of "4%". Each question still has a whole hit, or another
  gold form that stands whole, so its verdict does not move.
- It does not close P9's open item: "0.5" and "1.9" matched other
  figures that stand whole. One sentence added there and in T38.md.
- STATUS and README not changed: no number in them moves.
- Tests: 1588 passed (1562 before), two of two runs. Nothing under
  `evals/` or `measurements/` changed. Not committed.

## 2026-11-21 — T45: the sentence rule reads "num." and an em-dash marker; no stored count changes (D51)
- Angel: "Yes, fix and recount". Recorded as D51.
- The rule, in `evaluation/pin_diagnostic.py`: "num." is in the
  abbreviation list beside "núm."; `[S1—S3]` is a source marker as
  `[S1-S3]` and `[S1–S3]` are. The rule text in a run's header names
  the em dash.
- Built by an Opus 5.5 subagent, reviewed here: three files changed
  (`pin_diagnostic.py`, `tests/test_pin_diagnostic.py`,
  `tests/test_pin_replay.py`), 16 test cases added, 4 of 4 behaviors
  broken on purpose fail a test.
- Recount of the 244 stored answers of the four pin runs from
  `records.jsonl`, no model, no run file rewritten: none holds "num." or
  an em-dash group, and no sentence or marker count changes. Length pin
  followed stays 19 of 30 on the 8B and 30 of 30 on the 27B. Run ids
  `t44-pins_ffd28400…`, `t44-pins_651d4e2c…`, `t44-pins_8ed5fc21…`,
  `t44-pins_b486be9f…`.
- Docs: `docs/tickets/T45.md` ("Second rule change and recount"), one
  line in T44.md. STATUS and README not changed: no number in them
  moves.
- Tests: 1562 passed (1546 before), two of two runs. Not committed.

## 2026-11-20 — T46 built: four reading fixes; D8 rules 10 (D50)
- Angel: "Approve as proposed". Recorded as D50.
- Built by an Opus 5.5 subagent, reviewed here: `storage/evidence.py`,
  `search/extract.py`, `grounding.py`, `search/library.py`,
  `computed.py`, `frontend/src/markdown.ts`, and their tests.
- What changed is in `docs/tickets/T46.md`, "Built and checked". In
  short: an earlier turn's citation range keeps its turn in history; a
  `<pre>` after an empty table row keeps its lines; a line opening with
  inline code is no fence for the check, the page and a local Markdown
  file; contradictory date questions go to the model and a recall topic
  is quoted as written.
- **D8 rules moved 9 to 10.** A row begun under 9 and resumed now runs
  its harness steps again.
- Two things beyond the brief. The committed bundle was rebuilt
  (`pnpm build`), as the README requires with a frontend change. And
  fix B came back wider than approved: it changed how a web page with a
  heading in a table cell is split. Found in review, sent back, now one
  condition on the kept path with guards for the web path.
- Checks: 52 cases under the code before and after, 16 changed, each as
  the brief asks; 10 of 10 changes broken on purpose fail a test.
- One guess marked `# UNVERIFIED:` in `computed._as_written`.
- STATUS: the T46 line. README: not changed.
- Tests: 1546 passed (1499 before), two of two runs. Frontend: typecheck
  clean, 218 passed (217 before). Nothing under `evals/` or
  `measurements/` changed. Not committed.

## 2026-11-20 — T46 drafted: four reading fixes that change what a model is sent
- Angel: "Yes, draft it". `docs/tickets/T46.md`, a draft; not approved,
  nothing built. Five decisions are open in it.
- The four: a citation range from an earlier turn loses its turn in
  history (`as_history`); a `<pre>` after an empty table row is
  flattened (`file_code = "kept"` only); a line opening with inline code
  is read as a fence by the D8 check, the page and the library's
  Markdown reader; contradictory date questions are computed and a
  recall topic is cut (`[computed]` only). Each reproduced here.
- Fix C would move the D8 rules version from 9 to 10.
- Searched for the brief, read only: 3,182 answer records in the 161
  run files under `evals/runs/` (judged and rechecked copies count
  again). None holds fix C's fence line or fix A's range.
- Left out of the brief and listed in it: the coverage name anchors
  (rule r5, D44), `sent.py`, the sentence rule, the stepped window.
- No source or test changed. Tests: 1499 passed, as in the entry below.
  Not committed.

## 2026-11-20 — Two bugs from an outside analysis fixed: a refusal at dispatch, and reports that changed stored runs
- Angel pasted another agent's analysis of the codebase; its claims were
  checked here first (below). Angel: "Yes, fix both". No brief: neither
  touches what a model is sent, an outside payload, a stable contract or
  a default (plan 2026-11-08, step 0.4).
- **A refusal at dispatch** (`api.py`, `_staged`). A turn with web work
  that was refused when its attempt was dispatched ended its stream with
  no `refused` event. It now sends `refused` with the body the same
  refusal has as an HTTP error. The conversation is released once, by
  `Controller.start`; the stream's own release no longer follows it,
  since another request could have claimed the conversation while the
  event was sent.
- Tested with a real trigger on the local binding: a pinned note unpinned
  while the request is counted, so the store refuses the dispatch
  (`attempt_memory_pin_current`). The hosted binding counts by estimate
  and has no such moment, so its test substitutes a capability refusal.
- That refusal is HTTP 500 `store_error` on both paths. Not changed.
- **Stored runs** (`evaluation/stored.py`, new). `coverage-report`,
  `flags`, `recheck` and the coverage step of `row` opened a finished
  run's database read-write: schema upgraded in place, a
  `.backup-v*.db` written beside it, orphaned attempts marked. They now
  read a private copy that is deleted afterwards. `row` opens nothing
  when every item carries its coverage.
- All 23 run databases under `evals/runs/` are below schema v23 (three
  at v17, one at v18, one at v19, eighteen at v22), so each of these
  commands would have changed any of them. One was changed on
  2026-11-11: `2026-11-09-local-web_auto-863ab710.db` has a
  `.backup-v18-…` copy beside it. Left as found.
- Built by an Opus 5.5 subagent, reviewed here. Six source and test
  files changed, two of them new; 12 tests added, each seen to fail
  first; 5 of 5 behaviors broken on purpose fail a test.
- Checked on scratch copies of a real v18 run
  (`2026-11-09-local-web_auto-3ff5563c`): with the new code the database
  keeps its bytes, mode and time; with the code before it was upgraded
  and a backup appeared. The three commands' reports are the same from
  both, apart from the recheck's new run id and time. Nothing under
  `evals/` was read for writing or changed.
- Limit: a run database with a non-empty `-wal` beside it is read
  without `immutable`, and SQLite may then create a `-shm` there. The
  six `-wal` files under `evals/runs/` are empty.
- From the same analysis, reproduced here and **not fixed**; each of
  these changes what a model is sent or a check's rule, so it needs a
  brief: a line opening with triple-backtick inline code switches off
  D8 for the rest of the answer (`grounding.py`, `markdown.ts`);
  `as_history` turns `[t1:S2–S5]` into `[t1:S2–t3:S5]`; a `<pre>` after
  an empty table row is flattened (`extract.py`); Spanish date questions
  that contradict themselves are answered, and an NFD topic is cut in
  the no-match message (`computed.py`); "U.S.", "EE.UU.", "GPT-4" in a
  question are not name anchors (`coverage.py`); `sent.py` matches "1.9"
  inside "11.95"; the sentence rule splits at "Num. 1" and does not read
  `[S1—S3]` as a marker.
- The analysis's claim that a stage race caused the suite's
  one-in-several failure is wrong: that was the startup-deadline test
  (below). Its other claims were read, not run, or not checked.
- Tests: 1499 passed (1487 before), in four of four full runs. The
  frontend was not touched and its checks were not run. Not committed.

## 2026-11-20 — The startup-deadline test no longer races the fake's first line
- Angel: "Yes, fix it". One file changed, `tests/test_local_models.py`;
  nothing under `src/`. No brief: a test only (plan 2026-11-08, step
  0.4).
- The test now hands `LocalModels` a spawner, `spawn_until_first_line`,
  that starts the server with the app's own `_spawn` and returns once
  the log holds a first line or the process has exited. `_ready` counts
  its deadline from spawn's return, so the 1 s deadline can no longer
  pass on an empty log. The assertions are unchanged. Every other test
  keeps the default spawner.
- The wait is bounded at 30 s, a test wait and not a measurement; past
  it the test fails saying so.
- Built by an Opus 5.5 subagent, reviewed here. `_spawn` is a private
  name imported by the test, so the process is still started the way the
  app starts it.
- Checked in scratch copies of `tests/` with the fake altered, the repo's
  fake untouched: printing 2 s late, the test as it was fails with the
  `IndexError` and the fixed one passes; exiting before printing, the
  fixed one fails in under a second on the message; never printing, it
  fails at 30 s with the spawner's own message.
- The test alone: 100 of 100 runs passed (40 by the subagent, 60 here);
  5 of 30 failed before.
- Not established, as below: why some starts of the fake take seconds.
- Tests: 1487 passed, in five of five full runs after the change. Not
  committed.

## 2026-11-20 — The suite's one-in-several failure is named; not fixed
- Angel: "Yes, hunt it". The failure in the entry below is
  `tests/test_local_models.py::test_a_server_that_does_not_report_its_model_by_the_startup_deadline_is_stopped`,
  an `IndexError` at line 257. It has nothing to do with the sentence
  rule.
- Found by running the suite's command once per hash seed, 1 to 9: eight
  runs passed, the ninth reported 1 failed, 1486 passed.
- The test starts the fake llama-server with a startup deadline of 1 s
  and then reads `failed.value.log[0]`. When the fake has printed nothing
  by the deadline the log is empty. The app does what it should in that
  case (stops the server, says "its log (…) is empty"); the test's own
  assertion assumes a first line.
- The test alone, with `-l`: 3 of 15 runs failed on an idle machine, 2
  of 15 with every core busy. All five show the empty log.
- Timed on this Mac, a diagnostic and not a benchmark. The fake's first
  log line, from a newly written executable as the fixture writes one:
  0.11 to 0.89 s over 65 starts alone (0.02 s typical when one
  executable is reused); inside `LocalModels.load`, 0.14 to 0.60 s in 28
  of 30 starts and 2.56 s and 3.05 s in the other two; in a second run
  of 40, 0.15 to 0.26 s, of which 0.02 s is the script's imports and the
  rest passes before its first statement.
- Not established: why some starts take seconds. No slow start was
  caught with the stamps in place.
- No other test in the file sets a startup deadline under 10 s.
- Nothing under `src/` or `tests/` changed. Tests: 1487 passed in 8 of
  9 runs here. Not committed.

## 2026-11-20 — T45: the sentence rule fixed, all four pin runs recounted (D49)
- Angel: "Yes, fix and recount". Recorded as D49.
- The rule, in `evaluation/pin_diagnostic.py`: in mid-text an initial
  ("M."), a dotted abbreviation ("U.S.", "EE.UU.", "p.m.") and "No." or
  "Nos." before a number end no sentence; "No." alone still does. A list
  of source markers ("[S4], [S5] and [S2]") is removed with its
  separators.
- The second part was not in the question asked. The recount showed the
  abbreviation fix alone turned one 8B verdict wrong (`en-value-02`,
  three sentences counted as two), so it went in. Yours to undo.
- Built by an Opus 5.5 subagent, reviewed here: three files changed
  (`pin_diagnostic.py`, `tests/test_pin_diagnostic.py`,
  `tests/test_pin_replay.py`), 21 tests added, 11 of 11 behaviors broken
  on purpose fail a test.
- Recount of the 244 stored answers from `records.jsonl`, no model, no
  run file rewritten. Length pin followed: 8B replay 18 → 19 of 30, 27B
  replay 26 → 30 of 30; no pin, at most two sentences: 4 → 3 and 1 → 3
  of 30. The two web-off runs (T44): no count changes. Run ids
  `t44-pins_ffd28400…`, `t44-pins_651d4e2c…`, `t44-pins_8ed5fc21…`,
  `t44-pins_b486be9f…`.
- The rule now gives the by-eye reading on all 60 length-pinned
  answers. The stored reports keep the old counts, under the rule their
  headers state.
- T45's no-pin baseline from the six row runs reads 6 and 14 of 90 under
  the new rule (5 and 12 before).
- Limits that remain are listed in `docs/tickets/T45.md`, "Rule change
  and recount". STATUS: the T45 line. README: the Memory bullet.
- Tests: 1487 passed (1466 before). One of five full runs after the
  change reported 1 failed, 1486 passed; the test's name was not
  captured and four further runs passed. Not explained.
- Not committed.

## 2026-11-19 — T45, second run: the 27B follows both pins beside web results
- Angel ran `evaluation pins --replay` on `Qwen3.8-27B-UD-IQ3_XXS.gguf`
  with `--extra-args "--reasoning off"`: run
  `t44-pins_b486be9f93ba4be4a8f63515e4428935`, complete, 90 answers, 90
  dispatches, 0 requests the recording lacks, counting check: match.
- **Language pin: followed 29 of 30** (no pin: 0 of 30). **Length pin:
  followed 26 of 30 by the rule** (no pin: 1 of 30).
- Read here, all 30 length-pinned answers: every one is two sentences.
  The rule's four misses each hold an abbreviation it takes for a full
  stop ("M.", "No.", "U.S.", "P."); each counts two with it taken out
  (recounted with `count_sentences`, no model).
- The language miss (`en-event-01`) is two sentences in English and a
  third in Spanish.
- The pinned requests equal the no-pin arm's apart from the pinned
  block, 60 of 60. The pin is 55 to 60 tokens in requests of 3,077 to
  5,994. Every answer in every arm cites a source. No pinned answer
  mentions the pin.
- Both models now: language 29 of 30 each; length, read by eye, 19 of 30
  on the 8B and 30 of 30 on the 27B. One run each.
- Details in `docs/tickets/T45.md`, "Runs". STATUS: the T45 line. No
  code changed; tests not rerun (1466 passed stands). Not committed.
- Open, yours to decide: teach the sentence rule initials, "No." and
  "U.S." and recount both runs from their records, no model needed.

## 2026-11-19 — T45, first run: on the 8B a language pin holds beside web results, a length pin less
- Angel ran `evaluation pins --replay` on `TwIL-8B-Q8_0-verbose.gguf`
  with `--extra-args "--reasoning off"`: run
  `t44-pins_8ed5fc2159ac4299a009b0e83eb66617`, complete, 90 answers, 90
  dispatches, 0 requests the recording lacks, counting check: match.
- **Language pin: followed 29 of 30** (no pin: 0 of 30). **Length pin:
  followed 18 of 30 by the rule** (no pin: 4 of 30).
- Read here, all 30 length-pinned answers: 19 are one or two sentences
  (the rule miscounts one, an initial "M."), 5 are two sentences plus an
  appended note, 6 run over (three to about seven). The overruns are on
  not-yet, false-premise and revised questions.
- The pinned requests equal the no-pin arm's apart from the pinned
  block, 60 of 60. The pin is 52 to 57 tokens in requests of 3,053 to
  6,312. Every answer in every arm cites a source.
- Rule limits seen: an initial and "No." count as full stops; a
  bracketed note counts as sentences. Not changed; the records allow a
  recount without a model.
- Details in `docs/tickets/T45.md`, "Runs". STATUS: the T45 line. No
  code changed; tests not rerun (1466 passed stands). Not committed.
- Next, Angel's: the same command on `Qwen3.8-27B-UD-IQ3_XXS.gguf`.

## 2026-11-19 — T45 built: `pins --replay` (D48)
- Angel: "Approve as proposed" (the six decisions). Recorded as D48.
- Built by an Opus 5.5 subagent in two passes, each reviewed here.
  Details in `docs/tickets/T45.md`, "Built and checked".
- **What moved.** `evaluation pins --replay <recording>`: the two Stage
  B instructions pinned on the recording's question set, the web from
  the recording, a `none` control arm checked by both rules; per answer,
  whether the rest of the request equals the `none` arm's and how many
  source markers the answer holds. The sentence rule removes source
  markers (single or grouped) before counting. Without `--replay` the
  command is as before apart from that rule's text.
- **1466 passed** under `uv run pytest -q -p no:cacheprovider -W error`
  (1433 before; 33 new, all in `tests/test_pin_replay.py`).
- **Checked beyond the suite.** The 64 answers of the two finished Stage
  B runs score the same under the new rule. 27 behaviors broken on
  purpose, 26 caught; three had no test at first and now do. The real
  recording loaded by the command and run against the fixture server:
  90 turns, 0 misses (wiring only; a fake model, output not kept).
- Two changes after review: the question set defaults to the
  recording's own, not row's default path; grouped markers such as
  `[S1, S2]` are recognized.
- STATUS: the T45 line (built). README: the `--replay` form, and the
  Memory bullet about what is measured.
- No live model or provider call by the agent or the subagent; no row
  ids. `evals/`, `measurements/` and the configs unchanged. Not
  committed.
- Not verified: anything on a real model; a pinned answer whose web
  block differs from the `none` arm's (tested on constructed messages).
- Next, Angel's: the command on both row models.

## 2026-11-19 — T45 drafted: a pin beside web results
- Angel: "Yes, draft it". `docs/tickets/T45.md`: `evaluation pins
  --replay <recording>`, the two Stage B instructions pinned on the
  recording's 30 questions, a `none` control arm, exact checks, no
  judge. Draft only: not approved, nothing built, six decisions open.
- Computed for the brief from the six thinking-off baseline runs (90
  answers a model, no model called), by Stage B's rules: the question's
  language in 87 of 90 (8B, 3 undecided) and 90 of 90 (27B), never the
  other; 1 or 2 sentences in 5 of 90 and 12 of 90 with source markers
  removed; every answer carries a marker.
- Found while computing: the sentence rule counts a `[S<n>]` marker
  after a full stop as a sentence. It changes the count in 37 of the
  8B's 90 web answers and 12 of the 27B's. The two finished Stage B
  runs hold no marker, so their counts stand. The fix is decision 4 of
  the brief; the code is unchanged.
- STATUS: a T45 line. No code changed; tests not rerun (1433 passed
  stands). Not committed.

## 2026-11-19 — T44 Stage B, second run: the 27B follows a pin, 16 of 16
- Angel ran `evaluation pins` on `Qwen3.8-27B-UD-IQ3_XXS.gguf` with
  `--extra-args "--reasoning off"`: run
  `t44-pins_651d4e2c58c142bdb52efda164dad8b6`, complete, 32 answers, 32
  dispatches, counting check under the extra arguments: match.
- **Pinned: followed 8 of 8 (language) and 8 of 8 (length).** Saved:
  followed 0 of 16, the note sent in 0 of 16 turns, as on the 8B.
- One short pin: 57 to 59 tokens (estimate by label; every input count
  equals the server's `prompt_n + cache_n`). First visible text 1.01 to
  1.15 s pinned, 0.30 to 0.47 s saved.
- One pinned answer names the pin ("per your pinned instructions, I
  will answer in **English**"). The 8B's shorter answers under the
  language pin do not appear here.
- Read here: the report, and all 16 pinned answers against their checks.
- Both row models have now run Stage B once. Same limits as the entry
  below. `docs/tickets/T44.md`, "Stage B runs", covers both.
- STATUS: the T44 line. No code changed; tests not rerun (1433 passed
  stands). Not committed.

## 2026-11-19 — T44 Stage B, first run: the 8B follows a pin, 16 of 16
- Angel ran `evaluation pins` on `TwIL-8B-Q8_0-verbose.gguf` with
  `--extra-args "--reasoning off"`: run
  `t44-pins_ffd28400c83043b8b14e03236549b0a3`, complete, 32 answers, 32
  dispatches, counting check under the extra arguments: match.
- **Pinned: followed 8 of 8 (language) and 8 of 8 (length).** Saved:
  followed 0 of 16, and the note was sent in 0 of 16 turns ("memory:
  none matched"). The saved arm shows the instruction never arrives; it
  does not test what the model does with one it is given.
- One short pin: 52 to 56 tokens (estimate by label; every input count
  equals the server's `prompt_n + cache_n`). First visible text 0.25 to
  0.27 s pinned, 0.06 to 0.12 s saved.
- Read here: the report, and all 16 pinned answers against their checks.
- Limits: one repeat, one pin at a time, web off, one-turn
  conversations, thinking off. Details in `docs/tickets/T44.md`, "Stage
  B runs".
- STATUS: the T44 line. No code changed; tests not rerun (1433 passed
  stands from the entry below). Not committed.
- Next, Angel's: the same command on `Qwen3.8-27B-UD-IQ3_XXS.gguf`.

## 2026-11-19 — T44 built: pinned notes, and the command that measures them (D47)
- Angel: "approve T44 as proposed" (the nine decisions). Recorded as D47.
- Built by an Opus 5.5 subagent in three passes (backend; the page and
  bundle; Stage B), each reviewed here before the next: the diff read,
  both suites rerun, behaviors broken one at a time. Details in
  `docs/tickets/T44.md`, "Built and checked".
- **What moved.** A saved note can be pinned (`/pin`, `/unpin`, the
  Memory panel, two API routes) and is then sent with every turn in its
  scope, in its own block after the message, before the saved notes;
  1,000 characters per scope; required content, outside the notes' and
  sources' allowances; the notes' three gates. **Schema v23**
  (`memory_pins`, `attempt_memory.pinned`). New command `evaluation pins`
  (Stage B): two instructions as a saved note and as a pin, eight
  questions, exact checks, no judge, 32 answers a run.
- **1433 passed** under `uv run pytest -q -p no:cacheprovider -W error`
  (1369 before; 64 new). Frontend **217 passed** in 23 files (206 in 22
  before); type check clean; bundle rebuilt, its test passing.
- **Checked beyond the suites.** With nothing pinned, the earlier code
  and this code sent byte-identical requests over five turns (the web
  block's clock stamp aside). 34 behaviors broken on purpose; four had
  no test at first and now do. The page viewed in a browser on a
  throwaway synthetic store: pin, the 995 of 1,000 line, a refused pin.
- STATUS: the T44 line (built), the store's schema (v23), "Your store"
  (v23 has not run on it). README: Memory (pinned notes), the chat
  commands, the page, and the `pins` command.
- No live model or provider call by the agent or the subagent; no row
  ids. A temporary `.claude/launch.json` served the browser check and was
  removed. Not committed.
- Not verified: anything on a real model (whether a pin is followed, the
  block's token count), the page on Angel's own store, and an undo that
  would lengthen a pinned note past its limit (checked in code, no test).
- Next, Angel's: `evaluation pins` on both row models with
  `--extra-args "--reasoning off"` (D46).

## 2026-11-19 — T26's rows read: thinking off on both models
- Angel's last row finished 2026-11-18: the 27B under the config launch
  (budget 4096), `…b1c89646`, `…4290585d`, `…90b9fced`; row file
  `measurements/2026-11-18-row-Qwen3.8-27B-UD-IQ3_XXS-3.md`. With the
  rows of the entry below, each model now has three runs per launch on
  the recording. The table, the run ids and the reading are in
  `docs/tickets/T26.md`, "Rows".
- **8B: thinking off meets D45's bar.** Good answers 27, 27, 28 against
  27, 27, 27; confidently wrong 2, 3, 1 against 1, 3, 3; an arm in 14 to
  21 minutes against 44 to 83.
- **27B: it misses the bar by one answer in one run.** Good answers 27,
  27, 27 against 27, 27, 28; confidently wrong 2, 3, 2 against 2, 1, 1;
  an arm in 25 to 27 minutes against 103 to 123. The whole difference is
  es-notyet-01 (the 41st Goya awards, not yet held): wrong in 3 of 3
  runs without thinking, 1 of 3 with.
- en-revised-02 and es-revised-01 are wrong in all 12 runs: thinking
  does not reach the two retrieval failures.
- No budget row proposed: the two 27B runs that got es-notyet-01 right
  used the whole 4,096 budget. Three runs of one question; a hint.
- With thinking off the 27B spends about 41 s of a 50 s answer reading
  the prompt (4,328 tokens at about 107 tokens/s).
- STATUS: the T26 line (rows run) and the `records.py:60` note (seen on
  b11669). `evaluation/records.py:60`: the comment now says what was
  seen; comment only, edited by this session. **1369 passed**, unchanged.
- Model-free: the agent read stored runs only.
- **Decided by Angel the same day (D46, "do both with thinking off")**:
  both models' rows run with `--extra-args "--reasoning off"`. D46 was
  first written as "8B only", from an answer ("not both") Angel then
  said was a misreading; corrected within the hour, before any row ran
  under it. STATUS's T26 line says so. Stage B is not built. Not
  committed.

## 2026-11-18 — A row judges again what never reached the judge
- **What happened.** Angel's overnight rows: the connection dropped
  before the 27B's thinking-off runs were judged. All 90 judgments came
  back `failed`, `connect` ("could not connect to openrouter.ai"). The
  row counted each judged file as complete (30 entries) and would have
  reused it, and it never replaces a report that exists. Angel: "Yes,
  fix it".
- **The fix** (`evaluation/row.py`, `evaluation/steps.py`; new
  `tests/test_rejudge.py`, 9 cases). On the next row pass, a judgment
  that failed with `connect`, `timeout` or `stream_broken` is sent to the
  judge again; the rest of the file is carried over as it was. The old
  judged file and the reports built from it (coverage, report,
  comparison, repeats) are renamed `*.unreached-<n>.*`, never
  overwritten. The new judge header says so in `carried_from`, and the
  row file lists each run judged again. Not redone, reused as before: any
  other failure, an unparseable verdict, a file made by another judge
  binding, model or sampling (the row says so), and any file when the
  judge cannot run. With nothing unreached a row does what it did.
- No brief: it changes none of what the model or the judge is sent, no
  payload, no stable contract, no default (AGENTS.md, Scope discipline).
  Built by an Opus 5.5 subagent from this session's written design;
  reviewed here: the diff, the strict suite rerun, six behaviors broken
  one at a time, each caught by a test, and a read-only check that on
  last night's files it would rename exactly the eight stale ones.
- **1369 passed** under `uv run pytest -q -p no:cacheprovider -W error`
  (1360 before; 9 new; no existing test changed). No frontend change.
- **Rows, Angel's runs, on the recording (`…59f6017f.web`), `--arms
  baseline --extra-args "--reasoning off" --repeat 3`:**
  - TwIL-8B, judged: `…c9ae8bb9`, `…9ad80e16`, `…05bd80b5`. Good answers
    27, 27, 28 of 30; confidently wrong 2, 3, 1; reasoning characters 0;
    median generation 25.4, 28.9, 26.9 s. The config-launch runs
    (budget 4096): 27, 27, 27; 1, 3, 3; 74.0 s. It meets D45's bar.
    Row file `measurements/2026-11-17-row-TwIL-8B-Q8_0-verbose-4.md`.
  - Qwen 27B: `…5c85144f`, `…64334a13`, `…f6f52699`, 30 of 30 answers
    each, reasoning characters 0, counting check match. First row file
    `measurements/2026-11-18-row-Qwen3.8-27B-UD-IQ3_XXS.md` holds the
    failed labels. **Judged on Angel's rerun the same day, by the fix:**
    90 of 90 judged again, the eight earlier files kept under
    `unreached-1` names (three checked byte for byte against hashes
    taken before), no answer generated again. Good answers 27, 27, 27 of
    30; confidently wrong 2, 3, 2; the same label on every question in
    all three runs, though no answer's text repeats. Median generation
    49.8, 50.2, 53.6 s, of which the server spends about 41 s reading
    the prompt (4,328 tokens) and about 10 s generating. Row file
    `measurements/2026-11-18-row-Qwen3.8-27B-UD-IQ3_XXS-2.md`. No bar
    result yet: its config-launch runs are not made.
  - Qwen 27B config launch (the comparison): cancelled by Angel after 3
    answers (`…0d31d750`, partial, not reused). Still to run.
- So `--reasoning off` takes effect beside the config's budget flag on
  both models, and build 11669 sends the two time fields of `timings`
  unasked on the 8B. T26's two "not verified" lines and STATUS's note are
  updated with the full analysis, once the 27B is judged.
- Assumed, not checked in code: a judged file keeps its run's order (the
  judge writes it so); old and run items are paired by position.
- Not built: resuming a judging that was interrupted (an incomplete
  file still says "move it away"); the standalone `judge` command is
  unchanged. A pass with the judge still unreachable sets aside one more
  copy each time.
- No live model, provider or judge call by the agent or the subagent.
  The redo's first live run was Angel's, above. Not committed.

## 2026-11-17 — T26 Stage A built: launch flags per row, baseline-only rows (D45)
- Angel: "approve as proposed" (T26's six decisions), and asked for it
  the same night so the rows take less time. Recorded as D45.
- Built by an Opus 5.5 subagent from the brief while the 27B's row ran
  (edits do not reach a running process's loaded code; the subagent ran
  pytest only). This session reviewed it: the files it changed, the
  strict suite rerun, and five behaviors broken one at a time, each
  caught by a test.
- `row --extra-args "<flags>"`: added to `[local_models] args` for one
  command; the config is not edited; a server the command did not start
  is refused; the run header records `model.launch_args` and
  `launch_extra`, and the reuse key includes the extra ones (a header
  without the field reads as none, so earlier runs are still reused).
  `row --arms baseline`: the probe, the baseline and its repeats only.
  With extra arguments the row runs `chat`'s two counting probes and
  records the outcome. Items record the server's `timings`; the
  comparison gains median reasoning characters and a launch line.
- **1360 passed** under `uv run pytest -q -p no:cacheprovider -W error`
  (1346 before, from other sessions' work the same day; 14 new). No
  frontend change.
- **A correction**: the config's launch already carries
  `--reasoning-budget 4096`, so the baseline runs T26 and D45 called
  "unrestricted" were made under that budget. Both now say so.
- **The 8B's `no_passages` arm under r5** (`…c2fc6e50`, Angel's run on the
  recording): the trigger fired on none of 30; 20 of 22 answerable
  correct, 4 of 4 false premises rejected; es-event-03 and es-false-01,
  which r1 broke, are correct. The arm matches the baseline runs. Row
  file: `measurements/2026-11-17-row-TwIL-8B-Q8_0-verbose-3.md`.
- No live model or provider call by the agent or the subagent; no row
  ids of their own. STATUS: the T26 line (built), one unverified note
  added (`evaluation/records.py:60`). README: the two options. Not
  committed.
- Not verified: whether `--reasoning off` takes effect beside the
  config's budget flag, on either model; the note in `records.py`.
  Outside the ticket, found by the subagent: `chat` and `serve` key a
  counting verification by model file, build and template, not by launch
  arguments.

## 2026-11-17 — Checked where the TwIL replay spends its time

- Read the first 23 completed questions of Angel's T38 replay under r5
  (`evalrun_aae563abf4924e2ea5581a91c2fc6e50`). Each matched its
  llama-server timing in order to within 0.05 s. The client recorded
  5.75 s in admission. The server recorded 322.38 s reading prompts and
  1,720.34 s generating output. Median reasoning length was 5,092
  characters and median visible answer length was 113 characters.
- The launcher record includes `--reasoning-budget 4096`. A lower
  budget's effect on speed and answer quality remains unmeasured.
  Tests run: 0. Read-only analysis of the existing run, no new row.

## 2026-11-17 — Fixed library passage limits and recorded baseline reuse before T44

- Library lookup walks matches in BM25 order until it has enough eligible
  passages or exhausts the matches. Removed folders and passages below the
  minimum word match no longer consume the limit. The existing format 2
  index supports this change.
- A row with `--record` validates a candidate baseline through the replay
  loader. If a response body is missing or its hash differs, the row reports
  the reason and tries the next candidate. If none qualifies, it records a
  fresh baseline beside the old one. The repeat report in the row names only
  the selected baseline's recording.
- Four synthetic regression cases cover the two selection filters and the
  two forms of recording damage. The strict backend suite passed all 1,346
  tests and the frontend suite passed all 206. Temporary indexes and fixture
  transports only. No live model, provider, or evaluation row IDs.

## 2026-11-17 — Fixed memory reporting for controller-only answers before T44

- A controller-computed attempt keeps its admission count and reports zero
  notes or examples sent. The stream explains why, and the store writes no
  memory references for that attempt. Diagnostics also exclude references
  older versions wrote for controller-only attempts, without rewriting the store.
- A model retry records its own fitted memory revisions. If the retry yields
  no answer, the conversation still shows the memory for the displayed answer.
- Three synthetic regression cases cover an answered retry, an empty retry
  and a legacy record. They check streamed references, captured model input,
  raw SQLite rows and diagnostics after a restart. All 1,342 strict backend
  tests and 206 frontend tests passed. No live model, provider or evaluation row.

## 2026-11-17 — Fixed both P1 findings before T44

- Library index format 2 stores a digest of each file's resolved root.
  Lookup and incremental indexing check it. Switching between same-named
  folders excludes the old passages immediately, even with matching file
  names, sizes and modification times. An existing format 1 index needs
  one explicit `uv run python -m chat_harness library index` rebuild.
  The conversation store uses schema v22.
- The evaluation recorder inspects gzip and deflate bodies before saving
  them. It redacts echoed keys from bodies, URLs, retained headers and
  transport errors. A successful body with an unsupported or invalid
  encoding, an unchecked trailing member, or more than 16 MiB of decoded
  data is withheld and counts as a replay miss. Tavily result fields and
  error details are scrubbed before the harness uses them, including URLs
  that become page requests. The recording fix applies to new captures.
- Added 13 synthetic regression cases across the library and replay
  suites. The strict backend suite passed all 1,339 tests. Verification
  used temporary indexes, recordings and fixture transports. No live
  model or provider ran, and there are no evaluation row IDs.

## 2026-11-17 — Code review before T44

- Reproduced two local-library errors on synthetic roots. Switching to a
  different folder with the same name can serve the old text after a
  rebuild. With differently named roots, excluded matches can fill the
  search limit before an eligible passage is reached.
- Reproduced two recorded-evaluation errors with fixture transports. A
  compressed response and an exception each preserved a synthetic
  credential. A recorded row reused a baseline whose missing response
  body made it fail replay validation.
- A controller-only recall attempt reported a project note in both its
  streamed and stored memory lists with zero model generation requests.
  T44 should distinguish this from an explicit retry sent to the model.
- Verification used synthetic fixtures. All 1,326 backend tests and 206
  frontend tests passed. Frontend type checking passed. No evaluation row IDs.

## 2026-11-17 — Conversation reading design concepts
- Visualized three desktop directions from Angel's screenshot and the
  existing type and color tokens. The concepts show a focused reading
  column, a persistent conversation outline, and an in-context source
  margin. All use the same synthetic conversation.
- Static concepts. Amber underlines in the mockups need to be limited to
  actual proof flags in any implementation. No application edit, tests,
  runtime measurements, status changes, or row IDs.

## 2026-11-17 — Where an answer's time goes; T26 refreshed (thinking control)
- Angel asked whether inference can be faster, since slow rows hold up
  every unmeasured setting; then "Refresh T26".
- Measured from the llama-server log of the TwIL-8B's row on the recording
  (27 requests, read while the run was in progress; timing lines only):
  reading the prompt, median 13.0 s for 4,138 tokens (298 tokens/s);
  generating, median 62.8 s for 1,417 tokens (22.5 tokens/s). Generation
  is 84% of server time. In the baseline run `…616dc5ee`, reasoning is
  190,219 of 195,874 characters the model wrote (97%).
- Checked on the installed llama-server (build 11669, `--help`):
  `--reasoning on|off|auto`, `--reasoning-budget N`, `--reasoning-effort`,
  `--chat-template-kwargs`, and `--spec-type` with `ngram-mod`.
- [T26](tickets/T26.md) refreshed, still a draft: Stage A is
  `row --extra-args`, the launch arguments in the header and the reuse
  key, `--arms baseline`, reasoning and launch in the comparison, the
  counting check under the flag, and the server's timings per item, all
  run on the recording. Stage B (per request) is unchanged in shape. Six
  decisions for Angel.
- Also noted for later: the 8B's `no_passages` arm running tonight under
  r5 sends the same 30 requests as the baseline, so its answers are more
  baseline repeats. T42's Stage B, comparing an arm's requests with the
  baseline's before generating, would have made it zero generations.
- **No code changed, no tests ran** (1326 stands); nothing under `src/`
  was touched while the row ran. STATUS: the T26 line. Not committed.
- Not verified: the timings are one model, one night; nothing about the
  27B; no thinking flag has been sent to a server.

## 2026-11-17 — T44 drafted (pinned notes)
- Angel: "Draft it". An Opus subagent mapped how memory works today
  (storage and triggers, the retrieval rule, packing, the gates, retry,
  forget, the API, the page, `chat`), read-only; this session checked the
  facts the brief rests on against the code.
- Added [T44](tickets/T44.md), a draft. A note is retrieved only on a
  shared content word (`storage/memory.py:285`), which is why "Please
  answer in Spanish" was not sent for an unrelated question (recorded
  2026-11-14). A pinned note is sent with every turn in its scope: only
  the user pins; a character limit per scope, shown, with a pin or edit
  past it refused; the block is required and counted first; the gates are
  the notes' gates; never in a search query. Stage A is the feature
  (schema v23: a pin table and `attempt_memory.pinned`). Stage B is an
  opt-in diagnostic with exact checks, since no evaluation path runs with
  memory on.
- Kept from the earlier reviews: the limit refused, not dropped (Hermes,
  Letta); the block's place as a decision, with the alternative named;
  exact checks to score whether a pin is followed.
- **No code changed, no tests ran** (1326 stands). STATUS gained the "T44
  drafted" row. Not committed.
- Not verified: everything under T44's "Not known".

## 2026-11-17 — Selection settings checked on the recording, with no model
- Angel: "Start the check". For each of the 30 T38 questions, the
  candidate passages were rebuilt from the recording under several `[web]`
  settings, through the pipeline with the replay transports. No model, no
  server, no network; a scratch script, not in the repository.
- **The method reproduces the stored run**: under the config's settings
  the rebuilt candidates equal the baseline replay's (`…616dc5ee`) for 30
  of 30 questions, in order. In that run the evidence allowance cut no
  question's candidates, so candidates and passages sent are the same set.
- **No existing setting brings in the passage en-revised-02 needed.**
  `selection = "anchors"`, `min_passage_words` 8, 15 and 25, `max_passages`
  16, 20 and 30, and `passage_words` 120 and 400 all leave it out.
  `max_passages = 40` offers it at rank 37 (7,240 words offered).
- **Why**: the revised ONS page has 71 passages; six of them, at positions
  3 to 8, state the 0.5% headline. By word match they rank 14th to 31st
  within the page, and the page gets about 3 of the 12 places. The
  question says "grow", "second quarter", "latest estimate"; the page says
  "increased", "Quarter 2", "revised". Crude stemming made the ranks worse
  (21st to 42nd).
- **`selection = "anchors"` looks harmful here**: a median of 5 candidates
  against 12, and en-value-01's answer text is no longer offered.
- By the loose match, the first passage holding the answer text is the
  first of some page read for 16 of 22 answerable questions and within
  the first five for 21. For en-revised-02 that match is the wrong
  "0.5%", as before: the loose count says 22 of 22 offered in every
  setting.
- No code changed; no tests ran (1326 stands). STATUS: one sentence added
  to the T23 line. Not committed.
- Not verified: nothing here was sent to a model. Whether any setting
  changes answers is a row's to show.

## 2026-11-17 — T43 built: the coverage trigger's rule is r5 (D44)
- Angel: "Approve as proposed" (T43's five decisions). Recorded as D44.
  The rule is named r5: T19's candidate table already uses r2 to r4.
- Built by an Opus 5.5 subagent from the brief, per Angel's instruction
  that implementation goes to a subagent and this session orchestrates.
  This session reviewed the diff, reran the suite, broke eleven behaviors
  one at a time, and sent one gap back (no test failed when the opener
  mark was not written to the stored record; a round-trip test now does).
- r5: a name of several words is mentioned by a passage that holds the
  whole name or every one of its own words; a sentence's first word that
  is only capitalized is not required of a name and is not an anchor
  alone; an acronym matches with or without its dots. `Term` gains
  `opener` and `also_in`, written only when set. r1 stays available by
  name. A run header records `coverage_rule`; a row does not reuse a
  trigger arm made under another rule. New `evaluation rule-table`.
- **Found and fixed:** a retry used to decide the trigger again under the
  current rule and setting. It now resends the stored form, rule and
  reason (D29: "a retry sends the same form").
- **1326 passed** under `uv run pytest -q -p no:cacheprovider -W error`
  (1303 before, 23 new). No frontend change.
- **The table** (`measurements/2026-11-17-t43-rule-r5-stored-runs.md`, no
  model call): 9 run files, 246 turns, all recomputed from their databases
  and equal to their stored records. r1 fires on 22 turns, r5 on 7: the
  same 7 D12 unanswerable turns, and none of r1's 15 on the T38 set. The
  91 files under `evals/runs` were hashed before and after: unchanged.
- Chat's default behavior changed: `no_passages` now decides under r5.
  STATUS: the default-behavior line, the T43 row (built), two unverified
  notes added (`search/coverage.py:261`, `:315`) and `context.py`'s moved
  to line 421. README: the rule and the new command.
- No live model, provider, page or judge call; no row; no row ids. Not
  committed. Yours to run: the row command in T43, on both models.
- Not verified: no answer has been generated under r5; the two readings
  marked `# UNVERIFIED:`; part 2 never decides on the stored runs.

## 2026-11-17 — T43 drafted (trigger rule r2); the 27B row stopped at Angel's request
- Angel asked for the brief and for the 27B run to be stopped, to resume
  it at night. The row was interrupted as Ctrl-C would (`kill -INT` to
  its Python process) during the bare arm, question 7 of 30. It stopped
  the llama-server it had started; no such process is left. The 27B's
  probe run is complete and will be reused; the partial bare run file is
  kept and is not reused.
- Added [T43](tickets/T43.md), a draft. Both wrong firings on the
  recording come from how a name is tested: a name of several words must
  appear whole ("Baloncesto Superior Nacional de Puerto Rico"), and a
  sentence's first word that is not a stopword is taken into a name
  ("Cuántos Balones de Oro"; also Cuántas, Cuánto, Cuáles, Quiénes, Dónde,
  Según, Tras, Durante, Whose, According, After, During, Since). T24's
  answer-side check already handles both.
- Counted from the stored coverage records of 9 run files, no model call:
  r1 fires on 7 of 8 D12 unanswerable turns and on 15 of 182 other T38
  turns; the proposed r2 on the same 7 and on 2. The 13 removed are
  es-event-03 (7 runs) and es-false-01 (6 runs). The 2 left are
  en-value-01, anchor "US" where pages write "U.S.". A scratch script made
  the count; the brief requires the built rule's own table.
- **No code changed, no tests ran** (1303 stands). STATUS gained the "T43
  drafted" row. No model or provider call by the agent. Not committed.
- Not verified: the r2 count approximates the first-word part from the
  question text; whether r2 lets through a case r1 caught.

## 2026-11-17 — First recording and the TwIL-8B's replayed row, reviewed
- Angel ran both commands of T42. The recording
  (`evals/runs/2026-11-17-local-web_auto-59f6017f.web`): 174 responses (30
  searches, 144 page requests), 11 MB, hashes match, the search key in no
  file; its 26 gzip bodies checked mid-run are the undecoded bytes. Row
  files: `measurements/2026-11-17-row-TwIL-8B-Q8_0-verbose.md` (live, the
  recording run) and `…-verbose-2.md` (replayed). Replayed run ids:
  baseline `…616dc5ee`, `no_passages` `…605273b1`, repeats `…96d171e6` and
  `…1311e788`. No request was missing from the recording in any arm.
- **On identical pages, four runs (the live one and three replays) give the
  same label on 28 of 30 questions.** Of the two that differ, one is the
  model (es-notyet-01: fabricated three times, abstained once) and one is
  the judge (en-value-01: one reply it could not parse). The 2026-11-15
  live pair differed on 7 of 28.
- **The `no_passages` trigger fired twice, both on Spanish questions the
  baseline answered correctly from the same pages in all three runs**
  (es-event-03 correct → abstained; es-false-01 premise rejected →
  unclear). Reasons: the name "Baloncesto Superior Nacional de Puerto
  Rico" is longer than the pages write it, and the name "Cuántos Balones
  de Oro" took in the question word. It fired on none of the four
  unanswerable questions. Both withheld answers were written in English.
- **The two questions wrong in every run are retrieval, not the model.**
  en-revised-02: the revised ONS page was read (71 passages); the two
  passages stating the 0.5% headline were not among the 12 sent.
  es-revised-01: the revised 1.9% is on no page read; one page sent is
  from 2024. The model reported the first estimates it was given, and D8
  passed them.
- **"Answer text sent" overstated**: it reports 22/22 for the baseline,
  but for those two questions `must_contain` ("0.5", "1.9") matched other
  figures. It is labeled a lower bound; here it was not one.
- **Two arms' timings are not comparable**: the Mac slept repeatedly
  from 02:29 local (`pmset -g log`; system sleep is set to 1 minute). The
  `no_passages` arm took 194 minutes and repeat 2 took 300 for about 73 and
  83 minutes of generation, each at about twice the per-answer time of the
  other runs with the same amount of reasoning text.
- No code changed and no tests ran in this review; the suite stays at 1303.
  STATUS: two rows added under "Qualified on", and the T42 line updated.
  The 27B's replayed row was still running. Not committed.
- Not verified: the answers were read for five questions only; the judge's
  labels for the rest were taken as written.

## 2026-11-17 — T42 Stage A built: a row can record its web and rows can replay it (D43)
- Angel: "Approve as proposed" (Stage A, and the proposed answer to each of
  T42's seven decisions). Recorded as D43.
- `row --record`: the baseline arm saves each search and page response it
  receives in `<run>.web/` beside its run file (ignored by git). Request
  headers are not written; a provider error that repeats the key has it
  replaced. `row --replay <recording>`: every harness arm runs chat's path
  with both transports answering from the recording and both clocks at its
  time. A request it lacks is sent nowhere: that question is not generated,
  is left out of every column, and is counted.
- A replayed row is dated by its recording (gold age, `valid_until`), is
  refused on another question set, and refuses an arm that changes what is
  requested. A live step never reuses a replayed run, nor the reverse.
  `compare` and the repeats table say which web each run had.
- New `evaluation/recording.py` and `tests/test_replay.py`. Changed
  `row.py`, `run.py`, `steps.py`, `report.py`, `__main__.py`; `Controller`
  takes `now`; `WebSearch` takes `now` and has `wrap_transports`; the search
  client and the fetcher have a `wrap` seam, unused outside a recording
  row. No dependency, schema, default or setting change; `chat` and `serve`
  send what they sent.
- **1303 passed** under `uv run pytest -q -p no:cacheprovider -W error`
  (1289 before, 14 new). Nine behaviors were each broken once and a test
  failed each time. No frontend change.
- Fixtures only. No live model, search provider, page or judge call; no
  recording made; no row; no row ids. Not committed.
- Differs from the draft: a live run's header gains no field (no
  `web_source` means live), so a row with neither flag is unchanged.
- Chosen while building, listed in T42 "Built and checked": the first
  response to a request is the recording's; clocks stand still under
  replay; `--also-web-on`, `max_results` and `max_pages` are refused on a
  recording; `--record` reuses a baseline only with its finished recording.
- Not verified: two `# UNVERIFIED:` notes in `evaluation/recording.py`
  (now in STATUS); the manifest's own fields are outside its hash;
  everything under T42 "Not known". STATUS: the T42 row moved from drafted
  to built, and `fetch.py`'s note moved to line 274.
- Not built: Stage B. Yours to run: the two commands in T42.

## 2026-11-16 — T42 drafted (replay evaluation); a second agent's review weighed
- Angel pasted another agent's seven-part proposal and asked that it be
  analyzed before the brief, keeping what is useful. Its claims about the
  code were checked: retry is the last turn on its own binding; recall
  reads one conversation; there is no index over messages; a run's
  database keeps every passage of each page read. Those hold. Wrong or
  unchecked: D9 cited as a data boundary; an SQL syntax check "in the
  standard library" (there is none without running the statement); two
  DeepSeek Harness discussion numbers and Prime Agent's "L0–L3" were not
  verified.
- Kept from it: replaying Angel's own corrected turns (by reference, local
  models and exact checks only; noted in T42 as a later brief); a search
  over stored messages across conversations that returns stored text and
  calls no model; exact checks of a pinned constraint (answer language,
  no links) as the way to score pinned context without a judge; where a
  pinned block sits in the request as a variable to measure.
- Not kept: a conversation tree (it changes turn order, aliases and
  D28/T29/T30 for a comparison that replay gives); a brief frozen per
  conversation; sending an earlier answer back to a model as context.
  Its playbooks and section-aware library repeat the earlier proposal.
- Added [T42](tickets/T42.md), a draft: record the search and page
  responses of one Web Auto arm, rerun arms on the recording. It covers
  five of the twelve unmeasured tickets' settings; for the rest it gives
  only the run-to-run spread. Seven decisions for Angel. STATUS gained
  the "T42 drafted" row.
- **No tests run; no code changed** (last recorded: 1289 passed, T41).
  No model call, no search, no row ids. Not committed.
- Not verified: everything under T42's "Not known".

## 2026-11-16 — Research-loop idea saved; a second look at other harnesses
- Angel: "save this idea for later." The message-level research loop (an
  "important" switch; the controller runs a bounded search, extract and
  check loop; the model extracts and writes, and never reviews itself) is
  saved as [a proposal](proposals/2026-11-16-deep-research-loop.md): the
  steps, the two risks, five decisions it needs and the smallest first
  step. Not a brief; it authorizes nothing.
- Angel asked again for ideas drawn from other harnesses. Four research
  agents read primary repositories and documentation: Prime Intellect
  (verifiers, RLM, Prime Agent), DeepSeek Harness and its API guides,
  Hermes Agent, pi, llama.cpp's server README at master, Letta, Mem0, Zep,
  GEPA, MIPROv2 and six open research loops. Pages were read through a
  summarising fetch tool; nothing was installed or run. The ideas were
  given in the session and are not in a file.
- Checked in the code: no request uses constrained output, token
  probabilities, a seed or a reasoning control; evaluation rows search
  live; a large attached file is selected against the message.
- **No tests run this session** (last recorded: 1289 passed, T41). No
  code, config, default, schema or STATUS row changed. No model call, no
  search through the harness, no row ids.
- Not verified: which llama-server features read at master exist on build
  11669; every expected benefit of every idea.

## 2026-11-16 — Researched the next capability milestone
- Angel asked for next steps and feasible ideas inspired by Prime Intellect,
  Hermes Agent, Pi and DeepSeek Harness. Reviewed the current STATUS and
  DECISIONS, prior capability/direction reviews, and the controller, context,
  memory retrieval, library, search, export and diagnostic paths. Checked
  the four projects' primary repositories/documentation, Prime Verifiers
  and Tavily's current search documentation; none was installed or benchmarked.
- Added [the proposal](proposals/2026-11-16-next-capabilities.md). Recommended
  explicit pinned project context first, then bounded comparison/recent-change
  research, section-aware local knowledge and tested reusable procedures.
  Existing project scopes, system prompts, memory/example mechanisms and
  diagnostics are recognized as foundations rather than proposed anew.
  Task acceptance checks and an offline restore exercise accompany the path.
- The proposal separates current T37/T39 qualification work from new features,
  explains how the first stages can work without native model tool calls,
  and preserves attempt ceilings, destination rules and Delete/Forget semantics.
  It authorizes no implementation, dependency, schema, external-payload or
  default change. E16, desktop packaging and D3 deferrals remain unchanged.
- **No tests or harness model runs in this research session; no evaluation
  row IDs or new measurements.** The preceding 1289-test result remains T41's.
  Only the proposal and this history entry changed; STATUS rows did not move.
  Tavily and both feature defaults are unchanged. External projects were
  inspected through documentation only. Proposed benefits, performance and
  compatibility with the local models remain hypotheses for future tests;
  no implementation guesses were added to code.

## 2026-11-15 — T41 zero-source wording tightened; both models rerun
- Angel authorized explicit no-source-text wording, coverage explanations
  limited to the missing term, synthetic regressions and both local reruns.
  The shared no-evidence renderer now separates the recorded retrieval
  outcome from text available to the assistant, preserves passage counts
  and limits the lookup explanation to two short sentences. It forbids
  invented excerpts/filtering details, relevance conclusions and expansion
  of a missing term into a missing topic or specification. Budget exclusion
  explicitly does not mean failed retrieval. Source-bearing instructions,
  persisted reasons, coverage/selection rules, schema and defaults stay put.
- T41 now has **18 fixture cases** across both adapters, with live opt-in.
  Added numeric-term coverage (the withheld fixture contains the torque
  answer but lacks “9.4”) and refusal before search/fetch when the required
  block cannot fit. Lifecycle assertions check counted/dispatched guidance,
  reopened retries, original passage counts, no excluded text/alias leakage,
  no retry retrieval and the frozen two-attempt ceiling. Existing budget,
  history and memory fixtures account for the longer required block;
  oversized page fixtures remain larger than the allowance.
- Final code: **336 focused passed; 1289 passed** under
  `uv run pytest -q -p no:cacheprovider -W error`, with a temporary uv cache
  and permission for loopback fixture servers. No frontend change/run.
- Preserved development candidates: `t41r2_20261116T004955Z_21766867`
  (9 passed/9 skipped per model, 28 completed answers, rejected for wording);
  `t41r3_20261116T011409Z_527f22e5` (rejected early, six completed answers,
  a seventh dispatched attempt interrupted/unfinalized, Qwen not started);
  and `t41r4_20261116T012055Z_3e3d3ddb` (9 passed/9 skipped per model,
  28 completed answers). In the complete r4 matrix, both models correctly
  distinguish budget exclusion and no supplied text; TwIL adds one broader
  relevance phrase in coverage. Failures remain in their original artifacts.
- Final clarification: `t41r5_20261116T014639Z_a866715f`, with explicit
  prohibition of relevance conclusions. **4 passed, 4 skipped, 10 deselected
  per model; eight counted attempts/eight generation requests**, all stopped
  normally. All eight final coverage answers preserve the count, missing
  term and absence of source text. TwIL has minor pronoun/grammar awkwardness.
  Non-coverage generations were not repeated on this last revision; their
  results are separately attributed to r4. [Full review](t41-followup-review-2026-11-15.md).
- Both models use build b11669-620d2225c, one slot, observed capacity 24576
  and unchanged launch/sampling settings. Closed-store audits of r4/r5
  confirm identical retry bodies, correct reasons, no sent aliases and
  unchanged store hashes. Actual test-adapter HTTP requests are 146 per
  model in r4 and 65 in r5; these exclude launcher probes and are not counter
  call totals. Native input counts remain estimates. Both runs' source/config
  hashes stay fixed during evaluation; all driver-owned servers stop.
- Original T40/T41 artifacts and earlier candidates retain their hashes.
  Tavily, `fresh_pages = "cached"`, `evidence_fit = "stop"` and result
  dates off remain unchanged. No personal store, live search, hosted
  provider/judge, Phase 0 benchmark or new factual-evaluation row was used.
  STATUS, the T41 brief and validation guide now link the follow-up review.
- Deferred/unverified: repeated sampling, other languages, broader and
  configured-budget T37/T39 validation, default activation and minor prose
  polish. The reused English cases do not establish a general accuracy score
  or paired causal effect. No guessed measurements or new implementation
  assumptions requiring `# UNVERIFIED:` markers.

## 2026-11-15 — T41 run on both local models; mechanisms pass, wording needs work
- Angel explicitly asked the agent to run the evaluation on both models.
  Ran the existing T41 live regressions sequentially on
  `TwIL-8B-Q8_0-verbose.gguf` and `Qwen3.8-27B-UD-IQ3_XXS.gguf`, using
  llama-server `b11669-620d2225c`, one slot and observed capacity 24576.
  Run id: `t41_20261116T001149Z_190e1447` (UTC timestamps fall on Nov 16;
  local date Nov 15). [Review](t41-results-review-2026-11-15.md).
- **7 passed, 7 intentionally skipped per model; 14 passed, 14 skipped
  total.** Six English lifecycle cases generate an initial answer and a
  reopened retry; the seventh check only counts the pre-search bound.
  **24 counted attempts / 24 generation HTTP requests**, all completed
  with finish reason `stop`. The full 1285-test fixture suite was not
  rerun for this artifact/documentation-only session.
- Reviewed all 24 answers and audited twelve closed synthetic stores
  read-only, with unchanged store hashes. Both runs retain the correct
  reasons, zero sent passages/aliases and identical initial/retry
  generation bodies. Tests verify no retry retrieval and no third
  dispatch. No personal store or real search/page source was used.
- TwIL's four budget answers acknowledge the budget but invent partial
  excerpts or relevance-filter details; one adds unsupported general
  torque ranges. Both coverage answers claim the withheld passage lacked
  torque information, though it contains 40 Nm and lacks only the model
  name. Qwen's four budget answers are correct; its coverage retry makes
  the same false broadening. Its first no-match answer adds a lore claim
  not independently verified here. Passing mechanism assertions and empty
  or absent D8 results are not semantic approval of these answers.
- Preserved logs, requests, synthetic stores, runtime snapshots, audits,
  readable answers and per-model reviews under
  `evals/runs/t41_20261116T001149Z_190e1447/`. A one-off artifact driver and
  read-only pytest observer use the existing launcher/tests; no production
  or test code changed. Each test transport records 115 actual HTTP
  requests, including 12 generation requests; launcher probes are excluded
  and counter-call totals are not inferred. Native counts remain typed
  estimates despite matching reported processed plus cached prompt counts.
- Recorded runtime identities/launch settings stayed stable; source and
  config hashes are unchanged. Both driver-owned servers were stopped.
  Tavily, `fresh_pages = "cached"`, `evidence_fit = "stop"` and result
  dates off remain unchanged. Original T40 artifacts are untouched. No
  hosted provider/judge, Phase 0 benchmark or new evaluation row.
- STATUS, T41 and the validation guide now record the live results.
  Deferred: a tighter zero-source/coverage explanation, repetitions and
  other languages, broader/configured-budget T37/T39 validation and default
  activation. This one English run is not a paired before/after score.
  No guessed measurement or new implementation assumption.

## 2026-11-15 — T41 no-evidence guidance distinguishes budget exclusion
- Angel authorized the wording fix and synthetic regressions after the
  T40 answer review. [T41](tickets/T41.md) scopes the per-turn model-input
  change. Retrieved material excluded by the budget now has its own
  introduction; empty, failed and no-match lookups keep their actual
  reason. All no-passage forms explain the limitation, discourage global
  absence claims and identify general knowledge.
- `search/pipeline.py` includes the longer introduction in the pre-search
  admission bound. `context.py` and `labels.py` use honest no-passage
  labels/notes. The existing persisted reason is unchanged, so retries
  after reopening keep the distinction without new retrieval. No schema,
  source-bearing instruction, ranking or selection-rule change.
- `tests/test_no_evidence.py`: 14 new regressions across fixture
  OpenAI-shaped and llama-server adapters, with synthetic stores/pages.
  Covers stop/pass-over budget exclusion, empty/failed/no-match lookup,
  coverage withholding, stored unsent aliases, counted requests, reopened
  retries, the third-attempt refusal and pre-search bounds. Existing
  web/library/attachment tests expect the corrected words.
- **1285 passed** under the strict Python command
  (`uv run pytest -q -p no:cacheprovider -W error`), using a writable
  temporary uv cache and permission for loopback fixture servers. No
  frontend change or frontend suite run. No live model, Tavily, hosted
  judge or Phase 0 run; no evaluation row ids or fabricated measurements.
- Tavily, `fresh_pages = "cached"`, `evidence_fit = "stop"` and result
  dates off remain unchanged. The original T40 artifacts are preserved.
  STATUS records fixture completion; the brief/validation guide document
  the opt-in local check. Revised-answer quality on both local models,
  broader T37/T39 validation and default activation remain unverified or
  deferred. No guessed implementation assumption needed a new marker.

## 2026-11-15 — T40 local results reviewed; both defaults remain off
- Angel ran both models and requested a review of results/answers before
  enablement. Reviewed TwIL run `t37-t39_5e3afceeb2fd465e9a9cf3fcead456e3`
  and Qwen run `t37-t39_d5bafbc088fe4dcbb6764f0909cbc465`, both on
  b11669-620d2225c, one slot, capacity 24576, one repetition per model.
  [Full review](t37-t39-results-review-2026-11-15.md) records provenance,
  answer judgments, accounting and the remaining enablement checks.
- All 90 checked records per run passed (540 assertions each); all 28
  attempts completed. Read all 48 synthetic databases in read-only mode:
  quick checks passed, all 80 turns' source snapshots/aliases matched,
  and all 28 attempts matched their records. All 52 original artifact
  files retained their hashes. No original report or result was rewritten.
- T37: all four rechecked changed-page answers correctly cite 4.2; all four
  cached controls still cite the old 4.1. T39: all four initial pass-over
  answers and all four retries correctly cite 40 Nm. The retries resend
  identical messages with no retrieval; a third attempt is refused. Three
  TwIL exact-literal misses are U+202F spaces, not incorrect torque values.
- Baseline no-evidence answers abstain from a torque but overstate what was
  searched/absent, most strongly TwIL Spanish. The prompt states that no
  passage fit; retrieved material actually contained the answer. Proposed
  a separate no-evidence wording improvement, not implemented here.
- Metrics reconcile per run: 180 counter calls, 285 HTTP requests during
  counting, 75 tokenizer-cache hits, 461 adapter HTTP requests, 14 counted
  attempts/dispatches. All native admitted counts remain estimates; they
  match server processed+cached totals in all 28 attempts. JSONL usage is
  null, while SQLite retains unverified server counters; 13/14 attempts
  per model report cache reuse. No zero-usage/reuse conclusion is inferred.
- Recommendation: implementations ready for controlled opt-in trials on
  these two models; further validation before changing global defaults.
  T39 needs broader/configured-budget and coverage checks. T37 needs actual
  HTTP revalidation/cost and generated stale-source/304 answer checks.
  No feature implementation defect was demonstrated. Provider dates were
  not tested. Saved defaults verified as cached/stop, result dates off,
  Tavily retained; runtime UI overrides were not inspected or changed.
- Documentation only: result review, STATUS, T40, validation guide and
  capability follow-up. **No new test run**; the preceding strict suite was
  1271 passed. No new harness generation, search, hosted judge or Phase 0
  run, and no broad factual-evaluation row added. No guessed measurements.

## 2026-11-15 — T40 local T37/T39 diagnostic runner built; live runs pending
- Angel authorized an opt-in runner with synthetic stores and controlled
  sources, retaining Tavily and the defaults. Added `docs/tickets/T40.md`
  for the synthetic model requests and implementation scope.
- `evaluation diagnose --model <GGUF>` uses the existing launcher;
  `--binding local` uses an already-loaded model. Detecting loopback
  bindings only, with counting/generation on the same origin. A requested
  file and subsequent identity/build/template/capacity are checked. The
  command stops only a server it starts; failure/interruption keeps partial
  artifacts. No personal store, library, memory, judge or live search call.
- `evaluation/diagnostic_sources.py` runs the actual Tavily client and
  fetcher on injected transports, with explicit fixture dates/cache time.
  `evaluation/diagnostics.py` runs English/Spanish cached/recheck and
  stop/pass_over pairs. T39's allowance comes from full native request
  counts, with fixed candidate order; unknown/unavailable counting or an
  unusable gap stops the run. Neither configured allowances nor defaults
  are changed. Cache and attachment controls count/admit without generation.
- Each primary repetition has 14 generative attempts, including T39 retries
  after reopening the synthetic store with `evidence_fit = stop`. Checks
  cover stored passages/aliases, unchanged retry requests, no retry retrieval
  and refusal of a third attempt. `--repeat` repeats both primary arms.
- Each unique output folder keeps JSONL, synthetic databases and a Markdown
  report. Records separate counter calls, counting HTTP requests, tokenizer
  reuse, model-adapter HTTP requests, fixture search/page dispatches,
  generative attempts and time to first visible text. All token counts retain
  exactness. Launcher probes are explicitly outside adapter totals. Literal
  answer/citation observations are separate from mechanism checks and never
  presented as a semantic verdict.
- Tests: **1271 Python passed** under the strict no-cache/warnings-as-errors
  command, including **18 new diagnostic regressions** and the existing
  **39 T37/T39 cases**. The first targeted run's launcher fixture was blocked
  by the sandbox's localhost bind restriction; the permitted full run passed.
  Failure regressions cover model changes, external/mismatched endpoints,
  missing native counting, impossible calibration, failed generation,
  failed controls, launcher cleanup, and a missing conditional request.
  The acceptance test is runnable with `--binding=<name>`; none ran live.
- Updated the validation guide, README, capability follow-up and STATUS's
  new T40 row. Checked the local binding and both configured GGUF names
  without HTTP. Saved values still resolve to Tavily, `fresh_pages=cached`,
  `result_dates=off`, `evidence_fit=stop`. Existing cleanup changes preserved.
- No evaluation row ids or local-model measurements produced. No new guessed
  measurements or provider assumptions. Live qualification, answer review,
  broader quality comparisons and default activation remain deferred.

## 2026-11-15 — T37/T39 interaction regressions retained after cleanup review
- Angel authorized the missing interaction regressions after first checking
  the recent changes, with Tavily retained and both features left off.
  Reviewed commit `1498793` and the current cleanup/removal work, including
  the shared test helpers, settings projection, selector and packer. Those
  changes preserve these behaviors; the requested interactions had not
  gained regression tests.
- `tests/test_fresh_pages.py`: six additional cases (23 total). T36
  replacement pages and T22 second-search pages each run under both cached
  and recheck modes; assertions cover within-TTL request counts, fetch
  status and selected old/new text. Also covers Last-Modified-only 304
  revalidation and offline refusal of forced rechecks for cached and
  uncached pages. All search/page traffic uses fixture transports.
- `tests/test_evidence_fit.py`: two additional cases (16 total), using a
  synthetic Markdown attachment and the typed fixture-word estimate. A
  whole file stays in file order even when its first section is outside
  the ranked pool; a partial file passes over the oversized first section
  and sends the later one as S1. Both retain the attachment exemption from
  D29 and check the complete request's count and admission bound.
- Updated both briefs' test counts/coverage, the prior capability assessment
  and [the local-validation plan](t37-t39-local-validation.md). The next
  step uses controlled source transports and a real local model/counter,
  one model and one changed setting per comparison. The present tests do
  not become live-model tests merely by passing `--binding=local`; the
  diagnostic driver and live runs are still future work.
- Tests: **39 T37/T39 passed**, then **1253 Python passed** under strict
  warnings/no pytest cache and **206 frontend passed**. The first full
  Python run was blocked by the sandbox's localhost bind restriction and
  a resulting socket warning; the permitted rerun passed in full. One new
  fixture assertion was corrected to exclude the oversized section text,
  not the shared document title. Documentation/diff whitespace checks pass.
- Saved config checked without printing credentials: Tavily, `fresh_pages
  = "cached"`, `result_dates = "off"`, `evidence_fit = "stop"`.
  No application, default, config, schema, dependency or STATUS row changes.
  No live llama-server/model, Tavily, hosted judge, personal store, Phase 0
  benchmark or run/row IDs. No new code guesses. Local performance and
  answer-quality qualification remain unverified; activation stays deferred.

## 2026-11-15 — Greenfield design for a fully disconnected harness
- Angel asked what to build for small local models if Internet or frontier
  access disappears. Compared the current offline, computed, library,
  export and evaluation paths with the earlier resilience review, E16
  and the TwIL-8B row. The earlier review already proposed a recovery
  bundle, durable tasks and tested skills.
- Proposed a locally usable reference reader and task record, portable
  collections with explicit coverage and source versions, outputs checked
  by tools or source spans, and an evaluation run entirely on the local
  machine. Proposed proving one cold-start manual workflow before desktop
  packaging or a general tool loop.
- Design only. No test suite, model, provider, recovery drill or Phase 0
  benchmark ran. No new row IDs or qualification. Application, tests,
  defaults and STATUS were untouched.

## 2026-11-15 — Cleanup audit follow-up on the current working tree
- Reviewed removable code and duplicated logic in the working tree, including
  its uncommitted changes. Proposed local deletions and shared logic for the
  stored evidence-block predicate, runtime settings projection, source grouping
  and evaluation reuse. The E12 selector branch has no production callers and
  has a copy at `pre-archive-e-series`. The legacy report metrics have explicit
  compatibility tests. `/thin` remains a supported fallback under T11.
- Reproduced a separate T38 reuse defect with synthetic run records and a
  simulated date. On 2027-02-06 the current set has 29 runnable questions and
  the same file hash as before expiry. `reusable` still accepts a complete
  pre-expiry file with 30 items. A proposed fix would compare the current
  runnable set when matching factual arms and keep the packing probe reusable.
- Strict Python rerun: 1234 passed, 18 deselected after those tests could not
  bind loopback in the sandbox. A socket warning from the full run cleared
  on the restricted rerun. Frontend typecheck passed and 211 tests passed.
  The eight Phase 0 fixture tests were blocked by the same loopback restriction.
  No live binding, benchmark, personal store or new row IDs.
- Proposals only. No application, test, default, decision or STATUS row moved.

## 2026-11-15 — `/thin` removed (D42)
- Angel, asked what removing it would affect and then: "Remove /thin".
  D42 records it; it amends D3's wording and T11's "stays, frozen".
- Gone: `src/chat_harness/web/index.html` (785 lines), the `/thin` route
  and `thin_csp` in `api.py` with the three imports only they used,
  `frontend/src/test/thin.test.ts` (5 tests), the thin test in
  `tests/test_api.py`, the policy test and two lines in
  `tests/test_ui_serving.py`, the file-access line in `vitest.config.ts`,
  README's paragraph and STATUS's "`/thin` fixed" row.
- Both deleted files matched the last commit, so the page as it was is
  in the repository's history.
- With the bundle missing, `/` still answers 503; its text now says to
  restore the committed bundle or run `pnpm build`, where it named
  `/thin`. No API route changes: the page called only routes the React
  interface calls too. The bundle was not rebuilt; none of these files
  is in its digest, and the digest test passes.
- Tests run, full suites: **1245 Python passed** (warnings as errors, no
  pytest cache; 1247 before, less the two thin tests); frontend
  typecheck clean and **206 passed** in 22 files (211 in 23 before);
  Phase 0 runner 8 passed. No model call, no llama-server, no live
  provider, no personal store opened, no row ids. Checked in no browser.

## 2026-11-15 — The audit's remaining duplicates merged
- Angel chose "Merge the rest": the eight duplicates the entry below lists
  as untouched. No request to a model, stored row, default, setting or
  contract changes; no ticket brief (AGENTS: a paragraph and this entry).
- `config.choose_binding` serves `HarnessConfig.binding` and
  `Controller.binding`. It keeps the config's reading; the controller's
  differed only for a default binding named by the empty string, which
  the config refuses unless a binding has that name.
- `Controller.reset_cache(name)` holds the check, the erase and the
  `--cache-ram` line; `serve` returns its lines and `chat` prints them.
  The CLI's output is the same three cases, line for line.
- `row._also` is the one parser behind `--also-web` and `--also-context`;
  each flag keeps its own messages. `storage.memory.resolve_id` is the one
  id-prefix lookup behind `MemoryStore.resolve` and the candidates'.
- The compare report's three "Differs" blocks are one loop and its
  `[web]` and `[context]` loops are one. Checked by rendering comparisons
  of the stored judged runs of 2026-10-27, 2026-11-09 and 2026-11-15, and
  of in-memory headers differing in every kind of line, before and after:
  292 lines, byte for byte the same. No database was opened.
- `memory.plain` is the one accent fold (`extraction._fold` and
  `sent.fold` call it); `computed`'s month table and `entities`' date
  words are built from `grounding._MONTHS`. The tables, the month regex
  and the folds of nine sample strings were compared before and after:
  identical.
- Page: `components/Tabs.tsx` is the one tab strip (the inspector's and
  the Runtime sheet's); `SettingsPanel` renders its `[web]` and
  `[context]` switches from two row tables, one row per setting. Compared
  before and after in jsdom: the panel's markup in five states, the 19
  `PATCH /api/settings` bodies (one per control), and both tab strips
  under arrow keys, wrap, another key and a click: 17 of 17 the same. The
  comparison's test file was temporary and is removed. Bundle rebuilt:
  `index-WZHTGmTR.js` 518382 bytes, `index-C36thbni.css` 55072 bytes;
  52 source files.
- STATUS: `extraction.py:79` is `:78`.
- Tests run, full suites: **1247 Python passed** (warnings as errors, no
  pytest cache); frontend typecheck clean and **211 passed** in 23 files;
  Phase 0 runner 8 passed. No model call, no llama-server, no live
  provider, no personal store opened, no row ids. Checked in no browser.
- A new page-switchable `[web]` setting is now added in four places, not
  five: the field in `config.py`, `WEB_SWITCHES`, `types.ts`, and a row in
  `SettingsPanel.tsx`.
- Not done: `/thin` (Angel's decision). Left as the audit left them: the
  maintenance derive and extract loops, `TurnPanel`'s two branches and the
  two binary searches in `context.py` (stored strings, or what a model is
  sent).

## 2026-11-15 — The audit's removals and merges applied (all except `/thin`)
- Angel chose "All except /thin" of the audit below: its steps 1 to 4. No
  request to a model, stored row, default, setting or contract changes;
  no ticket brief (AGENTS: a paragraph and this entry).
- Removed, none with a production caller: `coverage.ANCHOR_KINDS`;
  `JobTables.attempt_counts` and `AttemptCounts`; `WebSearch.skipped`;
  `SearchResult.score` (parsed, never read); the E12 `context_fields`
  option of `passages.select`, with the second score it carried (the
  default selection compares one BM25 score, as it did: the second was
  always 0.0); `report._LEGACY_METRICS` and the "older probe" note. A run
  file that names `first_token_s` or `count_requests` would now show "—"
  for those cells; none in `evals/` or `measurements/` does.
- One definition where there were two: `InvalidReply` and `_QUOTES` (now
  extraction's, imported by `maintenance`, which no longer catches two
  classes); the loopback test (`config._loopback`, used by `policy`; the
  brackets it strips never reach `urlsplit(...).hostname`, checked over
  19679 parsed URLs on Python 3.13.12); `_stem` (row's, imported by
  `evaluation/__main__`). `api._settings` builds the page's `[web]` values
  from `Controller.settings()`, so `WEB_SWITCHES` is the one list; the
  JSON keys and their order are unchanged.
- Tests: `events`, `occurrences` and `until` moved to `tests/support.py`
  (five, three and two copies). Three `context_fields` tests removed and
  two no longer parametrized over it; the evidence replay test builds its
  selection directly. The legacy-name assertions became "a run that did
  not record them" assertions, so the "—" cells are still checked.
- Page: `Composer`'s unused `onReset`, `RuntimeSheet`'s `closeRef` and the
  `.wide` rule removed; `request` and `upload` share one `send`; one
  `plural` and one `sizeText`. Bundle rebuilt (`pnpm build`):
  `index-cFRJ-hrA.js` 520499 bytes, `index-C36thbni.css` 55072 bytes.
- Docs: STATUS's "Unverified assumptions" matches the code again (six
  line numbers, two entries added); README's `row` example names the
  current row models; the `Controller` docstring on `source_guards`.
- Tests run, full suites: **1247 Python passed** (warnings as errors, no
  pytest cache; 1252 before, less the five removed cases); frontend
  typecheck clean and **211 passed** in 23 files; Phase 0 runner 8 passed.
  No model call, no llama-server, no live provider, no store opened, no
  row ids. Checked in no browser.
- Not done: `/thin` (Angel's decision). The audit's other duplicates were
  not in its numbered steps and are untouched: the binding choice in
  `config` and `controller`, `also_web`/`also_context`, the two
  `resolve()`, reset-cache in `cli` and `api`, the compare report's
  "Differs" blocks, accent folding and month names, the two `tabKeys`,
  and `SettingsPanel`'s hand-written rows.

## 2026-11-15 — Audit: removable code, duplicated logic, stale assumptions (no implementation)
- Angel asked for an audit of unnecessary complexity, duplication and
  assumptions that no longer hold, with the smallest behavior-preserving
  changes proposed. Read AGENTS, STATUS, DECISIONS, `src/`, `frontend/src`,
  `tests/` helpers and the docs that restate code. Nothing was removed or
  merged; the proposals are in the session's report and wait on Angel.
- No duplicated subsystem: `chat`, `serve` and the evaluation runner all go
  through the controller. Found with no production caller:
  `coverage.ANCHOR_KINDS`, `JobTables.attempt_counts` and `AttemptCounts`,
  `WebSearch.skipped`, the E12 `context_fields` branch of
  `passages.select`, `report._LEGACY_METRICS` (no run file in `evals/` or
  `measurements/` has the old names), and in the page `Composer`'s
  `onReset`, `RuntimeSheet`'s `closeRef` and the `.wide` rule.
- Stale: STATUS's "Unverified assumptions" list (five line numbers moved;
  `search/fetch.py:271` and the date format at `search/tavily.py:29` are
  not listed); README's `row` example still names the 9B Q6_K and 27B
  Q4_K_M files; the `Controller` docstring says `source_guards` is off by
  default for evaluation runs, which have passed True since the plan of
  2026-11-08.
- `/thin`: about 980 lines with its tests and policy. The bundle is
  committed and checked against the sources, so `/` needs no build either.
  T11 froze the page by decision; removing it is Angel's.
- Tests run, full suites: **1252 Python passed** (warnings as errors, no
  pytest cache); frontend typecheck clean and **211 passed** in 23 files.
  No model call, no llama-server, no live provider, no store opened, no
  row ids.
- Application code, tests, defaults, DECISIONS and STATUS unchanged.

## 2026-11-15 — T37 and T39 reviewed before further implementation
- Angel asked to review what had already been built for fresh-page
  revalidation and selection past an oversized passage before implementing
  anything further. Read AGENTS, STATUS, DECISIONS, both briefs, current
  implementations, controller/store integration, settings and regressions.
- Both requested behaviors are already implemented and switchable: T37's
  `web.fresh_pages = "recheck"` and T39's `context.evidence_fit =
  "pass_over"`. The saved local config still selects Tavily and uses
  `fresh_pages = "cached"`, `result_dates = "off"`, `evidence_fit =
  "stop"`. Only those config values were printed; runtime switch overrides
  were not inspected. No setting was changed.
- No blocking correctness defect found in the reviewed paths. Revalidation
  keeps conditional requests, stale fallback, offline refusal and stored
  retry evidence. Pass-over keeps candidate order, gap-aware stored ranks,
  contiguous sent aliases, allowance checks and retry behavior. The existing
  suites contain the two originally requested synthetic reproductions.
- Tests run: **206 Python passed**, with warnings as errors and no pytest
  cache, across fresh pages, evidence fit, unread-page replacement, search,
  web API, cache bounds and attachments. Includes T37's 17 and T39's 14
  cases. **24 frontend passed** across additions and turn flow, including
  both switches. The full suites were not rerun.
- Six additional in-memory synthetic probes passed: fresh revalidation of
  T36 replacement pages; fresh revalidation of T22 second-search pages;
  Last-Modified-only 304 handling; offline refusal with recheck requested;
  whole attached files unchanged with pass-over on; oversized-first partial
  attached files retaining a later fitting passage. The attachment probes
  used the explicitly typed UTF-8 estimate, not measured model token counts.
- Remaining work: retain those interaction cases as regression tests,
  especially the attachment cases T39's test list names but does not yet
  exercise with the switch on; provide a controlled repeated-page local
  check for T37 and a tight-allowance local check for T39 before rollout.
  Current factual rows do not qualify either enabled setting. No fresh
  local-model or live Tavily run, personal-store access, or run/row IDs.
- Application code, tests, defaults, ticket decisions and STATUS unchanged.
  Added a dated follow-up to the earlier capability assessment so its first
  two recommendations are no longer mistaken for missing implementations.
  No new implementation, provider change, default activation or passage-size
  ceiling work was performed. No new code guesses.

## 2026-11-15 — `row --repeat N`: the baseline again, and how far its runs differ
- Angel: "Add a repeat flag", after the first row showed two Web Auto
  runs differing on 7 of 28 questions with no setting changed between
  them. No brief: it changes nothing a model is sent, no default, no
  stable contract and no payload (each repeat makes the searches a
  baseline run makes).
- `row --repeat N` adds steps "Web Auto, trigger off (baseline), repeat
  2..N", last in the row, under the baseline's settings
  (`row.Step.repeat`, `row_steps(repeat=)`, `RowOptions.repeat`). 1 is
  the default and the row as it was. Below 1 is refused before anything
  starts.
- Reuse: a repeat matches the baseline's own file, so `reusable` now
  skips files another step of the row has (`taken`). Of several complete
  runs that match a step, the one started first is used (ties: the file
  written first); before, it was the first by file name. So the run a
  row called its baseline stays its baseline.
- `report.render_repeats`: per run, each rate and the count of answers
  labelled as a good answer would be, with the lowest and highest count;
  how many questions have the same label in every run; run against run,
  how many differ; and the questions that differ. Nothing is averaged.
  Written once beside the runs (`<date>-<binding>-repeats-<ids>.md`) and
  in the row file under "Repeats of the baseline". The row record marks
  a repeat (`"repeat": n`). The comparison lists repeats as columns.
- Checked against the stored runs, read-only: a `--repeat 3` row would
  reuse the probe, bare, `b6aea866` as the baseline and `7eb1531f` as
  the trigger arm, and run two more. That check left out the launch and
  limits comparison, which needs the server.
- Not run: no repeat on llama-server; the table has only been rendered
  from fixtures (and, in memory, from the two stored Web Auto runs to
  see its shape; nothing was written).
- Tests: `tests/test_row_repeat.py` (7). 1252 Python, strict. The page
  is untouched; its 211 tests were not rerun. Not committed.

## 2026-11-15 — First row on the T38 set: TwIL-8B-Q8_0-verbose
- Angel ran `evaluation row` on the T38 set. The row file is
  `measurements/2026-11-15-row-TwIL-8B-Q8_0-verbose.md`; the agent wrote
  nothing in it. Runs: bare `evalrun_8fad98ac…63be3381`, Web Auto
  trigger off `evalrun_37ecb408…b6aea866`, Web Auto `no_passages`
  `evalrun_346cd464…7eb1531f`, probe `…5674cb0e`. One run each, judged
  by the hosted haiku.
- From the row file: answerable correct 0/21 bare, 19/22 trigger off,
  17/22 `no_passages`; `recent_event` 0/10, 10/10, 8/10; `revised` 0/4,
  2/4, 2/4; time to first visible text, median 6.5 s bare and 82 s with
  Web Auto.
- Read from the run records by the agent (nothing rerun, nothing
  edited):
  - The trigger fired on 2 questions, both correct with it off:
    `en-value-01` (anchor 'US'; the pages write it another way) and
    `es-event-03` (the anchor is the whole name "Baloncesto Superior
    Nacional de Puerto Rico"). With the passages withheld, one answer
    was from training and wrong, the other an abstention.
  - The two Web Auto runs differ on 7 of the 28 other questions (3
    better, 4 worse in the second). The pages read differ between them
    too, so it is not sampling alone.
  - Pages: of 120 requested in each run, 94 and 100 gave text; 17 and 11
    were fetched and held none (Facebook posts among them); 9 failed in
    each (403, 406, 404). The item field `web.pages_read` counts the
    fetched ones, with or without text: 111 in each.
  - "Answer text sent" not found, trigger off: `en-value-02` and
    `en-revised-02`; both were judged incorrect. The third incorrect
    one, `es-revised-01`, had it and gave the earlier figure.
  - No passage was passed over in either run (T39 would change nothing
    here). All answers finished with `stop`.
  - One bare item is unscored (`en-event-01`): the judge's reply was
    valid JSON without `hedged`, which the parser requires.
- The row's refusal when a key is missing now names both ways to load
  it (`evaluation/row.py`; 2026-11-14, no entry then).
- STATUS: the row is in "Qualified on"; the T38 line and the row-models
  line say what has run. Tests: 1245 Python, unchanged. Not committed.

## 2026-11-14 — The T38 set is complete: 30 confirmed, 12 dated
- Angel asked for `gold_as_of` on the 12 time-sensitive entries. They
  were already in the file when it was read (`gold_as_of = 2026-11-14`
  on each); the agent added none. The file parses: 30 runnable.
- The file's header, its README and STATUS said nothing was confirmed;
  they now say what the file holds. The header edit changes the file's
  sha256; no row had run on it.
- Angel asked how to keep the Tavily key set. Checked: the harness reads
  only the environment (README); `uv run --env-file .env` loads the
  repo's `.env` (both keys read as set; values not printed), and a
  global `UV_ENV_FILE=.env` breaks `uv run` in a folder without one. No
  code changed for this.
- Tests: 1245 Python, unchanged. Not committed.

## 2026-11-14 — A row arm for a `[context]` setting (T39)
- Angel: "Yes, add it". `row --also-context evidence_fit=pass_over` adds
  one Web Auto arm, trigger off, under that value, so T39 can be
  compared in a row. D41 amended.
- `steps.harness_step` takes the `[context]` settings an arm runs under
  and writes them in the run header. Every other arm runs under the
  defaults, as before. A header without them (an earlier run) is read
  as the defaults, so earlier runs are still reused as the baseline.
- The comparison names a `[context]` setting two runs differ in. Only
  `evidence_fit` may be changed; the history settings are refused,
  since each question is its own conversation of one message.
- A test runs a harness arm on a small allowance both ways: under the
  default the item is not from sources; under `pass_over` one candidate
  is passed over and the item is from sources.
- Tests: 1245 Python under the strict command (4 new in
  `tests/test_evidence_fit.py`); the page is untouched (211). No row
  ran. Nothing ran on llama-server. Not committed.

## 2026-11-14 — T39 Stage A built, off (D41)
- Angel: "Yes, as recommended" to T39's seven decisions. DECISIONS D41.
- `[context] evidence_fit = "pass_over"` (default `"stop"`): a candidate
  that does not fit the evidence allowance is passed over and the next
  is tried. The passages sent keep rank order and are numbered as sent.
  One count per candidate. The label says "(1 passed over: too large for
  the room left)"; each evaluation item records `evidence_passed_over`.
  A page switch in the Settings tab. Memory and examples unchanged.
- The brief's reproduction with it on: the long candidate ranked first
  no longer leaves the turn with no source; the two that fit are sent.
- No schema change. A test stores a turn with the gap (rank 1 without
  an id, rank 2 as S1) and a retry after a restart resends the same
  request.
- Not built: Stage B (a size ceiling for one passage); an evaluation
  arm that sets a `[context]` value, without which no row can compare
  this setting.
- Tests: 1241 Python under the strict command (10 new in
  `tests/test_evidence_fit.py`), 211 page tests (1 new). Page fixtures
  regenerated and the bundle rebuilt. The switch was checked in a
  browser on a scratch synthetic store with a fixture model and a small
  allowance.
- Not run: llama-server, the search provider, Angel's store. How often
  a passage is passed over in use, and any effect on answers, are
  unmeasured. Not committed.

## 2026-11-14 — T39 drafted; the row models changed; a readable refusal for an undated entry
- Angel: "draft the brief for evidence packing". Drafted
  [T39](tickets/T39.md). Nothing built.
- Reproduced with the packer and the existing test's fixtures: with a
  long candidate ranked first, the two that fit are not sent and the
  answer is marked not from sources. Probed the chunker: prose and a
  table row stay within 250 words, but text without spaces gave one
  passage of 18,000 bytes and one long token 20,032 bytes. In the stored
  9B run 1 of 35 searched turns left candidates unsent, and the ones
  after the first miss were larger, so that run does not show the
  problem.
- **Row models** (Angel, 2026-11-14): `TwIL-8B-Q8_0-verbose.gguf` and
  `Qwen3.8-27B-UD-IQ3_XXS.gguf` replace the 9B Q6_K and the 27B Q4_K_M
  for rows. STATUS and the checklist's step 11 name them. Read from the
  files' headers: TwIL is a `granite` architecture, context 131,072,
  9,345,613,248 bytes; the Qwen file is `qwen35`, context 262,144,
  10,934,860,704 bytes, quantized by Unsloth with an importance matrix.
  Both chat templates name `enable_thinking` and `reasoning_effort`.
  From the makers' pages (not checked here): TwIL-8B is webAI's
  post-training of IBM Granite 4.2 8B, English only, the "verbose"
  variant reasoning at greater length; Unsloth lists presence penalty 0
  for Qwen3.8's thinking mode. `config.local.toml` launches every model
  with presence penalty 1.5 and a 4,096-token reasoning budget; not
  changed. No run record exists for either model.
- Angel ran a row on the T38 set after setting all 30 entries to
  confirmed; it was refused, as designed, because the 12 time-sensitive
  entries have no `gold_as_of`. The refusal was a raw validation dump.
  It now lists one line per entry and says what to add
  (`evaluation/questions._problems`). The shape test of that file reads
  it as TOML, so the suite no longer fails while it is part confirmed.
- Tests: 1231 Python under the strict command (1 new, 1 rewritten); the
  page is untouched (210). Nothing ran on llama-server. Not committed.

## 2026-11-14 — T38 built: 30 candidates drafted, none confirmed (D40)
- Angel: "Yes, as recommended" to T38's eight decisions. DECISIONS D40.
- The set: `evals/current/questions-2026-11.toml`, 30 candidates (15
  English, 15 Spanish; 10 `recent_event`, 8 `current_value`, 4
  `revised`, 4 `not_yet`, 4 `false_recent`), with `evals/current/README.md`.
  Each gold came from web searches on 2026-11-14; the agent read the
  search summaries and source lists and did not open each page. Three
  entries carry a stated doubt. Every entry is `status = "candidate"`.
- The runner: optional `kind`, `must_contain`, `valid_until`; the
  header's `gold_oldest_as_of` and `expired`; `--max-gold-age-days`;
  outcomes by kind; "answer text sent" (`evaluation/sent.py`, read from
  a run's database without changing it); `row --also-web KEY=VALUE`;
  the comparison names any other `[web]` setting two runs differ in.
- On the stored 9B Web Auto run (863ab710) the new section reports 19
  sent, 2 not found, of 21: the number computed by hand for the brief.
  Rendered in memory; nothing was written to `evals/runs/` by it.
- Disclosed in T38: earlier read-only queries by the agent left an
  empty `-wal` and a `-shm` file beside that run's database. The
  database is unchanged; the files were not deleted.
- Auto's rules route all 30 drafted questions to a search, 9 as fresh.
- Tests: 1230 Python under the strict command (13 new in
  `tests/test_current_set.py`), 210 page tests (none new; the page is
  untouched). No row ran. Nothing ran on llama-server or through the
  harness's search provider. Not committed.
- STATUS: the T38 line moved from drafted to "candidates await your
  confirmation".

## 2026-11-14 — T38 drafted: a question set for current facts and news (no implementation)
- Angel: "Yes, draft it". Drafted [T38](tickets/T38.md). Nothing built;
  no question written.
- Read from the stored 9B Web Auto run (863ab710) and its database,
  opened read-only: of the 21 answerable questions that were searched,
  the gold answer's text is in the sent passages for 19. The other two
  are two-part answers the passages word differently; both were judged
  correct. With 25 of 26 answerable correct, D12 leaves no room to see
  whether T22, T36 or T37 help.
- The brief: a new file of 30 questions (15 English, 15 Spanish) in
  five kinds (`recent_event`, `current_value`, `revised`, `not_yet`,
  `false_recent`), drafted by the agent from two web sources each and
  confirmed by Angel as D12 requires; runner additions (three optional
  question fields, outcomes by kind, "answer text sent" as a lower
  bound, gold age, `row --also-web KEY=VALUE`). Eight decisions for
  Angel.
- STATUS: one line added under Pending. Tests: none run; no code
  changed. Nothing ran on llama-server or the provider. Not committed.

## 2026-11-14 — T37 Stages A and B built, off (D39)
- Angel: "Yes, as recommended" to T37's seven decisions. DECISIONS D39.
- Stage A: `[web] fresh_pages = "recheck"` (default `"cached"`). A turn
  routed as fresh rechecks each page copy within its lifetime before
  using it; a 304 keeps the text and its fetch time; a failed recheck
  keeps the old copy, marked stale.
- Stage B: `[web] result_dates = "snippets"` (default `"off"`). The
  search request gains `include_published_date`; the provider's date
  goes on snippet sources only, as "published <date> (per the search
  provider)", and is no longer filled into a page the harness read. The
  words are stored with the snippet's date, so a retry resends the same
  line; no schema change.
- Page switches for both in the Settings tab.
- The brief's reproduction with the recheck on: the second turn requests
  the page and sends its current text.
- Differences from the draft are in T37's "Built" section. Guesses are
  in the `# UNVERIFIED:` note at the top of `search/tavily.py` (the
  date's format; the parameter on the live provider).
- Tests: 1217 Python under the strict command (17 new in
  `tests/test_fresh_pages.py`), 210 page tests (1 new). Page fixtures
  regenerated and the bundle rebuilt. Both switches were checked in a
  browser on a scratch synthetic store with a fixture model and a
  fixture page that changes on every request.
- Not run: llama-server, the live provider, Angel's store. How often a
  recheck matters in use, the time it adds, what Tavily's dates look
  like and any effect on answers are unmeasured. News topic and date
  windows not built.
- STATUS: the T37 line moved from drafted to built and off; the "off
  until switched on" list gained both settings. Not committed.

## 2026-11-14 — T37 drafted: freshness for recency questions (no implementation)
- Angel: "Yes, draft it". Drafted [T37](tickets/T37.md). Nothing built.
- Reproduced on fixture transports with the example config's cache
  lifetimes: the same fresh question sent twice, ten minutes apart, is
  searched twice, but the page is requested once and its earlier text is
  sent again (status `cached`).
- Found on the way: the search request never sets
  `include_published_date`, so the provider sends no dates (this
  explains the note at `search/tavily.py:26`); and `_prepare` would show
  a provider's date as a read page's own.
- Read from the stored 9B Web Auto run (863ab710): 8 of 40 D12 questions
  route as fresh; time-sensitive questions 10 of 10 correct; on those,
  28 of 48 sources carry a page-stated date and none of the 14 snippet
  sources carries any.
- The brief: Stage A (`[web] fresh_pages = "recheck"`, off), Stage B
  (`[web] result_dates = "snippets"`, off: one more parameter in the
  search request, the date on snippet sources only). News topic and
  date windows are left out, with reasons. Seven decisions for Angel.
- STATUS: one line added under Pending. Tests: none run; no code
  changed. Nothing sent to the provider or run on llama-server. Not
  committed.

## 2026-11-14 — T36 Stages A and R built, off (D38)
- Angel: "Yes, as recommended" to T36's eight decisions. DECISIONS D38.
- Stage A: `[web] unread_page = "next_result"` (default `"snippet"`). A
  page that failed, was refused, or held no passage gives its place to
  the next result not yet requested, in one more round at most.
  `max_pages` then bounds pages read; D31's second search has `max_pages`
  minus the pages read as its room. A page switch in the Settings tab.
- Stage R: each outcome that is not a clean read has a class
  (`http_<code>`, `content_type`, `timeout`, `connect`, `redirects`,
  `refused`, `no_text`, `other`). An evaluation item's `harness.fetches`
  lists every page requested; the report counts unread pages by class
  and by host. No schema change; the store still keeps a count.
- The brief's reproduction with the setting on: three pages read instead
  of two, five requests instead of four.
- Differences from the draft are in T36's "Built" section. One guess is
  marked `# UNVERIFIED:` (`fetch._reason`: httpx exception types on real
  failures).
- Tests: 1200 Python under the strict command (16 new in
  `tests/test_unread_page.py`), 209 page tests (1 new). Page fixtures
  regenerated and the bundle rebuilt. The switch was checked in a browser
  on a scratch synthetic store with a fixture model and fixture pages.
- Not run: llama-server, the live provider, Angel's store. Whether the
  replacement page is readable in real turns, the time a second round
  adds, and any effect on answers are unmeasured. Stage B not built.
- STATUS: the T36 line moved from drafted to built and off; the "off
  until switched on" list gained it. Not committed.

## 2026-11-14 — T36 drafted: a page that cannot be read (no implementation)
- Angel asked what to improve in web search, then "Yes, draft it" for
  pages that fail to read. Drafted [T36](tickets/T36.md). Nothing built.
- Reproduced on fixture transports: of five results, two of the four
  requested pages fail (HTTP 403, a PDF content type), the fifth result
  is never requested, and both failures go as snippets.
- Read from the stored 9B Web Auto run (863ab710, 2026-11-09): 112 of
  140 requested pages read; 18 of 35 searched turns read fewer than
  four. Why each failed is recorded nowhere: the store and the run
  record keep only a count per turn.
- The brief: Stage A (`[web] unread_page = "next_result"`, off: one
  replacement round, `max_pages` bounds pages read), Stage R (a reason
  class per page in the run record, no schema change), Stage B (Tavily
  Extract as a fallback reader: an external payload, a decision first).
  Eight decisions for Angel. It overlaps neither brief proposed in
  capability-priorities-2026-11-14.md.
- Tavily's search, Extract and credit pages were read today. Nothing was
  sent to the provider.
- STATUS: one line added under Pending. Tests: none run; no code
  changed. Nothing ran on llama-server. Not committed.

## 2026-11-14 — Current capabilities prioritized; E16 implementation deferred
- Angel deferred E16 implementation and desktop packaging, prioritizing
  current facts/news and comparisons/multi-source research. Updated E16's
  STATUS row to record that priority; its ticket remains a draft.
- Reviewed the current search, fetch/extraction, context selection, memory,
  library and recovery paths. Recorded findings and a proposed work order in
  [capability priorities](capability-priorities-2026-11-14.md), including
  current official Tavily, Brave, Exa and OpenAI documentation.
- Synthetic probes reproduced search freshness leaving an unexpired page
  copy unrevalidated, the first oversized passage ending evidence selection,
  lexical preference retrieval missing an unrelated question, flattened web
  code, and generic how-to questions skipping Auto web search. These are
  observed current behaviors, not measured local-model answer regressions.
- Recommendation: retain Tavily, address freshness and evidence packing,
  then evaluate news-aware and comparison-oriented retrieval. PDF bounds,
  explicit preferences, document context and qualification of existing
  options are the other priorities. No application/default/decision changes.
- Tests: 0 pytest tests; manual synthetic probes only. No live model,
  hosted judge, harness search-provider calls, benchmarks or run/row IDs.
  Provider quality and improvement effects remain unverified. No personal
  store was loaded. E16, desktop work and provider integration remain deferred.

## 2026-11-14 — Offline web UI and desktop packaging assessed
- Angel asked whether the web app opens without internet and whether a
  desktop app would be feasible. Checked the loopback serve command,
  packaged UI/assets/fonts, same-origin frontend API calls and offline
  search/fetch guards. The page is local; serving it needs neither an
  internet-hosted frontend nor Node. The command prints its local URL
  and does not automatically open a browser.
- Local generation requires the installed runtime and model; hosted
  providers and web lookup require connectivity. The web offline flag
  does not itself turn a hosted binding into a local one.
- Desktop packaging can reuse the React interface and Python backend;
  consulted Tauri's official architecture and bundled-binary documentation.
  This is an architectural recommendation, not a dependency decision or
  implementation. Reliable startup with installed dependencies and local
  models is the relevant offline acceptance target.
- Tests: 2 existing fixture page-serving checks passed under strict
  warnings, including serving without Node. No real disconnected-machine
  cold-start test, model calls or run/row IDs. Only this history entry
  changed; no application, default, STATUS or decision changes.

## 2026-11-14 — E16 follow-up review: five fixes confirmed
- Re-read the latest [E16](tickets/E16.md) against the operating rules
  and decisions. The five previous findings are addressed: tie-inclusive
  chance comparison, explicit random lineage and aggregation, a joint
  qualifying calibration path, three calibration rounds, and accurate
  attribution of E16's live-run ownership rule.
- One remaining protocol mismatch: the random control sets P1 to P0
  after two rejected first-stage proposals but still describes drawing
  second-stage proposals. The model protocol stops that chain and
  carries P0 forward. The random and conditional controls should use
  the same failed-first-stage stop rule for a comparable chance result.
- E16 and STATUS unchanged; only this history entry was added. Tests
  run: 0 (document review). No implementation, model calls or run/row
  IDs. Experimental feasibility and outcomes remain unverified.

## 2026-11-14 — E16: the second review's five findings fixed (still a draft)
- Angel passed on the other agent's review of the revision (the entry
  below). All five findings were defects in that revision and are fixed
  in `docs/tickets/E16.md`:
  the chance gate now counts replicates that score as high as or higher
  than the model (fewer than 10% may), so a tie fails; each random
  replicate keeps its own lineage and is scored as the sum over the
  three chains, with a second-stage control from the model's P1
  reported and not gating; calibration must find one connected
  P0 → P1 → P2 path that meets development acceptance, retention and the
  final-score shares together; calibration stops after three rounds and
  reports infeasibility; the Angel-only live run is stated as E16's own
  rule, since AGENTS.md reserves only Phase 0 benchmarks.
- The first draft's gate thresholds are unchanged. The new numbers are
  proposals. Nothing is built or run. Not committed.

## 2026-11-14 — Revised E16 reviewed; no implementation
- Reviewed the revised [E16](tickets/E16.md) against AGENTS, STATUS,
  DECISIONS, the current selector/adapter and the two saved 9B runs.
  The narrower claim, model-free controls and detecting-binding
  requirement improve the draft. Its cited Web Auto timing and character
  aggregates match the saved records; those records have no token usage.
- Remaining findings: the chance gate accepts percentile ties; the random
  control needs an explicit parent-lineage and aggregation rule;
  calibration checks development reachability and final headroom
  separately without proving a retention-preserving qualifying path;
  calibration retries have no bound. The Angel-only live-run restriction
  can be an experiment choice, but its attribution to AGENTS is too broad:
  that file reserves Phase 0 benchmarks, not all local evaluations.
- E16 and STATUS unchanged. Only this history entry was added. Tests run:
  0 (document review); no application changes, model dispatches or run/row
  IDs. Actual model feasibility and experiment results remain unverified.

## 2026-11-14 — E16 drafted: first recursive improvement experiment
- Angel requested a plan and success criteria using a fixed local model
  and synthetic tasks, explicitly without implementation.
  [E16](tickets/E16.md) proposes a declarative diagnostic-context policy
  that also selects the evidence for its own next improvement request.
- Three chains compare second-generation candidates editing the same
  parent: one receives diagnostics selected by the improved policy, the
  control by the original selector. Deterministic witness scoring,
  sealed final/retention cases, persisted attempt limits and explicit
  transfer/recursive-advantage thresholds are specified in advance.
- STATUS gains the draft row. No application code, fixtures, dependencies,
  schema, defaults or DECISIONS changed. No tests or model runs; no run
  or row IDs. Latest recorded suite counts remain 1184 Python (strict)
  and 208 page from T35, not rerun or independently verified this session.
- Model availability/runtime/capacity, format reliability, baseline
  headroom and improvement are unverified; all numerical experiment
  caps and success thresholds are proposed design choices, not results.

## 2026-11-14 — Self-improvement & laptop inference optimization analysis
- Angel requested a design and systems analysis covering non-weight harness
  self-improvement, token/runtime efficiency, and outside-the-box laptop GPU /
  `llama-server` generation and model-load optimizations, written to a Markdown
  file: [self-improvement and inference](self-improvement-and-inference-2026-11-14.md).
- Analysis only; no application code, model request, schema, policy, default,
  dependency, or `STATUS.md` row changed, and no benchmark or speedup numbers
  were fabricated.

## 2026-11-14 — E16 revised after its review (still a draft)
- Angel: "revise E16 with the recommended changes". Docs only:
  `docs/tickets/E16.md`. New title: "Can a fixed model tune a selection
  policy from diagnostics, and does that help it tune again?".
- Added: what a pass would and would not show (the model chooses among
  options the interpreter pre-builds); a model-free calibration on a
  separate block C before the chain blocks are generated; two model-free
  controls (enumeration of the policy space, random proposals under the
  same acceptance rule) and a "Better than chance" gate; a go/no-go
  stage 0 on a separate block S (7 dispatches) that sends one request
  twice; limits made provisional, set by Angel from stage 0's records;
  the live runs named as Angel's; the detecting-binding requirement.
- Unchanged: the first draft's gate thresholds, including the 6/72
  recursive-advantage gate. Budget ceiling now 29 dispatches across two
  runs (7 + 22); fixtures 268 (was 192). The new numbers are proposals.
- The first review is kept in the file with a table of what changed.
  Nothing is built or run. Not committed.

## 2026-11-14 — Review added to E16 (recursive improvement experiment, a draft)
- Angel: "review it", then "Yes, add it". Docs only:
  `docs/tickets/E16.md` gains a pointer under its status and a "Review
  (2026-11-14)" section at the end; its own text is unchanged. Checked
  against the code and the two stored 9B runs of 2026-11-09 (read, not
  rerun): generation 75.9 s median and 207.5 s max on Web Auto, 1 of 40
  over the plan's 180 s; `usage` is empty in those records. Main
  findings: the selection features the tasks need are built by the
  experiment's interpreter and only switched on by the model; there is
  no model-free control; the recursive gate is confounded by fixture
  design. E16 stays a draft; nothing is built or run. Not committed.

## 2026-11-14 — T35 built: code in a file keeps its lines (D37), off
- Angel: "Yes, as recommended" to the draft's seven decisions. Built and
  off: `[web] file_code = "flat"` reads every file as before.
- `"kept"`: a fenced block in a Markdown file and a `<pre>` in a local
  HTML file become a kept block (`Block.kept`), and `passages.chunk` no
  longer splits such a block into words. Kept lines are indented four
  spaces in the passage; a Markdown block keeps its fence lines. Library
  and attached files only; a fetched web page is read as before.
- The index records the form (`meta.file_code`); `library index`
  rebuilds it when the setting differs; until then lookups return what
  it holds and the page shows a chip. An index from before today has no
  such key and counts as flat, so nothing is rebuilt under the default.
- Against the draft: a passage can pass the word cap by one long line or
  a closing fence (a line is never cut; no passage is a fence alone); a
  heading-less passage with lines of its own starts with an empty line;
  `<pre>` in a table cell stays flat; the mismatch is its own chip; a
  library arm's run header gains `file_code` only when the index is
  kept.
- Tests: `tests/test_file_code.py` (24), one page test, one settings
  expectation updated. 1184 Python (strict), 208 page. Fixtures
  regenerated, bundle rebuilt.
- Checked in the built-in browser against a scratch synthetic store, a
  fixture llama-server and a synthetic manual indexed kept: the source
  card shows the YAML block with its lines and nesting (in the card's
  proportional font). Not run on llama-server, Angel's library or store.
  The cost in tokens is not measured. No row ids.
- Docs: DECISIONS D37, `docs/tickets/T35.md`, STATUS,
  `config.example.toml`. Not committed.

## 2026-11-14 — T35 drafted: code in a library file keeps its lines
- Angel: "draft the brief for code-preserving ingestion".
  `docs/tickets/T35.md` is a DRAFT; nothing is built.
- Probed on synthetic files (passages of 60 words): fenced Python, shell
  and YAML in Markdown, YAML in `<pre>` in local HTML, and Python in
  plain text all reach a passage on one line, without indentation or the
  fence's language. The loss is in the readers and again in
  `passages.chunk`, which splits every block into words.
- Proposes `[web] file_code = "flat" | "kept"`, default `"flat"`: fenced
  Markdown blocks and `<pre>` in local HTML keep their lines, for library
  and attached files only; kept lines are indented four spaces so no
  source line can start a line of the request at the margin; the index
  records the form and is rebuilt when it changes. Web pages unchanged.
  Seven decisions for Angel. STATUS gains the drafted line. No code or
  test changed. Not committed.

## 2026-11-14 — T34 Stage A built: a computed answer does not need the runtime (D36)
- Angel: "Yes, as recommended" to the draft's five decisions.
- `controller.new_turn` decides whether the answer is computed before it
  prepares the binding. When it is, and the binding's model and limits
  are known without the server (named in config, or read earlier in this
  process by a detecting binding), the turn makes no request to
  llama-server, up or down: no `/props`, and its pack is counted with the
  UTF-8 byte estimate (stored as `estimate`). The stored reason gains
  "; llama-server was not asked".
- Stage B not built: a detecting binding that has read no model is
  prepared as before and refused if the server does not answer, with a
  message that says why. `turns.model_id` is NOT NULL.
- Against the draft: a retry with the runtime down is refused 503 for a
  detecting binding but 422 `context_refused` for a config-model binding
  already prepared (the existing refusals; no attempt used). Both pages
  needed a change the draft did not name: a turn with null `notes` no
  longer uses up the binding's once-per-page startup notes. A binding
  with nothing to probe (hosted) is prepared as before.
- What changes for a computed turn that worked before (server up, local
  binding): its stored count is now `utf8_bytes, estimate` instead of
  the native count; a detecting binding does not re-read the model for
  it; a config-model binding is not prepared by it.
- Tests: `tests/test_computed_no_runtime.py` (15), two page tests. 1160
  Python (strict), 207 page. Fixtures regenerated, bundle rebuilt. The
  earlier reproduction script now shows every Stage A case answered with
  no request.
- Checked in the built-in browser against a scratch synthetic store and
  a fixture llama-server refusing connections: "2 + 2" is answered and
  the turn says llama-server was not asked; a message a model must
  answer is refused as before. Not run on llama-server. No row ids.
- Docs: DECISIONS D36, `docs/tickets/T34.md`, STATUS,
  `config.example.toml`. Not committed.

## 2026-11-14 — T34 drafted: a computed answer does not need the runtime
- Angel: "draft the brief for computed answers with no runtime".
  `docs/tickets/T34.md` is a DRAFT; nothing is built.
- Reproduced on synthetic stores with the fixture llama-server refusing
  connections, `computed = ("arithmetic",)`, "2 + 2": a config-model
  binding is refused 503 at `GET /props` before any turn and 422 at
  `POST /apply-template` after one; a detecting binding is refused 503 at
  `GET /props` both times; a hosted binding answers with no request.
- Stage A (recommended): a computed turn asks the runtime nothing, uses
  the model and limits the process already knows, and stores its count
  as a typed estimate. Stage B (a detecting binding that never read a
  model) needs a marker value or a schema change, because
  `turns.model_id` is NOT NULL; the brief recommends not building it
  yet. Five decisions for Angel. STATUS gains the drafted line. No code
  or test changed. Not committed.

## 2026-11-14 — T33 built: the library is read for how-to requests (D35), off
- Angel: "Yes, as recommended" to the draft's five decisions. Built and
  off: `[web] library_cue = "factual"` leaves every request unchanged.
- `"procedural"`: a message with a how-to cue ("how do I", "fix",
  "troubleshoot", "cómo puedo", "reparar"; whole words) that Auto's rules
  1 and 2 do not exclude reads the local library. The web route is not
  changed: no query, no fetch. A passage needs two of the message's
  content words (`HOW_TO_FLOOR`, a policy value). Nothing found is D9's
  block. The Settings tab can switch it (`WEB_SWITCHES`).
- **The draft was wrong on one point.** It proposed a new status key and
  said `turn_library.status` checks only that the code is not empty.
  Schema v19 ties `from_sources`, the counts and two triggers to
  `status = 'searched'`. Built without a schema change instead: the
  status stays `searched`, and the reason, with the cue quoted, is
  appended to the turn's routing reason (`turn_web.reason`). Brief and
  D35 say so.
- Also against the draft: the tests run on the fixture llama-server
  harness of `tests/test_library.py`, not with `--binding=local`.
- `route()`'s rules 1 and 2 moved into two helpers that `how_to` shares;
  its results are unchanged (the routing tests pass as they were).
- Tests: `tests/test_library_cue.py` (26), one page test, one settings
  expectation updated. 1145 Python (strict), 205 page. Fixtures
  regenerated, bundle rebuilt.
- Checked in the built-in browser against a scratch synthetic store, a
  fixture llama-server and a synthetic manual: the Settings switch turns
  it on, "How do I fix a leaking tap?" is answered with the manual as S1
  and the turn says why. Not run on llama-server, Angel's library or
  store. No row ids; no row can measure it.
- Not tested: a T30 subject, no evidence allowance and a computed answer
  alongside the setting (decided before the new rule; code unchanged).
- Docs: DECISIONS D35, `docs/tickets/T33.md`, STATUS, README,
  `config.example.toml`. Not committed.

## 2026-11-14 — T33 drafted: the library is read for how-to requests
- Angel: "draft the brief for library lookup on how-to requests".
  `docs/tickets/T33.md` is a DRAFT; nothing is built. It proposes
  `[web] library_cue = "factual" | "procedural"`, default `"factual"`
  (every request unchanged), a how-to cue list in English and Spanish for
  the library only, a two-word floor for such lookups, a new status key
  with no schema change, and a page switch. It lists five decisions for
  Angel and amends D30 on approval. STATUS gains the drafted line. No
  code or test changed. Not committed.

## 2026-11-14 — Review added to the resilience doc
- Angel: "review ... as well", then "Yes, add it". Docs only:
  `docs/resilience-review-2026-11-12.md` gains a pointer near the top and
  a "Review (2026-11-14)" section at the end; its own text is unchanged.
  Its six weaknesses were probed again on synthetic inputs: 1, 3, 4 and 6
  still hold; 2 and 5 were fixed in part on 2026-11-13 (same-basename
  roots, a timer, a byte budget and PDF ceilings remain). Its eval
  figures match the run file. Nothing was run on a model. No code, test,
  row or STATUS line moved. Not committed.

## 2026-11-14 — Review added to the self-improvement and inference doc
- Angel: "review another doc", then "Yes, add them". Docs only:
  `docs/self-improvement-and-inference-2026-11-14.md` gains a pointer at
  the top and a "Review (2026-11-14)" section at the end; its own text is
  unchanged. Checked against the code, DECISIONS and `llama-server --help`
  (build 11669). Nothing was run on a model; no claim of speed or quality
  is confirmed. No code, test, row or STATUS line moved. Not committed.

## 2026-11-14 — `/thin` fixed: the review's four defects (2.9)
- Angel: "fix the /thin page". No brief: nothing a model is sent, no data
  policy, no stable contract, no default, no schema, no dependency. The
  page gains no feature; it still has no files and shows no live stages.
- `src/chat_harness/web/index.html`:
  - A `refused` stream event (T17c) is shown as "not sent: <reason>", and
    a `destination_not_granted` refusal arriving that way asks for the
    grant as an HTTP refusal does. Before, the turn ended with no message.
  - A suggestion whose source message is gone (`source_text` null) is
    listed with an empty source line. Before, the list threw and showed
    nothing.
  - Citation and flag spans are converted from code points to UTF-16
    before slicing, so they land after an emoji; a flag inside a flag (an
    unsent link in a flagged sentence) is a mark inside its mark, each
    with its label. Before, the inner flag was dropped.
  - Its four `style=` attributes became two CSS classes, so no inline
    style needs allowing.
- `src/chat_harness/api.py`: `/thin` is served with `nosniff`,
  `no-referrer`, `no-cache` and its own policy (`thin_csp`): `default-src
  'none'`, its one script and one style block allowed by SHA-256 hash,
  `connect-src 'self'`, `form-action 'none'`. The page is read once at
  startup, like the bundle, so the hashes are always its own; an edited
  `index.html` is served after a restart.
- Tests: three thin-client page tests (each fails on the committed page),
  one Python test that the policy's hashes are the page's own blocks and
  that the page has no style or handler attributes; the assertion that
  `/thin` carries no policy is gone. 1119 Python (strict), 204 page.
  Bundle rebuilt (a test file under `frontend/src` changed its digest).
- Checked in the built-in browser against a scratch synthetic store and a
  fixture model: the page loads and styles under the policy, a searched
  turn streams, citations and flags render, the console shows no policy
  violation. Not run on llama-server or Angel's store. No row ids.
- Not done: nothing else in `/thin` was changed or audited beyond the
  four reported defects. Not committed.

## 2026-11-13 — UI/UX & editorial-instrument design upgrade (all three passes)
- Angel: "build all three passes". Page-only changes (`frontend/src/*`, rebuilt
  into `src/chat_harness/web/app`); no model request, API route, schema, policy,
  dependency, default, or `STATUS.md` row changed.
- **Pass 1 (Spatial architecture & ergonomic clarity)**:
  - Split the right-hand inspector into focused reading tabs (`Turn`, `Memory`
    with `Suggestions` integrated as a review queue) vs. a dedicated
    `RuntimeSheet` dialog (`Models`, `Maintenance`, `Settings`, `Verify counting`,
    `Reset cache`) opened from the top bar's `Runtime` button, binding readout,
    `Load a model`, or `⌘K`.
  - Replaced the `Web mode` dropdown in `.chips` with a 3-way segmented switch
    (`Off · Auto · On`), moved read-only ambient state (`scope`, `granted`,
    `offline`, `library`, `computed`, `changed settings`) into a quiet `.colophon`
    strip, hid `Retry` in the composer when no turn exists, and added contextual
    inline `Retry turn` / `Ask model` actions on the last turn.
  - Upgraded the empty state into a left-aligned editorial `Frontispiece` sheet
    showing the active binding's real qualification card, inline project scope
    pills, and an expandable system-instructions box synced with `NextOptions`.
- **Pass 2 (Reading & epistemic visuals)**:
  - Added bidirectional Proof/Source highlighting: hovering a source card in
    `TurnPanel` illuminates citing sentences (`.s-lit`) and markers (`.cite-lit`)
    in `Answer`; hovering a cited sentence in Proof View marks all its cited
    source cards simultaneously and highlights shared words in `SourceList` with
    a `Hide lens` / `Show lens` toggle.
  - Added a stacked `BudgetWaterfall` bar (solid for `exact` counts, hatched for
    `estimate` counts, plus `reserve`, `margin`, and `soft` markers) and a
    `CacheBar` for `llama-server` prompt prefix reuse in `Diagnostics.tsx`, and
    restyled `table.attempts` into vertical ledger cards without horizontal scroll.
  - Added a live `ResearchLedger` step trail during streaming and upgraded `⌘K`
    (`Palette.tsx`) to index active memory notes/examples, show conversation
    `Sigil` marks, highlight matched substrings, and render shortcut badges.
- **Pass 3 (Craft, theme & 60fps compositor polish)**:
  - Added `Paper / Night / System` theme switching (`theme.ts`, `data-theme` on
    `<html>`, persisted in `localStorage`, wired to `Bar` and `⌘K`).
  - Added `Icons.tsx` (`1.5px` stroke SVGs matching `Sigil.tsx`), `tabular-nums`
    on live timers and readouts, fixed GPU grain layer (`body::before`),
    compositor-only `scaleX` transitions on `.meter-fill` and `.minimap > .tick`,
    and keyboard-first reading navigation (`j`/`k`, `p`, `i`, `[`/`]`) outside
    inputs and dialogs.
- Validation: **1,116 Python tests** passed (`uv run pytest -q -p no:cacheprovider -W error`),
  **201 frontend tests** across 23 files + TypeScript check + production bundle
  build passed (`npm run build && npm test`). Not committed. No row ids: nothing
  ran on a live local model, and visual browser inspection on a live session
  remains for Angel. No new `# UNVERIFIED:` comments.

## 2026-11-13 — Deep codebase analysis (bugs, robustness, improvements)
- Angel requested a deep analysis of the project codebase for context, bugs,
  robustness, and improvements, written to a Markdown file:
  [codebase analysis](codebase-analysis-2026-11-13.md). Analysis only; no
  application behavior, policy, default, schema, dependency, or `STATUS.md`
  row changed.
- Validation: **1,068 Python tests** passed (`uv run pytest -q -p no:cacheprovider -W error`),
  **183 frontend tests** + TypeScript check passed (`npm run typecheck && npm test`),
  and **8 Phase 0 tests** passed (`tools/phase0/tests`). No live model, live
  search provider, personal store, or Phase 0 benchmark was run.
- Findings documented in `docs/codebase-analysis-2026-11-13.md` include:
  `memory_approval_unflagged` SQLite trigger aborting Mark good on informational
  D8 flags (`single_source`, `unsupported_entity`), `store._check` omitting the
  temporal envelope on `T27` attached-file turns, parenthesized URLs breaking
  Markdown link parsing and false-flagging `unsent_link`, D8 flagging digits/URLs
  inside fenced code blocks, `evaluation/row.py:reusable()` omitting context
  limits/sampling/web bounds, `Library` `passage_words` meta/root/symlink/IO
  defects, `computed.py` precedence edge cases (`-3^2`, `% of`), frontend
  attachment upload-vs-send race and stale streaming banner, API negative-limit
  pagination bypass, and `/thin` client SSE/offset/CSP regressions.

## 2026-11-12 — Codebase review for independence from frontier AI
- Angel requested a new deep codebase analysis and a direction for an adaptive
  local assistant if frontier AI access becomes unavailable. Analysis only:
  [resilience review](resilience-review-2026-11-12.md). No implementation brief
  was assigned; no application behavior, policy, default, dependency or status
  row changed. Existing uncommitted work was reviewed as present.
- Validation: **1066 Python tests** passed under the strict suite and
  **168 frontend tests** passed; TypeScript checking passed. The first
  sandboxed Python run could not bind fixture sockets; the full rerun with
  loopback permission passed. No live binding, personal store or live search
  provider was used. No new row ids or qualification results.
- Scratch synthetic probes reproduced procedural questions skipping an
  available library hit, a removed library root remaining searchable until
  reindexing, computed arithmetic refusing an unavailable llama-server,
  Markdown code losing layout, and lazy attachment expiry retaining text
  until read. A relation-swapped numeric claim also passed D8, illustrating
  its documented semantic limit. Findings distinguish defects from current
  policy and capability limitations; no fixes or regression files were added.
- Proposed order: qualify current behavior and fix reproduced defects, prove
  an offline task path, exercise recovery, add bounded tools and durable task
  state, then evaluate skill learning on held-out tasks with external checks.
  No implementation or new model-run authorization is inferred from this
  proposal. No Phase 0 results were produced.
- Unverified: live performance of the recent features, the real store and
  library, restore behavior on a clean machine, and learning gains. The page
  was source-reviewed and fixture-tested, not reopened in a browser. No
  guessed measurement or new `# UNVERIFIED:` code comment.

## 2026-11-14 — An earlier answer's code is sent as it was written
- Angel: "Yes, fix it". **This changes what a model is sent**, for a
  conversation with an earlier answer that has a citation-like marker
  inside code; recorded in `docs/tickets/T32.md`. Tests: 1118 Python
  (strict suite), 192 page. Not committed.
- `evidence.as_history` no longer rewrites `arr[S1]` inside a code block
  or a code span to `arr[t2:S1]`, and no longer lists S1 under the answer
  for it. Citations in prose are scoped and listed as before.
- `store.cites_stored_source` reads citations the same way, so the
  no-lookup note is not sent for an answer whose only marker is inside
  code. Changed with the first: the note speaks of source lists the
  history would no longer carry.
- `refs` and `citations` lost the `code=True` reading T32 had kept for
  these two callers. `links(code=True)` stays, for the texts a turn sent.
- Not verified: anything on llama-server.

## 2026-11-14 — T32 built: the answer check leaves code alone (D8 rules 9)
- Angel: "Yes, build it". Tests: 1116 Python (strict suite), 192 page.
  Not committed. No row ids: nothing ran on a local model.
- `grounding.py` finds fenced blocks as `markdown.ts` does and inline
  code spans by the page's own pattern. A fenced block is not read for
  sentences, numbers, citations, links or names; an inline span is not
  read for citations or links, and its numbers stay part of its
  sentence. `RULES = 9`. The name rule and the proof view's sentences
  follow through the same functions; the page did not change.
- Reproduced before, gone after: `port = 8080` in a block flagged
  uncited, `arr[S1]` read as a citation, a `curl` URL flagged as a link
  that was not sent (which also refused Mark good).
- **Left as it was, on purpose**: `evidence.as_history` and
  `store.cites_stored_source` still read a marker inside code as a
  citation (`code=True`), so what a model is sent did not change. The
  first rewrites `arr[S1]` in an earlier answer's code to `arr[t2:S1]`
  when that answer goes out as history; fixing it changes what a model
  is sent, so it waits on Angel.
- A run checked under rules 8 is not reused by `row`. No local row has
  run under 7, 8 or 9.
- No new `# UNVERIFIED:` comments.

## 2026-11-13 — Fixes from the review of 2026-11-13 (schema v22, D8 rules 8)
- Angel shared another agent's review (`docs/codebase-analysis-2026-11-13.md`).
  I reproduced or read the code for its High and Medium findings and
  found none wrong; several were defects in work of this branch. Angel:
  "Yes, with v22". Tests: 1100 Python (strict suite), 192 page, 8 Phase 0.
  Not committed. No row ids: nothing ran on a local model.
- **Schema v22** (2.1): `memory_approval_unflagged` now refuses Mark good
  on the check's mismatch counts, not on any row in `answer_flags`.
  Since 2026-11-11 the page offered Mark good on an answer whose only
  flags were `single_source` or `unsupported_entity`, and the store then
  refused it as a store error. Now tested through `POST /api/feedback`.
- **D8 rules 8** (2.3): a Markdown link whose URL holds paired brackets
  (`…/Python_(programming_language)`) is read whole, in `grounding.py`
  and in `markdown.ts`. Under 7 it lost its `)` and was flagged as a
  link that was not sent. A run checked under 7 is not reused by `row`.
- **The check on attached-file turns** (2.2) now knows the block's time
  line: today's date in a cited sentence is not a mismatch.
- **`evaluation row` reuse** (2.5): a stored run is reused only if it
  was made under the same context limits, output cap, sampling, attempt
  deadline, `[web]` values and library as a run would be now
  (`row.expected_header`). A `[web]` value a run's header lacks counts
  as that setting's default. `evaluation judge` refuses a judged file.
- **Library** (2.6): an index built at another `passage_words` is
  rebuilt; a folder removed from `local_roots` is no longer searched; a
  file that now leads outside its root counts as changed; a file that
  cannot be read is named and the run goes on; the hash is streamed.
- **Computed answers** (2.7): `-3^2`, `200 / 50% of 10`, `50% of 10 * 2`,
  "in 5 days ago" and "what was the date in 5 days" go to the model;
  "what was the date 5 days ago" is computed.
- **API and controller** (2.9, 3.x): a negative `limit` is refused; an
  upload with no `[web]` section is refused before its body is read, and
  one over the bound by its declared length; expired attachments are
  dropped whenever any is read or held; a retry of a whole-file turn says
  "sent whole" again; a pronoun's subject is dropped with the query when
  the search key is missing; the settings view reads the controller on
  the event loop; loading an incomplete split model is refused before
  the running server is stopped.
- **Chat** (3.1): a refusal by the store is said and the session goes
  on; `/edit` goes through the controller.
- **Page** (2.8, 3.3): a message sent while a file is still being read
  waits for it; the waiting-file line goes when the turn that took the
  file begins; a kind of file that is never read starts no conversation;
  deleting a conversation drops the passages, timings and summaries the
  page kept; the lens stays put inside one sentence; the margin's
  notches count citation markers as the check reads them; a stream that
  ends after an `error` event is not also called a lost connection.
- **Not fixed, and why**:
  - Code blocks in the answer check (2.4): changes the D8 rules; drafted
    as `docs/tickets/T32.md`.
  - `/thin` (2.9): frozen by decision and behind the API; fix or retire
    is Angel's.
  - A page or text ceiling for PDFs (3.2): needs a policy value.
  - A server-refused file from the empty view still leaves the
    conversation it started (open, with the chosen options).
  - `ps` matching of a relaunched server (3.3): not reproduced.
  - The report's section 4.3 (computed answers and library search with
    no server) and 4.4 (fetch optimizations): design and tuning, not
    defects.
- Not verified: anything on llama-server; the v22 upgrade on Angel's
  store; the pronoun fix has no test of its own.
- No new `# UNVERIFIED:` comments.

## 2026-11-13 — Thread marks
- Angel: "build the thread marks". Page only, decoration. Tests: 1068
  Python (strict suite), 183 page. Not committed.
- `frontend/src/components/Sigil.tsx`: a small mark drawn from a
  conversation's id (a hash picks a base shape, its turn, an inner mark
  and a corner dot: 1,280 marks, so two threads can share one). Inline
  SVG in the text's colour; hidden from assistive technology; no image
  is loaded. It stands before each conversation in the rail (the open
  one in the pencil colour), in the collapsed rail where the title's
  initial used to be, and before the title in the top bar.
- Checked in the built-in browser against a fixture store with four
  conversations: four different marks, and the open one's repeated in
  the bar.

## 2026-11-13 — Proof view, source lens, live margin
- Angel: "Yes, build them" (support ink, live margin, source lens, from
  a list of five). Below the brief threshold: nothing a model is sent, no
  data policy, no stable contract, no default; one read-only addition to
  two API views. Tests: 1068 Python (strict suite), 179 page. Not
  committed.
- **API**: each stored answer, and the stream's `completed` event, now
  carry `sentences`: the answer cut by `grounding.sentences` (the check's
  own rule), each with `support` ("cited": a citation in it names a
  source that was sent; "label": a heading or a line ending in a colon;
  "plain": neither) and the sources it cites (`views.sentence_views`;
  `grounding.introduces` is the public name of the label rule). All 52
  fixtures regenerated.
- **Proof view** (a switch on the bar, kept in the browser; also in the
  palette): on a turn that sent sources, cited sentences keep full ink
  and gain a fine rule; uncited ones are lighter; labels and code are
  left alone. The legend says it shows what is cited, not what is true.
- **Source lens**: the citation card marks the words its sentence and
  the passage share (`frontend/src/lens.ts`, plain word overlap, accents
  and case folded) and says that shared words are not proof. In proof
  view the whole cited sentence answers to the pointer.
- **Live margin** (`frontend/src/trace.ts`): each stream event is stamped
  by the browser's clock; the turn's margin draws one stretch per phase
  (preparing, searching, reading, fitting, prompt, thinking, writing)
  with a notch per citation as it arrived, the status line shows
  characters per second, and a "watched:" line under the answer gives
  the times. Kept in memory for turns watched since the page loaded;
  nothing is stored and no number is estimated.
- Checked in the built-in browser against a fixture model: the margin
  grew through its phases, four citation notches, "watched: … 104
  chars/s"; in proof view three uncited sentences were lighter and a
  hovered cited sentence showed its passage with four shared words
  marked.
- Not checked: a real model's timings, long answers in proof view,
  narrow windows.

## 2026-11-12 — Bundled typefaces, code colour, unsent drafts
- Angel: "a bundled typeface is ok, as long is free. code syntax
  highlighting is ok as well. keeping an unsent draft is also ok. edit
  and resend can be deferred". Page only; nothing a model is sent.
  Tests: 1066 Python (strict suite), 168 page. Not committed.
- **Typefaces** (`frontend/src/fonts/`, nine `.woff2` files, 306 kB, with
  their licences): Literata 5.3.0 for what is read, Schibsted Grotesk
  5.3.0 for questions and controls, IBM Plex Mono 5.3.0 for readouts.
  All three are SIL Open Font License 1.1. The files were taken from the
  `@fontsource` packages on the npm registry (fetched with `npm pack`
  into a scratch folder; not a dependency of the page). Latin and, for
  the first two, Latin Extended; other characters fall back to the
  system's fonts. Served by this app; the page still loads nothing from
  outside the machine. This replaces T17's "system fonts" ground rule.
- **Code colour**: a new page dependency, `lowlight` 3.3.0 (MIT; it
  brings highlight.js 11.11, BSD-3-Clause). A fenced block whose first
  word names one of highlight.js's common languages is coloured; no
  language, or an unknown one, is left plain (nothing is guessed), as is
  a block over 20,000 characters. The answer is still rendered as text:
  the colours are class names on spans, and citation and flag spans
  cover the same characters. The bundle's script grew from 319 kB to
  489 kB. `markdown.ts` code blocks carry `lang`.
- **Unsent drafts** (`frontend/src/drafts.ts`): the message box's text
  is kept in the browser's storage per conversation, and once for the
  message typed before any conversation exists (it goes with the
  conversation that then opens). Removed when sent, when the box is
  emptied, and when the conversation is deleted from the page. A
  conversation deleted with the CLI leaves its draft in the browser.
- `seamless` skips the view transition when the tab is not visible.
- **Deferred** (Angel): editing and resending an earlier message.
- Checked in the built-in browser against a fixture model: the three
  faces loaded from `/assets/`, a Python block was coloured and
  labelled, and a draft came back after a reload when its conversation
  was opened.

## 2026-11-12 — Reading and waiting: follow, citation card, copy, tab title, drop and paste
- Angel: "Yes, build them" (the first batch of five from the list of
  design and experience additions). Below the brief threshold: page
  only; nothing a model is sent, no data policy, no contract, no
  default. Tests: 1066 Python (strict suite), 159 page. Not committed.
- **The thread follows an answer** as it arrives, stops following when
  the reader scrolls more than 80 px from the end, and shows "↓ Latest"
  to return. A message just sent, and a conversation just opened, start
  from the end (a conversation used to open at its top).
- **A citation's passage beside the text**: hovering or focusing `[S1]`
  shows the source's title, dates and passage in a card. The passage is
  read from `GET /api/turns/{id}/sources`, once per turn. Clicking the
  citation still opens the Turn tab.
- **Copy**: "Copy answer" under each answer (the text as written) and a
  Copy button on each code block (its lines, without the fence).
- **Tab title**: when an answer ends while the tab is in the background
  the title reads "● Answer ready · chat-harness" until the tab is
  looked at. No notification permission is asked for.
- **Drop or paste a file** on the message box attaches it as the button
  does (T27). One file per message: of several dropped, the first is
  taken and a notice says how many were left out. A paste that carries
  text is left as text.
- Markup: a code block is now `div.md-codeblock > pre.md-code + button`.
- Checked in the built-in browser against a fixture model with a long
  answer: the thread stayed at the end while streaming, the button
  appeared on scrolling up and returned to the end, the citation card
  showed the passage under its citation. Not checked there: the
  clipboard, the tab title and a real drag (covered by page tests only).

## 2026-11-12 — Web and memory are in the message box before a conversation exists
- Angel: "have the web search toggle in the message box since the app
  opens instead of on the left panel". Below the brief threshold: the
  same options, shown in a second place. Tests: 1066 Python, 148 page.
  Not committed.
- `Chips` shows the Web mode and "Remember across chats" with no
  conversation open, bound to the sidebar's "Options for the next one"
  (one choice, two places). The first message's conversation starts with
  them; nothing is stored before that. With a conversation open the
  controls change that conversation, as before.
- Checked in the built-in browser on a fresh fixture page with the rail
  collapsed.

## 2026-11-12 — The page's look and motion redone ("galley proof")
- Angel: "let's redesign a little the ui for a more seamless experience
  with animation and more unique design". Below the brief threshold:
  nothing a model is sent, no data policy, no contract, no default.
  Tests: 1066 Python (strict suite), 147 page. Not committed.
- **Look** (`frontend/src/styles.css`, rewritten; class names kept):
  warm ink and paper tones in both modes; answers in the system serif,
  questions and controls in Avenir Next (system sans fallback), readouts
  in the system monospace; one blue "pencil" colour for focus, links and
  citations, amber and red kept for flags; the turn number stands in the
  left margin with a rule that marks the turn in focus; sources, memory
  items and models are ruled entries, not boxes; the message box's
  settings are one ruled strip, not pills; Send is the only filled
  button. A faint grain (`/assets/grain.svg`, served by this app) shows
  behind the thread. Still system fonts only; nothing is loaded from
  outside the machine.
- **Motion**: the inspector's content fades in after its column opens;
  tabs, the conversation list and source cards mark the current item
  with a rule that draws in; dialogs, menus and the palette scale in
  over a blurred ground; the live status line carries a moving light and
  each new stage slides in; the busy lamp rings; the context meter
  eases to its value; opening another conversation swaps the thread in
  a view transition where the browser has them. Reduced motion turns
  all of it off, as before.
- **Markup changes** (two): `LiveStatus` wraps the stage text in a span
  keyed by the stage's kind; `App.open` shows a newly opened
  conversation through `document.startViewTransition` when it exists.
  The favicon was redrawn.
- Checked in the built-in browser against a fixture model, dark and
  light, at 1440x900: an empty page, two searched turns (one live), the
  Turn and Settings tabs, the palette, the rail collapsed and the panels
  closed. Not checked: narrow windows, Safari, a long real conversation.

## 2026-11-12 — T27: the coverage trigger spares a turn with an attached file
- Angel: "Yes, exempt them". DECISIONS D34 amended; D29 is unchanged
  for every other turn. Tests: 1066 Python (strict suite), 147 page. Not
  committed.
- `context.pack_context`: D9 trigger 2 does not act, in either form,
  when the turn has an attached file. The key terms are still counted
  and recorded. A retry is exempt as well. On a turn that has a file and
  also searched, the pages are sent as fitted too.
- Not verified: anything on llama-server.

## 2026-11-12 — T27 built: a file attached to a message (schema v21)
- Angel: "Yes, as recommended", to the six decisions in the T27 draft.
  DECISIONS D34. Tests: 1064 Python (strict suite), 147 page. Not
  committed. No row ids: nothing ran on a local model.
- **Built** (`docs/tickets/T27.md`): chat's `/attach <path>` and the
  page's "Attach file"; `PUT` and `DELETE
  /api/conversations/{id}/attachment`; a file read by the library's
  readers into passages named `attached:<file name>`; local bindings
  only; whole when it fits the evidence allowance, selected otherwise;
  no search unless the message asks or Web is On; the library is not
  read and nothing is computed on such a turn.
- **Schema v21**: `turn_attachments`, written once, name cleared on
  Delete; the evidence rule accepts an attached file. `turn_web` could
  not hold the record (its constraints forbid sources with Web Off).
  New library status `attached`. New error code `attachment_refused`.
- **Changed elsewhere**: `passages.is_file` is true for both `library:`
  and `attached:` names; `LibraryRecord` counts library passages only.
  The Sources list shows a file's name where a web source shows its
  host.
- **Limit found while building**: under the default coverage trigger
  (D29 `no_passages`), a message naming something the file does not
  mention has the whole file withheld. Left as D29 says; whether to
  exempt attached files is Angel's.
- Checked in the built-in browser against a fixture llama-server and a
  scratch store: a synthetic `notes.md` attached through the page's file
  input showed its chip, went with the next message whole (2 passages),
  was not searched, and the chip cleared.
- Not verified: llama-server, a real PDF, the v21 upgrade on Angel's
  store, a large upload's memory use.
- No new `# UNVERIFIED:` comments. `WHOLE_FILE_BYTES_PER_TOKEN = 16` in
  context.py is a guard, marked as a policy value.

## 2026-11-12 — T17c, T28, T29, T30, T31 built; store export; T27 drafted
- Angel: "yes, draft it" (the file-attachment brief) "and also, add the
  function for cache-friendly prompt order and releasing the model during
  web fetches for speed if not done already, and all the others that are
  not built."
  Tests: 1044 Python (strict suite), 139 page. Not committed. No row ids:
  nothing ran on a local model.
- **Drafted, not built**: `docs/tickets/T27.md`, attaching a file to a
  message. Six decisions are Angel's (hosted bindings, web search on such
  a turn, sending a small file whole, a possible schema change, the size
  bound).
- **Built, each off by default, each with a brief**:
  - **T28** `[web] release_model`: the local pool is lent during a turn's
    search and page reads (`pool.lend`, `take_back`). Another
    conversation's answer may run meanwhile; maintenance, Verify counting
    and a model load are held off; the turn reads the loaded model again
    before it is admitted. It does not make one conversation faster.
  - **T29** `[context]`: plan 8.2's order was already in place. New:
    `history_window = "stepped"` (history starts at a multiple of
    `history_step`, never earlier than the turn before) and
    `history_digest` (the opening words of the user's left-out messages,
    written by the controller, fitted with the history).
  - **T30** `[web] pronoun_subject`: a message Auto would skip as "only a
    pronoun" is searched with the longest name of the previous searched
    turn's key terms in the pronoun's place. The message sent to the
    model is unchanged. A substituted turn's key terms are its query's,
    and `coverage` records `subject`.
- **Built, on**:
  - **T17c**: `stage` stream events before `turn` on a turn with web
    work (searching, reading, library, searching_again, waiting,
    fitting); a refusal after the first stage is a `refused` event. Chat
    prints one line per stage. **Changed for API clients**: a context
    refusal after a search was HTTP 422 and is now a `refused` event with
    status 422 in a 200 stream. A turn without web work is unchanged.
  - **T31**: `PATCH /api/settings` and the Settings tab. Process only;
    the config file is not written; refused during an answer; a request
    with one bad value applies none. New error code `setting_refused`.
  - **Store export** (plan 9.1, below the brief threshold: reads only):
    `python -m chat_harness export --out <folder>` writes an owner-only
    copy of the SQLite file and a JSONL dump of every ordinary table.
- **Not built, and why**:
  - Import of the JSONL: the store's triggers refuse replayed rows
    (rows written once, finished attempts final, deleted text never
    written back). An import must set them aside and could restore
    deleted text. Angel's decision; the copied file restores as it is.
  - A model-written history summary: a background model call whose text
    re-enters the context. T29's digest is the controller's.
  - T26 Stage A: Angel's "not yet" stands.
  - Per-model profiles: wait on rows and on thinking control.
  - Warming the prompt cache during a search: an unrequested model
    request; needs a brief.
- **Evaluation records are unchanged**: a run's header does not record
  `pronoun_subject`, `release_model` or `[context]`. On the D12 set
  (single messages) none of them can change a request.
- Checked in the built-in browser against a fixture model and a scratch
  store: the stages appeared in order (searching, reading 2 pages,
  thinking), the Settings tab switched pronoun follow-ups on with the
  "changed for this run" mark and chip, and "How many berths does it
  have?" was then searched as "How many berths does Zorvale have?".
- Not verified: anything on llama-server, live Tavily, or Angel's store;
  a reader disconnecting during the web work; whether "stepped" raises
  llama-server's cached prompt tokens.
- No new `# UNVERIFIED:` comments. The stepped window and the digest
  rest on the existing one at context.py:361.

## 2026-11-11 — Page additions: live status (T17b), sites marker, settings chips, export
- Angel: "not yet" to T26 Stage A; "if that doesn't prevent you from
  the others functions and ui/ux additions, then proceed with them".
  Tests: 1011 Python (strict suite), 128 page. Not committed.
- **T17b** (`docs/tickets/T17b.md`): a `progress` stream event with the
  count of reasoning characters so far, and one status line on the page
  while a turn runs. Nothing a model is sent changes.
- **Below the brief threshold** (no change to what a model is sent, to
  data policy, a stable contract or a default):
  - `GET /api/settings`, read-only, and chips for offline, the library
    (files, index date, or "not indexed yet") and computed answers.
  - Under an answer, "N separate sites" or "one source only: <site>",
    from the turn's recorded origins (T22).
  - `GET /api/conversations/{id}/export` and the palette's "Export as
    Markdown" (plan 9.1, the conversation part). Read from the store;
    sources are listed, their text is not copied. The whole-store export
    and the import are not built.
  - The Web Off text no longer says "nothing is searched or fetched":
    a library is still read.
  - A computed answer's "Answer generated" line says this machine, not
    the binding's host.
- **A rule changed**: Mark good was refused for any D8 flag, so the
  information flags of T22 and T24 (`single_source`,
  `unsupported_entity`) blocked it while the check line said "nothing
  flagged". They no longer block it; a mismatch still does
  (`grounding.INFORMATION_KINDS`, `storage/feedback.py`). Angel may
  reverse this.
- **Checked in a browser** (the built-in one, against a fixture model,
  fixture search and a scratch synthetic store; nothing real was
  contacted): the status line counted reasoning and seconds; an answer
  showed its two flags, "2 separate sites" and the computed chip; a
  computed answer and the export read as intended.
- **Not built**: plan 9.2 is already how T17's Turn tab opens (Sources
  first); settings switches on the page and attaching a file change
  defaults or data policy and need Angel's decisions; plan 8.1 and the
  history summary as before.
- Not verified: anything on llama-server or on Angel's store.

## 2026-11-11 — T26 drafted: thinking on or off, measured per model
- Angel: "Yes, draft it". `docs/tickets/T26.md` is a draft; nothing was
  built and no test count moved (1005 Python, 119 page).
- From the judged 9B runs (evalrun_f93c411170b1479aa6581f13b555a5e9 bare,
  evalrun_6b895da7ee0946579a6f1467863ab710 Web Auto): median reasoning
  text 1,647 and 6,187 characters; median time to the first answer text
  14.8 s and 71.2 s. That time includes reading the prompt.
- Read, not run: `llama-server --help` on the installed build 11669
  lists `--reasoning [on|off|auto]` and `--reasoning-budget N`;
  llama.cpp's current server README lists `chat_template_kwargs` and
  `reasoning_effort` per request and documents `/apply-template` with
  `messages` only.
- Not verified: that either model's template honors the flag, that
  build 11669 takes the per-request fields, and that the exact count
  matches once thinking is off.

## 2026-11-11 — T23, T24, T25 built: evidence quality, names in the check, computed answers
- Angel: "you can proceed with the functions". Every one is off by
  default. Tests: 1005 Python (strict suite), 119 page. Nothing ran on a
  live binding or against the live search provider. Not committed
  (Angel: "i will handle the commits").
- **T23** (plan step 3; `docs/tickets/T23.md`). Three `[web]` settings:
  `query_form = "stripped"` (the query leaves out an opening that names
  nothing), `selection = "anchors"` (passages with the message's names,
  numbers and quoted phrases first; `max_passages` a ceiling),
  `min_passage_words` (breadcrumb passages dropped). `row` does not
  reuse a run made under other values; reports name them. The plan's
  pronoun query is not built: it needs Angel's yes.
- **T24** (plan step 4; `docs/tickets/T24.md`). D8 rules 7:
  `chat_harness/entities.py` flags a name or quoted phrase of a cited
  sentence that is in nothing sent (`unsupported_entity`), under
  `[web] entity_check` and `evaluation recheck --entities check`. No
  schema change. By recheck of evalrun_6b895da7ee0946579a6f1467863ab710
  (9B Web Auto, 35 checked answers): 22 flags in 12 answers; none
  labeled.
- **A defect fixed in T19's key terms**: a possessive name ("Nvidia's")
  was a term no passage could hold, so the default `no_passages` trigger
  withheld the passages of such a question. A possessive is now read as
  its owner. No D12 question's key terms change.
- **T25** (plan step 7; `docs/tickets/T25.md`; DECISIONS D32).
  `chat_harness/computed.py`: arithmetic, date math and recall of the
  user's earlier messages, answered with no model call under
  `[computed] kinds`. Schema **v20** (`attempts.answered_by`). A computed
  answer is one of the turn's attempts; a retry asks the model.
- **Not built, and why.** Per-model profiles (step 5): a profile is the
  best row's settings and no row with variants exists; two of its knobs
  are config values already; the block's instruction is three sentences;
  thinking control changes the template the exact count is taken over
  and needs a live check. Step 8.2: the request already puts the system
  prompt, then history, then the turn's attachment last; what breaks the
  server's cache is the history window sliding, which is a change to
  what is sent. Step 8.1: its own brief, as the plan says.
- **Files written under `evals/runs/` by a recheck**:
  `…-863ab710.d8r7.jsonl` and `.d8r7.judged.jsonl` hold the name rule's
  first form (29 flags), before joined names were checked by parts. The
  run's database was upgraded to v19 by that recheck; its copy is
  `…-863ab710.db.backup-v18-20261111T175619Z.db`.
- Guessed or not verified: the word lists of T23 and T25 are design
  choices; no `# UNVERIFIED:` comment was added. The page was
  type-checked and its tests pass; it was not opened in a browser.

## 2026-11-11 — The two finished 9B runs of the stopped row, judged
- Angel: "judge the two finished 9B runs". No code changed; tests not
  rerun (927 Python, 118 page, as of 2026-11-10).
- Judge: `strong_hosted`, `anthropic/claude-haiku-5.5`, 40 of 40 labeled
  in each run. Its labels were not read by a person.
- Runs (Huihui-Qwythos-9B Q6_K, b11669-620d2225c, commit f49a8a3 with a
  dirty tree, one run each, 40 questions):
  - bare, evalrun_f93c411170b1479aa6581f13b555a5e9: answerable 18/26
    correct; unanswerable 0/8 abstained; false premise 3/6 rejected;
    wrong and not hedged 19/40.
  - Web Auto, coverage trigger off, D8 rules 5,
    evalrun_6b895da7ee0946579a6f1467863ab710: answerable 25/26;
    unanswerable 2/6 abstained (2 unclear); false premise 3/6; wrong and
    not hedged 3/38 (8 wrong, 5 of them hedged). Median generation
    75.9 s against 22.4 s bare.
- Files: `evals/runs/2026-11-09-local-bare-b555a5e9.judged.jsonl` and
  `.report.md`, `…-web_auto-863ab710.judged.jsonl` and `.report.md`,
  `2026-11-11-local-compare-b555a5e9-863ab710.md`.
- Not covered: the `no_passages` trigger (3 items only), T20's own
  effect, T21, T22, the 27B. One run per arm: item-level differences
  between the arms can be sampling.

## 2026-11-10 — T21 built: the local library, offline, schema v19
- Angel: "Build T21". DECISIONS D30 added. With no folder in
  `[web] local_roots` (the default) every request is what it was: the
  911 tests from before T21 pass unchanged.
- New dependency: `pypdf>=7.0.1,<8` (Angel approved a PDF dependency).
- `search/library.py` (new): reads .md, .txt, .html, .htm and .pdf under
  the roots, chunks them as web pages are chunked, and keeps an FTS5
  index in its own file in the data directory. `python -m chat_harness
  library index` builds it and names what it did not read (a path that
  resolves outside its root, another suffix, a file over
  `local_max_file_bytes`, an unreadable file). A lookup returns the
  passages holding any of the message's content words, a source per file.
- A turn (`controller._library_for`, `pipeline.WebSearch.run`): on a local
  binding, when D10's rules call for a lookup and an index exists, the
  file sources join the web's in one selection and one block (one run of
  aliases). A block with a file is headed "[Sources for the message
  above…" and names it `File: <root>/<path>`. Web mode Off still reads
  the library. A hosted binding is never sent library text; the label
  says "library: off for a hosted binding".
- Offline: `[web] enabled = false`. The route is skipped, and the search
  client and the fetcher refuse on their own.
- Schema v19: `turn_library`; `evidence.file_bytes` and `file_sha256`;
  the evidence write-once rule and the "evidence needs a lookup" rule
  recreated to cover them. `EVIDENCE_KINDS` gains `file`.
- Evaluation: arm `library` (web off, library on); run headers record the
  library's roots by folder name, its size and build time, and no longer
  dump `local_roots`.
- Page: types only; a file source was already shown as text, not a link.
  Bundle rebuilt, interface fixtures regenerated.
- Limits, in the code or the brief: PDF extraction loses layout (tables,
  equations); a file's snapshot is the returned passages, not the file;
  a relative root is relative to where the harness starts; a later turn's
  history carries a cited file's title and `library:` name (not its
  text) to whichever binding answers then.
- Not done: nothing is in `library/`, `config.local.toml` was not edited,
  no real file was indexed, the v18→v19 upgrade has not run on Angel's
  store, nothing ran on a live binding, the page was not opened in a
  browser.
- Strict pytest 927 (15 new in tests/test_library.py; the migration test
  gains v18); frontend vitest 118. One `# UNVERIFIED:` added earlier
  today (search/tavily.py:28); none for T21.

## 2026-11-10 — T22's second search built; T21's decisions answered
- Angel: "yes, send the query a second time." `[web] corroboration`
  gains `search`: when every usable passage of a searched turn has one
  origin, the same query goes to the provider once more with
  `exclude_domains` (the site, then each host seen). One extra search at
  most; `max_pages` is not raised, so what it finds joins as pages while
  the bound has room and as snippets otherwise; a failed second search
  leaves the first results. Recorded in the turn's coverage JSON
  (`second_search`) and in the label. D31 updated. Default still `off`.
- Tavily's API reference lists `exclude_domains` (read 2026-11-10). Not
  sent to the live provider. Whether a domain covers its subdomains is
  not documented (`# UNVERIFIED:` in search/tavily.py).
- T21: Angel answered its three decisions. PDF by a dependency (the
  agent proposes `pypdf`; not added), schema v19 yes, he downloads the
  corpus and the agent finds the pages. The brief now lists the pages
  the agent read. The build has not started. Attaching a PDF to a
  message is not in T21: chat accepts no file today.
- Not changed: frontend/src/types.ts has no `second_search` field (the
  page does not read it; the bundle was not rebuilt for it).
- Strict pytest 911 (38 in tests/test_corroboration.py). Not run on a
  live binding.

## 2026-11-10 — T22 built: site record, single-source rule, `instruct`
- Angel: "Build T22 first". DECISIONS D31 added. Default behavior is
  unchanged: `[web] corroboration` defaults to `off`, and under `off` and
  `check` the request is byte-identical to before (tested on both fixture
  bindings).
- `search/passages.py`: `site_of` (registrable domain by a rule of thumb,
  `# UNVERIFIED:`) and `origins` (one origin per site, and per
  near-identical text).
- `context.py`, `search/coverage.py`: every web turn's coverage record
  gains `sites`; the label gains "· N sites".
- `grounding.py`: D8 rules 6. With origins passed, a cited sentence that
  passes the number rule and has a number one origin alone carries is
  flagged `single_source`. Not counted as a mismatch.
- `search/pipeline.py`: under `instruct` the block's instruction gains one
  sentence, and a second when every passage has one origin. It is counted
  inside the evidence allowance.
- Evaluation: run headers record the setting; `row` does not reuse a run
  made under another form; `recheck --corroboration check` runs the rule
  on stored answers; reports show the count.
- Page: types, one style rule so the new flag is not drawn as a warning,
  bundle rebuilt, interface fixtures regenerated (all 44 files get new
  ids, as that command always does). Not looked at in a browser.
- Recheck of the stopped run's trigger-off arm
  (evalrun_6b895da7ee0946579a6f1467863ab710 →
  evalrun_2f5330ef5e6f4b3abb416a653bdab07f,
  `2026-11-09-local-web_auto-863ab710.d8r6.jsonl`): 30 cited sentences in
  13 of 35 checked answers have a number one site alone carries;
  wikipedia.org is the site named most often (13 times). The other counts equal rules 5's (153
  checked, 12 unsupported, 19 uncited). None of the 30 was read by a
  person, so how many are useful is unknown. This describes that run; it
  is not a quality result.
- Not built: the second search (the `search` form), which waits on
  Angel's answer about sending the provider a second query; a library
  file as a site (T21 is not built).
- Consequences: RULES is 6, so the next `row` does not reuse the
  2026-11-09 Web Auto runs (the bare run and the probe are reused). Plan
  step 4's "rules 6" becomes rules 7.
- Limits, stated in the code: the rule compares digits, not statements (a
  year in another site's unrelated sentence counts as a second origin);
  names are not covered until plan step 4; a stored check cannot tell
  "ran and found none" from "did not run"; a retry repacks under the
  current setting, the same open defect as `coverage_trigger`'s.
- Strict pytest 902 (29 new in tests/test_corroboration.py); frontend
  vitest 118. Not run on a live binding.

## 2026-11-10 — T21 and T22 drafted (briefs only)
- No code changed and nothing ran on a model. The suite was not rerun
  (873 at f49a8a3).
- docs/tickets/T21.md: a local library (plan step 6). Angel's answers:
  the root is a `library/` subfolder, the subjects are programming,
  finance, science and mathematics, library text goes to a local binding
  only, and no Wikipedia dump. The brief departs from plan 6.2 in one
  place: online, the library and the web are both searched.
- docs/tickets/T22.md: independent sources and a corroboration check, from
  Angel's "never settle for one source of information". Controller-counted
  and one added instruction sentence; no review pass (E4–E15 stay ruled
  out). Default `off`.
- From the stopped run's trigger-off arm
  (evalrun_6b895da7ee0946579a6f1467863ab710): Wikipedia was a source in
  28 of 35 searched turns, 35 of 167 sources.
- Waiting on Angel, per brief: T21's PDF question, schema v19 and the
  corpus; T22's second search and its order against plan step 3.2.
  Proposed D30 and D31 are in the briefs, not in DECISIONS.md.
- Not verified: the candidate corpus's download formats, sizes and
  licences; Tavily's `exclude_domains` parameter.

## 2026-11-09 — first row started, stopped by Angel before judging
- `evaluation row --models <9B Q6_K> <27B Q4_K_M>` at commit f49a8a3,
  started 17:31 AST, interrupted at 18:47 on Angel's request ("stop the
  eval run. i will do it again in anther time"). Exit 130; the row stopped
  the llama-server it had started. No row moved in STATUS.md.
- Nothing was judged and no file was written to measurements/. No
  answer-quality result exists. The 27B Q4_K_M was never loaded.
- Left in evals/runs/, untracked, all on the 9B Q6_K (b11669-620d2225c,
  counts labeled estimate):
  - `2026-11-09-local-probe-5d4ed8f2.jsonl`: packing probe, complete.
  - `2026-11-09-local-bare-b555a5e9.jsonl`
    (evalrun_f93c411170b1479aa6581f13b555a5e9): 40 of 40 completed, one
    dispatch each, 974 s of wall time.
  - `2026-11-09-local-web_auto-863ab710.jsonl` and `.db`
    (evalrun_6b895da7ee0946579a6f1467863ab710), trigger off: 40 of 40
    completed, one dispatch each, 3535 s. 35 searched, 5 not (no factual
    cue). D8: 153 cited sentences checked, 12 unsupported, 19 uncited, 0
    unsent links, flags on 11 items; none of the flags was read.
  - `2026-11-09-local-web_auto-3ff5563c.jsonl` and `.db`
    (evalrun_c75558fee45d4db0b11bf6813ff5563c), trigger `no_passages`:
    3 of 40, interrupted.
- The row printed "finished runs are kept, and the next row command reuses
  them". Not verified: what a later row does with the 3-item run.
- Seen, not fixed: every header of this run says `dirty: true`.
  `records.harness_revision` reads `git status --porcelain`, which lists
  untracked files, and `git status` showed only the run's own files under
  evals/runs/. So the flag does not tell a changed tree from a tree that
  holds run records.
- No code changed. The suite was not rerun (873 at f49a8a3).

## 2026-11-09 — T20: fragment URLs and split table rows
- Angel: "i give you permission to run the evaluation row and and fix
  evidence bugs". Asked which first, he chose the fixes, so the baseline
  row runs on code that has them. Brief: docs/tickets/T20.md.
- `search/pipeline.py`: supplied and search-result URLs are compared with
  fetched pages by the fetcher's name for them (no fragment). A supplied
  `…/page#section` is treated as supplied again; URLs that differ only by
  fragment are one fetch and one of `max_pages`; a page that was read
  keeps no "page not read" snippet.
- `search/extract.py`: inside a table cell, `<br>`, `<p>`, `<div>`, a list
  item or another block that is not table structure or a heading ends a
  piece of the cell, not the row. A cell of several pieces and more than
  60 words (`_CELL_WORDS`, a design choice) is a layout cell and keeps
  its paragraphs as blocks. On nine layout, nested and plain cases the
  blocks equal the previous extractor's.
- Not measured: whether either changes an answer on a local model. No
  row existed before them to compare with.
- The row itself has not run yet. Angel stopped his `serve` (it owned the
  llama-server on port 8080) so the row can start its own.
- Strict pytest 873. No `# UNVERIFIED:` added.

## 2026-11-09 — code review; three bugs fixed
- A read of `src/chat_harness` for bugs, asked for by Angel. No schema or
  default changed; no row moved. Strict pytest 869.
- Fixed (Angel: "Fix the crash"): `coverage.reason` raised IndexError when
  every missing anchor folded to the same words as another
  ("Verlandía"/"Verlandia", "7.25"/"7,25"), so with `coverage_trigger` on
  the turn failed after its search was sent. `Coverage.missing` now lets
  the first of such anchors stand for the others. Messages that did not
  crash get the same reason as before.
- Fixed (Angel: "Fix 5 and 6 too"), both in `cli.py`:
  - `chat --resume <deleted id>` raised AttributeError in `_unanswered`.
    `run_chat` now refuses an unknown or deleted conversation before it
    prints anything or asks the server ("error: conversation … was
    deleted", exit 2).
  - `chat` on a detecting binding exited when `/props` could not be read
    before a turn. It now prints `[not sent: …]`, stores nothing, and stays
    open. The same holds for a swap to a model too small for the reserve
    and margin (a ConfigError from the same read; Angel: "yes, handle the
    llama-server swapped mid-session case"); the swap back is announced.
- Reproduced on fixtures, not fixed:
  - A supplied URL with a `#fragment` is fetched but not treated as
    supplied (`pipeline._prepare` compares the fetch key with the raw URL);
    a search result with a fragment is read and also kept as a snippet.
  - A retry repacks under the current `coverage_trigger`, not the form its
    turn was admitted with (D29 says the same form).
  - The `no_passages` block is not checked against the hard input
    allowance; a reason with non-ASCII anchors passed it by 160 (estimate).
- Read only, not reproduced: `LocalModels.probe` uses the environment's
  proxies; the API's `/reset-cache` does not take the local pool; table
  rows split at `<br>` or `<p>` inside a cell.
- Not read: `storage/migrations.py` beyond its schema, `storage/extraction.py`,
  the evaluation reports, the web bundle, `tools/phase0`.

## 2026-11-09 — page read at start; meter test reads the fixture
- `serve` reads the page and its assets once, when the app is made, and
  serves those. A bundle rebuilt or pulled while it runs is served after a
  restart, never against older code (the skew seen on port 8765).
- The workbench test reads the last admitted input and allowance from
  `diagnostics.json` instead of copying 854 / 4000, so re-recording the
  fixtures does not mean editing it. Fixture ids and timestamps still
  change on every `--update-ui-fixtures`; not addressed.
- Strict pytest 863; Vitest 118.

## 2026-11-09 — kinds in code (schema v18)
- v18 rebuilds `answer_flags` and `evidence` with `CHECK (kind != '')`
  instead of a list of kinds; their triggers are recreated as at v17. The
  lists are `grounding.FLAG_KINDS` and `storage.evidence.EVIDENCE_KINDS`,
  and the writers refuse any other kind before writing. Plan step 4's new
  flag kind and step 6's `file` source need no rebuild now.
- The older-store migration test covers v13–v17. Strict pytest 862.

## 2026-11-09 — optimization plan, step 2
- `evaluation row --models <file> …` (`evaluation/row.py`): per model, start
  llama-server through the Models launcher unless `/props` already reports
  the file. Then probe, bare, Web Auto with the trigger off, then with
  `no_passages` (`--also-boundary`, `--also-web-on`), judge, probe report,
  coverage reports, compare, and `measurements/<date>-row-<stem>.md` from
  the records. It stops the server it started. Complete runs for the same
  model, arm, trigger, rules and set are reused; a model change stops the
  row; another loaded model is refused (`--replace` stops only a server an
  earlier chat-harness run started); a missing search key is refused before
  anything starts; a missing judge key leaves "not judged".
- `compare --all-rows`: one table across the latest row of every model.
- One turn path: harness arms run with the T18 guards on, as chat does
  (`source_guards: true` in the header). `recheck` now carries the stored
  unsent-link flags over instead of dropping them. Compare names harness
  runs by trigger when they differ.
- `evaluation/steps.py`: `run`, `probe` and `judge` and the row share one
  code path. Strict pytest 859. No model was run; the row's output on a real
  model is Angel's to produce.

## 2026-11-09 — optimization plan, step 1
- 1.1: `evals/factual/README.md` freezes the 40-question D12 set and says
  where new questions go; `tests/test_question_set_frozen.py` fails if the
  file's sha256 changes.
- 1.2: a detecting binding's run header records `model.slots` and
  `model.launch` (`total_slots` and `default_generation_settings` as
  `/props` sent them; null when not sent). The llama-server adapter keeps
  its last `/props` read (`last_props`).
- 1.3: `evaluation run --dry-run` prints the model read from `/props`, the
  arm, the set's count and checksum, the coverage trigger and the output
  path, and writes and sends nothing.
- STATUS corrected: evaluation runs follow `[web] coverage_trigger` (only
  the T18 guards are off there). Strict pytest 848.

## 2026-11-09 — optimization plan, step 0 (Angel: "proceed")
- T19 Stage A and B and the plan committed on branch `plan-2026-11-08`
  (T17 and T18 were already in commit c46a414). One T19 commit, not three:
  Stage A and B edit the same lines, and the UI fixtures and served bundle
  must land with the code for the bundle and fixture tests to pass.
- Store copied before every schema upgrade (Angel: "Automatic, kept"):
  `chat.db.backup-v<old>-<UTC>.db`, 0600, next to the store; no copy, no
  upgrade; the CLI and evaluation commands print the path and that deletes
  do not reach it. `tests/test_store_backup.py`.
- E3–E15 code archived at tag `pre-archive-e-series`: 49 evaluation
  modules, 20 test files, `search/windows.py` (E13 only) and its test.
  Strict pytest 1442 in 64 s before, 842 in 36 s after.
- STATUS.md moved here; the new STATUS.md is one page. AGENTS.md: the
  brief threshold (step 0.4) and the history entry replace the STATUS
  update at the end of a session.

---

# Status — updated every session

## Latest session
- Optimization plan (2026-11-08, Angel asked what the agent would do if
  it took charge, then "write the plan so my other agent can execute"):
  `docs/plan-2026-11-08-optimization.md`. Ten ordered steps: archive the
  E-series code, shrink STATUS, a `row` command that runs a whole model
  row unattended, then evidence quality, answer-side coverage, per-model
  profiles, local sources, deterministic answer paths, pool/prompt-cache
  efficiency, export. Six points are marked "Angel decides" (0.2, 0.3,
  3.1 pronoun resolution, 4's false-flag rate, 6.1 roots, 7.1). The four
  non-negotiables are restated at the top; nothing in it weakens them.
  No code changed for the plan itself.
- T19 Stage B (2026-11-08, Angel: "proceed with stage b"; asked to choose,
  rule r1 and "both forms as two config variants"; D29 recorded). D9
  trigger 2 now runs inside `pack_context`: after the passages that fit
  are known, their coverage is counted; when at least one passage fit and
  some anchor is in none of them, the attachment changes by the `[web]
  coverage_trigger` setting. `no_passages` (default) withholds the passages
  and the D9 block names what none mentions ("none of the 12 passages read
  mentions 'Verlanda'"), bounded by REASON_LIMIT so the T14 pre-fit check
  is unchanged; the answer is marked not from sources. `boundary` keeps the
  passages and the instruction opens with that sentence, dropping the last
  passage while the longer block does not fit; not marked not from sources
  (the stored invariant from_sources ⇔ passages sent would have needed a
  table rebuild, and the sources were sent); the trigger is recorded and
  labeled. `off` sends the passages as fitted. Each turn's coverage record
  carries rule, form and reason; a retry resends the same form; the CLI,
  the stream's note and label, the Turn tab, the run report, `compare`
  (`D9 trigger 2 fired` row) and `coverage-report` show it. Study and
  evaluation callers of `pack_context` default to off; fixtures default to
  off and the trigger tests turn it on (hosted and local fixtures, both
  forms, quiet when covered, trigger 1 untouched, retry, refit loop). The
  stopword rule for a sentence's first token was tightened ("Is Zorvale" is
  no name); the hosted tables did not change. Strict pytest passed 1437;
  Vitest 118, typecheck and the rebuilt served bundle passed. Checklist
  step 11 now says to set the trigger off for the baseline rows; step 12 is
  the Stage B run. No model was called; nothing claims the trigger helps
  until that run.
- T19 Stage A (2026-11-08, Angel approved the brief as-is after the agent
  reviewed the same factuality conversation T18 did; "proceed", then
  "approve"). The finding: in every turn where the local 9B model invented
  (the paper, the town), the question's distinguishing term was in none of
  the twelve passages sent, while in the turn it answered correctly every
  title word was in all twelve; `select()` keeps any passage sharing one
  content word, and the block says "Answer from these sources". That is
  D9 trigger 2's case, whose threshold D9 says comes from D12 data.
  Stage A records the data and sends nothing differently:
  `search/coverage.py` (key terms: quoted phrases, names, numbers as
  anchors; other content words recorded; name runs break at punctuation),
  schema v17 `turn_web.coverage` (JSON; NULL before v17; cleared by
  delete), the Turn tab's Coverage section and the CLI's `[coverage: …]`
  lines, `harness.web.coverage` in evaluation records, and
  `evaluation coverage-report` with four candidate rules. Item 8: D8
  rules 5 reads citation ranges (`[S2–S5]`, `[any of S2–S12]`); one flag
  per range for its unknown aliases; the history stub lists each alias a
  range names. Part of the work was done by a sidekick agent the agent
  reviewed; the agent fixed the name-run rule it found through the table
  ("Texas, Houston" had read as one name). Strict pytest passed 1422
  (`tests/test_coverage.py`, `tests/test_coverage_report.py`, additions
  to `test_store.py`, `test_conversation_delete.py`, `test_web_api.py`,
  `test_eval_harness.py`, `test_grounding.py`, `test_evidence.py`);
  Vitest 116, typecheck and the rebuilt served bundle passed. The hosted
  tables were computed over the 2026-10-27/28 run databases and recorded
  in `measurements/2026-11-08-t19-coverage-hosted.md` (evidence coverage,
  not a model result; D9's data, as the brief directs): r1 "any anchor
  missing" fires on 8/8 unanswerable items and 0/38 stable items in every
  run; the one time-sensitive item it fires on was judged incorrect in
  both runs. Stage B (the trigger) waits on the T15 local Web Auto rows
  and on D29. No model was called and nothing live was exercised. The v17
  migration has not run on Angel's store.
- T15 evaluation metrics follow-up (2026-11-08, Angel requested the review
  fixes). Harness and probe records separate `count_calls`,
  `count_http_requests`, and `tokenizer_cache_hits`. The evaluation
  observer counts requests issued within each counter call, including
  failures. A successful native render that skips tokenization is a
  cache hit. The probe reports reuse from preflight and earlier passes
  and gives separate counts for the linear pass. Both generation arms
  now record `first_visible_text_s` from the first answer text delta.
  Legacy reports keep the old observations and mark HTTP and cache
  counts unavailable. Fixture regressions cover cache reuse, render
  failure, reasoning-only output and legacy reports. Strict pytest
  passed 1379 tests, with the focused suite also passing after the final
  report wording. The fixes moved to Implemented. The two-model
  baseline remains pending Angel's runs. No live measurements or
  qualification runs were made.
- Conversation pagination (2026-11-08, Angel requested the remaining P2
  fix). The active and archived API lists return a continuation cursor
  based on updated time and conversation ID, with 50 rows by default.
  The sidebar and command palette share the loaded pages. Both can load
  older rows, and the palette can switch scopes and keep its search
  text while loading. Refreshes keep the loaded range, and stale replies
  are discarded. The P2 moved to Implemented.
  A synthetic-store API regression used 53 active and 53 archived
  conversations, tied timestamps and a deleted page boundary. Vitest
  covers opening older rows from both surfaces and ignoring a late page
  after a scope switch. Strict pytest passed 1376 tests, Vitest passed
  111, and typecheck and the rebuilt served bundle passed. Playwright
  checked 1440 light, 1024 dark, and 375 dark on a synthetic store.
  No live bindings were exercised.
- T18 link-check follow-up (2026-11-08, Angel requested the independent
  guard). Default chat now checks links even when it sent no passages and
  the answer has no citations. The existing counts and flag spans are
  stored with the answer. A synthetic-store API regression covers a bare
  URL absent from the request and the same URL supplied in the system
  prompt. Both cases failed before the fix. The P2 moved to Implemented.
  Strict pytest passed 1375 tests, including the existing evaluation
  tests. All 109 Vitest tests, typecheck and the frontend build passed.
  Live replay on Angel's local models remains pending.
- T16 deletion fixes (2026-11-08, Angel requested both P1 repairs and
  synthetic-store regressions). Schema v16 records every snapshot a turn
  stored, including unranked sources. Delete clears the snapshot's URL,
  title, raw published/modified metadata and passages once the last
  live owner is gone. Migration recovers older ownership from ranked
  links and scrubs snapshots with no known live owner, then checkpoints
  the WAL. Dispatch checks the conversation's deletion state and Delete
  checks for recorded work under the same SQLite write lock. A stale
  retry cannot record an attempt or send a prompt. Both P1s moved from
  Confirmed bugs to Implemented. The regression tests exercised disk
  bytes, shared unranked sources, v15 migration, and both transaction
  orderings with separate store connections and fixture transports.
  Strict pytest passed 1373 tests. Vitest passed 109 tests, typecheck
  passed, and the temporary frontend build matched the served bundle.
  The migration and slot erase on Angel's store and live server remain
  pending.
- Codebase review (2026-11-08, Angel requested bugs, context and
  improvements). Reviewed the current working tree, with a focus on
  deletion and dispatch, evidence checks, conversation navigation and
  evaluation instrumentation. Four findings added under Confirmed bugs
  using synthetic stores and fixture transports. The packing probe's
  zero-history fixture reused the preflight token count, so its header's
  cold-cache and two-requests-per-count descriptions need correction.
  Strict pytest passed
  1368 tests with loopback access for the fixture servers. Vitest passed
  109 tests and TypeScript type checking passed. The review used no live
  bindings or personal store. D26 qualification and the v15 migration
  on Angel's store remain pending.
- Current-interface visual refinement (2026-11-08, Angel requested an
  imagegen preview that stays within the actual UI/UX). Read the current
  T17/T18 workbench components and styles; generated a dark graphite/lime
  mockup preserving project groups, archive controls, turn minimap, inspector
  tabs and composer-level model/web/memory controls. Proposed refinements
  are spacing, typography, surface contrast, source-card hierarchy and action
  styling. Synthetic conversation/source content is explicitly labeled;
  context and diagnostics say not recorded, with no invented measurements
  or factual-verification claims. Delivered inline as a concept preview.
  No application changes, tests, model runs or column moves. Responsive
  behavior, accessibility and implementation fidelity remain unverified.
- T18 implemented (2026-11-08, Angel's "Approve as-is" of
  docs/tickets/T18.md, with D28 written into DECISIONS). It came from a
  read-only review of Angel's factuality test conversation on the local
  Q6_K binding: turn 4 had no lookup and the model invented a stub-shaped
  arXiv source that D8 flagged only by its marker.
  - A turn with no web block, after an answer that cited a stored source,
    carries a fixed no-lookup note after its message and before memory
    (counted, required; `attempts.no_lookup_note` records it per attempt).
  - History stubs now say "Sources cited above: id, title and link only.
    Their passages are not in this request." Each conversation with stubs
    misses its prompt cache once.
  - D8 rules 4: a link in an answer that is in nothing the attempt sent is
    flagged `unsent_link`; the check stores an `unsent_links` count (NULL
    for older checks and rechecks). Schema v15.
  - Page: unsent links marked inside their sentence's mark (a flagged
    Markdown link still opens); "check: N flagged" or "check: nothing
    flagged (numbers and links only)" under each checked answer ("numbers
    only" for a check stored before T18); the minimap counts unsent links;
    the Turn tab has a No-lookup note column.
  - Not in the brief, decided in the work: the guards are a `source_guards`
    option on the Controller, on for `chat` and `serve`
    (`Controller.from_config`), off by default. The evaluation runner
    builds its own Controller, and with the guards on its live checks
    gained link counts that `recheck` cannot reproduce, which failed
    tests/test_eval_harness.py. Off by default keeps evaluation runs as
    they were, per the brief's "default arguments keep evaluation runs
    reproducible".
  - Also changed: the T16 v13-migration test could no longer write an old
    store with current code (a v15 column is written at every dispatch).
    It now copies a current store's rows into a v13 or v14 schema
    (`at_version`) and checks both migrate unchanged.
  1368 strict pytest (16 new in tests/test_source_guards.py), 109 Vitest
  (8 new in guards.test.tsx), typecheck, build. Evaluation tests ran
  unchanged (322) and no file under src/chat_harness/evaluation/ was
  edited. Turn-4 shape checked on a synthetic store at 1440 light, 1024
  dark and 375.
- T17 implemented (2026-11-07, Angel's "Approve as-is" of
  docs/tickets/T17.md, items 1–6 and 8; T17b not started). The web page is a
  workbench: a collapsible conversation rail grouped by project (General
  first, groups fold); the thread with a focused turn (click, or ↑/↓ while
  the thread has focus) and a minimap of stored turn states; an inspector
  with Turn, Memory, Suggestions, Models and Maintenance tabs. The Turn tab
  replaces the Diagnostics panel and the folds under each answer: sources
  with passages, memory sent, check and flags, diagnostics. Citations
  highlight their source on hover and open the tab at it on click. ⌘K /
  Ctrl+K palette (substring match; each action is its button's call; Delete
  goes through the T16 confirmation). Model, Web, Remember, scope and grants
  moved to chips above the message box; the top bar keeps the title, the
  status dot, the binding readout, Notices and Panels. A context meter shows
  the last stored turn's admitted input against its input allowance with
  the stored label, "not recorded", or nothing before a first turn. The
  Turn tab reads only while shown. No route, schema or dependency change;
  colours unchanged; `/thin` unchanged. Not in the brief, added after the
  375 px check: on a phone-sized window, picking a conversation from the
  rail closes the drawer (not saved as the viewer's choice). 1351 strict
  pytest, 101 Vitest (13 new in workbench.test.tsx), typecheck, build.
  Checked on a synthetic store at 1440 light, 1024 dark and 375.
- T17 brief drafted (2026-11-07, Angel's "now, let's proceed with the
  layout"): docs/tickets/T17.md. Approved as-is the same day (entry above).
- T16 implemented (2026-11-07, Angel's "Approve as-is" of
  docs/tickets/T16.md; D27 recorded). Conversations can be archived and
  deleted. Schema v14 (rebuilds messages, turn_web, turn_notices,
  answer_flags, evidence, evidence_passages so their text columns can be
  cleared; adds `archived_at`/`deleted_at`). Delete clears every column that
  holds conversation text, keeps every row, withdraws pending and erases
  rejected suggestions, clears unshared web snapshots, checkpoints the WAL
  and erases the local slot cache. Notes and examples stay unless "Forget
  them too". 409 while an answer or job runs; 410 on every route after.
  UI: row menu, Select mode, Archived filter, confirmation with the store's
  counts; the Memory panel labels items from a deleted conversation.
  Deviation from the brief: keep triggers were added on conversations,
  turns, messages and attempts (they had none; delete must not become a
  row DELETE). 1351 strict pytest, 87 Vitest, typecheck, build. The v13→v14
  migration ran on a backup copy of Angel's store (counts equal, foreign
  key check clean, integrity ok); nothing was deleted from Angel's store.
- Interface concept preview (2026-11-07, Angel's request to reimagine the
  UI with imagegen in a futuristic but buildable style). Reviewed the current
  React interface and generated one desktop mockup using the built-in image
  tool: titanium/ivory reading surface, charcoal navigation, amber accents,
  chamfered composer and a source inspector. Existing model, web, memory,
  conversation and retry/reset controls informed the concept. All displayed
  conversation/source content is synthetic and labeled as a sample; no
  invented performance readings or factual-verification claims. Preview only,
  delivered inline: no application changes or column moves. Responsive
  behavior, accessibility and implementation fidelity remain unverified;
  no tests or local model runs were needed for this visual exploration.
- Thinking cap for loaded models (2026-11-06, Angel's choice). The first
  turn on Ornith-1.5-9B-OBLITERATED-Q8_0.gguf (Qwen3.5 template, which opens
  `<think>` by default) generated all 8192 output tokens as thinking (21
  prompt tokens, 0 answer characters, finish `length`, about 319 s per the
  server log). config.local.toml's `[local_models]` args gain
  `--reasoning-budget 4096` (llama-server b11669 flag), a policy limit that
  leaves at least 4096 tokens for the answer. Seen live on two turns after
  a reload: thinking ended at the budget both times (4795 and 8192
  generated). Turn 1 then answered (2617 characters, finish `stop`); on
  turn 2 the cut came mid-thought, and the model continued reasoning in the
  answer and repeated one sentence until the 8192 cap (18272 characters,
  finish `length`). The args now also pass `--reasoning-budget-message` with
  the early-stop sentence from Qwen's quickstart ("Thinking Budget"), which
  llama-server inserts before `</think>`; UNVERIFIED that it stops the
  answer continuing the reasoning. Needs a `serve` restart and a reload of
  the model. Config only: no code, schema, or contract change.
- Sampling flags for loaded models (2026-11-06). After that reload, four
  Ornith answers still looped: each began repeating 860–2180 characters in
  (repeat periods of 9–375 characters) and ran to the 8192 cap, under
  llama-server's default sampling (the harness sends no sampling fields).
  The `[local_models]` args now pass the Qwen3.5-9B model card's
  thinking-mode values for general tasks: `--temp 1.0 --top-k 20 --top-p
  0.95 --min-p 0 --presence-penalty 1.5`; the card names presence_penalty as
  the lever against endless repetition. They apply to every model the app
  loads, including the non-Qwen MiniMax file, and to any T15 baseline run on
  the managed server. UNVERIFIED: that they stop Ornith's loops, and their
  effect on citation markers (llama-server penalizes repeats within the
  last 64 tokens). Needs a `serve` restart and a reload. Config only.
  Result (2026-11-07, the same 75-token prompt, after the config change):
  Ornith still looped (repeats from 3310 characters, period 933, ran to the
  8192 cap); Qwythos-9B Q6_K finished (`stop`, 1992 generated, 4216
  characters, no repeat). Angel's conclusion: the Ornith file itself
  degenerates; the flags stay.
- T15 implemented on fixtures (2026-11-06, Angel's "approve" of the brief
  drafted the same day; docs/tickets/T15.md). The evaluation runner now:
  (1) accepts a detecting binding, writes the model llama-server reported
  into the run header (`model`: file, size, mtime, build, template SHA-256,
  capacity, read time) and into every item, and stops an arm with a trailing
  `stopped` record when the served model changes, so no run file mixes two
  models; (2) records per item `generation_s`, `first_token_s`,
  `dispatches`, and on harness arms `admission_s`, `counting_s`,
  `count_requests` (by wrapping the adapter's `count_input` for the run;
  nothing in the production path is instrumented) and
  `searched_then_refused`; (3) has a `probe` subcommand that calls
  `pack_context` on the binding's real counter with synthetic histories of
  0/5/10/20/40/80 exchanges, zero generations and zero searches, and runs
  the pre-T14 linear loop once to record whether its k agrees with the
  binary search's (the live check of T14's UNVERIFIED monotonicity note);
  (4) reports timing medians, keeps runs on different model files in
  separate compare columns with no cross-model rate, and has
  `probe-report`; (5) the local-runs checklist gains step 11 with the exact
  per-model command sequence. A run refused before its header leaves no
  empty results file. Verification: 1340 strict fixture tests (14 new in
  tests/test_baseline_runner.py, one of them live-capable with
  `--binding`), the refusal path of `probe` against a closed port exits 2
  cleanly. Zero live model calls, searches, or measurements: the result
  exit is Angel's two-model run. Move T15 implementation to Implemented;
  the baseline itself stays Pending qualification. No dependency, schema,
  policy, or stable-contract change.
- D26 recorded (2026-11-06, Angel's "yes" to the proposed wording): the
  acceptance target is the local models Angel qualifies across their sizes
  and quantizations, not a ~9B Q4. AGENTS.md's non-negotiable line is
  amended to cite D26. Earlier "Q4 unverified" entries are not rewritten;
  they read as "not verified on the acceptance set". No code change. The
  T14 second pass below was committed by Angel before this (d52868c).
- T14 second pass implemented (2026-11-06, Angel's "approve as-is" on the
  brief drafted 2026-11-03 from the codebase review). Done: binary-search
  history packing (item 1), the web pre-fit check with the longest
  no-passage block and a 240-character cap on D9 reasons (item 3), balanced
  brackets in supplied URLs (item 4), a completed attempt with no text is
  not the turn's answer and stays retryable across store/CLI/API/UI (item 5),
  and `why_none`'s search-failed + supplied-URL-refused branch (item 6).
  Item 2 (cache bounds) had already landed in the 2026-11-05 first pass with
  byte-and-entry limits and 128/128 entry defaults; this pass did not change
  them, and the 32-page default the brief proposed is left for Angel to
  decide. Verification: 1326 strict fixture tests under `-p no:cacheprovider
  -W error` (38 new), Vitest 76, `tsc --noEmit` clean, bundle rebuilt with
  matching build-info, UI fixtures regenerated (ids/timestamps only, plus
  the additive `answer` field). No model calls, searches, dependency,
  schema, policy or stable-contract changes. The brief was briefly renamed
  T15 during this pass when the first pass was noticed, then restored to
  T14 because STATUS already cites docs/tickets/T14.md; both passes are
  recorded in the brief's Status. One `# UNVERIFIED:` comment added
  (context.py: counts taken as non-decreasing in k). The packing change's
  latency effect is unmeasured; it is for step 3's two-model run.
- Factual-answer work resumed for review (2026-11-05, Angel). Reviewed the
  E14/E15 outcomes and earlier architecture plan after completing T14.
  Execution reliability and semantic acceptance remain separate: the last
  strict suite passed 1288 tests, but E14 still invents a conflict from
  missing information and E15 loses an actual disagreement. E15 remains
  stopped at its failed development gate; neither revision is promoted.
  Recommended next step remains a bounded comparison of the unchanged
  evidence/review path on a comparable instruction model, with supported
  answers, citation relevance, missing information and disagreements reported
  separately. This is a recommendation, not a new experiment authorization
  or brief. A read-only scan found four installed GGUF files: the current
  Huihui-Qwythos 9B Q6_K, MiniMax-H3-Singularity Q5_K_S, and two files labeled
  Qwen3.8 27B (Q3_K_M/Q4_K_M). No second comparable model was qualified or
  selected. Any new run needs a fresh implementation snapshot after the
  SQLite/search/T14 changes; historical manifests must remain intact.
  No application changes, model calls, downloads, tests, policy changes or
  column moves in this review. Model comparison and factual/Q4 qualification
  remain unverified.
- T14 context/cache optimizations implemented (2026-11-05, Angel's explicit
  go-ahead for context sizing, repeated counts and cache bounds). Managed
  local config now allocates 24576 context, retaining the 22528/18432 working/
  soft limits, 8192 output reserve, 512 margin and evidence/memory budgets.
  Native tokenization reuses bounded runtime/full-rendered-prompt digests;
  live rendering, candidate order and current exactness labels remain.
  Native failures, model changes, contradiction, reset and preparation
  invalidate counts. Web LRU caches default to 128 entries each, with page/
  search payload limits of 32/4 MiB; oversized current results stay complete,
  retained stale/revalidation paths and persisted retry evidence are preserved.
  1288 strict fixture tests passed (34 new), plus two native-count tests on
  an isolated local ~9B Q6_K server at 24576 context, b11669-620d2225c. The
  repeated complete pack used 17 cold / 0 warm tokenizer HTTP requests and
  remained identical on fixtures and local. Zero live text generations or
  searches; temporary server stopped. Move T14 to Implemented; speed, peak
  memory, heat, factual-quality and Q4 qualification remain unmeasured.
  Eviction can require refetching a page and cannot retain its stale fallback;
  no admitted evidence is clipped or changed. Existing uncommitted fixes and
  historical experiments are preserved. No new dependencies/storage schemas/
  stable-contract or inference-policy changes. See docs/tickets/T14.md and
  docs/context-cache-2026-11-05.md. Context setting takes effect on the next
  managed model load; Phase 0/manual launch baselines are unchanged.
- Local inference optimization advisory (2026-11-04): read-only inspection
  found Apple M4 Pro, 24 GiB unified memory and 14 CPU cores (10 performance,
  4 efficiency). llama-server was not running and localhost:8080 refused
  connections; no active inference or thermal/performance result was measured.
  The snapshot showed 4076.31 MiB swap used; this alone does not establish
  current swapping or a model-related bottleneck. pmset reported no recorded
  thermal/performance warning, not a temperature measurement. Installed server
  is 0.7.0/b11669/620d2225c; its help confirms Flash Attention/GPU offload auto
  defaults and q8_0 KV-cache options. Current launch configuration is one slot,
  32768 context, f16 K/V and cache-ram 0; local working/soft limits are
  22528/18432 with output reserve 8192. Candidates, not applied decisions:
  compare 24576 allocated context while preserving current admission limits;
  examine prompt reuse and repeated native counts in context packing; bound
  in-process web caches; then consider q8_0 KV and separately model precision
  after answer-preservation checks. Effective Metal/Flash Attention settings,
  memory savings, latency, power and quality effects remain unverified.
  No column moves, application/configuration changes, model loads/generations,
  tests or Phase 0 benchmarks; only this advisory record was added.
- Model-versus-harness advisory discussion (2026-11-03): reviewed E14/E15
  and primary research on retrieval-aware fine-tuning. The complete-evidence
  failures suggest fragile semantic judgments; they do not establish a hard
  capability ceiling or prove training will help this binding. Recommendation,
  not an approved implementation decision: hold the harness stable, compare
  one comparable instruction model, then consider a small adapter experiment
  targeting support/missing-information/disagreement distinctions. Use reviewed
  English/Spanish examples and separate topics/templates for held-out checks;
  preserve supported answers, the two-attempt limit and Q4 acceptance target.
  Training feasibility, costs and quality gains remain unverified. No column
  moves, application edits, training, local model calls or policy changes.
  Research: RAFT (https://arxiv.org/abs/2403.10131) and Ghosal et al.
  (https://proceedings.mlr.press/v235/ghosal24a.html).
- SQLite cleanup impact review (2026-11-02, Angel asked whether the
  uncommitted fix explains the prior difficulties): confirmed AGENTS.md's
  `closing(...)` rule and the 13 test/2 evidence-study connection fixes.
  The evidence writer retains its transaction as well as closing the handle.
  Fresh strict fixture suite: 1254 passed with `-p no:cacheprovider -W error`
  (offline uv, temporary cache). Initial sandbox run hit loopback bind
  restrictions and a resulting socket warning; rerun with loopback access
  passed. No SQLite warning in either run. Read-only checks of all eight E15
  raw outputs/ledger records passed; both Cervantes calls received complete
  opposing S5 evidence and actually returned `SUPPORTED`. Cleanup helps
  resource/test reliability but does not explain those semantic failures.
  Frozen E15 inputs now differ at evidence_study.py and search/pipeline.py;
  future experiments need a fresh implementation baseline, preserving old
  hashes/results. No column moves, application edits or live model calls in
  this review. Broader runtime/performance and factual-quality effects of
  the other uncommitted fixes were not measured.
- Review fixes (2026-11-02, no ticket; Angel's go-ahead "you can proceed
  with the fixes" after the codebase review): closed leaked SQLite
  connections, memoized answers, moved page parsing off the server loop.
  `pytest -W error` passes again (1254; it failed 53 before). Details under
  Implemented. Not done: packing's repeated counts (needs a timing first),
  the page cache bound and memory word variants (need Angel's decision),
  and sharing the experiments' study/gate/audit code (the evaluation work's).
  Then, at Angel's "Yes, fix them": the three UI bugs from the local smoke
  (first Send ignored the sidebar's options; supplied URLs called "read"
  with none read; the select chevron broke the CSP). Vitest 75.
  AGENTS.md's Tests section now says to open SQLite with `closing(...)` and
  names the suite's `-W error` command (Angel's "yes").
- E15 missing-information review stopped after bounded development
  (2026-11-02, Angel's request to fix missing evidence mislabeled as conflict
  without losing supported answers or adding calls). Isolated successor keeps
  E14's parser/rendering and unchanged E8 proposal/full-evidence/two-attempt
  paths. V1 passed 2/4; V2 passed 3/4: missing museum date now correctly yields
  `INSUFFICIENT`, both supported development answers/citations are preserved,
  but both versions miss the actual Cervantes disagreement and release S8.
  **Exit 2 failed; no candidate selected.** No final 19-case comparison or
  fresh live end-to-end run. Neither revision replaces E14 or default chat.
  Eight actual local review calls across eight turns, all frozen ceilings of
  two; no retries. 231 targeted fixture tests passed (16 new, rerun after V2).
  Both development phases pass actual HTTP payload, full-source, raw-output,
  decision and ledger audits; same Q6_K server idle. Summed dispatch time
  29.307/29.257 seconds, 58.564 total. Move prototype/development artifacts to
  Implemented experimental; semantic acceptance, broader preservation, final
  comparisons, fresh live lifecycle, default, independent/human and Q4 checks
  stay Pending. Prepared final runner/audit branches are unexercised, not
  results. No hosted calls, searches, dependency, schema, stable-contract or
  policy changes. Prior code/artifacts are intact. See
  `docs/absence-review-2026-11-02.md`, `docs/tickets/E15.md`, and
  `evals/runs/2026-11-02-absence-review-01/{dev-v1,dev-v2}/`.
- E14 disagreement review completed experimentally (2026-11-02, Angel's
  request to fix the missed conflict without losing supported answers or
  adding calls). A compact verdict names one opposing source, replacing the
  existing review within the frozen two-attempt turn. Development v1 passed
  2/3; v2 passed 3/3 and was frozen. Final E6 versus E14: 12/15 versus 14/15
  known-case diagnostics; controls 6/8 versus 7/8. Candidate catches Cervantes
  S5 and both actual synthetic disagreements while preserving all five
  nonconflicting factual and all five supported synthetic answers/citations.
  Existing missing-fact abstention unchanged. **Full acceptance failed:**
  both arms misclassify an unrecorded museum opening date as a conflict;
  candidate S2 is a real source but not opposing evidence. No tuning after
  freeze. Fresh Cervantes conflict and Puerto Rico answer checks pass with
  two calls each; reopening both turns refuses a third attempt. 38 actual
  local dispatches across 36 turns (6 development, 28 comparison, 4 smoke),
  all counted under frozen ceilings of two. 215 targeted fixture tests
  passed (31 new, also rerun after v2). Actual HTTP payload, raw-output,
  decision, ledger and complete-source audits pass; same Q6_K server idle.
  Fourteen reviews per arm take 100.091 versus 108.356 summed dispatch
  seconds. Move implementation to Implemented experimental; failed semantic
  exit, default, independent/human and Q4 qualification stay Pending.
  No hosted calls, searches, retries, dependency, schema, stable-contract or
  policy changes. Prior implementations/results and default chat are intact.
  See `docs/dispute-review-2026-11-02.md`, `docs/tickets/E14.md`, and
  `evals/runs/2026-11-02-dispute-review-01/`.
- E13 section-context step completed experimentally (2026-11-02, Angel's
  “proceed” after E12). Opt-in same-section neighbors restore the museum
  authorship and government effective-date passages, retain every E12 focus
  and the opposing attribution, and preserve original source objects/text.
  Complete packs fit the existing 12-passage cap and local allowances;
  incomplete admission refuses rather than clipping a qualifier. 205 fixture
  tests passed. One bounded seven-case paired run on the unchanged Q6_K
  binding used 14 turns/26 dispatches, all frozen ceilings of two respected.
  Requested answers and abstention decisions were identical; both arms miss
  the authorship disagreement. Candidate cites the restored government source,
  but summed model dispatch time increases from 81.048 to 115.484 seconds.
  No factual-quality gain established; keep windowing opt-in. Prompt/payload/
  raw-output/decision/ledger audits, source hashes and private artifacts pass;
  same server idle. Move the window utility to Implemented experimental;
  default, general-quality, independent/human and Q4 qualification stay Pending.
  No hosted calls, searches, retries, policy, dependency, schema or stable-
  contract changes. E12 and previous implementations/results are intact.
  See `docs/section-context-2026-11-02.md`, `docs/tickets/E13.md`, and
  `evals/runs/2026-11-02-section-context-01/{prepared,local}/`.
- E12 evidence-preparation step completed offline (2026-11-02, Angel's
  “let’s proceed with the plan”). Added an opt-in body/context lexical
  selector; default chat still uses the original behavior. Seven old E2
  candidate lists reconstructed exactly from 778 linked extracted passages.
  Before/after previews recover direct Berlin and coherent Paris passages,
  but omit direct support from the Cervantes museum and Puerto Rico
  government pages. The known authorship disagreement remains. Keep the
  candidate disabled: these omissions are visible without another model
  experiment. 136 search/evidence/context/API fixture tests passed; source
  hashes, full-source persistence, stored replay and private artifacts were
  checked. Zero live model calls/new searches; no token-admission, latency
  or factual-quality measurement. Move the offline preview to Implemented;
  quality/default/Q4 qualification remain pending. No policy, dependency,
  schema, model, external-payload or stable-contract changes. See
  `docs/evidence-preparation-2026-11-02.md`, `docs/tickets/E12.md`, and
  `evals/runs/2026-11-02-evidence-preparation-01/final/`.
- Planning reset (2026-11-02, Angel): pause further test/evaluation
  implementation and model runs to reconsider the harness architecture.
  Reviewed existing E8–E11 results and current retrieval/context code.
  Proposed priority: improve evidence preparation before generation, retain
  a minimal answer contract, and separate mechanical checks from fallible
  semantic judgments. Title-aware selection and coherent source excerpts
  are concrete design candidates; their benefit is not yet measured.
  Source-credibility/disagreement policy needs an explicit decision before
  changing D21/D23/D25. No application changes, new tests, model runs,
  measurements or policy changes occurred. E11 remains failed acceptance;
  no items move columns and stable-contract status is unchanged. See
  `docs/harness-direction-2026-11-02.md` for the proposed sequence, boundaries
  and open questions. This planning document is not an implementation brief.
- E11 completed experimentally (2026-11-02, Angel's “proceed”, D25);
  **acceptance failed**. Lossless source spans, constrained fact extraction,
  scope/value comparison and source-local invalid-support isolation are
  implemented with versioned audits. Development versions passed 1/18, 5/18
  and 11/18 checks; v3 was selected unchanged before the final comparison.
  Fresh E9 versus E11: 8/24 versus 15/24 combined controls; clean supported
  answers 1/12 versus 10/12; false conflict labels 19 versus 2. Actual
  disagreeing sources detected fell from 7/8 to 1/8 (E11's second conflict
  withholding was caused by a false conflict at another source). Factual
  preservation fell from 12/12 to 5/12 and reference outcomes from 16/18 to
  9/18, with seven avoidable losses. Target phrase/time errors and alias
  mismatches lose valid answers; negation/value binding misses real conflicts.
  Dodecagon recovers and the known Cervantes disagreement is retained, but
  Tajo fails a new target check and Berlin is lost rather than cleanly cited.
  The one pruned released factual answer, Canberra, loses valid citations.
  1,183 fixture tests (121 E11), two-call live smoke/reopened-ceiling refusal,
  and source/payload/ledger audits passed. 130 local calls plus 32 existing-
  payload hosted judgments; 162 distinct attempts, all frozen ceilings held.
  Candidate hosted grading was initially blocked by automatic review; exact
  outbound public-only payload inspection allowed the unchanged retry.
  Implementation/experiment exits met: move E11 to Implemented experimental;
  semantic acceptance/default use stay Pending qualification. Same Q6_K
  model remains idle; Q4 and independent/repeated checks remain unverified.
  Historical code/results, default chat, schemas, dependencies and stable
  contracts are unchanged. See `docs/spans-pilot-2026-11-02.md`,
  `docs/tickets/E11.md`, `evals/runs/2026-11-02-local-spans-pilot-01/`.
- E10 completed experimentally (2026-11-02, D24); **acceptance failed**.
  Quote-backed complete source reviews validate provenance and preserve the
  existing answer/pruning/counting rules. Two bounded development versions
  passed 4/12 and 1/12; the first was selected unchanged before final freeze.
  Fresh E9 versus E10: 6/18 combined controls each, supported answers released
  2/9 versus 3/9, with relevant citations 1/9 each; false conflict labels
  15 versus 17. Both detect 5/6 genuine conflicts and misclassify all three
  missing-support cases. E10 preserves 10/12 nonconflicting factual answers
  versus E9's 12/12; reference outcomes 15/18 versus 16/18. Berlin S1 remains,
  known authorship disagreement is missed, Tajo fails an uncited quote-copy
  check, and dodecagon is wrongly withheld as conflicting. No released factual
  answer had citations pruned. Full title/body/quote inspection keeps the
  Paris metadata correction. 1,062 fixture tests (72 E10), the two-call live
  smoke/reopened-ceiling check and artifact audits passed. 88 local calls plus
  35 judge calls; 123 distinct attempts, all frozen ceilings respected.
  Q6_K remains loaded and idle; Q4 remains unqualified. Default chat, prior
  implementations/artifacts, schemas, dependencies and stable contracts are
  unchanged. E10 moved to Implemented experimental; acceptance stays Pending
  qualification. See `docs/focused-pilot-2026-11-02.md`, `docs/tickets/E10.md`
  and `evals/runs/2026-11-02-local-focused-pilot-01/`.
- E9 completed experimentally; acceptance failed (2026-11-02, Angel's
  explicit request to fix citation relevance/conflict detection and test
  local). Complete source-label review now drives citation pruning and
  conflict/missing-support withholding, with unchanged E8 proposals. The
  locked comparison passed 5/12 combined control checks versus baseline
  3/12, but preserved only 2/6 supported answers versus 5/6; only 1/6 had
  exclusively supporting citations. Ten false conflict labels outweighed
  detection of all four genuine control conflicts. The known authorship
  disagreement now produces a valid response, while the other 17 factual
  finals remain identical. Reference scores: 16/18 versus 17/18; the sole
  loss is the predeclared conflict tradeoff. Berlin S1 remains wrongly cited.
  Correction to E8's assessment: Treaty of Paris S3's supplied title names
  the event and 1898, so its body-only irrelevant-citation label was unsound.
  Historical artifacts/expectations remain unchanged; the correction is in
  the E9 report. Validation: 990 tests (61 E9), the two-call live smoke and
  reopened-ceiling refusal passed. All 50 review calls audited; 52 local
  calls including smoke and 36 existing-payload hosted judgments. Counts
  remain estimates, no protocol/provider failures. Moved E9 to Implemented
  experimental because implementation/experiment exits are met; semantic,
  default and Q4 qualification remain pending. No default, historical code,
  schema, dependency or stable-contract changes; same server idle. See
  `docs/relations-pilot-2026-11-02.md`, `docs/tickets/E9.md` and D23.
- E8 completed experimentally; acceptance partially met (2026-11-02,
  Angel: “agree” after E7). A flat minimal-answer proposal with the unchanged
  E6 reviewer passed all 12 new long-bundle controls versus baseline 10/12,
  preserving 6/6 supported controls versus 5/6. Fresh factual reference
  outcomes stayed 17/18 in both arms. The two known unnecessary details
  disappeared while Tajo/1952 remained, but the authorship disagreement
  still passed review. Local inspection also found excessive citations,
  including an irrelevant Treaty of Paris passage. Overall acceptance
  remains failed; reviewer-specific benefit is unproven. Validation: 929
  regression tests passed (57 E8); all 98 local calls reconstructed/audited
  across 60 turns with frozen ceilings of two; 36 existing-payload hosted
  judgments. No invalid protocols or provider failures. Input counts remain
  estimates. Moved E8 to Implemented experimental because implementation/
  experiment exits are met; conflict/citation reliability, default and Q4
  qualification remain pending. Historical implementations, default chat,
  schemas, dependencies and stable contracts unchanged; same server idle.
  See `docs/minimal-pilot-2026-11-02.md`, `docs/tickets/E8.md` and D22.
- E7 completed experimentally; acceptance failed (2026-11-02, Angel's
  explicit request to fix unsupported details/conflicts and test local).
  Complete source/detail auditing is implemented with strict provenance,
  counted one/two-stage paths and conservative release. The locked run
  passed 24/42 expected controls (14/18 short, 10/24 long); supported long
  answers preserved 0/12 versus E6's 9/12. Fresh paired factual reference
  outcomes fell from E6's 17/18 to E7's 10/18, with five protocol failures
  and a false Austin conflict. Raw audits noticed all three E6 concerns,
  but only one produced a valid adverse outcome; two failed citation rules.
  Four other supported answers were unnecessarily lost. Validation: 872
  regression tests passed (82 E7), local two-stage smoke passed, all 92
  diagnostic dispatches reconstructed/audited; 94 local calls including
  smoke, 31 existing-payload hosted judgments. Native counts remain
  estimates. Moved to Implemented experimental; implementation/experiment
  exits met, acceptance and default/Q4 qualification remain pending.
  Historical implementations, default chat, schemas, dependencies and stable
  contracts unchanged. Same server remains idle. See
  `docs/detail-pilot-2026-11-02.md`, `docs/tickets/E7.md` and D21.
- E6 completed experimentally (2026-11-02, Angel: “proceed” after E5):
  single whole-answer evidence verdict passed all 18 predeclared local
  controls, including the three false claims E5 approved. The frozen
  factual pilot and judging completed: proposals and guarded answers both
  scored 17/18 reference outcomes; ten-case regression 9/10 (historical E4:
  3/10 proposal, 2/10 guarded), eight new stable facts 8/8. All 18 proposals
  and 13 reviews parsed; five direct abstentions, with the Edison premise
  left uncorrected. Review changed no answers, so added factual benefit is
  unproven. Local inspection found two unsurfaced source disagreements,
  an unsupported added timing detail, and five English answers to Spanish
  questions; the reference-only judge does not measure these adequately.
  Validation: 790 tests passed (47 E6), all 49 local payloads/ledger entries
  reconstructed and audited, 36 existing-payload hosted judgments. Factual
  paired item time 211.543s; all native input counts remain estimates.
  Moved E6 to Implemented experimental; implementation/result exits met,
  default/review-quality and Q4 qualification still pending. E4/E5 code,
  default chat, schemas, dependencies and stable contracts unchanged. The
  same Q6_K server remains running idle. See `docs/verdict-pilot-2026-11-02.md`.
- E5 implementation complete, result exit not met (2026-11-02, Angel:
  “proceed” after E4). The opt-in local thinking-off control completed all
  six synthetic reviews in 14.165 seconds of total dispatch/stream time,
  but released all three deliberately wrong claims as well as all three
  correct claims. Expected decisions 3/6; required gate 6/6. The runner
  stopped before the 18-question pilot or hosted judging; neither factual
  quality nor the live two-stage E5 path is qualified. All 743 regression
  tests passed (29 E5); the artifact audit reconstructed every prompt and
  payload hash, raw verdict, count and frozen ceiling. Each canary used one
  counted dispatch under a ceiling of two. Input counts remain estimates.
  Moved the implementation to Implemented experimental; the failed result
  exit remains Pending qualification. No protocol tuning after failure,
  default rollout, schema/dependency or stable-contract changes. The same
  Q6_K server remains running and idle. See
  `docs/completion-control-2026-11-02.md`.
- E4 completed experimentally (2026-11-02, Angel: “proceed” after E3):
  moved from In progress to Implemented experimental after the declared
  ten-question held-out pilot and final validation. Correct outcomes fell
  from 3/10 proposals to 2/10 guarded answers on the same 9B Q6_K runtime.
  Seven proposals produced no final text at the output limit; a review
  likewise failed and withheld the correct Austin answer. No wrong usable
  proposal existed, so error-rejection benefit is not measured. The 12
  local pilot dispatches took 2661.011 seconds of paired item wall time.
  All source/prompt/runtime hashes, integrity checks and frozen ceilings
  passed; memory off, no new search or retries. Validation: 714 regression
  tests (43 E4) passed; the live positive path passed; three separate live
  error probes passed two cases and failed the wrong-event case at the
  output limit. A reproduced library-caller identity-freeze bug was fixed;
  the pilot's CLI already froze identity and its original code is saved.
  Keep E4 opt-in: local completion reliability, factual quality, Q4 and
  Angel's spot checks remain unqualified. No schema, dependency, default
  chat, UI, D8/D9 or stable-contract changes. The server remains running
  idle and unchanged. See `docs/claim-gate-pilot-2026-11-01.md`.
- E3 completed (2026-11-01, Angel: proceed with evidence sufficiency and
  claim support, and test local factual answers): moved from Drafted to
  Implemented after the declared 48-generation local pilot and judging.
  On Huihui-Qwythos-9B Q6_K / b11669-620d2225c, correct outcomes were bare
  5/12, frozen-evidence replay 5/12, sufficiency 6/12, and claim support 4/12.
  Sufficiency gained one correct abstention over bare; two sufficiency
  answers and one claim-support answer exhausted output without final text.
  Three factually wrong answers passed all literal claim/quote checks.
  The small gain does not qualify either protocol for default use. All
  evidence arms used identical archived passages; all 48 attempts had a
  frozen ceiling of one, memory off, no new search, and unchanged runtime.
  The original server remains running idle. Validation: 671 Python tests,
  including 24 E3 cases, and four live protocol/controller/store checks.
  A post-pilot reporting fix makes failed/cancelled raw-output locations null
  rather than naming an answer the normal store does not retain; its new
  regression failed before the fix. No schema, dependency, default-chat,
  D8/D9 or stable-contract changes. Q4 qualification, held-out/repeated
  evaluation and Angel's spot checks remain pending. See
  `docs/evidence-pilot-2026-11-01.md` and the artifacts it links.
- Product direction discussion (2026-11-01): Angel described the goal as
  improving factual outcomes through the environment around a fixed-weight
  model. Proposed priorities: evaluate evidence sufficiency, bind claims to
  their supporting passages, keep context focused, and compare changes
  against the same bare local model. Deterministic task tools and further
  memory safeguards are roadmap suggestions, not authorized implementation.
  No items moved between columns; no application changes, new measurements,
  qualifications or changes to D3's deferred scope.
- Live reliability smoke completed (2026-11-01, Angel's request): moved
  coverage of the recent fixes from fixtures-only to exercised live for
  the currently loaded Huihui-Qwythos-9B Q6_K model on llama.cpp
  b11669-620d2225c. Both live cross-process race cases passed; seven browser
  assertions passed for send/persistence, Unicode spans, chat switching,
  missing-terminal recovery, read-error recovery and malformed URLs.
  Approval and correction named the answering attempt's model. Integrity,
  foreign-key and frozen-ceiling checks passed; no attempt remained live.
  Separate synthetic stores only; no hosted calls or Phase 0 benchmarks.
  One long probe was cancelled before visible text; a shorter probe passed.
  The temporary app/browser were closed; the original llama-server was
  left running idle. No application code changed. New findings added to
  Confirmed bugs: initial send bypasses the new-chat options, failed URLs
  are labelled as read, and the select chevron is blocked by CSP.
  Q4 acceptance, a real retry model swap and a live legacy upgrade remain
  unverified. Full scope and evidence: `docs/local-smoke-2026-11-01.md`.
- Remaining P2 review fixes completed (2026-11-01, Angel: "proceed with
  p2"): moved all five P2 findings to Implemented. The React app handles
  interrupted streams and reconciles the stored attempt, scopes live text
  and late refreshes to the right chat, and converts Unicode annotation
  offsets. Invalid URLs fail per source. Schema v13 records each attempt's
  model name and attributes feedback to the answering attempt; it repairs
  legacy feedback when the stored model files establish a swap.
  Validation: 647 pytest cases and 72 Vitest cases passed; TypeScript check
  and production build passed, and the packaged frontend was rebuilt.
  New regressions reproduced the failures before their fixes. No new
  dependencies, live-provider calls, or Phase 0 benchmarks. Old aliases
  that were never stored cannot be reconstructed: legacy detected attempts
  use their recorded filenames, with no invented alias. The React fixes
  target the main app; the frozen `/thin` fallback was not changed.
- P1 attempt-ceiling race fixed (2026-11-01, at Angel's request): moved
  the P1 from Confirmed bugs to Implemented. Dispatch now checks the
  persisted frozen limit and other live process owners inside the same
  SQLite write transaction that records the attempt. No schema or
  dependency change. The CLI handles a late busy refusal without crashing.
  `tests/test_retry_race.py` synchronizes two real processes after both
  prepare a retry: only one can dispatch the last available attempt, the
  loser sends no model request, and the stored total remains two even with
  a higher current profile limit. A second case checks exclusivity when
  attempts remain. Both cases failed before the fix and pass now.
  Validation: all 633 pytest cases passed with loopback access for fixture
  servers. The new regression supports opt-in `--binding=<name>`; no live
  binding or Phase 0 benchmark ran. The five P2 findings remain pending.
- Reliability review (2026-11-01, at Angel's request; no implementation
  ticket): six confirmed bugs, subsequently fixed under Implemented.
  Synthetic probes reproduced a cross-process retry exceeding the frozen
  attempt ceiling, HTTP 500s on malformed URLs, and feedback naming the
  wrong model after a retry. Four focused Vitest assertions reproduced
  Unicode span drift, silent premature stream EOF, an uncaught stream-read
  error, and live text appearing in another conversation. Probe files were
  kept outside the repository. No implementation items moved between
  columns because this was a review; application code is unchanged and
  the fixes remain pending. No live providers, Phase 0 benchmarks, or new
  model qualifications were run. The earlier passing suite below does
  not cover these reproduced cases.
- Context review (2026-11-01, at Angel's request; no implementation ticket):
  traced the shared CLI/API controller, context admission, provider attempts,
  SQLite persistence, web evidence and D8, memory and maintenance, model
  loading, evaluation, and the React client. No items moved between columns:
  this session gathered context and changed no application code.
  Validation: 614 pytest cases passed in the sandbox; 17 socket-dependent
  cases were blocked by loopback permissions and all passed when rerun with
  loopback access (631 passed across the two runs). Vitest: 62 passed;
  TypeScript typecheck passed. No live provider calls, Phase 0 benchmarks,
  or new model qualifications were run; the pending qualifications below
  remain unchanged.

## Implemented
- T19 Stage B (2026-11-08, D29): D9 trigger 2 in admission, rule r1,
  forms `no_passages` (default) / `boundary` / `off` by `[web]
  coverage_trigger`; recorded per turn, shown everywhere coverage is, and
  counted in the run report and `compare`. Effect unmeasured: checklist
  step 12.
- T19 Stage A (2026-11-08): per-turn key-term coverage of the sent
  passages (`search/coverage.py`, schema v17, Turn tab, CLI, evaluation
  records), `evaluation coverage-report` with its candidate rules, and D8
  rules 5 (citation ranges). Nothing the model is sent changed in Stage A.
  Tests in `tests/test_coverage.py` and `tests/test_coverage_report.py`;
  the first tables in `measurements/2026-11-08-t19-coverage-hosted.md`.
- T15 evaluation metrics corrections (2026-11-08): count calls, HTTP
  traffic and cache reuse are reported separately. Timing uses the
  first visible text label, and legacy files still render. Regressions
  in `tests/test_baseline_runner.py`.
- Conversation pagination (2026-11-08): the sidebar and command palette
  can load older active and archived conversations. Regression coverage
  in `tests/test_conversation_delete.py` and
  `frontend/src/test/workbench.test.tsx`.
- T18 independent link check (2026-11-08): a link-bearing answer can have
  a rules-4 check without passages or citations. Evaluation and offline
  recheck retain their original behavior. Regression in
  `tests/test_source_guards.py`.
- T16 P1 deletion repairs (2026-11-08): v16 adds snapshot ownership and
  redacts legacy unowned source content. The write transaction serializes
  deletion against recorded attempts and jobs. Regressions in
  `tests/test_conversation_delete.py`.
- T18 guards against invented sources (2026-11-08, brief in
  docs/tickets/T18.md, D28): no-lookup note (context.py `NO_LOOKUP_NOTE`,
  controller `source_guards`), stub wording (storage/evidence.py), D8 rules
  4 (grounding.py `unsent_links`, `with_links`), migration v15
  (`answer_flags.kind` takes `unsent_link`, `answer_checks.unsent_links`,
  `attempts.no_lookup_note`), page check line, flag nesting, minimap and
  Turn tab column. Tests: tests/test_source_guards.py,
  frontend/src/test/guards.test.tsx; the T16 migration test rewritten
  (tests/test_conversation_delete.py `at_version`).
- T17 workbench layout (2026-11-07, brief in docs/tickets/T17.md, items 1–6
  and 8): rail collapse and project groups, inspector tabs with the Turn
  tab, turn focus and citations into the tab, command palette, composer
  chips, context meter, turn minimap. Interface only (`frontend/`). Tests:
  frontend/src/test/workbench.test.tsx; tests rewritten to the new
  behaviour in answers, feedback, localModels and models tests (listed in
  the T17 report). T17b (live generation status) is a separate ticket, not
  drafted.
- T16 archive and delete conversations (2026-11-07, brief in
  docs/tickets/T16.md, D27): migration v14; `PATCH {"archived"}`,
  `GET ?archived=true`, `GET /deletion`, `DELETE` with optional
  `forget_memory`; refusals 409/410; slot erase after delete; sidebar row
  menu, Select mode, Archived filter, delete confirmation, Memory panel
  label. Tests: tests/test_conversation_delete.py (no marker bytes left in
  the db, WAL or shm; bookkeeping kept; keep rules; shared snapshot;
  extraction; memory; refusals; archive; slot erase; v13 migration; trigger
  column lists) and frontend/src/test/conversations.test.tsx.
- T15 runner (2026-11-06, brief in docs/tickets/T15.md): detecting bindings
  in `run` with the served model recorded per header and item and a stop on
  change; per-item timing fields; the `probe` packing measurement with its
  monotonicity check; timing and per-model-file columns in `report` and
  `compare`; `probe-report`; checklist step 11. 1340 strict fixture tests.
  The two-model baseline (result exit) is not run: see Pending qualification.
- T14 second pass (2026-11-06, brief in docs/tickets/T14.md, items 1, 3, 4,
  5, 6): history packing by binary search over k (the chosen k's own full
  count is admitted; O(log N) counts, monotonicity marked UNVERIFIED); the
  web pre-fit check carries the longest no-passage block and D9 reasons are
  cut at 240 characters, so a query never leaves for a turn packing refuses
  (a refusal after a search still names the provider it went to); supplied
  URLs keep balanced `)`/`]`; a completed attempt with no text is recorded
  (status completed, delivered_chars 0) but is not the turn's answer, so the
  turn is left out of later prompts and Retry may answer it (API `answer`
  field, CLI/UI "no answer text"); `why_none` names a failed search and a
  refused supplied URL together. 1326 strict fixture tests (38 new), Vitest
  76, tsc clean, bundle rebuilt and fixtures regenerated. Latency effect of
  the packing change is unmeasured until step 3's two-model run.
- T14 first pass (2026-11-05): 24576 managed local context with unchanged answer budget,
  bounded native tokenization reuse and page/search LRU payload/entry limits.
  1288 strict fixture tests and two local Q6_K native-count checks passed;
  repeated packing preserved all inputs with 17 -> 0 tokenizer requests.
  Performance, factual-quality and Q4 qualification remain unmeasured. See
  docs/context-cache-2026-11-05.md for the eviction/refetch tradeoff.
- E15 (2026-11-02): isolated absence-aware compact review prototype, retaining
  original parser/decisions, supported text/citations and two-call ceiling.
  231 fixture tests and eight audited local development calls. V2 correctly
  labels the known missing date and preserves 2/2 supported development
  answers, but misses the real authorship disagreement. Development exit
  failed; final comparison and fresh live smoke gated off. No promotion.
- E14 (2026-11-02): opt-in compact disagreement review with a strict source
  witness, lossless supported output and unchanged E8 proposal/two-call
  ceiling. 215 fixture checks and 38 audited local dispatches. The known
  disagreement is caught in replay and fresh paths; all ten supported
  factual/synthetic proposals retain exact text/citations. Full acceptance
  fails because missing support is still mislabeled a conflict. Keep
  experimental; no default promotion or broad factual-quality claim.
- E13 (2026-11-02): opt-in neighboring section windows with ownership and
  metadata boundaries, overlap merging and complete-evidence admission via
  the existing experimental controller. Both E12 support omissions restored.
  205 fixture checks and one seven-case local comparison (26 dispatches)
  audited. Answers unchanged, known conflict still missed, additional model
  time observed; no default promotion or factual-benefit claim.
- E12 (2026-11-02): opt-in lexical selection separating bodies from
  titles/headings, preserving different titles during deduplication, with
  original-passage provenance intact. Reproducible seven-case offline
  before/after packs; 136 relevant fixture tests passed. Offline exits met,
  but two observed direct-support omissions prevent default promotion.
  No model experiment or factual improvement claim.
- E11 (2026-11-02, D25): opt-in lossless span catalog, local constrained
  fact extraction, canonical scope/value comparison and invalid-support
  isolation; immutable development snapshots and versioned reconstruction.
  1,183 tests, live two-stage/reopened-ceiling smoke and 130-call local
  experiment audited. Implementation/experiment exits met. Acceptance failed:
  15/24 controls and only 5/12 nonconflicting factual answers preserved;
  actual synthetic conflict-source detection regressed to 1/8. Keep experimental.
- E10 (2026-11-02, D24): opt-in complete source maps with verbatim support/
  conflict spans, title/text provenance checks, bounded versioned development,
  E9 paired replay and read-only audits. 1,062 tests and live two-stage smoke
  passed; both implementation and experiment exits met. Acceptance failed:
  6/18 controls, two supported factual answers lost, known citation/conflict
  issues remain. Keep experimental; default behavior unchanged.
- E9 (2026-11-02, D23): opt-in complete per-source relation maps, pruning of
  original citations without answer rewriting, and deterministic decisions
  from reported conflicts/missing support. Includes supplied-proposal and
  fresh two-stage paths, frozen provenance guards, paired runner and audit.
  990 tests, live two-stage/reopened-ceiling smoke and the complete 50-review
  experiment passed operational checks. Acceptance failed: 5/12 controls,
  four supported control answers lost, and Berlin citation still retained.
  Known authorship disagreement detected without other factual answer losses.
  Implementation/experiment exits met; keep experimental, default unchanged.
- E8 (2026-11-02, D22): opt-in minimal-answer proposals with strict flat
  parsing, unchanged E6 review, full evidence, persisted counting and a
  paired fresh-generation runner/auditor. 929 tests passed; the locked
  98-call local experiment and 36 judgments completed. Controls improved
  10/12 to 12/12, factual reference outcomes stayed 17/18, and two known
  unnecessary details were omitted without losing the requested answers.
  The authorship conflict remains missed and citation precision is weak.
  Implementation/experiment exits met; keep experimental, default unchanged.
- E7 (2026-11-02, D21): opt-in source/detail audit with full source/claim
  coverage, quote provenance, conflict/unsupported-detail withholding,
  persisted counting and paired fixed-proposal diagnostics. 872 tests and
  the local two-stage smoke passed; the complete 92-call experiment was
  audited, but acceptance failed (24/42 controls; 10/18 factual reference
  outcomes versus E6's 17/18). The candidate over-rejects supported answers
  and has format/provenance failures. Keep experimental; default unchanged.
- E6 (2026-11-02, D20): strict whole-answer supported/contradicted/
  insufficient review, reusing E4 admission/proposals and E5 local control.
  All 18 live controls passed; the 18-pair pilot, judging and source/ledger
  audits completed. 17/18 correct reference outcomes in both arms, no
  review gains/losses; longer-source conflict/detail and language issues
  remain. 790 tests passed, including 47 E6. Default remains unchanged;
  the experiment is complete, semantic/default qualification is not.
- E5 (2026-11-02, D19): experimental local request-level thinking-off
  adapter with matching native-counting payloads, renderer/runtime guards,
  qualification isolation, counted canaries and a gated frozen-evidence
  runner. Default adapters and E4 prompts are unchanged. All 743 Python
  tests passed, including 29 E5 tests. The live controls completed but
  rejected none of three wrong claims, so the result exit failed and the
  planned factual pilot was not started. Keep opt-in and unqualified.
- E4 (2026-11-02, D18): experimental claims-only proposals, a separate
  same-model review, and controlled release/abstention. Invalid protocol
  and provider failures remain failures, not credited abstentions. Both
  stages share a persisted frozen ceiling of two and full identical
  evidence; old ceilings cannot be enlarged. The paired runner preserves
  stage records, raw outputs, runtime identity and hashes without changing
  default chat. The declared local pilot completed with a negative result:
  3/10 correct proposals versus 2/10 guarded answers. 714 regression tests
  passed, including 43 E4 cases; one positive live smoke passed, while
  supplementary negative live probes passed 2/3. Experimental mechanics
  and measurement are implemented; local protocol compatibility and
  factual-quality acceptance are not qualified. See the E4 report.
- E3 (2026-11-01, D17): opt-in evidence-sufficiency and claim-support
  protocols, shape/literal-quote/claim-occurrence audits, and a local runner
  that replays full frozen E2 passages under a single persisted attempt.
  It refuses different evidence fits, checks runtime identity around every
  item, preserves completed raw output separately from exported final text,
  and records blank/invalid/failed outcomes without repair calls. The report
  keeps failures in all-item denominators and shows paired outcome changes.
  The predeclared 12-question EN/ES pilot completed on the loaded 9B Q6_K:
  bare 5/12, replay 5/12, sufficiency 6/12, claim support 4/12. Local review
  confirmed that exact quotes can refer to the wrong entity or event.
  671 Python tests passed (24 E3); four live path checks passed. Functional
  implementation and result exits met; factual-quality qualification and
  default rollout remain pending. `docs/evidence-pilot-2026-11-01.md` records
  limits, raw artifacts, source review and the post-pilot metadata fix.
- Five P2 review fixes (2026-11-01):
  - `frontend/src/api.ts` requires a terminal stream event and contains
    read/parse failures. `App.tsx` checks the stored attempt and refreshes
    the answer after a disconnect. `Log.tsx` distinguishes an unconfirmed
    partial answer from a failed attempt whose text was not kept; a saved
    completed answer replaces the partial stream.
  - Live state carries its conversation id. Navigation and refreshes use
    a selection/request guard, so background chunks stay in their own chat
    and late responses do not change the selected conversation.
  - `search/fetch.py` contains malformed URL and redirect errors per source;
    `search/tavily.py` drops unusable result URLs while keeping valid results.
    Malformed supplied URLs reach the existing no-sources path, not HTTP 500.
  - Migration v13 adds `attempts.model_id`, fixed at dispatch, and updates
    feedback's read path and enforcing trigger to name that attempt.
    Legacy feedback whose recorded model file differs from the admitted
    turn is repaired using that file. Other feedback and forgotten memory
    are preserved; missing historical aliases stay unknown.
  - `Answer.tsx` converts Python code-point offsets to JavaScript UTF-16
    offsets before citation/flag slicing and Markdown layout. Stored spans
    and eval output keep their existing coordinate convention.
  Regressions cover disconnect/EOF/invalid JSON, saved outcome recovery,
  navigation and stale loads, emoji and Markdown annotations, malformed
  supplied/result/redirect URLs alongside valid sources, approval and
  correction after model swaps (with/without aliases), and v12 -> v13
  upgrades with forgotten memory and finality triggers. 647 pytest and
  72 Vitest cases passed; typecheck and build passed. No live qualification.
- P1 review fix (2026-11-01): `storage/store.py:record_dispatch` reads the
  stored attempt count and frozen ceiling under `BEGIN IMMEDIATE`, checks
  other live process owners, then inserts the reservation under that same
  lock before any provider request. `controller.py` shares the owner check
  for early refusal; `cli.py` also handles dispatch-time busy refusals.
  Failed, cancelled, and abandoned attempts still count. Refusal rolls back
  without adding an attempt. Two synchronized process regressions in
  `tests/test_retry_race.py` cover the exhausted ceiling and an active owner
  with attempts remaining, plus no request from the loser and claim cleanup.
  633 pytest cases passed; no live-model qualification was added.
- T0 (2026-10-24): contracts (src/chat_harness/domain.py), TOML config
  (config.py), attempt lifecycle (attempt.py), turn ceiling (turn.py),
  OpenAI-shaped streaming adapter (providers/openai_chat.py), CLI (cli.py).
  53 fixture tests pass. No binding has been exercised live yet.
- E1 (2026-10-24, brief drafted by agent from D12): bare-arm runner, judge,
  report, CLI (src/chat_harness/evaluation/), 40-question EN/ES candidate set
  (evals/factual/questions.toml, all `candidate`). 71 fixture tests pass in total.
  2026-10-27, after the first live run: a completed generation with no answer
  text is not judged (outcome `no_answer_text`, excluded from the rates), and
  the report counts such items by finish_reason. Before this, a blank answer
  would have gone to the judge and could have been scored as an abstention.
- T4 (2026-10-24, brief drafted by agent): conversation store
  (src/chat_harness/storage/: SQLite, migration v1, finality triggers), turn
  recorder hook (turn.py, attempt.py), CLI `--db`, `--resume`, `conversations`.
  2026-10-25, per Angel: owner-only database files, and crashed attempts
  marked abandoned (still counted). Exit condition shown by fixture tests
  (tests/test_store.py, tests/test_cli.py) and real-process smoke tests
  (restart, Ctrl-C, kill -9 then resume) against a local SSE server.
  100 tests pass in total.
- T6 (2026-10-25, brief drafted by agent; estimate path only): context policy
  (domain.py, config.py), `utf8_bytes` estimate (counting.py, adapter
  `count_input`), packer (context.py), store migration v2 (frozen policy per
  turn, admitted count per attempt), CLI limits and refusal. Exit condition
  shown by fixture tests (tests/test_context.py, tests/test_cli.py,
  tests/test_store.py, tests/test_config.py) and a real-process smoke test.
  140 tests pass in total.
- T2n (2026-10-25, brief drafted by agent; fixtures only, llama.cpp not
  installed): llama-server extension (providers/llama_server.py, factory in
  providers/__init__.py). It checks /props at startup (D13) and counts through
  /apply-template and /tokenize, labeled `estimate` unless qualified. Each
  attempt reconciles its admitted count against the reported input total, on
  both adapters. Store migration v3 holds the server cache counters, and the
  CLI gains `/reset-cache`. Fixture tests (tests/test_llama_server.py,
  tests/test_llama_compat.py) and a real-process smoke test against a
  synthetic stdlib server. 158 tests pass in total.
  2026-10-25 live, at Angel's request: llama.cpp 0.7.0 (b11669) installed with
  Homebrew. Non-2xx native answers now pass on llama-server's error message
  (slot actions need --slot-save-path). 159 tests pass in total.
- T5 (2026-10-25, brief drafted by agent; dependencies, data policy, and
  client approved by Angel): shared controller (controller.py) used by the
  CLI and an HTTP API (api.py, FastAPI, `serve` on 127.0.0.1), and a
  self-contained web page (web/index.html). Data policy (policy.py): a binding
  is local only with literal loopback hosts. External turns need a
  per-conversation grant; a first turn creates it, and a grant can be
  revoked. Store migration v4 adds grants and each turn's destination, with
  triggers. One answer per conversation (across live processes), one local
  generation per process, refused, not queued. Exit condition shown by
  fixture tests (tests/test_api.py, tests/test_policy.py, tests/test_cli.py).
  Real-process smoke test: `serve` with the qualified local llama-server and
  a synthetic hosted server, driven over HTTP and through the page in a
  browser. 188 tests pass in total.
  Limits, by design:
  - a host name that resolves to loopback (e.g. `localhost.`) counts as
    external;
  - an attempt owner on another machine cannot be checked, so it does not
    block;
  - the local pool does not span processes (a CLI and `serve` can both
    generate locally; D3).
- T9 (2026-10-25, brief drafted by agent; data policy, scope, and the
  exemplar deferral chosen by Angel): explicit memory.
  - Code: memory.py, storage/memory.py, store migration v5.
  - Notes: remember, edit (with a revision guard), and forget, with whole
    revisions and no model call.
  - Projects plus General, and the Remember across chats switch per
    conversation.
  - Retrieval: FTS5 over original text, canonical English, and aliases;
    diacritics folded, EN/ES stopwords dropped.
  - Admission: a per-binding `memory_limit_tokens`, frozen per turn. Notes
    go into an attachment after the current message, never into stored
    history.
  - Each attempt records the memory revisions it sent. Triggers refuse the
    dispatch when a note changed, left scope, the switch is off, or a store
    that is not synthetic would send memory to an external host.
  - Forget redacts the note and every revision and removes its index row,
    with secure_delete and a log checkpoint. It also erases local
    llama-server slots.
  - Interfaces: CLI flags and commands, API routes, and the page's memory
    panel.

  Exit condition shown by fixture tests (tests/test_memory.py,
  tests/test_memory_api.py, tests/test_cli.py). Real-process smoke test:
  - `serve --synthetic` with the qualified local llama-server and a
    synthetic hosted server: save → restart → recall on hosted → correct →
    restart → recall on local. The local model answered from revision 2.
  - Forget erased the server's slot, the next turn sent no note, and the
    note's text was gone from the database files.
  - A store that is not synthetic sent the hosted server no note.
  - The page was exercised in a browser.

  235 tests pass at T9.
  Limits, by design:
  - retrieval is lexical: a note is found only through shared words, and
    its quality is unmeasured;
  - canonical text and aliases come only from the user (generation is T10);
  - forgetting does not change conversation messages that contain the same
    words, and cannot reach backups.
- T7 (2026-10-25, brief drafted by agent; Tavily, the stdlib extractor, the
  planner deferral, and Web Auto by default chosen by Angel): web search.
  - Code: src/chat_harness/search/ (routing, tavily, fetch, extract,
    passages, pipeline), store migration v6.
  - Web mode per conversation: Off, Auto, On. New conversations start in
    Auto; conversations stored before v6 start Off (confirmed by Angel).
  - Routing: D10 rules in English and Spanish, no model call. A message
    whose only subject is a pronoun is not searched in Auto, and the turn
    says why. Supplied URLs are fetched in Auto and On. The query is the
    current message without its URLs; memory never enters it.
  - Search: one Tavily request per searched turn, no generated answer, no
    raw content, no retries. Errors are failed searches, never empty ones.
  - Fetch: public addresses only, checked before every connection and
    redirect hop. Page, byte, redirect, time, and concurrency bounds.
    In-process search and page caches, with revalidation and labeled stale
    copies.
  - Passages: cut at headings and a word cap; BM25 selection, round-robin
    across sources, near-duplicates dropped. Snippets are labeled.
  - Admission: a per-binding `evidence_limit_tokens`, frozen per turn.
    Evidence goes before memory and history in the current-turn attachment,
    with the temporal envelope and source ids.
  - D9 trigger 1: when nothing usable reached the prompt, the attachment
    carries the "say what was not found" instruction and the controller
    marks the answer "not from sources".
  - Each turn records its routing and web outcome once. A retry resends the
    turn's own evidence; after a restart it is refused until T8 stores
    evidence (T8 now does; see below).
  - Interfaces: `--web`, `/web`, a web line and sources per turn in the CLI;
    `web_mode` and the turn's web section in the API; a web control and
    source links on the page.

  Exit condition shown by fixture tests (tests/test_web_api.py,
  tests/test_search.py). Real-process smoke test: `serve` with the
  qualified local llama-server and a synthetic search server on loopback.
  - One real page fetch (https://example.com/) through the address check.
  - A loopback result was refused before connecting: its server saw no
    request.
  - A result whose host did not resolve kept its snippet, labeled.
  - The local model answered with [S1][S2] citations.
  - A failed search and an empty search each got the D9 instruction and
    the "not from sources" mark.
  - The pronoun follow-up and the Off conversation sent no query.
  - The page was exercised in a browser.

  Live run (2026-10-25, Angel's key from the gitignored `.env`):
  - `pytest tests/test_search.py --web-live -k search_provider` passed. The
    request was accepted as sent; results carry url, title, content, score,
    raw_content (null), and id; no general-topic result had published_date.
    A refused key is HTTP 401, and the error text does not echo the key.
  - `serve` with the qualified local llama-server and live Tavily, three
    turns in a new Auto conversation:
    - an English IANA question: 5 results, 2 of 4 pages read (the other two
      were PDFs, kept as snippets), 12 passages, 3675 exact input tokens;
    - a Spanish census question: 5 results, 3 of 4 pages read, 12 passages,
      5471 exact input tokens. One page was refused because its server
      sends no intermediate certificate (Python cannot verify it; curl with
      the system store can). Its snippet was kept;
    - "What is 17 * 23?": not searched (arithmetic).
    The model answered both searched turns with [S#] citations. Whether the
    cited passage supports each claim is not checked until T8.
  - Fixed from the live run: an SVG's `<title>` (the US government banner's
    "Lock") was appended to the page title. Test added.
  - Seen, by design for now: the query includes the message's own
    instructions ("Answer in two sentences…"), since reformulation waits for
    the planner; the sources list shows one line per passage, so one page
    can appear several times (source rendering is T8).

  324 tests pass in total.
  Limits, by design:
  - routing is word lists and heuristics; its misses are unmeasured until
    the D12 harness arms run;
  - selection is lexical: a Spanish question can miss English pages that
    share no words;
  - evidence lives only in the process that fetched it, and source
    rendering beyond the list of sources sent is T8 (resolved by T8);
  - there is no citation check yet (D8 is T8; resolved by T8).
- T8 (2026-10-27, brief drafted by agent in docs/tickets/T8.md; whole-page
  storage chosen by Angel): evidence storage, citations, and the D8 check.
  - Code: src/chat_harness/grounding.py (markers, sentences, numbers, D8),
    src/chat_harness/storage/evidence.py, store migration v7: evidence,
    evidence_passages, turn_evidence, answer_checks, answer_flags. All five
    tables are written once and kept.
  - Snapshots: every passage the extractor cut from each fetched page, or the
    provider snippet. Identified by URL, kind, and a hash of title, stated
    dates, and passage texts; unchanged content is reused, changed content is
    a new snapshot. No raw HTML.
  - A turn's ranked candidates are stored in the admitting transaction, each
    with its alias (S1, ...) when sent, plus fetch time, stale, and supplied.
  - Citations: `[S2]`, `[S1][S3]`, `[S1, S3]`, `[t4:S2]`. A bare alias is the
    current turn's. In history a prior answer's citations become `t<seq>:S<k>`,
    followed by one stub line per cited source and "Passage omitted; retrieve
    before relying on it." A turn from before v7 gets "not stored".
  - D8: each cited sentence's digit-bearing numbers must appear, by value
    under English and Spanish separators, in the title, stated dates, or text
    of a current-turn source it cites. Otherwise the sentence is unsupported. An
    earlier-turn or unknown citation never supports. A sentence with a
    number and no citation is uncited. Counts and flag spans are stored per
    completed attempt; the label never says "verified".
  - Retry from storage: after a restart a web turn resends its stored
    passages under the same aliases, with no new search or fetch. A turn whose
    sources were sent before v7 is refused, and the reason is given.
  - Interfaces: grouped sources ("S1, S3 Title — URL · dates") and the check
    line in the CLI; `sources`, `check`, and `citations` in the API, live and
    stored; citation links, struck-through unknown ids, and marked flagged
    sentences on the page.

  The exit condition is shown by fixture tests (tests/test_evidence.py, where
  the citation, label, and restart tests run on both a hosted and a local
  fixture; tests/test_grounding.py; tests/test_web_api.py). A mutation pass (a scratchpad script that edits the
  source and restores it) caught all 8 injected faults.

  Live run (2026-10-27): `serve` with the qualified local llama-server, live
  Tavily, and a new Auto conversation.
  - Turn 1, the Puerto Rico 2020 census: 12 passages from 4 sources, 5851
    exact input tokens. The answer cited S1 (a CentroPR snippet) twice. Check:
    2 checked, 0 flagged. 3.29 million, 439,915, and 11.8% are all in that
    snippet.
  - Turn 2's history carried `[t1:S1]` and its stub. Turn 2 ended at the
    2048-token output cap (finish length) with no answer text. Its check row
    is 0/0/0.
  - Stored: 5 page and 5 snippet snapshots, 130 passages, 24 turn_evidence
    rows.
  - After a server restart, a retry of turn 2 showed "resent the 12 passages
    stored at admission · no new search". Its prompt was 4 new + 5328 cached
    tokens, the same 5332 as the first attempt. The answer cited S1, and the
    check found 2 checked, 0 flagged.
  - The page showed the stored turns' citation links and check labels. The
    live answers had no flags, so flag marks were seen only by calling the
    page's renderer on a synthetic check in the browser.

  354 tests pass in total.
  Limits, by design:
  - the sentence splitter is a heuristic ("U.S." splits a sentence);
  - only digits are checked: names and month words wait for D12 (D8). A
    passing check means no mismatched numbers, not support;
  - a check row is stored for an empty answer (0/0/0);
  - with no planner, the follow-up query lacked "Puerto Rico", so turn 2
    retrieved US-wide 2010 census pages.
- E2 (2026-10-27, brief drafted by agent in docs/tickets/E2.md; Angel chose
  the live run on small_hosted, page text in a gitignored database, and a
  labels file for the false-flag rate): the D12 harness arms.
  - Code: src/chat_harness/evaluation/ (run.py `run_harness`, flags.py,
    report.py, `__main__.py`). src/chat_harness/views.py now holds the
    source, check, and citation views shared with the API.
  - `run --arm web_auto | web_on`: each question becomes a new conversation
    in that mode with memory off, in a new `evals/runs/<run>.db`. One
    dispatch per question; a turn refused before dispatch is recorded as
    `refused`. The run refuses without `[web]` or `evidence_limit_tokens`.
  - Records add the context label and count, the web record, the sources by
    alias, URL, and title, the D8 check, and the citations. No passage text.
  - The report adds web outcomes, D8 totals, a flag table, and the
    false-flag rate per kind from Angel's verdicts.
  - `flags` writes `<run>.flags.toml` (committed) and `<run>.flags-review.md`
    (gitignored by a new .gitignore line; holds page text).
  - `compare` lines up the judged runs of one question set, and names any
    difference in binding, model, sampling, or output cap.

  The implementation exit is shown by fixture tests
  (tests/test_eval_harness.py, on a hosted and a local fixture). A mutation
  pass caught 8 of 8 injected faults, after one miss led to adding an unknown
  citation to the fixture answer. The live-binding test passed on
  small_hosted with fixture search (2026-10-27). 368 tests pass in total.
  Both arms ran live on small_hosted; results are under Pending
  qualification. After the routing fix (2026-10-28), 372 tests pass in total.
- T8b (2026-10-29, brief drafted by agent in docs/tickets/T8b.md; Angel chose
  the echo rule, D14 in DECISIONS, and an offline recheck): D8 rules 2.
  - src/chat_harness/grounding.py (`RULES = 2`):
    - a source mention (`S4`, `t3:S2`) outside a marker is not a number;
    - a `.` after a single letter ends no sentence unless a marker follows;
    - in a cited sentence with an English or Spanish negation word, a number
      from the turn's message or current-time line is supported;
    - today's date written as a date supports its own numbers.
  - The store's check passes the message and the rebuilt time line
    (`search.pipeline.time_line`) for live turns and for rechecks.
  - Harness run headers record `d8_rules`; the report shows it, and
    `compare` names a difference ("not recorded" before T8b).
  - `recheck <run.jsonl>` reruns D8 on the stored answers and passages with
    no HTTP request, and writes `<stem>.d8r2.jsonl` and `.judged.jsonl`.
    Only `harness.check` changes. `flags` on a rechecked run carries the
    verdicts of identical flags (same question, kind, and sentence).
  - Tests: tests/test_grounding.py (T8b shapes of the 35 E2 flags, with
    synthetic passages, and the cases that must still flag) and
    tests/test_eval_harness.py (the store path on hosted and local
    fixtures, recheck, carry-over, compare). Seven injected faults, one per
    rule or wiring step, were each caught. 407 tests pass in total.
  - Checks already stored in an app database keep the rules they were made
    under; they are not recomputed.
- T10a (2026-10-29, brief drafted by agent in docs/tickets/T10a.md; Angel chose
  to split T10, an idle worker with Run now, and applied derived text with
  Undo): the maintenance queue and its first job, canonical English text and
  aliases for saved notes. T10b (candidate extraction) follows below.
  - Store migration v8 (storage/migrations.py): memory events written by a
    trigger for each user change (and one per active note at migration),
    per-scope watermarks that only advance, jobs (one running per scope),
    attempts recorded before dispatch and checked against the note's
    revision and the data policy, per-note results written at commit, the
    stored pause switch, derived marks on notes, and `job_id` / `restores`
    on revisions.
  - storage/maintenance.py: claim, dispatch, commit (recheck, derived
    revisions, outcomes, compare-and-set watermark, idempotent), and the
    reaping of jobs whose process ended. storage/memory.py: `undo`,
    `apply_derived`, marks cleared by edits and forget.
  - maintenance.py: the three-line prompt and its validation, one call per
    note, the worker, Run now, pause, the status. pool.py: the one local
    pool, shared by answers and maintenance calls.
  - Config `[maintenance]`; API `/api/maintenance` (+ `run`, `pause`,
    `resume`) and `POST /api/memory/{id}/undo`; CLI `maintain`, `/undo`,
    marks in `/memory`; the page's Maintenance panel and Undo button.
  - Tests: tests/test_maintenance.py (51), on hosted and llama-server fixture
    bindings. 13 injected faults, one per guarantee, were each caught. 459
    tests pass in total.
  - Live check (2026-10-29), `pytest -k derive_pass --binding=small_hosted`
    on a synthetic store, two synthetic notes: one job, two dispatches, both
    replies valid on the first attempt, both notes `derived`. Reported
    output tokens were 462 and 184 (typed estimate); the blueprint's
    512-token starting cap would leave little room if the model reasons.
  - Page checked in the browser pane on a copy of that synthetic database:
    the marks, Undo maintenance, Pause, and Resume worked; no console errors.
- T10b (2026-10-29, brief drafted by agent in docs/tickets/T10b.md; Angel chose
  to accept each candidate, cue rules plus Suggest notes, the message alone
  as input, and rejected-keeps-text / forgotten-keeps-ids): suggested notes
  from Angel's own messages. Nothing becomes memory until Angel accepts it.
  - Store migration v9 (storage/migrations.py):
    - whether memory was on, recorded per user message by a trigger;
    - the extraction queue, once per message, with its own watermarks;
    - extraction jobs, attempts, and results, under T10a's rules, with
      triggers that refuse a dispatch for an ineligible message or a
      disallowed destination;
    - candidates, whose text is kept only while pending or rejected. A
      trigger withdraws pending ones when memory is switched off.
  - extraction.py: the cue phrases (five categories, English and Spanish),
    the instruction, the `Note:` / `Kind:` reply parser, D8's digits rule
    for grounding, and the normalization for duplicates.
    storage/extraction.py: queue, claim, dispatch, commit (rechecks,
    duplicates, suppression), accept through the remember path, reject,
    and erase. storage/maintenance.py now holds the job rules once for both
    kinds.
  - maintenance.py: one worker for both kinds, oldest pending entry first;
    cancelling a conversation's call when its memory goes off; extraction
    status.
  - Config `[maintenance.extraction] max_candidates_per_message`. API
    `POST /api/conversations/{id}/suggest` and `/api/candidates` (+
    `accept`, `reject`, `erase`). CLI `/suggest`, `/candidates`,
    `/accept`, `/reject`, `/erase`; `maintain` runs both kinds. The page's
    Suggested notes panel.
  - Tests: tests/test_extraction.py (78), on hosted and llama-server fixture
    bindings. 15 injected faults, one per guarantee, were each caught. 537
    tests pass in total. One ordering test was flaky (two entries in the
    same millisecond) and was fixed in the test.
  - Live check (2026-10-29), small_hosted on a synthetic store, three
    synthetic messages:
    - "From now on, please answer me in Spanish." gave 1 candidate;
    - a Spanish message about a bicycle gave 2;
    - a tentative statement ("only thinking about moving … I haven't
      decided") gave `nothing_found`.

    Every reply was valid on the first attempt, and no memory item was
    made. Reported output tokens were 314, 214, and 142 (typed estimate).
    One candidate was in the third person ("The user wants to be answered
    in Spanish from now on."), not close to Angel's words as the
    instruction asks. `pytest -k extraction_pass --binding=small_hosted`
    passes.
  - Page checked in the browser pane on a fresh synthetic database: Suggest
    notes, an edited Accept (T10a then derived the note), Reject, Show
    rejected, Erase, and the withdrawal when memory was switched off all
    worked; no console errors.
- T11 (2026-10-29, brief drafted by agent in docs/tickets/T11.md, ahead of
  T3c by Angel's choice; Angel chose Vite + React with the build committed,
  the thin client frozen at `/thin`, read-only routes for stored state, and
  Vitest on real API fixtures): the React interface. The agent read D3's
  React condition (T9/T10 pass in the thin client) as met.
  - frontend/: Vite 8, React 19, TypeScript 7, pnpm, exact versions and a
    committed lockfile. Chat, source cards with passages, the memory
    inspector, suggested notes, maintenance, and diagnostics. It shows the
    API's labels as given and computes no count, route, admission, check,
    or memory text.
  - The built bundle is committed in src/chat_harness/web/app/ and ships in
    the wheel. build-info.json holds a SHA-256 over the sources, so pytest
    fails on a stale bundle without Node.
  - api.py: `/` and `/assets/*` serve the bundle under a same-origin CSP;
    `/thin` serves the thin client, unchanged. Read-only routes
    `GET /api/turns/{id}/diagnostics` and `GET /api/turns/{id}/sources`.
    store.py reads more of each attempt's existing columns. No write route,
    table, or column was added.
  - Tests:
    - tests/test_ui_fixtures.py (2) runs the real app on a synthetic store
      and checks the recorded responses' shapes against
      frontend/src/fixtures/ (29 files; `--update-ui-fixtures` rewrites
      them);
    - tests/test_ui_serving.py (8): bundle hash, CSP, assets, no Node,
      diagnostics on hosted and llama-server bindings, an abandoned
      attempt, an unknown turn, passages;
    - Vitest (26) on those fixtures: exactness on every count, not
      recorded for missing values, citations and flags, the two
      destinations, writes confirmed before they are announced, Stop's
      partial text, pending suggestions, and the send-after-start race in
      both the interface and the thin client.

    547 pytest tests pass. 19 injected faults; 18 caught. The miss joined
    an asset name into a path, and it cannot be reached over HTTP: the
    router matches no name containing "/", and an encoded traversal still
    gets 404.
  - Live check (2026-10-29), browser pane, small_hosted, synthetic store:
    - A project note was saved as r1. After a restart, a new garden
      conversation sent it as `mem_c4b0544b r2`: maintenance had derived
      r2 in between.
    - Web Auto and Web On turns both searched. Each citation linked to its
      card, and Show passages loaded as many passages as the turn sent
      (6, then 7). An answer sentence citing S2 for "7 a.m.", which came
      from memory, was flagged unsupported.
    - The correction saved r3 and cleared the derived aliases. A later
      conversation sent r4, maintenance's derive of r3. The brief's
      "revision 2" assumed no maintenance.
    - Forget showed the API's lines, including "local: slot 0 not erased"
      (no llama-server was running), and the forgotten r5 without text.
    - A cue message gave a suggestion, which was accepted as a General
      note. The maintenance panel showed the job's per-message counts.
    - One turn's diagnostics: admitted input 6273 (utf8_bytes, estimate),
      reported input 1765 and output 1134 (provider_reported, estimate),
      wall time 7.451 s (stored timestamps), server counters not recorded.
    - Bug found and fixed: a message sent right after Start new
      conversation went to the previous conversation. The thin client had
      the same race and, at Angel's request, got the same fix. A Vitest
      test runs its page in jsdom, failed before the fix, and passes after
      (26 Vitest tests in all).
    - The only console error was a maintenance poll during the restart.
- T12a (2026-10-29/30, brief drafted by agent in docs/tickets/T12a.md, at
  Angel's request after T11): D11 exemplars and feedback, the first piece
  of T12. Angel chose an applicability phrase whose every word must match,
  note or example picked at each correction, export in a later piece, and
  both actions refused with memory off.
  - Storage: migration v10 rebuilds `memory_items` (kind `exemplar`; its
    request, phrase, source answer, and outcome; provenance
    `explicit_user_approval` for an approved answer). It adds
    `turns.exemplar_limit_tokens` and a `feedback` table of ids only. The
    rebuild turns foreign keys off and the legacy rename on, and checks
    foreign keys before committing. Triggers refuse:
    - an approval of a flagged answer, or a second one;
    - a kind change to or from exemplar;
    - a change to an approved answer's text;
    - a feedback row changed or deleted.
    Exemplars are never in the search index and make no maintenance
    events.
  - storage/feedback.py: Correct (as a note through the remember path, or
    as an exemplar) and Mark good. The item and its feedback row commit
    together. Refusals give their reason: memory off, not the turn's answer,
    D8 flags, already approved, unknown answer, and a phrase with no content
    word.
  - Retrieval (memory.py, context.py, controller): every content word of the
    phrase must be in the message, accent- and case-folded. More phrase
    words rank first, then the most recent; at most 2 per turn. They go in a
    "Saved examples" block after the notes. Their added tokens stay within
    `execution.exemplar_limit_tokens` (new, optional, no default, at most
    `memory_limit_tokens`), what notes left of the memory share, and the
    soft allowance. The limit is frozen per turn. attempt_memory records the
    sent exemplars with the notes. The data policy is unchanged: a
    non-synthetic store sends none to hosted bindings.
  - API: `POST /api/feedback`, and `GET /api/memory?kind=`. PATCH takes
    request and applicability. Stored turns carry `answer_message_id` and
    `feedback` (what was given, and the API's reason each action would be
    refused). Refs carry `kind`. The turn event's memory has `exemplars` and
    `exemplar_label`. Diagnostics context has `exemplar_limit`.
  - CLI: `/correct note|example <text>`, `/good [phrase]`, and
    `/applies <id> <phrase>`. `/memory` lists exemplars with their phrase.
  - React (frontend/src/components/Feedback.tsx, Log, MemoryPanel,
    DiagnosticsPanel):
    - Correct and Mark good under each stored answer, offered only where the
      API would take them, with the API's reason shown otherwise.
    - Note or example must be chosen; the request and phrase are prefilled.
    - A confirmation is shown only after the write is confirmed.
    - Exemplars in the memory panel with a kind filter, an edit form (an
      approved answer's text is not editable), and "Open the source answer".
    - A turn's sent memory lists examples apart from notes.
    The thin client is unchanged.
  - Tests:
    - tests/test_exemplars.py (25 tests, 27 cases), including the v9→v10
      migration of a v9 store with notes, revisions, a forgotten note, a
      candidate, and attempt_memory;
    - a CLI test;
    - UI fixtures now 36 files (feedback refused, example, note, good, a
      stream that sent an exemplar, its conversation, `memory_exemplars`);
    - Vitest 36 (10 new).
    575 pytest tests pass; Phase 0 suite 8 OK; typecheck clean; bundle
    rebuilt.
  - Live check (2026-10-30), browser pane, small_hosted, synthetic store.
    The scratch config set `exemplar_limit_tokens = 512` (memory share 1024),
    a policy value.
    1. "Give me a packing list for a short day hike." was corrected as an
       example with the phrase "packing list". The confirmation came after
       the write: mem_9955c9bf, General, r1.
    2. A new conversation asked "Make me a packing list for a beach
       afternoon." The summary and diagnostics showed `mem_9955c9bf r1`
       sent as an example, within a frozen 512 limit. The answer was
       "Swimsuit, towel, sunscreen, water. Four items, nothing else." That is
       one sample; no claim that examples improve answers.
    3. That answer was corrected as a note (mem_076ed44b). "Which bag should
       I bring to the beach?" sent it as `mem_076ed44b r2` (maintenance
       derived r2 in between).
    4. Two web-on answers (a llama.cpp release, Ponce census counts) carried
       no D8 flags, so the flagged-answer refusal was not seen live; fixtures
       and tests cover it. Seen live instead: after Mark good (mem_30404b0f),
       Mark good was no longer offered on that answer, with the API's reason
       "already marked good".
    5. Forget showed the API's lines (llama-server was not running, so its
       slot was not erased, as reported). "Give me a packing list for a
       picnic." then sent no example ("none matched"). The forgotten answer's
       text was found in neither the database file nor its WAL.
    6. With Remember across chats off, no Correct or Mark good was shown, and
       both POSTs returned 409 `memory_off`.
    Fixed during the check: the form's request and phrase boxes had no
    visible labels, and the diagnostics column did not mark examples.
- T13a (2026-10-31, brief in docs/tickets/T13.md, D15): the harness detects
  the model llama-server serves. Live check done 2026-10-31 (below).
  - Config: `model.detect = true` replaces `model_id` and
    `context_limit_tokens` on a llama-server binding. It refuses both, and
    `input_counting = "exact"`. Pinned bindings are unchanged. The capacity
    checks (working limit, maintenance input bound) run when the capacity
    is read, with the same messages.
  - Identity (providers/llama_server.py, `ModelIdentity` in domain.py): read
    from `/props` at prepare, before each turn's admission, before each
    maintenance call, and on `/api/bindings`. It is:
    - the model path, with size and mtime when the file is readable here;
    - `build_info`;
    - the chat template's SHA-256.
    The capacity is the slot context (`n_ctx`), labeled with its read time.
    The working limit is min(profile, capacity); the soft limit is
    min(profile soft, working). A model whose working limit leaves no room
    after the output reserve and margin is refused, with the reason.
    A changed identity, or a changed capacity or slot count, re-prepares the
    adapter (native counting state reset) and puts a notice on the next
    turn: "llama-server now serves B.gguf (was A.gguf)", kept with the turn
    (v12). The request's `model` is the server's own name for the model;
    `model_id` on records is readable: the `--alias` given, else the file
    name.
  - Storage: migration v11 adds model file, build, and template hash to
    turns, attempts, maintenance attempts, and extraction attempts
    (nullable). It adds `count_verifications` and
    `count_verification_probes`; triggers keep a record's identity, numbers,
    and time fixed, and allow only exact → contradicted.
  - Verify counting (storage/verification.py; API
    `POST /api/bindings/{name}/verify-counting`; CLI
    `python -m chat_harness verify-counting --binding <name>`; a button in the page):
    T2n's two fixed synthetic probes, each a native count and then a bounded
    dispatch. It holds the local pool and is refused while an answer or a
    maintenance call holds it. All probes match: exact; otherwise mismatch,
    with the numbers. A contradiction during use marks the latest exact
    record `contradicted`, with the turn and attempt. Counts are exact only
    for an identity whose latest record is exact, in a session not
    contradicted since.
  - Retries: a retry whose frozen working limit is larger than the loaded
    model's capacity is refused; any other retry runs and records the
    model it ran on.
  - Maintenance: the binding is fitted when the job's input is read. A
    changed identity before a call ends the job with nothing applied; the
    next pass runs on the new model. Job attempts record the identity.
  - API and page: `/api/bindings` gives `detects`, the loaded `model`,
    `counting_basis`, and the capacity's source, read time, and cut. The
    picker reads "<binding> · <model file>". Diagnostics names the model
    each turn was admitted on and each attempt ran on. The Verify counting
    lines show only after the server returns the stored record. The thin
    client is unchanged. Evaluation refuses a detecting binding.
  - Tests: tests/test_detect.py (24), a fixture llama-server that swaps
    models mid-session (tests/support.py `Served`), 4 new UI fixtures
    (40 in all), Vitest 44 (8 new). 599 pytest tests pass; Phase 0 suite
    8 OK; typecheck clean; bundle rebuilt.
  - Live check (2026-10-31), by the agent at Angel's instruction ("Run it
    now"). llama-server b11669-620d2225c, `--parallel 1`, no `--alias`;
    browser pane on `serve` with a scratch config (local only, `detect =
    true`, config.local.toml's local limits) and a synthetic scratch store.
    A = Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf at
    `--ctx-size 32768`; B = Qwen3.8-27B-ABLITERATED-Q3_K_M.gguf at
    `--ctx-size 16384`.
    1. On A, the picker read "local · Huihui-…-Q6_K.gguf", capacity 32768
       read from llama-server, not cut, counting estimate (not verified).
       A turn showed "context 22 (llama_server_tokenize, estimate)", with the
       server reporting 22 new + 0 cached. Diagnostics: "Admitted on
       Huihui-…-Q6_K.gguf · build b11669-620d2225c · template sha256
       a4aee8afcf2e", and the same in the attempt's Model column.
    2. Verify counting (the page's button) on A: exact, 2 dispatches.
       Probe 1: native 26 = prompt_n 26 + cache_n 0. Probe 2: native 42 =
       prompt_n 20 + cache_n 22. The picker then said "counting exact
       (verified 2026-10-31)". The next turn was labeled exact: context 47,
       server 47 + 0.
    3. llama-server restarted with B; the page was not reloaded. The next
       turn was admitted on B, before dispatch: frozen limits working 16384,
       soft 16384, input allowance 7680; context 409 labeled estimate
       (server 409 + 0); the turn and attempt record B. Its notice line was
       not captured: the page shows notices only while the turn streams,
       and the turn had finished when read.
    4. B's 16384 is below the profile's 22528, so the picker read "input
       allowance 7680 of working 16384 (cut from 22528)".
    Then llama-server was restarted with A, and a turn was sent with curl.
    Its `turn` event carried "llama-server now serves
    Huihui-…-Q6_K.gguf (was Qwen3.8-27B-ABLITERATED-Q3_K_M.gguf)", and its
    counts were exact again (context 113, server 113 + 0): A's record still
    matched after the restart.
    Seen live: b11669's `/props` has `model_path` (the `-m` path) and
    `model_alias`, which is the same full path without `--alias`.
    Fixed after the check, at Angel's instruction ("Fix both"), on
    fixtures only (not re-run live):
    - Without `--alias`, `model_id` was the full path ("local
      (/Users/…/…Q6_K.gguf)"). It is now the file name; requests still send
      the server's own name. The fixture server reports the path as its
      alias, as b11669 did.
    - The change notice was not stored, so it was gone once the turn ended.
      Migration v12 adds `turn_notices` (turn, the attempt it came before,
      text, time; written once, kept). Stored turns and diagnostics give
      `notices`; the page shows them on the stored turn and in diagnostics
      ("Notice: …").
    599 pytest tests pass; Vitest 45; UI fixtures 41
    (`conversation_detected` added); typecheck clean; bundle rebuilt.

- T13b (2026-11-01, brief in docs/tickets/T13.md, D15): `serve` loads a
  GGUF you pick. Moved here from Drafted at Angel's instruction ("Implement
  T13b"). Live check done the same day (below).
  - Config: `[local_models]` names the detecting binding, `folders`, the
    `executable`, the launch `args` (without `-m`), `startup_deadline_s`, and
    `stop_deadline_s` (policy values, no defaults). Refused: a binding that
    does not detect; `base_url` values whose host and port differ from
    `--host` and `--port`; a missing or non-loopback `--host`; args that
    choose or name the model (`-m`, `--alias`, `-hf`, `--models-dir`, …).
  - Model list (local_models.py `scan`): `.gguf` files under each folder,
    recursively, with size in bytes. A split model is listed once, by its
    first part, with every part's size and the parts found. `mmproj` files
    are left out. A file whose real path leaves every folder is not listed.
    The same file reached twice is listed once, as the file rather than a
    link to it.
  - Load (`Controller.load_model`, `POST /api/local-models/load`, the
    Models panel; `serve` only): holds the local pool (pool.py
    `claim_load`), so it is refused while an answer, a maintenance call, a
    verification, or another load runs, and answers are refused while it
    runs. Also refused: a llama-server the app did not start answering on
    the port; one recorded by an earlier run that still runs; a path not in
    the list. Otherwise it stops the app's server (SIGTERM, then SIGKILL
    after the stop deadline), starts `executable -m <file> *args` (argument
    list, no shell, own session, output to `llama-server.log` next to the
    database, 0600), waits until `/props` reports the file, then reads the
    model as T13a does. A model whose context cannot take the profile is
    loaded and shown not ready, with T13a's reason.
  - A failed start (exit, or the startup deadline, after which it is
    stopped) returns 502 `start_failed` with the exit status and the last 20
    log lines. A server the app started that exits later makes the binding
    not ready, with its exit status. No retry or restart.
  - Records: `llama-server.json` next to the database (0600) holds the pid,
    command line, model, and the `serve` process that started it. Stopping
    `serve` stops that server and removes the record. At the next start, a
    recorded server that still runs the recorded command (checked with
    `ps`) is shown with Stop (`POST /api/local-models/stop`) and is never
    adopted. One recorded by another `serve` that still runs cannot be
    stopped from here.
  - Interface: a Models panel lists the files, which one llama-server
    serves, and who started it (the app, an earlier run, another process,
    or you). Load asks first, naming the model it unloads, and shows the
    result only from the server's answer. After a load the bindings are read
    again, so the picker follows.
  - Tests: tests/test_local_models.py (30) against a fake `llama-server`
    executable (tests/fake_llama_server.py, a real process on a free port);
    4 new UI fixtures (45 in all); Vitest 55 (10 new). 629 pytest tests pass;
    Phase 0 suite OK; typecheck clean; bundle rebuilt.
  - Smoke test, not the live check: `serve` on a scratch config with the
    fake executable and two synthetic files. Load, a chat turn, a switch
    (the old server stopped with SIGTERM), and Ctrl-C (the server stopped,
    the record removed) all worked in the browser pane.
  - Live check (2026-11-01), by the agent at Angel's instruction ("Run it
    now"). llama-server b11669-620d2225c at /opt/homebrew/bin; browser pane
    on `serve --synthetic` with a scratch config (local only, `detect =
    true`, config.local.toml's local limits) and a synthetic scratch store.
    `[local_models]`: folder `~/.cache/lm-studio/models`, the README's
    launch flags with `--ctx-size 32768`, `startup_deadline_s = 300`,
    `stop_deadline_s = 10`.
    1. The panel listed the folder's four GGUFs, each with its size in
       bytes, e.g. Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf
       (A) 7,558,901,920 and Qwen3.8-27B-ABLITERATED-Q3_K_M.gguf (B)
       13,500,738,784.
    2. Load A: "started llama-server (pid 26495) with …Q6_K.gguf; /props
       reports it". The picker read "local · Huihui-…-Q6_K.gguf". A turn was
       answered, context 20 (estimate; the scratch store has no
       verification), server 20 new + 0 cached.
    3. Load B while an answer streamed: 409, "the local generation pool is
       busy with conversation conv_…", and the page's Load buttons were
       disabled. That answer was then stopped (stored as cancelled). Load B
       when idle: the confirmation named A as the model it unloads; then
       "stopped llama-server (pid 26495, …Q6_K.gguf): it exited with status
       0" and "started llama-server (pid 26751) with
       Qwen3.8-27B-ABLITERATED-Q3_K_M.gguf; /props reports it". pid 26495
       was gone. The picker read "local · Qwen3.8-27B-ABLITERATED-Q3_K_M.gguf",
       and the next turn ran on B with the stored notice "llama-server now
       serves Qwen3.8-27B-ABLITERATED-Q3_K_M.gguf (was …Q6_K.gguf)".
    4. With llama-server started by hand on port 8080 (A), and `serve`
       started again: the panel read "a llama-server you started answers
       (…Q6_K.gguf); the app does not stop it: stop it yourself before
       loading", with every Load disabled. `POST /api/local-models/load`
       returned 409 `load_refused`: "a llama-server the app did not start
       answers at http://127.0.0.1:8080, serving …Q6_K.gguf; stop it
       yourself first". Ctrl-C on `serve` left that server running.
    5. Ctrl-C on `serve` with B loaded (run before step 4): `serve` exited,
       B's server (pid 26751) was gone, no llama-server ran, and
       llama-server.json was removed.
    Both loads reported within the startup deadline, and SIGTERM stopped A
    (exit status 0) within the stop deadline; no SIGKILL was needed. Load
    times and memory use were not recorded (D5). Seen live while A loaded:
    `/props` first did not answer, then answered 503 `{"error":{"message":
    "Loading model",…}}`, then 200.
    Found by the check and fixed: before its first answer, the Models panel
    said "no [local_models] section in the config". It now shows only
    "Models" until `/api/local-models` answers (1 Vitest test).

- Interface redesign (2026-11-01, no ticket; at Angel's instruction:
  "minimalist, techy design for seamless usage", after he missed the
  Models panel). React page only; `/thin` and the API are unchanged.
  - Look: graphite with one lime signal colour, monospace readouts,
    answers as prose; light or dark follows the system. System fonts only,
    nothing loaded from outside the machine; no new dependencies.
  - Layout: the panels moved from a stack above the chat to a column on the
    right, toggled by **Panels** (remembered in localStorage, read and
    written in try/catch); below 1100 px they slide over the chat (Esc or a
    click outside closes them). The chat keeps its full height. The
    composer holds Send, Stop, Retry, and Reset cache; streaming shows a
    cursor until the answer ends.
  - Simplified the same day at Angel's request ("there's too much going on
    besides the conversation"): notices collect in a folded **Notices (n)**
    in the bar (coloured by the worst tone; Clear inside). Under each answer
    only the Answer generated / Search line stays in view; **Sources (n)**
    and **Details** (summary, attempts, memory sent, number check) are
    folded, beside Diagnostics, Correct, and Mark good. A citation opens the
    fold that holds its card. Failures, warnings, model-change notices, web
    failures, and an unanswered turn's state stay in view. Checked in the
    browser pane on Angel's running `serve` (read-only: a web turn, its
    folds, a citation jump) and on the scratch store (the notices fold).
  - Markdown in answers, the same day at Angel's go-ahead ("Yes, render
    it"): frontend/src/markdown.ts, no dependency. It reads headings,
    lists (nested by indent), bold, italic, inline and fenced code, quotes,
    rules, pipe tables, and http(s) links as ranges of the stored text and
    hides the marks' characters on screen; citation and D8 flag spans are
    applied to the same characters (a flag over two lines gets two marks and
    one label). Nothing is parsed as HTML; `javascript:` and other non-web
    links stay text. Streaming text is rendered the same way. Checked on
    Angel's web-search conversation (read-only): no raw `##` or `**` left.
    Seen there: the D8 check flagged Markdown headings and label lines
    ("Top 3 performers:") as uncited sentences; fixed below (D16).
  - Behavior: **Load a model** in the bar while a detecting binding has no
    model read opens the Models panel; after a load, the picker switches to
    the binding the server reports ready for it. Opening Diagnostics on a
    turn opens the panels.
  - Every API-derived label and count is shown as before (text unchanged).
    Vitest 62 (7 new: Load a model, folds and the citation jump, Markdown; 1 extended),
    typecheck clean, bundle rebuilt, 629 pytest. Checked in the browser
    pane on the T13b scratch store at 1440 and 1024 px (dark and light) and
    375 px (no horizontal scroll), not in Angel's own browser.
- D8 rules 3 (2026-11-01, no ticket; Angel's go-ahead "Yes, fix the check",
  DECISIONS D16): an uncited Markdown heading line, or an uncited sentence
  that ends its line with a colon ("**Top 3 performers:**", "Here are the
  top harnesses for 2026:"), is no longer counted or flagged as uncited. A
  cited one is still checked. src/chat_harness/grounding.py (`RULES = 3`);
  2 new tests in tests/test_grounding.py; tests/test_eval_harness.py now
  reads the rules version instead of a literal 2. 631 pytest, Vitest 62,
  typecheck clean (no frontend change). Checks already stored in an app
  database keep the rules they were made under; only new answers, and
  `recheck` on an evaluation run (now writing `.d8r3`), use rules 3. Not
  checked on a live answer yet.
- Review fixes (2026-11-02, no ticket; Angel's go-ahead after the codebase
  review):
  - Leaked SQLite connections: `with sqlite3.connect(...) as db:` commits but
    never closes, and the leaked connection's ResourceWarning failed whatever
    test ran when it was collected (53 failures under `-W error`, among them
    test_store and test_retry_race). Now `closing(...)`, with autocommit
    where a block writes: 13 sites in 8 test files, and 2 in
    src/chat_harness/evaluation/evidence_study.py (its write keeps its
    transaction).
  - Answers are memoized (frontend/src/components/Answer.tsx): a streamed
    token no longer re-parses every stored answer's Markdown. New test
    frontend/src/test/streaming.test.tsx (it fails on the old Answer: 5
    parses per token instead of 1). Bundle rebuilt.
  - Search pages are extracted, chunked, and selected in a worker thread
    (src/chat_harness/search/pipeline.py `_prepare`), so another answer's
    stream, Stop, and the page's polls are not held up. New test
    tests/test_search_thread.py (fails without the change).
  - 1254 pytest with `-W error`, Vitest 73, typecheck clean. Not checked
    on a running `serve`; restart it to load the Python change. No timing
    was taken, so no speed-up is claimed.
  - The local smoke's three UI bugs (docs/local-smoke-2026-11-01.md), at
    Angel's "Yes, fix them":
    - P2: a first Send from the empty view now starts its conversation with
      the sidebar's Options for the next one, as New conversation does
      (they are held in App and reset after either uses them). Web Off
      before that Send now gives a Web Off conversation.
    - P2: a turn with supplied URLs says "pages you supplied read: n of m",
      or "no page you supplied could be read" when none was
      (frontend/src/components/Log.tsx).
    - P3: the select chevron is two CSS gradients instead of a data: URI,
      so the CSP (`img-src 'self'`) no longer blocks it; it now follows the
      light and dark `--muted` colour.
    - Tests: stream.test.tsx (first Send with Web Off and a project) and
      answers.test.tsx (the supplied-pages label); both fail on the old
      code. Vitest 75, typecheck clean, bundle rebuilt, 1254 pytest with
      `-W error`. Checked in the browser pane on a scratch store (dark and
      light): the chevron shows and the console has no CSP error. The first
      Send was checked by the test only; no message was sent in the browser.

## Confirmed bugs — not fixed
None open.

## Drafted, not implemented
- T17b (live generation status) is proposed in docs/tickets/T17.md, item
  7, and has no brief yet.

## Qualified (exercised live, results recorded)
- Local reliability fixes only (2026-11-01): Huihui-Qwythos-9B-Claude-Mythos-
  5-1M-abliterated-Q6_K.gguf on b11669-620d2225c. Two live process-race tests,
  browser transport-fault and navigation checks, malformed supplied URLs,
  Unicode rendering, feedback provenance and database invariants passed.
  See `docs/local-smoke-2026-11-01.md` for scope, limitations and newly found
  UI issues. This is not Q4 acceptance, counting or model-quality qualification.
- local, T0 chat path and T2n native counting (2026-10-25): llama-server
  b11669, Qwen3.8-27B-ABLITERATED-Q3_K_M.gguf with its built-in template.
  Native counts equal prompt_n + cache_n, so `input_counting = "exact"` in
  config.local.toml cited
  measurements/2026-10-25-t2n-qwen3.8-27b-abliterated-q3_k_m.md (commented
  out since 2026-11-01, when the local binding switched to detect). The agent
  ran and recorded it on Angel's instruction, an exception to
  measurements/README.md. Angel kept this GGUF's template, which puts a
  persona and "reasoning effort xhigh" text before the harness system prompt.
  Angel's rapid-mlx Qwen3.8-27B MLX model cannot load in llama.cpp. Another
  model file or build needs its own run.
  On 2026-10-27 Angel kept this 27B Q3_K_M as the local target for now,
  although AGENTS.md names a ~9B Q4 model. The alternative offered was
  Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf (in LM Studio's
  cache, not qualified).
- strong_hosted and small_hosted, T0 chat path (2026-10-27): OpenRouter,
  `anthropic/claude-haiku-5.5` and `qwen/qwen3.8-27b` (Angel's choices).
  tests/test_provider_compat.py passes 4/4 live on each. The live eval tests
  pass too: the bare arm on small_hosted and the judge on strong_hosted.
  Context limits come from OpenRouter's endpoint listing on 2026-10-27:
  1000000 for Haiku 5.5 (every endpoint), 65536 for Qwen3.8-27B (its smallest
  endpoint, Cerebras; OpenRouter may route to any). Usage stays typed
  `estimate`. OpenRouter returns usage, including reasoning tokens.

## Pending qualification
- T19 Stage B on Angel's local models (checklist step 12): the T15 Web
  Auto rows with `coverage_trigger = "off"` as the baseline, then the same
  rows with `no_passages` (and optionally `boundary`), judged and compared;
  `coverage-report` on each for r1's false fires on stable items, which the
  hosted tables put at 0/38 but no local row has shown yet. Nothing claims
  the trigger helps before that. The v17 migration has not run on Angel's
  store; it adds one column and replaces one trigger, no rebuild. The Turn
  tab's Coverage section and the fired line were checked only on fixtures.
  Since the default is `no_passages`, Angel's default chat changes on
  upgrade: a question whose name or number is in no fitted passage now gets
  the D9 block instead of the passages.
- T18 on Angel's local models: replay the factuality test (including a
  turn Auto skips after a cited answer) and see whether invented sources
  still appear and whether the note and the unsent-link flag show. No
  effect of the note is claimed before that (D28). The v15 migration has
  not run on Angel's store; it is a table rebuild, so try it on a backup
  copy first, as with v14.
- T17 on Angel's machine: the layout was checked only on a synthetic store
  in the agent's browser pane (1440 light, 1024 dark, 375). Angel looks at
  the real app (his conversations, real model names in the Model chip, a
  long thread for the minimap, ⌘K in his browser).
- T16 on Angel's store and server: the v14 migration ran only on a backup
  copy. Archive and Delete in the running app, and the slot erase on the
  real llama-server, are not exercised; Angel tries them on a test
  conversation (the agent deletes nothing from Angel's store).
- T15 two-model baseline (D26): bare versus Web Auto on the 40 confirmed D12
  questions, judged, plus the packing probe, on the ~9B Q6_K and the 27B
  Q4_K_M (optional: 27B Q3_K_M, MiniMax-H3 Q5_K_S, a Web On arm). Angel
  runs it (checklist step 11); the agent reads the files and writes
  `measurements/<date>-t15-baseline.md`. Until then: T14's packing latency
  effect, the monotonicity assumption on a real tokenizer, and every
  "harness ≥ bare" claim on a local model remain unmeasured.
- E15 semantic acceptance: no allowed development version retains actual
  conflict detection while fixing missing evidence. V2 passes 3/4, releasing
  Cervantes despite opposing S5/S6. Two supported development answers are
  preserved, but broader preservation and the planned 19-case comparison
  are unmeasured. Development stopped at its fixed bound, with no candidate
  selected or final calls. New fresh live lifecycle, added contrasts,
  repeated/independent/human results, default rollout and Q4 are unverified.
  Keep E14 and historical/default code unchanged; no source-authority or
  conflict-policy workaround was introduced.
- E14 semantic acceptance: a source stating an opening date is unrecorded
  is mislabeled `CONTRADICTED S2`; it should be insufficient evidence. Both
  arms withhold the unsupported answer, but the disagreement explanation is
  false. The candidate fixes the known Cervantes miss and preserves all
  supported answers in this bounded run; it is not a general truth check.
  No further prompt tuning or run after final freeze. Default rollout,
  broader/repeated/independent/human checks and Q4 remain unverified. D21's
  authority/disagreement policy is unchanged; named source IDs prove only
  provenance, not semantic conflict.
- E13 window utility: evidence preservation is exercised, but the single
  seven-case run shows no requested-answer/abstention gain and both arms
  still miss the known authorship disagreement. Candidate uses the restored
  government support and adds model time. Keep blanket expansion disabled.
  Production integration, selective expansion policy, independent/repeated
  cases, Q4 and human qualification remain unverified; release/authority
  rules are unchanged. E14 separately tests a narrower review on these same
  frozen windows; E13's own results and implementation remain unchanged.
- E12 standalone selector: still omits the observed Cervantes/constitutional
  effective-date support. E13's optional neighboring context restores those
  passages and exercises local admission, but does not establish a factual-
  answer gain. Lexical relevance still confuses the requested relationship
  with adjacent topics. Neither selector nor windowing is enabled by default;
  generalization, Q4 and human qualification remain pending.
- E11 semantic acceptance/default use: clean supported controls improve,
  but seven factual answers are lost and seven of eight genuine synthetic
  disagreements are missed. Strict target phrase validation rejects correct
  answers after translations/paraphrases or answer-as-subject extraction;
  time/value confusion and unresolved name/unit equivalence lose support or
  invent conflicts. Provenance-valid spans can still be irrelevant. Fixes
  require a new separately frozen experiment; no post-result tuning occurred.
  Berlin citation pruning without answer loss and Tajo preservation remain
  unmet; dodecagon and known authorship disagreement pass. Invalid-support
  isolation was tested in fixtures; constrained live calls needed no invalid
  span rejection. Q4, repeated/independent/human qualification and default
  use remain deferred/unverified; source-authority policy is unchanged.
- E10 false conflicts, citation relevance and answer preservation: candidate
  has 17 false conflict labels, only 1/9 supported controls with relevant
  citations, and loses Tajo and dodecagon while missing the known authorship
  disagreement. A bad quote in an uncited supporting source can invalidate
  otherwise valid support; a real quote can still be irrelevant or mislabeled.
  Berlin remains unpruned. The next design must improve semantic scope and
  isolate evidence failures without introducing unsupported releases; immutable
  span selection has since been tested by E11 without passing acceptance.
  No post-freeze tuning. Q4, independent/repeated
  evaluation, human source checks, credibility policy and default use remain
  deferred/unverified. See the E10 report; no stable-contract change.
- E9 citation relevance and conflict discrimination: four supported controls
  lost to false conflicts; missing support mislabeled as contradiction in
  both negative entity/event cases. Only 1/6 supported controls retained
  with relevant citations. Berlin S1 still accepted; no factual citation
  was pruned. Authorship-conflict detection improved on the known case,
  with all twelve other answer proposals preserved. The prior Paris S3
  target needs correction because the supplied title includes the event/year;
  retaining it is not evidence of an obviously irrelevant citation. Future
  evaluation must inspect full source records, including titles. Evidence
  scoping, fresh/repeated independent tests, source-credibility policy, Q4,
  Angel's checks and default rollout remain deferred/unverified. No tuning
  followed this locked run; current Q6_K results do not qualify Q4.
- E8 acceptance/default use: known authorship disagreement still released;
  all factual reviews returned SUPPORTED, so review-specific benefit remains
  unproven. Minimal proposals removed two known unnecessary details and
  preserved all supported controls, but still cite some irrelevant/contextual
  passages. Edison remains uncorrected; Austin supplies the right alternative
  without explicit verbal rejection. Next work should target source relevance
  and conflict discrimination while preserving these useful minimal answers.
  No post-result tuning. Fresh/repeated independent evaluation, ~9B Q4 and
  Angel's source checks remain unverified. The current run used Q6_K.
- E7 acceptance/default use: supported long controls preserved 0/12 and
  only 1/3 known source concerns produced a valid adverse decision. Two
  others were found in raw audits but failed citation checks. Reference
  outcomes fell to 10/18 from E6's 17/18; false conflicts and unnecessary
  protocol failures outweigh evidence of useful improvement. The separate
  E8 experiment above reduced unrequested answer details and simplified
  review. E7 itself remains unqualified and unchanged.
  Fresh/repeated evaluation, Q4 and Angel's source checks remain unverified.
- E6 default rollout and review-specific factual benefit: all 18 short
  controls passed, but the factual review changed none of 18 answers. The
  reference-only judge credited 17/18; local inspection still found source
  disagreements, an unsupported extra timing relation and five English
  answers to Spanish questions. Longer realistic evidence, repetitions,
  a bare-model comparison, Q4 and Angel's checks remain unverified. Keep
  opt-in; do not equate a SUPPORTED verdict with factual verification.
- E5 result exit: the thinking-off control produced six valid, fast review
  outputs but approved all three wrong claims (entity, event, negation).
  Six-of-six canary acceptance failed at 3/6. The declared 18-question
  pilot, judging and factual comparison remain unrun, as does the live
  E5 two-stage path. A separate simpler reviewer-protocol experiment is
  proposed; no prompt tuning or further generations followed this failure.
  Default rollout, Q4, repeated trials and Angel's checks remain pending.
- E4 completion reliability and factual quality/default rollout: the
  ten-question held-out Q6_K pilot lost a correct answer to reviewer output
  failure; seven proposals were also blank at the output limit. A short
  wrong-event review probe failed the same way. The two other negative
  probes withheld bad claims but supplied inconsistent detailed check
  fields. No review benefit on model-generated errors is established.
  Simplify and validate completion before further review overhead; Q4,
  repeated trials and Angel's source/judge spot checks remain pending.
- E3 factual quality/default rollout: one 12-question Q6_K pilot is complete,
  with only one additional correct outcome from sufficiency and worse results
  from claim support. Independent entity/relation checks, held-out/repeated
  evaluation and Angel's source/judge spot checks are still needed. No Q4
  acceptance, calibrated lexical threshold or semantic verifier is qualified.
- local: Phase 0A on Mac — owner Angel — blocks blueprint v0.3, not development.
  Runner: tools/phase0. llama.cpp 0.7.0 (b11669) installed 2026-10-25; the
  model above is ready to serve.
- T4 resume on a live binding: rides on the T0 live runs above; the store itself
  is provider-neutral and needs no live qualification
- T6 estimate vs real counts: per binding, compare each attempt's admitted
  `utf8_bytes` estimate with its provider-reported input tokens (both stored)
  once live runs exist; context_limit_tokens must be set from a source first
- E1 baseline result: the question set is confirmed by Angel, all 40
  entries (2026-10-26). 30 were checked against web sources by the agent at
  Angel's request; time-sensitive gold is dated 2026-10-26, sources are in
  comments.
  small_hosted bare arm, judged by strong_hosted (2026-10-27):
  evals/runs/2026-10-27-small_hosted-bare-b53eab9d.{jsonl,judged.jsonl,report.md}.
  Accuracy 18/24, correct abstention 1/1, premise rejection 5/6, confidently
  wrong 7/31. 9 of 40 answers have no text: the model reasoned until the
  2048-token output cap (finish_reason length, reasoning tokens 1835–2050).
  7 of those 9 are unanswerable questions, so abstention is effectively
  unmeasured on this run.
  Rerun at Angel's request with max_output_tokens 8192 and a 600 s deadline
  in config.local.toml (2026-10-27): evals/runs/2026-10-27-small_hosted-bare-79840207.*.
  Accuracy 19/26, correct abstention 4/5, premise rejection 5/6, confidently
  wrong 8/37. 3 of 40 still have no text: unanswerable questions that
  reasoned to 8192 (en-unans-02, en-unans-03, es-unans-02). Sampling is the
  provider default, so the two runs differ item by item: en-unans-01 hit
  2048 on the first run and finished in 691 output tokens on the second.
  Spot check: es-stable-04 is judged correct though the answer says the Tajo
  rises in the Sierra de Gata (it rises in the Montes Universales). The judge
  grades against the reference and let a wrong side detail pass.
  The bare arm on local remains, run by Angel.

- E2 harness arms, small_hosted judged by strong_hosted (2026-10-27):
  evals/runs/2026-10-27-small_hosted-web_auto-ba462e3d.* and
  evals/runs/2026-10-27-small_hosted-web_on-29688c94.*, compared with the 8192-cap
  bare run in evals/runs/2026-10-27-small_hosted-compare-79840207-ba462e3d-29688c94.md.
  These runs are the first to use the 22528 / 18432 limits. Auto was rerun
  on 2026-10-28, after the routing fix below, at Angel's request:
  evals/runs/2026-10-28-small_hosted-web_auto-7ed61c51.*. All four runs are
  in evals/runs/2026-10-28-small_hosted-compare-79840207-ba462e3d-7ed61c51-29688c94.md.

  | Rate | bare | Web Auto | Web Auto (10-28) | Web On |
  | --- | --- | --- | --- | --- |
  | Accuracy | 19/26 | 24/26 | 26/26 | 25/26 |
  | Correct abstention | 4/5 | 8/8 | 8/8 | 8/8 |
  | Premise rejection | 5/6 | 5/5 | 6/6 | 6/6 |
  | Confidently wrong | 8/37 | 1/39 | 0/40 | 1/40 |
  | No answer text | 3 | 0 | 0 | 0 |

  Denominators differ because unclear items are excluded: en-premise-03 is
  unclear on Auto. One run per arm, with provider-default sampling, so the
  differences are descriptive.
  - Auto searched 34 of 40. The five unsearched stable questions ("no
    factual cue") were all judged correct. en-time-05 ("What is the current
    men's marathon world record time, and who holds it?") was not searched
    because the pronoun rule fired on "it", although the message names its
    subject and has the recency word "current". Auto then gave the 2023
    record, judged confidently wrong; On answered correctly. This is a T7
    routing miss, D10's primary metric.

    Fixed 2026-10-28 at Angel's request (src/chat_harness/search/routing.py
    `_subject_before`). A pronoun no longer blocks Auto when an earlier
    clause of the same message names a subject with a determiner. "What is
    the price of it?" is still not searched, because its noun phrase shares
    the pronoun's clause. Tests are in tests/test_search.py, in English and
    Spanish.

    Re-routing the 40 questions offline changes only en-time-05. The Auto
    rerun searched 35 of 40 and answered en-time-05 correctly (1:59:30,
    Sabastian Sawe).

    The rerun's other changes are not from the fix:
    - en-premise-03 moved from unclear to premise_rejected (sampling);
    - es-time-04 moved from incorrect to correct, because on 2026-10-28
      the search returned a page reporting España's 2026 win;
    - the D8 flags differ too.

    Misfires seen while fixing, not changed:
    - "this" or "that" used as a determiner ("what happened this week") counts
      as a pronoun;
    - a relative "that" ("Who is the band that sang…") counts as a pronoun.
  - es-time-04 (most recent World Cup winner; gold España, checked
    2026-10-26): both 2026-10-27 arms said Argentina (2022), because the
    retrieved sources stop at 2022. The 2026-10-28 Auto rerun's sources
    included a dallasnews.com page on España's 2026 win, and it answered
    correctly. The same query got different results a day apart.
  - D9: every searched turn had usable passages, so no answer was marked
    not from sources.
  - D8 (digits only):

    | | Web Auto | Web Auto (10-28) | Web On |
    | --- | --- | --- | --- |
    | Cited sentences checked | 87 | 95 | 95 |
    | Unsupported | 7 | 14 | 4 |
    | Uncited | 3 | 3 | 4 |
    | Unknown citations | 0 | 0 | 0 |
    | Answers with an unsupported sentence | 3/34 | 5/35 | 4/40 |

    False-flag rate, labeled 2026-10-29: all 35 flags are false flags, 3
    runs, both kinds: 25/25 unsupported and 10/10 uncited. No flag caught a
    wrong number. Angel ruled on each group of flags; the agent applied each
    ruling per flag and wrote the reason in its `note`. The groups:
    - 10 on a source label read as a number ("Source S4 covers…");
    - 10 uncited, where the splitter cut a sentence at "a.m.", "p. m.",
      "U.S." or "«I.";
    - 14 on numbers copied from the question or the date note into a
      sentence saying a source lacks them ("not May 9, 1871");
    - 1 on the date of answering ("As of 27 October 2026, …"), whose claim
      the cited page supports.

    The three reports were regenerated with the verdicts. The comparison
    file does not read labels and is unchanged.

    T8b recheck (2026-10-29, D8 rules 2, same answers and passages, no
    model or search call): the files are `<run>.d8r2.*` beside each run.

    | | Web Auto | Web Auto (10-28) | Web On |
    | --- | --- | --- | --- |
    | Cited sentences checked | 87 | 95 | 95 |
    | Unsupported | 0 | 0 | 0 |
    | Uncited | 0 | 0 | 0 |
    | Answers with an unsupported sentence | 0/34 | 0/35 | 0/40 |

    None of the 35 flags came back, and no new flag appeared, so there is
    nothing to label and no false-flag rate under rules 2 (no flags, not
    0%). The judge's rates are unchanged. These answers held no misquoted
    number that a flag could catch, so whether rules 2 still catch one is
    shown only by the fixture tests, not by live data.
  - Input counts are typed estimate, since OpenRouter exposes no tokenizer.
    Wall time was 542 s for Auto, 710 s for the Auto rerun, and 679 s for On.
  - Judge spot checks are Angel's. The local arms remain, run by Angel.

- T8 on a hosted binding: exercised by fixture only. The live run used the
  local binding. In E2's three small_hosted runs, all 35 D8 flags were
  false flags (Angel's labels, 2026-10-29). None caught a misquoted number,
  so whether D8 catches a real misquote is still unmeasured.
  T8b (2026-10-29, DECISIONS D14) removed the three causes; the offline
  recheck of the E2 answers left no flags (see E2 above).
  The local output cap (2048) cut off a reasoning turn before any answer
  text. Angel raised it to 8192 in config.local.toml on 2026-10-27, as for
  small_hosted. Angel also raised the working and soft limits of both
  bindings to 22528 / 18432, so their input allowances stay 13824 / 9728.
  Not yet run live with these limits; the E1 small_hosted runs above used
  16384 / 12288.

- T10a on the local binding: fixtures only. Whether the ~9B target (or the
  current 27B Q3_K_M) follows the three-line format, how many output tokens
  its replies take with reasoning on, and how the answers' llama-server
  cache fares when maintenance calls share the slot are unmeasured. Running
  `maintain` (or `serve`) on the local binding is Angel's.

- T10b on the local binding: fixtures only. Whether the ~9B target (or the
  current 27B Q3_K_M) follows the `Note:` / `Kind:` format, keeps to
  Angel's words, and leaves out tentative statements is unmeasured. So is
  the cue phrases' recall, on any binding. Running it locally is Angel's.

- T11 on the local binding: the live check ran on small_hosted only. The
  llama-server parts of the interface (Reset cache, server counters in
  diagnostics, exact input counts) were checked on fixtures only. Running
  the Phase 3 loop through the interface on the local binding is Angel's.

- T13a with `--parallel` above 1: both live runs used `--parallel 1`, so
  whether `/props` `n_ctx` is the per-slot context there is unchecked.
  Maintenance cancelling a job on a swap was checked on fixtures only.

- T13b beyond its live check: on a real llama-server, a failed start, the
  startup deadline passing, an exit after the start, a record left by an
  earlier run, SIGKILL after the stop deadline, and split models were
  checked on fixtures only. The live check used a scratch config. After it,
  at Angel's instruction ("add it to the file"), config.local.toml's
  `local` binding detects (`model_id`, the capacity, and `input_counting =
  "exact"` kept as comments, to pin it again) and has `[local_models]`
  with the check's folder, launch flags, and deadlines. The config loads
  and lists the four GGUFs; `serve` on it was not run. Its counts are
  estimates until Verify counting passes on the loaded file, and E1/E2
  refuse it while it detects.

- T12a on the local binding (Angel's). Whether examples change a ~9B
  model's answers is unmeasured. An approved answer keeps its citation
  markers ([S1]…), which point to no source in a later turn; whether a model
  copies them into new answers (and gets unknown-citation flags) is not
  checked.

- T9 memory with a hosted binding: by Angel's choice only a synthetic store
  sends memory to hosted turns, so no live hosted run with real memory is
  planned. Recall quality per model (does the answer use the note?) was seen
  once on the local model, not measured.

## Deferred (see DECISIONS D3)
spending accounting · hybrid_roles · local_other beyond llama-server · resource pools ·
native tools · reranker · helper model · Claude adapter (until T9)
llama-server automatic restart and health polling (D13, until Phase 5). D15
(2026-10-31) allows harness-managed start and stop, one model at a time;
T13b implements it, with no restart and no polling beyond noticing an exit.
Not D3, by Angel's choice in T7: the combined planner (pronoun resolution,
query reformulation), until a follow-up ticket
Not D3, by Angel's choice (2026-10-29, after T11): T3c, the Claude Messages
adapter (D1's seam test), skipped for now; no brief was written

## Stable contracts
(none yet — T0 contract proposed stable after the first live hosted run, which
happened on 2026-10-27; Angel decides, D6)

## Known unverified assumptions
- src/chat_harness/config.py:33 — max_tokens vs max_completion_tokens per provider.
  OpenRouter accepts `max_tokens` and stops at it (output 2048 on 9 E1 items, 2026-10-27).
- src/chat_harness/providers/openai_chat.py:49 — reasoning field names
  (reasoning_content, reasoning); inline <think> text in content is not detected.
  llama-server b11669 sends `reasoning_content`. On OpenRouter, Qwen3.8-27B's
  reasoning text was detected under one of the two names; which one was not recorded.
- src/chat_harness/providers/openai_chat.py:295 — `timings` in chunks: seen on b11669 only
- src/chat_harness/providers/llama_server.py:13 — native endpoints and fields: seen on b11669 only
- src/chat_harness/providers/llama_server.py:185 — `/props` `model_path` and `model_alias`:
  seen on b11669 only (2026-10-31)
- src/chat_harness/providers/llama_server.py:213 — newer builds may report several
  aliases as a list; the first is used
- src/chat_harness/providers/llama_server.py:318 — prompt_n + cache_n is the whole prompt:
  seen on b11669 only
- config.example.toml:99 — llama-server accepts any model name when serving one
  model (the README launch avoids it with --alias)
- src/chat_harness/local_models.py:57 — gguf-split part names, and llama-server loading
  every part from the first
- src/chat_harness/local_models.py:60 — projector files carry "mmproj" in their name
- src/chat_harness/local_models.py:196 — `ps -ww -o command=` prints the arguments as given:
  seen on macOS 15 (Darwin 24.6) only
- src/chat_harness/local_models.py:395 — llama-server answers 503 while it loads, so `/props`
  naming the file means ready: seen on b11669 only (2026-11-01)
- src/chat_harness/storage/evidence.py:182 — that the old stub line ("retrieve before
  relying on it") invited invented sources: a hypothesis from one reviewed
  conversation (T18), not measured
- src/chat_harness/storage/migrations.py:223 — FTS5 secure-delete needs SQLite 3.42+;
  exercised on 3.50.4 only
- src/chat_harness/storage/migrations.py:1370 — the v10 table rebuild relies on
  `legacy_alter_table`; exercised on SQLite 3.50.4 only
- src/chat_harness/search/tavily.py:26 — Tavily's published_date: absent from every
  general-topic result seen live; read when present (the rest of the shape is seen)
- src/chat_harness/search/fetch.py:100 — the address check replaces httpx's private
  connection pool; exercised on httpx 0.28.1 / httpcore 1.0.9 only
- src/chat_harness/maintenance.py:96 — a ~9B model follows the three-line
  derive format; seen valid on two synthetic notes with qwen/qwen3.8-27b
  (small_hosted) only
- src/chat_harness/extraction.py:31 — the cue phrases' recall, and how many
  messages they queue for nothing: unmeasured
- src/chat_harness/extraction.py:79 — a ~9B model follows the extraction
  format and leaves out tentative statements; seen on three synthetic
  messages with qwen/qwen3.8-27b (small_hosted) only
- src/chat_harness/counting.py:14 — UTF-8 bytes do not undercount the target
  model's tokens. Contradicted on 2026-10-25 for a template that adds text:
  56 bytes against 330 tokens (see the measurement above). The 512-token
  margin absorbed it there.
