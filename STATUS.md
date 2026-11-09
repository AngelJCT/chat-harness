# Status

One page. Change it only when a row moves; each session's entry goes to
[docs/status-history.md](docs/status-history.md), newest first (which also
holds this file's text up to 2026-11-09).

## Default behavior today
- **Chat**: `chat` (terminal) and `serve` (loopback page) through a binding
  from the config. The local binding is llama-server: `detect = true` reads
  the loaded model from `/props`; `[local_models]` loads a GGUF you pick, one
  at a time.
- **Every turn** runs under limits frozen at admission. A turn makes at most
  two generative attempts, retries included. Token counts are labeled exact
  or estimate; they are exact only after Verify counting passes on the
  loaded file.
- **Web**: new conversations use Auto (`[web]`, Tavily). Passages are fitted
  to the evidence allowance. `coverage_trigger = "no_passages"` (D29, the
  default): when a key term of the message is in none of the fitted
  passages, the passages are withheld, the block names the missing term, and
  the answer is marked not from sources.
- **No-lookup note** (D28): when no web lookup runs and an earlier answer
  cited a stored source, the request says so.
- **Answer check** (D8 rules 5, no model call): numbers, citations, citation
  ranges, and links that were in nothing sent to the model. Passing it is
  not verification.
- **Memory**: notes and examples (T9, T12a). Memory goes to a hosted binding
  only from a store created with `--synthetic`.
- **Store**: SQLite outside the repository, schema v18. An older store is
  copied next to itself before it is upgraded. Delete clears a
  conversation's text from the store; it does not reach copies.
- **Evaluation** (D12 runner): harness arms take chat's path, T18 guards
  included (`source_guards: true` in the header; earlier runs had them
  off). The coverage trigger follows `[web] coverage_trigger`, or the
  `row` command's setting per run; each header records it.

## Qualified on
No answer-quality result exists yet on any local model.

| Model file | Build | What was exercised | Date | Record |
|---|---|---|---|---|
| Qwen3.8-27B-ABLITERATED-Q3_K_M.gguf | b11669 | T0 chat path; T2n native counts exact | 2026-10-25 | measurements/2026-10-25-t2n-qwen3.8-27b-abliterated-q3_k_m.md |
| Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf | b11669-620d2225c | Reliability fixes only (not quality, not counting) | 2026-11-01 | docs/local-smoke-2026-11-01.md |
| OpenRouter claude-haiku-5.5 and qwen3.8-27b (hosted: a convenience, not acceptance) | — | Provider suite 4/4; bare arm and judge | 2026-10-27 | status-history, "Qualified" |

## Pending (code exists, no local row)
- **T15 baseline and T19 Stage B, in one command** (D26, D29):
  `evaluation row --models <9B Q6_K> <27B Q4_K_M>` (docs/local-runs-checklist.md
  step 11). Each row covers bare and Web Auto with the trigger off and then
  `no_passages`, judged. Every quality claim waits on it. Your default chat
  already uses `no_passages`; whether it helps is unmeasured.
- **T18**: a replay of the factuality test on a local model, to see whether
  the note and the unsent-link flag change invented sources.
- **T20** (fragment URLs, table rows kept whole): fixtures only. The first
  row will include it, so its own effect is not measured.
- **Your store**: v15 and v18 (table rebuilds), v16 and v17 have not run on it. The
  next `chat` or `serve` copies the store first and prints where.
- **On your machine**: the T17 layout with real conversations; T16 Archive
  and Delete, and the slot erase on the real llama-server.
- **Local binding, fixtures only**: T10a/T10b format following and recall,
  T11's interface parts, T12a's effect of examples, T13a with `--parallel`
  above 1, T13b failure paths, T6 estimate against reported counts.
- **D8**: whether it catches a real misquote. All 35 hosted flags were false
  (2026-10-29); the rules have changed since.
- **Phase 0A on the Mac** (yours): blocks blueprint v0.3, not development.
- **Drafted, no brief**: T17b (live generation status).

## Stable contracts
None yet. The T0 contract may be proposed stable now that the first live
hosted run has happened; Angel decides (D6).

## Unverified assumptions
From `rg -n "UNVERIFIED" src/ config.example.toml`; the comment in the code is
the full statement.
- config.example.toml:99: llama-server serving one model accepts any model name.
- config.py:35: `max_tokens` against `max_completion_tokens`, per provider.
- context.py:293: a prompt's token count never decreases as messages are added.
- counting.py:14: the UTF-8 byte estimate is never below the token count.
- extraction.py:31: recall of the suggested-note cue phrases.
- extraction.py:79, maintenance.py:96: a ~9B model follows the note formats.
- local_models.py:57, :60: gguf-split part names; "mmproj" in projector names.
- local_models.py:196: `ps -ww -o command=` output (macOS 15 only).
- local_models.py:395: `/props` naming the file means the model is loaded.
- providers/openai_chat.py:49: reasoning field names.
- providers/openai_chat.py:295, providers/llama_server.py:13, :193, :221,
  :365: llama-server fields and counts, seen on b11669 only.
- search/fetch.py:101: httpx's private pool attribute (httpx 0.28.1).
- search/tavily.py:26: Tavily's `published_date`.
- storage/evidence.py:184: the old stub line invited invented sources.
- storage/migrations.py:223: FTS5 secure-delete needs SQLite 3.42 or later.
- storage/migrations.py:1948: the legacy rename in table rebuilds (SQLite
  3.50.4 only).
