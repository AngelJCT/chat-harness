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
- **Answer check** (D8 rules 7, no model call): numbers, citations, citation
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
  the previous turn's name), `[context] history_window = "stepped"` and
  `history_digest` (T29: history that keeps the start of the request
  unchanged; a list of left-out messages).
- **Whole-store export**: `python -m chat_harness export --out <folder>`
  writes a copy of the SQLite file and a JSONL dump. No import.
- **Computed answers** (T25, D32, off): with `[computed] kinds`, the
  harness answers plain arithmetic, date math and "what did I say about
  X" itself; no model is called and Retry asks the model.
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
- **Store**: SQLite outside the repository, schema v21. An older store is
  copied next to itself before it is upgraded. Delete clears a
  conversation's text from the store; it does not reach copies.
- **Evaluation** (D12 runner): harness arms take chat's path, T18 guards
  included (`source_guards: true` in the header; earlier runs had them
  off). The coverage trigger follows `[web] coverage_trigger`, or the
  `row` command's setting per run; each header records it.

## Qualified on
One partial answer-quality result: the 9B, bare against Web Auto with the
trigger off, one run each (2026-11-11 history entry). No full row yet.

| Model file | Build | What was exercised | Date | Record |
|---|---|---|---|---|
| Qwen3.8-27B-ABLITERATED-Q3_K_M.gguf | b11669 | T0 chat path; T2n native counts exact | 2026-10-25 | measurements/2026-10-25-t2n-qwen3.8-27b-abliterated-q3_k_m.md |
| Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf | b11669-620d2225c | Reliability fixes only (not quality, not counting) | 2026-11-01 | docs/local-smoke-2026-11-01.md |
| Same file | b11669-620d2225c | Bare 18/26, Web Auto (trigger off, D8 rules 5) 25/26 on answerable questions; judged by haiku, one run each | 2026-11-09, judged 2026-11-11 | evals/runs/2026-11-11-local-compare-b555a5e9-863ab710.md |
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
- **Your store**: v15 and v18 (table rebuilds), v16, v17, v19, v20 and v21 have not run on it. The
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
- **Drafted, waits on your decision**: T26 (thinking on or off, measured
  per model; `docs/tickets/T26.md`). Nothing built.
- **T27** (a file with a message): fixtures and synthetic files only; no
  real PDF, nothing on llama-server.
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
  harm there.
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
- context.py:393: a prompt's token count never decreases as messages are
  added (the stepped window and the digest rest on it too).
- search/passages.py:193: which second-level labels make a site's name
  three labels long (bbc.co.uk); not the public-suffix list.
- counting.py:14: the UTF-8 byte estimate is never below the token count.
- extraction.py:31: recall of the suggested-note cue phrases.
- extraction.py:79, maintenance.py:96: a ~9B model follows the note formats.
- local_models.py:57, :60: gguf-split part names; "mmproj" in projector names.
- local_models.py:196: `ps -ww -o command=` output (macOS 15 only).
- local_models.py:395: `/props` naming the file means the model is loaded.
- providers/openai_chat.py:50: reasoning field names.
- providers/openai_chat.py:297, providers/llama_server.py:13, :196, :224,
  :368: llama-server fields and counts, seen on b11669 only.
- search/fetch.py:101: httpx's private pool attribute (httpx 0.28.1).
- search/tavily.py:26: Tavily's `published_date`.
- search/tavily.py:28: `exclude_domains` covering a domain's subdomains; not
  yet sent to the live provider.
- storage/evidence.py:192: the old stub line invited invented sources.
- storage/migrations.py:223: FTS5 secure-delete needs SQLite 3.42 or later.
- storage/migrations.py:2158: the legacy rename in table rebuilds (SQLite
  3.50.4 only).
