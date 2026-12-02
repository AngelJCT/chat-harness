# Status

One page. Change it only when a row moves; each session's entry goes to
[docs/status-history.md](docs/status-history.md), newest first (which also
holds this file's text up to 2026-11-09).

## Default behavior today
- **Chat**: `chat` (terminal) and `serve` (loopback page) through a binding
  from the config. In **Runtime → Models**, `[local_models]` loads a GGUF on
  llama-server, `[mlx_models]` loads standard MLX folders, and `[lamq_models]`
  loads packed Inkling folders with the separate `lamq serve` executable (T49).
  The chat picker follows the selected model. The app runs one managed model at a time.
  GGUF preflight now refuses known architecture/NariQ incompatibilities before
  stopping the current model. macOS linked runtimes can be inspected; unavailable
  checks stay explicitly unknown. llama.cpp was updated to b12774 and Inkling
  IQ3_S loaded/chatted successfully before returning to the current Qwen GGUF,
  using a synthetic store only. [Runtime smoke and limits](docs/runtime-compatibility-2026-11-27.md).
  T56 adds opt-in `local_models.nari_executable`: Trellis GGUFs select the
  separate Nari runtime; ordinary GGUFs retain the original executable/flags.
  Qwen3.8 NariQ 3.0bpw loaded and chatted, then the original Qwen GGUF loaded
  and chatted in a synthetic store. Both test-owned runtimes were stopped.
  [Nari implementation and smoke](docs/nari-runtime-2026-11-27.md).
  [T57](docs/tickets/T57.md) adds thinking choices to Models for this load/reload:
  Runtime default starts selected and preserves configured settings. Supported
  runtime controls are offered; explicit GGUF overrides have separate counting
  qualifications. Wide code now scrolls inside its block without widening the answer.
- **Every turn** runs under limits frozen at admission. A turn makes at most
  two generative attempts, retries included. Token counts are labeled exact
  or estimate; they are exact only after Verify counting passes on the
  loaded file. Inkling uses native lamq counting and qualifies each managed load separately (T50).
- **Web**: new conversations use Auto (`[web]`, Tavily). Passages are fitted
  to the evidence allowance. `coverage_trigger = "no_passages"` (D29, the
  default): when a key term of the message is in none of the fitted
  passages, the passages are withheld, the block names the missing term, and
  the answer is marked not from sources. Since 2026-12-01 the rule is r6
  (T62, D68, amending T43/D44's r5): a name of several words is mentioned by a
  passage holding all its words, a sentence's first word is not part of a name,
  an acronym matches with or without its dots (including dotted acronyms and
  title abbreviations across sentences), and `seen_text` excludes local fetch
  timestamps. A retry resends what its turn
  was sent. Stale web copies carry explicit guidance to disclose a failed
  refresh and avoid claiming the cached fact is current (T52). Mixed read
  pages use their admitted aliases to retain the non-failed report and
  scope the caveat to the failed copy (T54). T55 labels page retrieval as
  not independently fact-checked, with a separate failed-refresh label
  beside the old copy; retries keep that request.
- **No-lookup note** (D28): when no web lookup runs and an earlier answer
  cited a stored source, the request says so.
- **Answer check** (D8 rules 11 since 2026-12-01, no model call): numbers, citations, citation
  ranges, and links that were in nothing sent to the model. Passing it is
  not verification. `[web] entity_check` (T24, off) also flags a name in
  a cited sentence that is in nothing sent.
- **Evidence quality** (T23, all off): `[web] query_form`, `selection`
  and `min_passage_words` change the search query, which passages are
  sent and how many.
- **The page while a turn runs** (T17b, T17c): what the turn is doing
  (searching, reading N pages, fitting, thinking with a character count,
  answering) and the seconds since it was sent. Under an answer: how many
  separate sites its passages came from. Chips for offline, the library
  and computed answers. The palette exports a conversation as Markdown.
- **Settings tab** (T31): switches the `[web]`, `[context]` and
  `[computed]` choices for the running process only; the config file is
  not written.
- **Off until switched on** (2026-11-12): `[web] release_model` (T28:
  another conversation can be answered while one searches),
  `[web] pronoun_subject` (T30: "When was it released?" is searched with
  the previous turn's name), `[web] library_cue = "procedural"` (T33,
  2026-11-14: a how-to request reads the library), `[web] file_code =
  "kept"` (T35, 2026-11-14: code in a file keeps its lines), `[web]
  unread_page = "next_result"` (T36, 2026-11-14: a page that cannot be
  read gives its place to the next result), `[web] fresh_pages =
  "recheck"` and `[web] result_dates = "snippets"` (T37, 2026-11-14),
  `[context] evidence_fit = "pass_over"` (T39, 2026-11-14),
  `[context] history_window = "stepped"` and
  `history_digest` (T29: history that keeps the start of the request
  unchanged; a list of left-out messages).
- **Whole-store export**: `python -m chat_harness export --out <folder>`
  writes a copy of the SQLite file and a JSONL dump. No import.
- **Computed answers** (T25, D32, off): with `[computed] kinds`, the
  harness answers plain arithmetic, date math and "what did I say about
  X" itself; no model is called and Retry asks the model. Since
  2026-11-14 (T34, D36) such a turn asks llama-server nothing, so it is
  answered while the server is down, unless the binding detects its model
  and has read none in this run.
- **Independent sources** (D31): every web turn records which sites its
  passages came from. `[web] corroboration` is `off` by default; `check`
  flags a cited number that one site alone carries, `instruct` also asks
  the model to say so and to name disagreements, and `search` also sends
  the query once more, without that site, when everything came from one.
- **Memory**: notes and examples (T9, T12a). Memory goes to a hosted binding
  only from a store created with `--synthetic`.
- **Local library** (D30): off until `[web] local_roots` lists a folder
  and `library index` has run. Then a local binding's turns can cite
  files (.md, .txt, .html, .pdf); a hosted binding never receives them.
  `[web] enabled = false` is offline: no search, no page fetch.
- **A file with a message** (T27, D34): chat's `/attach <path>` or the
  page's "Attach file" sends one `.md`, `.txt`, `.html` or `.pdf` file
  with the next message, to a local binding only. A small file goes
  whole; a larger one is selected against the message. The turn is not
  searched unless the message asks or Web is On, and the coverage
  trigger does not act on it.
- **Store**: SQLite outside the repository, schema v29. An older store is
  copied next to itself before it is upgraded. Delete clears a
  conversation's text from the store; it does not reach copies.
- **Evaluation** (D12 runner): harness arms take chat's path, T18 guards
  included (`source_guards: true` in the header; earlier runs had them
  off). The coverage trigger follows `[web] coverage_trigger`, or the
  `row` command's setting per run; each header records it. A row can
  record its web and later rows can replay it (T42, D43).

## Qualified on
One partial answer-quality result: the 9B, bare against Web Auto with the
trigger off, one run each (2026-11-11 history entry). One full row: the
TwIL-8B on the T38 set (2026-11-15 history entry), and its row on one
recording of that set (2026-11-17 history entry). T53 adds three repeated
T39 comparisons on that recording and controlled T37 freshness answers
on both current GGUFs. T54 fixes the observed T37 mixed-source failure
and passes its repeated synthetic conditions on both models. T55 passes
22 targeted retrieval-versus-verification conditions per model, including
200/304 initial/retry cases; broader prose limitations remain. T39's T53
result still passes on Qwen and fails on TwIL. Shared defaults remain off.
None on the D12 set.

| Model file | Build | What was exercised | Date | Record |
|---|---|---|---|---|
| Qwen3.8-27B-ABLITERATED-Q3_K_M.gguf | b11669 | T0 chat path; T2n native counts exact | 2026-10-25 | measurements/2026-10-25-t2n-qwen3.8-27b-abliterated-q3_k_m.md |
| Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf | b11669-620d2225c | Reliability fixes only (not quality, not counting) | 2026-11-01 | docs/local-smoke-2026-11-01.md |
| Same file | b11669-620d2225c | Bare 18/26, Web Auto (trigger off, D8 rules 5) 25/26 on answerable questions; judged by haiku, one run each | 2026-11-09, judged 2026-11-11 | evals/runs/2026-11-11-local-compare-b555a5e9-863ab710.md |
| TwIL-8B-Q8_0-verbose.gguf | b11669-620d2225c | Full row on the T38 set (30 questions, D8 rules 9): answerable correct bare 0/21, Web Auto trigger off 19/22, trigger `no_passages` 17/22; judged by haiku, one run each | 2026-11-15 | measurements/2026-11-15-row-TwIL-8B-Q8_0-verbose.md |
| TwIL-8B-Q8_0-verbose.gguf | b11669-620d2225c | T40 controlled T37/T39 mechanisms and answers: 14 attempts, one English/Spanish repetition; defaults remain off | 2026-11-15 | [Diagnostic review](docs/t37-t39-results-review-2026-11-15.md) |
| Qwen3.8-27B-UD-IQ3_XXS.gguf | b11669-620d2225c | Same controlled T40 checks: 14 attempts, one English/Spanish repetition; defaults remain off | 2026-11-15 | [Diagnostic review](docs/t37-t39-results-review-2026-11-15.md) |
| TwIL-8B-Q8_0-verbose.gguf | b11669-620d2225c | T52: synthetic PDF answer; T37/T39 rerun; final stale-source caveats and retries; 90 native-count T38 admissions without generation | 2026-11-25 | [T52 review](evals/runs/2026-11-25-t52/review.md) |
| Qwen3.8-27B-UD-IQ3_XXS.gguf | b11669-620d2225c | Same T52 checks; both models' final 12 stale-source answers disclose the failed refresh; defaults remain off | 2026-11-25 | [T52 review](evals/runs/2026-11-25-t52/review.md) |
| TwIL-8B-Q8_0-verbose.gguf | b11669-620d2225c | T53, reasoning off: 444 answers across three repeats; T37 recheck 37/42 fails mixed-source condition; T39 pressure pass_over 71/90 vs stop 73/90 fails improvement condition | 2026-11-26 | [T53 review](evals/runs/2026-11-26-t53/review.md) |
| Qwen3.8-27B-UD-IQ3_XXS.gguf | b11669-620d2225c | T53, reasoning off: 444 answers; T37 recheck 42/42; T39 pressure pass_over 73/90 vs stop 69/90; passes measured gates, shared defaults unchanged | 2026-11-26 | [T53 review](evals/runs/2026-11-26-t53/review.md) |
| TwIL-8B-Q8_0-verbose.gguf | b11669-620d2225c | T54 guidance 6, reasoning off: 42/42 primary; 6/6 mixed and 8/8 initial/retry answers preserve the fetched report and scope failed-copy uncertainty; broader wording limits remain | 2026-11-27 | [T54 review](evals/runs/2026-11-27-t54-v6/review.md) |
| Qwen3.8-27B-UD-IQ3_XXS.gguf | b11669-620d2225c | T54: 41/42 primary (one valid abstention on a correct failed-refresh caveat); same 6/6 mixed and 8/8 retry conditions pass; defaults unchanged | 2026-11-27 | [T54 review](evals/runs/2026-11-27-t54-v6/review.md) |
| TwIL-8B-Q8_0-verbose.gguf | b11669-620d2225c | T55 guidance 10, reasoning off: 40/42 primary, 22/22 targeted mixed conditions in independent review; retrieval distinguished from truth verification; agreement/closing prose limitations remain | 2026-11-27 | [T55 review](evals/runs/2026-11-27-t55-v10/review.md) |
| Qwen3.8-27B-UD-IQ3_XXS.gguf | b11669-620d2225c | T55: 41/42 primary (one Spanish release abstention), 22/22 targeted mixed conditions, including unchanged 304 copies and reopened retries; defaults unchanged | 2026-11-27 | [T55 review](evals/runs/2026-11-27-t55-v10/review.md) |
| TwIL-8B-Q8_0-verbose.gguf | b11669-620d2225c | T41 full matrix: 9 passed/9 skipped, 14 attempts; final coverage revision: 4 passed/4 skipped, 4 attempts; missing-term explanations correct, minor pronoun/grammar issues | 2026-11-15 | [T41 follow-up](docs/t41-followup-review-2026-11-15.md) |
| Qwen3.8-27B-UD-IQ3_XXS.gguf | b11669-620d2225c | Same full/focused T41 checks and attempt counts; final coverage answers stay within the recorded count, missing term and no supplied text | 2026-11-15 | [T41 follow-up](docs/t41-followup-review-2026-11-15.md) |
| TwIL-8B-Q8_0-verbose.gguf | b11669-620d2225c | T38 set, live, the run that made the recording (D43): answerable correct, Web Auto trigger off 20/22; judged by haiku, one run | 2026-11-17 | measurements/2026-11-17-row-TwIL-8B-Q8_0-verbose.md |
| TwIL-8B-Q8_0-verbose.gguf | b11669-620d2225c | T38 set on that recording (identical pages): answerable correct, Web Auto trigger off 20/22, 19/21 and 20/22 in three runs, trigger `no_passages` 19/22; judged by haiku | 2026-11-17 | measurements/2026-11-17-row-TwIL-8B-Q8_0-verbose-2.md |
| OpenRouter claude-haiku-5.5 and qwen3.8-27b (hosted: a convenience, not acceptance) | — | Provider suite 4/4; bare arm and judge | 2026-10-27 | status-history, "Qualified" |

## Pending (code exists, no local row)
- **Repeated model/judge evaluations paused by Angel, 2026-11-27.**
  Everyday reliability is the current focus; the remaining T55 prose
  limitations do not block it. Fixture tests and build checks continue.
  [First reliability fixes](docs/reliability-fixes-2026-11-27.md).
- **T59 Build 1 hardened in-browser interactive preview built and Step 0 verified**
  ([T59](docs/tickets/T59.md), D64, 2026-11-29): supersedes the memory-blocked
  D63 Linux CPU VM spike (`tools/preview_cpu/` preserved as history). When
  `[preview]` is configured, both single kept `html` code blocks and saved
  combined HTML files offer an explicit opt-in **Run interactive** panel beside
  the unchanged scripts-off static preview. Serves active sessions from an
  ephemeral loopback origin (`127.0.0.1:<ephemeral>`) inside an opaque-origin
  `<iframe sandbox="allow-scripts">` with strict CSP, pre-run egress/import
  scanning, SHA-256-verified offline libraries under `src/chat_harness/web/vendor/`
  (Three.js r180 + 75 addons, Chart.js 4.4.7, Mermaid 11.4.1, KaTeX 0.16.21 + 20
  `.woff2` fonts, p5.js 1.11.3), exact source-line error reporting with manual
  Copy and **Fix in chat** pre-fill, inference-aware `rAF` pause during local
  model turns, and server-side revocation on Stop, file edit, archive, delete,
  model load/switch, and shutdown. Passed **7/7** real-Chrome synthetic Step 0
  checks ([record](measurements/2026-11-29-t59-interactive-libs-step0.json)),
  **2,350** strict Python tests, and **421** frontend tests (0 Vite chunk
  warnings after code-splitting). No new dependencies, schema changes, default
  changes, or model dispatches; static preview remains default and broader
  evaluations stay paused.
- **T60 single-file iterative code editing built** ([T60](docs/tickets/T60.md),
  D65, 2026-11-29): schema v28 adds `combined_file_revisions` (immutable
  revision history cleared on delete per D27) and `conversation_workspace`
  (active workspace file per conversation). The first complete closed `html`
  answer block (or a combined/promoted file) becomes the conversation's active
  file, shown as an `Editing: <name> · rev N` composer chip with Open and pause
  (`×`) controls. Follow-up turns inject the current revision under counted
  context admission, apply `SEARCH/REPLACE` patches (including unique
  indentation-tolerant fallback) or full-HTML replacement atomically as `rev N+1`
  with expandable **View diff**, 1-click **Undo/Restore**, **Retry as full file**
  on missed patches, and interactive preview revocation. Prior assistant
  complete/large HTML blocks are compacted in packed requests only while an
  active file is attached; a split-pane `File` tab in the resizable inspector
  shows live revision-keyed interactive preview, code editor, and revision
  history side-by-side with chat; `POST /api/local-models/unload` and Models
  **Unload** / composer **Switch model** allow unloading or switching app-started
  GGUF/MLX/Inkling runtimes in place, and D66 adds explicit confirmation-gated
  **Stop server** (`POST /api/local-models/stop-external`) for a verified
  user-owned external loopback runtime without allowing `Load` to auto-stop
  external processes. Verified with **424** frontend tests and **152** focused
  strict Python tests (on top of the 2,350-test full baseline). No new
  dependencies; broader evaluations remain paused.
- **T63 MLX local limits, dimension-token routing exclusion, and cross-runtime code continuation built**
  ([T63](docs/tickets/T63.md), D69, 2026-12-01): raised Angel's gitignored
  `config.local.toml` `[bindings.mlx]` policy to 16,384 context/working, 12,288
  soft, and 4,096 output tokens (leaving `config.example.toml` unchanged);
  masked standalone `2D`/`3D`/`4D` from D10 Web Auto's generic number cue
  (`search/routing.py`); and added an explicit user-initiated **Continue code**
  action (`POST /api/conversations/{cid}/continue-code`) for truncated code
  blocks across all runtimes (MLX, `llama-server`, `lamq`, hosted) without
  altering D59 Form A Continue or schema v29. Continuation turns skip web
  search, compact prior large/truncated code in packed requests only, send
  bounded exact cutoff context, stitch appended output with overlap
  deduplication and restart-duplication guards, and persist multi-step HTML
  progress in `combined_files` (activating the workspace file once `</html>`
  lands). Verified with **450** frontend tests (0 Vite chunk warnings), **147**
  focused strict Python tests, and **2,423 passed / 1 unrelated pre-existing
  MLX maintenance-identity failure** in the full strict suite. No new
  dependencies or schema changes; broader evaluations remain paused.
- **T15 baseline and T19 Stage B, in one command** (D26, D29):
  `evaluation row --models TwIL-8B-Q8_0-verbose.gguf Qwen3.8-27B-UD-IQ3_XXS.gguf`
  (docs/local-runs-checklist.md step 11). Since 2026-11-14 these two are
  the row models, by Angel's choice, in place of the 9B Q6_K and the 27B
  Q4_K_M; neither has a run record on the D12 set yet (the TwIL-8B has
  a row on the T38 set, 2026-11-15). The file name is matched exactly,
  capitals included. Each row covers bare and Web Auto with the trigger off and then
  `no_passages`, judged. Every quality claim waits on it. Your default chat
  already uses `no_passages`; whether it helps is unmeasured.
- **T18**: a replay of the factuality test on a local model, to see whether
  the note and the unsent-link flag change invented sources.
- **T20** (fragment URLs, table rows kept whole): fixtures only. The first
  row will include it, so its own effect is not measured.
- **Your store**: v15 and v18 (table rebuilds), v16, v17, v19, v20, v21, v22 and v23 have not run on it. The
  next `chat` or `serve` copies the store first and prints where.
- **On your machine**: the T17 layout with real conversations; T16 Archive
  and Delete, and the slot erase on the real llama-server.
- **Local binding, fixtures only**: T10a/T10b format following and recall,
  T11's interface parts, T12a's effect of examples, T13a with `--parallel`
  above 1, T13b failure paths, T6 estimate against reported counts.
- **D8**: whether it catches a real misquote. All 35 hosted flags were false
  (2026-10-29); the rules have changed since.
- **Phase 0A on the Mac** (yours): blocks blueprint v0.3, not development.
- **Page additions of 2026-11-11** (T17b live status, the sites marker,
  settings chips, Markdown export): checked in a browser against a
  fixture model only, not on llama-server or your store.
- **T26 Stage A built 2026-11-17** (D45; `docs/tickets/T26.md`):
  `row --extra-args "<flags>"` adds launch flags for one command and is
  part of what decides reuse; `row --arms baseline` runs the probe, the
  baseline and its repeats only; headers record the launch, items the
  server's timings, and the comparison the median reasoning length.
  The config's launch already has `--reasoning-budget 4096`, so that is
  what the baseline runs measure. **Rows run 2026-11-17 and -18**, three
  per launch on the recording. 8B with `--reasoning off`: 27, 27, 28
  good of 30 against 27, 27, 27, an arm in about 15 minutes instead of
  45; it meets D45's bar. 27B: 27, 27, 27 against 27, 27, 28, an arm in
  about 26 minutes instead of 100 to 120; it misses the bar by one
  confidently wrong answer in one run (3 where the config launch's
  highest is 2), all of it one question, es-notyet-01. **Decided
  2026-11-19 (D46):** both models' rows run with `--extra-args
  "--reasoning off"`; Angel chose it for the 27B knowing the miss. Stage
  B is not built and these rows do not earn it.
- **T44 built 2026-11-19** (D47; `docs/tickets/T44.md`): pinned notes. A
  saved note you pin (`/pin`, or the Memory panel) is sent with every
  turn in its scope, in its own block after the message, within 1,000
  characters per scope; schema v23. With nothing pinned, requests are
  byte-identical to before (checked against the earlier code). Stage B is
  the `evaluation pins` command: exact checks, no judge. Run once on
  each row model, thinking off (2026-11-19, `t44-pins_ffd28400…` 8B,
  `t44-pins_651d4e2c…` 27B): each followed the pin in 16 of 16 answers;
  the same instruction as an ordinary saved note was sent in 0 of 16
  turns on each (retrieval matched nothing), so it was never followed.
  One short pin costs 52 to 59 tokens. Not measured: a pin beside a web
  block, in a long conversation, several pins, more than one repeat.
- **T46 built 2026-11-20** (D50; `docs/tickets/T46.md`): four reading
  fixes that change what a model is sent. A citation range written for
  an earlier turn keeps its turn in history. A `<pre>` after an empty
  table row keeps its lines (`file_code = "kept"` only). A line that
  opens with inline code is no longer read as a code fence by the
  answer check, the page or a local Markdown file. A date question that
  contradicts itself goes to the model, and a recall topic is quoted as
  written (`[computed]` only). **D8 rules are now 10**: a run checked
  under 9 is rechecked before it is compared, and a row begun under 9
  runs its harness steps again when resumed. None of the four cases was
  seen in a stored run. The library index is not rebuilt: a file gives
  its new passages when `library index` is next run. No model was run.
- **T45 built 2026-11-19** (D48; `docs/tickets/T45.md`): `pins
  --replay <recording>`, the same two pins on the recording's 30
  questions with the web block in the request, against a no-pin arm;
  exact checks, no judge, 90 answers a run. The sentence rule now
  removes source markers first; the two finished Stage B runs score the
  same under it. Run once on each row model, thinking off (2026-11-19,
  `t44-pins_8ed5fc21…` and `t44-pins_b486be9f…`). Beside a web block
  the language pin was followed in 29 of 30 answers on each (0 of 30
  with no pin). The length pin: 19 of 30 on the 8B, 30 of 30 on the 27B
  (3 of 30 with no pin on each), by the rule as changed on 2026-11-20
  (D49) and read by eye; on the 8B, 5 add a note after two sentences and
  6 run over. The stored reports say 18 and 26: the rule then took
  initials, "No. 1" and "U.S." for full stops, and glued a sentence that
  starts with a list of markers to the one before. All 244 stored
  answers were recounted from their records, no model. The pin changed
  nothing else in any request. Whether a pinned answer is still right is
  not measured; one repeat each.
- **T43 built 2026-11-17** (D44; `docs/tickets/T43.md`): rule r5 for the
  coverage trigger, in force for chat. Over the 246 stored turns
  (`measurements/2026-11-17-t43-rule-r5-stored-runs.md`, no model call):
  r1 fires on 7 D12 unanswerable turns and 15 T38 turns, r5 on the same 7
  and on none of the 15. T52's 30 native-count admissions per model with
  r5 on the recording withheld no fitted passage; the requests matched
  the trigger-off arm. A generated, judged comparison remains pending.
- **T42 Stage A built 2026-11-17** (D43; `docs/tickets/T42.md`):
  `row --record` saves the baseline arm's search and page responses
  beside its run file; `row --replay <recording>` reruns every harness arm
  on them, with no search and no page fetch. Repeats then show the
  model's own spread, and `selection`, `min_passage_words`,
  `entity_check`, `evidence_fit`, corroboration's `check` and `instruct`
  and the trigger forms are compared on identical pages. Angel made a
  recording of the T38 set on 2026-11-17 (174 responses) and replayed the
  TwIL-8B's row on it: no request was missing. The 27B's row on it was
  stopped at Angel's request during its bare arm and has not run. Found
  there, and since changed by T43's rule r5: both times
  the `no_passages` trigger fired it was on a Spanish question that the
  baseline answered correctly from the same pages (a name longer than the
  pages write it; a name that took in the question word "Cuántos").
  Stage B (no generation) is not built.
- **T47 approved 2026-11-22** (D53; `docs/tickets/T47.md`): MLX models
  through a second local runtime (`mlx_lm.server`): attach and identify,
  counts from the model's own tokenizer, load from the page. An MLX
  model is not an acceptance row. **Step 0 done 2026-11-22:**
  `tools/mlx_probe.py` ran on all three MLX folders against mlx-lm
  0.32.2 (the agent's run, on Angel's instruction); records in
  `measurements/2026-11-22-mlx-probe-*.json`. The server loads all
  three and the documented shape holds. A count from each folder's own
  tokenizer and template matched the server's in 18 of 18 short
  requests. **T47a built and checked live 2026-11-22:** a
  `[bindings.<name>.mlx]` binding attaches to a server you start,
  refuses one that is down or was started with another folder, and
  records the folder, its template's hash and the server's version on
  each turn; counts are byte estimates. Live on
  Ornith-1.5-9B-uncensored-MLX-8bit (the agent's run, on Angel's
  instruction): two turns through the page, the records, and the
  refusal with the server stopped (README, "MLX models"). **T47b built
  and checked live 2026-11-22:** input is counted with the folder's own
  tokenizer and template, and Verify counting works on an MLX binding.
  `tokenizers` and `jinja2` are dependencies now, with the Hub client
  `tokenizers` asks for excluded. Live on all three folders (the
  agent's run, on Angel's instruction; scratch stores): Verify counting
  passed with thinking off and on, eight page turns were counted as the
  server reported them, and a server started with its own template
  flag gave a reported mismatch. **The 27B folder ran out of GPU
  memory** at 5,624 input tokens on a fresh server and at 1,136 after
  ten short requests (default flags; the server then answers 503 until
  restarted). Two wording defects found there were fixed the same day
  (a stale startup note after Verify counting; a dead server described
  as a stopped one), and the same stale note on llama-server bindings
  (detecting, and named in config after a contradiction), all on
  fixtures and stand-ins
  (`docs/tickets/T47.md`, "T47b live check"). A pass is stored per
  store. [T48](docs/tickets/T48.md) adds tokenizer fingerprints, runtime
  identity checks at verification and retry, and conditional cleanup
  for failed attachment uploads. Upgraded MLX stores need a fresh
  Verify counting pass. **T47c built and checked live 2026-11-22.** In a single
  synthetic chat, the Models panel loaded TwIL-8B GGUF, switched to Ornith
  9B MLX, then back to TwIL. Each selected model answered and its attempt
  recorded the corresponding runtime and model.
- **Combine into file built** ([T58](docs/tickets/T58.md), D62).
  Select and order code blocks from kept answers to create one editable
  HTML file. Reopen it under Files; save, download or use the existing
  cleaned static preview. Source retries cannot replace it; stale saves
  refuse. Archive is read-only and conversation deletion clears its files.
  Synthetic lifecycle and Chrome create/edit/reopen/preview/narrow-layout
  checks pass. No model calls, changed defaults or broader evaluation runs.
  Scripts, including Three.js, still do not run inside preview.
- **T51a, T51b and T51c built** ([T51](docs/tickets/T51.md), D56–D60).
  Stored answers can be saved as Markdown, PDF and Word. Code blocks can
  be saved separately. A kept answer cut off at its output cap says so.
  Angel opened the saved PDF and the Word file in Pages.
  The revised preview passed 17 checks in Chrome 158 on 2026-11-24.
  DNS prefetch was unobserved. Angel's config enables Preview with
  [the revised record](measurements/2026-11-24-t51a-step0-chrome-158-2.json).
  The first T51b comparison ran on both row models with reasoning off
  and on their config launches. All 28 counts matched. Form A joined
  cleanly in 12 of 12 continuations. Both config runs used fixed
  prefixes. Form B passed only on the TwIL-8B row launch.
  In the [config-launch follow-up](docs/tickets/T51.md#config-launch-follow-up-2026-11-25),
  Form A continued each model's own visible cutoff through 300.
  The joined text matched the entire requested sequence on both models.
  Continue is off by default. On a qualified app-launched GGUF it can extend
  the latest kept cutoff under both frozen limits. Failed or empty attempts keep
  the prior answer. [Both models passed the browser check on both launches](docs/tickets/T51.md#t51b-implementation-and-browser-results-2026-11-25).
  In a [prose and code check](docs/tickets/T51.md#t51b-follow-up-on-prose-and-code)
  on the row launches, both code joins parsed. TwIL restarted the prose
  after its closing and hit the cap again. Qwen finished but missed the
  requested format. All eight input counts matched.
  The [configuration instructions](docs/tickets/T51.md#configuring-continue)
  show how to opt in for new turns. **New document** is also off by default.
  TwIL and Qwen each passed 4/4 in the latest English/Spanish comparison,
  including repetition and instructional voice checks. No later-step
  repetition, invented authorization check or first-person Spanish appeared
  in the final jobs. All eight completed without retries and reopened intact.
  All 40 final admission counts matched server input. Longer and unseen
  briefs remain unverified.
  [Scored answers and raw attempts](evals/runs/2026-11-25-t51c/section-scope.md)
- **E16 drafted 2026-11-14** (`docs/tickets/E16.md`): a fixed local model
  proposes a diagnostic-context policy, then uses it to improve again,
  compared with the original selector. Synthetic tasks, sealed final
  scoring and a bounded run. Plan only; no implementation or model calls.
  Implementation deferred by Angel, 2026-11-14; improving current app
  capabilities takes priority over E16 and desktop packaging.
- **T41 wording follow-up reviewed 2026-11-15**:
  [No-evidence guidance](docs/tickets/T41.md) distinguishes retrieved
  material excluded by the evidence budget from empty/failed/no-match
  lookups, states that no source text was provided, and limits coverage
  explanations to the missing term. Synthetic lifecycle/counting cases
  now total 18; final strict suite **1289 passed**. The complete live matrix
  passed 9 checks per model; a final relevance clarification then passed
  4 focused checks per model. All eight final coverage answers preserve
  the count/term/no-text facts; TwIL has minor pronoun/grammar awkwardness.
  Non-coverage generations belong to the preceding revision. All answers,
  failures and synthetic stores are preserved and reviewed.
  [Results and limits](docs/t41-followup-review-2026-11-15.md).
  Tavily and T37/T39 defaults unchanged; the
  [T53 repeated evaluation](evals/runs/2026-11-26-t53/review.md) now records
  separate results for both models without promoting shared defaults.
- **T40 local runs reviewed 2026-11-15**: Angel ran `evaluation diagnose`
  on both current models; all checks and 28 attempts completed. The agent
  reviewed all answers and read the synthetic stores: updated facts and
  retry sources are correct. Three TwIL literal misses are Unicode spaces;
  no-evidence baseline answers overstate what the lookup established.
  [Results and readiness](docs/t37-t39-results-review-2026-11-15.md): ready
  for controlled opt-in trials, further validation before changing defaults.
  Tavily and defaults unchanged; no broad factual evaluation row added.
- **T39 built 2026-11-14, off** (D41; `[context] evidence_fit =
  "pass_over"`: a passage that does not fit the evidence allowance is
  passed over and the next is tried, where the default ends the
  selection): T40 passed on both local models, including correct initial
  answers and retries with contiguous source aliases. T52 reran those checks
  and admitted the 30 T38 questions on both models: no passage was passed
  over at the configured budgets, so requests matched stop. T53 generated
  three repeats per policy/model at configured and 512-token pressure
  allowances. At pressure Qwen improves 69/90 to 73/90 good answers and
  passes its measured gate; TwIL falls from 73/90 to 71/90 and fails.
  Configured-budget admissions still match. Two TwIL judge verdicts remain
  unscored after the permitted repair. [Results and limits](evals/runs/2026-11-26-t53/review.md).
  No shared default promotion.
- **T38 built 2026-11-14; candidates await your confirmation** (D40;
  `evals/current/questions-2026-11.toml`): a second question set, for
  current facts and news. 30 entries in five kinds, each with two
  source pages. All 30 are set to confirmed (Angel, 2026-11-14) and the
  12 time-sensitive ones carry `gold_as_of = 2026-11-14`, so the file
  runs. With `--max-gold-age-days 7` it is refused after 2026-11-21
  until those 12 are checked again. The runner gained outcomes by kind,
  "answer text sent" (a lower bound), a gold-age check and
  `row --also-web KEY=VALUE`. One row has run on it: the TwIL-8B,
  2026-11-15 (`measurements/2026-11-15-row-TwIL-8B-Q8_0-verbose.md`),
  without an `--also-web` arm. Its two Web Auto runs differ on 7 of the
  28 questions the trigger did not fire on, so one run per arm does not
  show a difference of a few questions. `row --repeat N` (2026-11-15)
  runs the baseline N times and reports the spread. Repeats on the saved
  recording are recorded on 2026-11-17 and in T53; T53 uses the original
  recording time and gold, not a refreshed current-facts qualification.
- **T37 built 2026-11-14, off** (D39; `[web] fresh_pages = "recheck"`:
  a recency question rechecks its page copies; `[web] result_dates =
  "snippets"`: the search asks for dates and a snippet shows the
  provider's, marked as the provider's): T52 passed controlled real HTTP
  200/304/stale cases and a public-site full refresh. It fixed overlooked
  stale-source labels with explicit guidance; the final 12 English/Spanish
  answers and retries on both models disclose the failed refresh. Two live
  Tavily requests verified the date option's compatibility, not its date
  accuracy. T53 exposed TwIL's mixed-source suppression. T54 now scopes
  guidance by admitted alias and separates source fetch and reference
  clocks from unknown refresh time. Its final three repeats score TwIL
  42/42 and Qwen 41/42 (one valid abstention on a correct failed-refresh
  caveat). Both preserve the fetched report in 6/6 mixed and 8/8 focused
  initial/retry answers, with no invented timestamp; changed facts remain
  18/18, controls 12/12 and uncertain failed-refresh answers 6/6.
  [Final run and retained failures](evals/runs/2026-11-27-t54-v6/review.md).
  T55 then distinguishes retrieval from independent factual verification
  with per-page metadata and concise source notes. Both pass 22/22
  targeted mixed conditions across repeated and 200/304 initial/retry
  answers. Primary scores are TwIL 40/42 and Qwen 41/42; all original
  verdicts are preserved. [T55 report](evals/runs/2026-11-27-t55-v10/review.md).
  These are known synthetic regressions; agreement wording, occasional
  extra closing text and grammar remain limits. Shared defaults stay off;
  Stage B date accuracy, held-out and combined-switch quality remain unqualified.
- **T36 built 2026-11-14, off** (`[web] unread_page = "next_result"`,
  D38: a page that cannot be read gives its place to the next search
  result, once; every run record now lists each page with why it was not
  read): fixtures only; nothing on llama-server or the live provider.
  The next `row` will show the reasons. Stage B (Tavily Extract as a
  fallback reader) is not built.
- **T35 built 2026-11-14, off** (`[web] file_code = "kept"`, D37: a
  fenced block in Markdown and a `<pre>` in local HTML keep their lines,
  for library and attached files; the index is rebuilt by
  `library index` after a change): synthetic files and a fixture model
  only; nothing on llama-server or your library. No row can measure it.
- **T34 built 2026-11-14** (Stage A; D36): fixture llama-server only,
  nothing on your Mac's llama-server. Stage B (a detecting binding that
  never read a model) is not built: it stays refused, and says why.
- **T33 built 2026-11-14, off** (`[web] library_cue = "procedural"`, D35:
  the library is read for a how-to request, with no web query for it):
  fixtures and a synthetic manual only; nothing on llama-server or your
  library. No row can measure it: the D12 questions are not how-to
  questions.
- **T52 built 2026-11-25**: the shared PDF reader refuses over 200 pages
  or 1,000,000 extracted characters, bounds stream/parsing work, and rejects
  incomplete extractions. Library format 3 requires an explicit rebuild;
  saved turn evidence is retained. 15 synthetic PDF regressions pass.
- **T27** (a file with a message): a valid synthetic PDF answer passed on
  both local GGUFs under T52. No personal documents or OCR were exercised.
- **Built 2026-11-12, fixtures only** (T17c, T28, T29, T30, T31, the
  store export): nothing ran on llama-server, live Tavily or your store.
  No row can measure T28, T29 or T30: the D12 questions are single
  messages. The page was checked in a browser against a fixture model.
- **T22** (independent sources): `check`, `instruct` and `search` exist,
  fixtures only; no row has run with any, and the second search has not
  been sent to the live provider. The next `row` reruns the Web Auto
  arms: the 2026-11-09 runs are D8 rules 5.
- **T23** (evidence quality): fixtures only. One `row` per setting,
  against the same model's Web Auto arm. The 40 D12 queries do not change
  under `query_form = "stripped"`, so a row shows only that it does no
  harm there. A model-free check on the recording of 2026-11-17 (history,
  same date): `selection = "anchors"` offers a median of 5 candidates
  where the default offers 12 and drops one question's answer text;
  `min_passage_words` changes 19 to 24 of 30 candidate sets with no
  change in whether the answer text is offered. Neither brings in the
  passage en-revised-02 needed.
- **T24** (names in the answer): 22 flags in 12 of 35 answers of the 9B
  Web Auto run, by recheck; none labeled. Turning it on waits on your
  labels (`evaluation flags`). The two `.d8r7` files in `evals/runs/` hold
  the rule's first form (29 flags).
- **T25** (computed answers): fixtures only. The D12 set has no such
  message, so no row measures it.
- **Not built**: per-model profiles (plan step 5) wait on rows and on
  thinking control, which changes token counting and needs a live check;
  a model-written history summary (T29 sends a list of your own earlier
  messages instead); an import of the JSONL export (the store's
  write-once and delete rules refuse replayed rows).
- **T21** (local library): fixtures only. Nothing is in `library/` yet,
  no real file has been indexed, and no `library` arm has run.

## Stable contracts
None yet. The T0 contract may be proposed stable now that the first live
hosted run has happened; Angel decides (D6).

## Unverified assumptions
From `rg -n "UNVERIFIED" src/ config.example.toml`; the comment in the code is
the full statement.
- config.example.toml:99: llama-server serving one model accepts any model name.
- config.py:35: `max_tokens` against `max_completion_tokens`, per provider.
- search/coverage.py:261: how the reason names a name that opens its
  sentence (without its first word).
- search/coverage.py:315: which name runs count as opening a sentence
  (not one that also occurs mid-sentence; a one-word run does).
- context.py:421: a prompt's token count never decreases as messages are
  added (the stepped window and the digest rest on it too).
- search/passages.py:243: which second-level labels make a site's name
  three labels long (bbc.co.uk); not the public-suffix list.
- counting.py:14: the UTF-8 byte estimate is never below the token count.
- computed.py:411: folding a text character by character gives the whole
  text's folding (the recall topic, T46); where it does not, the topic
  is quoted in its folded form.
- extraction.py:31: recall of the suggested-note cue phrases.
- extraction.py:78, maintenance.py:97: a ~9B model follows the note formats.
- local_models.py:57, :60: gguf-split part names; "mmproj" in projector names.
- local_models.py:196: `ps -ww -o command=` output (macOS 15 only).
- local_models.py:399: `/props` naming the file means the model is loaded.
- providers/openai_chat.py:50: reasoning field names.
- providers/openai_chat.py:297, providers/llama_server.py:13, :196, :224,
  :368: llama-server fields and counts, seen on b11669 only.
- search/fetch.py:109: httpx's private pool attribute (httpx 0.28.1).
- search/fetch.py:274: which httpx exception a real failure raises (DNS,
  TLS, a reset); seen on fixture transports only.
- evaluation/records.py:60: llama-server sends both time fields of
  `timings` in a streamed chat completion without being asked. Seen on
  b11669 only (270 items, both row models, 2026-11-17 and -18).
- evaluation/recording.py:76: a deadline is the only cancel inside a
  finished arm's requests.
- evaluation/recording.py:178: a recorded encoded body decodes to the same
  bytes on replay (gzip on fixtures only; nothing recorded live).
- search/tavily.py:26: Tavily's `published_date`.
- search/tavily.py:29: that date's format, and `include_published_date`
  on the live provider.
- search/tavily.py:31: `exclude_domains` covering a domain's subdomains; not
  yet sent to the live provider.
- storage/evidence.py:201: the old stub line invited invented sources.
- storage/migrations.py:223: FTS5 secure-delete needs SQLite 3.42 or later.
- storage/migrations.py:2176: the legacy rename in table rebuilds (SQLite
  3.50.4 only).
