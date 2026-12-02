# Status

One page. Change it only when a row moves; each session's entry goes to
[docs/status-history.md](docs/status-history.md), newest first. The amendment
index at the top of [docs/DECISIONS.md](docs/DECISIONS.md) is part of this
status; [docs/README.md](docs/README.md) separates active documents from frozen
and historical records.

## Default behavior today

- **Chat and managed local runtimes**: `chat` (terminal) and `serve` (loopback
  web UI) run through configured bindings. `[local_models]` manages GGUF files
  on `llama-server`; optional T56 `nari_executable` uses the NariQ fork only
  for GGUFs carrying NariQ/Trellis metadata. `[mlx_models]` manages standard
  MLX folders through `mlx_lm.server`; `[lamq_models]` manages packed
  LookAtMyQuant folders through `lamq serve` (T49/T50). One managed model is
  active at a time. Models offers per-load thinking choices where the runtime
  supports them (T57), Verify counting, Unload, Switch model, and D66's
  confirmation-gated **Stop server** action for a verified user-owned external
  loopback runtime. Load never silently stops an external server.
- **Frozen turn limits and honest counting**: every turn runs under limits
  frozen at admission. A turn makes at most `max_attempts_per_turn` generative
  attempts, retries included. Token counts carry exact-vs-estimate types;
  llama.cpp and supported folder runtimes are exact only for the qualified
  model, build/template, and counting basis. Hosted counts remain estimates
  unless the provider reports usage.
- **Web search**: new conversations use Auto. D10 routes factual cues to
  search; D69 masks standalone `2D`, `3D`, and `4D` so creative dimension
  words alone are not numeric cues. `coverage_trigger = "no_passages"` is the
  default, under coverage rule **r6** since D68: multi-word names are covered
  by their words, dotted acronyms and title abbreviations survive sentence
  splitting, and local fetch timestamps do not count as source facts. T52
  labels stale copies and failed refreshes, T54 scopes mixed-source caveats,
  and T55 separates retrieval from independent verification. When no lookup
  runs after a source-citing answer, the D28 no-lookup note says so.
- **Answer check**: D8 rules **11** (since D68) run without a model call:
  numbers, citations, ranges, links, and unsupported named entities that were
  in nothing sent are flagged. Passing the check is not factual verification.
- **Code preview and workspace**: T51a/D57 static HTML preview is the default
  when `[preview]` is configured. T59/D64 adds explicit opt-in interactive
  preview in a hardened opaque-origin iframe with strict CSP, pre-run egress
  scanning, loopback isolation, exact source-line errors, pause/resume, server
  revocation, and offline SHA-256-verified Three.js r180 plus 75 addons,
  Chart.js 4.4.7, Mermaid 11.4.1, KaTeX 0.16.21, and p5.js 1.11.3. T58 can
  combine answer blocks into a file. T60/D65 iterative workspace editing
  injects the active file as counted input, prefers exact `SEARCH/REPLACE`,
  falls back to full HTML, compacts stale HTML in packed history, and exposes
  the split-pane File tab, expandable View diff, 1-click Undo/Restore,
  Fix in chat, and Retry as full file. D59 exact llama-server Continue is
  unchanged; T63/D69 adds cross-runtime **Continue code** for truncated code
  blocks. T51c New document remains opt-in.
- **Memory, pins, feedback, and maintenance**: memory is per conversation and
  local-only unless the store is synthetic. Correct/Mark good save feedback;
  suggested notes require acceptance; pins can scope instructions. Maintenance
  canonicalizes notes and extracts candidates in the background under its own
  frozen call budgets and cumulative caps.
- **Local library and attachments**: T21 indexes configured local roots for
  local bindings. T27 attaches a file to the next message. T52 bounds PDFs
  (page count, extracted characters, stream and parser work) and requires an
  explicit library rebuild for format changes.
- **Computed answers**: when `[computed] kinds` is enabled, plain arithmetic,
  date math, and recall of what the user said can be answered without a model
  call (T25/T34); Retry can ask the model instead.
- **Settings and defaults**: the Settings tab (T31) changes `[web]`,
  `[context]`, and `[computed]` switches only for the running process. Opt-in
  quality switches remain off unless enabled in config or Settings.
- **Store**: SQLite schema is **v29**. Upgrades make a pre-upgrade copy.
  D27 deletion scrubs message, source, workspace, revision, extraction, and
  maintenance content while preserving write-once accounting. Whole-store
  export writes the SQLite copy and JSONL dump; JSONL import is not built.
- **Evaluation runner**: `python -m chat_harness.evaluation` provides `row`,
  `--record`/`--replay`, `run`, `judge`, `report`, `compare`, `flags`,
  `recheck`, `coverage-report`, `diagnose`, and `pins`.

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

## Pending / Unqualified

- **Model-quality rows pending**: D12 baseline rows remain pending for
  `TwIL-8B-Q8_0-verbose.gguf` and `Qwen3.8-27B-UD-IQ3_XXS.gguf`. Phase 0A on
  Angel's Mac remains pending. Agents do not create these rows.
- **Live T63 check pending**: cross-runtime **Continue code** has fixture and
  API coverage, but the raised MLX 16k/4k local policy still needs Angel's
  live model check.
- **Opt-in quality switches remain off** pending local evaluation rows:
  evidence-quality controls, corroboration, entity check, procedural library
  cue, file-code preservation, unread-page substitution, freshness recheck,
  result-date snippets, pass-over evidence fitting, stepped history, history
  digest, and computed answers. Their fixture behavior exists; fixture success
  is not model quality.
- **T36** (`unread_page = "next_result"`): fixtures only. Stage B Tavily
  Extract fallback is not built.
- **T35** (`file_code = "kept"`): synthetic files only; no real library row.
- **T33** (`library_cue = "procedural"`) and **T21** library quality:
  fixtures/synthetic manuals only; no real library row.
- **T24** answer-name flags: recheck counts exist, but labels and a quality
  decision are pending.
- **T25/T34 computed answers**: fixture-qualified only; no D12 row measures
  them because that set has no such prompts.
- **T51c New document**: local comparison passed bounded English/Spanish
  checks on two GGUFs, but longer and unseen briefs remain unverified and the
  feature is off by default.
- **Not built**: per-model profiles, a model-written history summary, JSONL
  import, spending ceilings, `hybrid_roles`, native tool calling, reranker,
  helper model, multi-slot generation pools, and automatic server restart.
- **Known test-suite issue**: the full strict suite currently reports one
  pre-existing failure in
  `tests/test_mlx_server.py::test_verify_counting_reset_cache_and_maintenance_treat_it_as_a_plain_binding`.
  The test expects maintenance identity to be `None`, while the worktree's
  MLX maintenance change intentionally records the folder identity so model
  switches can be detected. The focused documentation-gate tests are clean;
  resolve the test/implementation mismatch separately.

## Stable contracts

None formally frozen yet; Angel decides (D6).

Weakening core safety or privacy invariants requires asking first, regardless
of contract status: local-only data, memory, and library boundaries; D27
delete scrubbing; preview sandbox and egress isolation; frozen per-turn
attempt ceilings; exact-vs-estimate token labeling.

## Unverified assumptions

Current locations from `rg -n "UNVERIFIED" src/ config.example.toml`, excluding
enum/constant definitions and explanatory references that are not assumption
comments. Read the code comment for the full statement:

- `config.example.toml:99`; `src/chat_harness/config.py:64`.
- `src/chat_harness/computed.py:443`; `src/chat_harness/context.py:469`;
  `src/chat_harness/counting.py:14`.
- `src/chat_harness/preview.py:46`.
- `src/chat_harness/extraction.py:31`, `src/chat_harness/extraction.py:78`; `src/chat_harness/maintenance.py:97`.
- `src/chat_harness/local_models.py:55`, `src/chat_harness/local_models.py:59`, `src/chat_harness/local_models.py:302`, `src/chat_harness/local_models.py:935`.
- `src/chat_harness/providers/llama_server.py:13`, `src/chat_harness/providers/llama_server.py:223`,
  `src/chat_harness/providers/llama_server.py:251`, `src/chat_harness/providers/llama_server.py:399`.
- `src/chat_harness/providers/mlx_counting.py:167`, `src/chat_harness/providers/mlx_counting.py:182`, `src/chat_harness/providers/mlx_counting.py:193`, `src/chat_harness/providers/mlx_counting.py:206`.
- `src/chat_harness/providers/mlx_server.py:141`.
- `src/chat_harness/providers/openai_chat.py:50`, `src/chat_harness/providers/openai_chat.py:312`.
- `src/chat_harness/search/coverage.py:261`, `src/chat_harness/search/coverage.py:323`;
  `src/chat_harness/search/fetch.py:120`, `src/chat_harness/search/fetch.py:351`;
  `src/chat_harness/search/passages.py:243`;
  `src/chat_harness/search/tavily.py:31`.
- `src/chat_harness/storage/evidence.py:206`;
  `src/chat_harness/storage/migrations.py:223`, `src/chat_harness/storage/migrations.py:2561`.
- `src/chat_harness/evaluation/recording.py:78`, `src/chat_harness/evaluation/recording.py:223`;
  `src/chat_harness/evaluation/records.py:60`.
