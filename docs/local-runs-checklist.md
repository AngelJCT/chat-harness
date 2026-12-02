> **EARLY-PHASE CHECKLIST.** Written for Oct-Nov 2026 runs before llama.cpp b12774, MLX, `lamq`, NariQ, and T59-T63. See `README.md` and `STATUS.md` for current runtimes, commands, and qualification state.

# Local-binding runs: checklist

Angel's runs on the Mac, in order. Each step says why it comes where it does.
Results go in `measurements/` (Phase 0A) or `evals/runs/` (E1, E2). Send the
rest to the agent, which updates STATUS.md. Written 2026-10-30, from STATUS.md
"Pending qualification".

Run times on the local binding are unmeasured. The only recorded local figure
is 208.98 s for the step 2 pytest run on 2026-10-25.

## 0. Before anything

- [ ] **Decide the model.** Under D26 (2026-11-06) the acceptance target is
  the local models you qualify, across their sizes and quantizations; see
  step 11 for the two-model baseline. You kept
  `Qwen3.8-27B-ABLITERATED-Q3_K_M` for the 2026-10-27 steps.
  Every step below is tied to one model file and one llama.cpp build;
  changing either later means doing them again. If you switch:
  - set `model_id`, `--alias`, and `context_limit_tokens` (with its source)
    for the new file;
  - set `input_counting = "estimate"` until step 2 passes.
- [ ] **Check the build.** Run `llama-server --version`. Exact counting is
  qualified on b11669 only, and Homebrew may have upgraded it. If the build
  changed, step 2 is required.
- [ ] **Start llama-server** with the README command. Use the same flags for
  every step.

```bash
mkdir -p ~/.cache/chat-harness/slots
```

```bash
llama-server -m /path/to/model.gguf --alias qwen3.8-27b-abliterated-q3_k_m --host 127.0.0.1 --port 8080 --parallel 1 --ctx-size 32768 --cache-type-k f16 --cache-type-v f16 --cache-ram 0 --slot-save-path ~/.cache/chat-harness/slots --no-mmproj --no-webui
```

- [ ] **Load the keys.** E1 and E2 need OpenRouter for the judge, and E2 also
  needs Tavily.

```bash
set -a; . ./.env; set +a
```

- [ ] **Use a separate database** for steps 5–8 (for example
  `~/chat-harness-qualify.db`), so test notes stay out of your real memory.
  Do not mark it `--synthetic`: that would let its notes go to hosted
  bindings.
- [ ] **Quit other heavy apps.** Phase 0A asks you to record memory pressure
  and swap yourself. Keep Activity Monitor open during every step.

## 1. Phase 0A: is the model usable on this Mac?

First, because the rest is moot if the model is too slow or swaps. It also
blocks blueprint v0.3.

- [ ] In `tools/phase0`, copy `config.example.json` to `config.local.json`
  and `manifest.example.json` to `manifest.local.json`. Fill in what you
  know, and leave unknowns `null`.
- [ ] Inspect first, and tune `--prefix-repetitions` toward about 8K or 12K
  serialized input (tools/phase0/README.md, "Inspect without generating").

```bash
python3 bench.py inspect --config config.local.json --manifest manifest.local.json --sequence interleaved --output runs/inspect-01
```

- [ ] Run the three sequences. Restart llama-server before each one, or use
  `--reset-label not_verified`.

```bash
python3 bench.py run --config config.local.json --manifest manifest.local.json --sequence chat --reset-label operator_restarted --output runs/chat-01
```

```bash
python3 bench.py run --config config.local.json --manifest manifest.local.json --sequence interleaved --reset-label operator_restarted --output runs/interleaved-01
```

```bash
python3 bench.py run --config config.local.json --manifest manifest.local.json --sequence tail_edit --reset-label operator_restarted --output runs/tail-edit-01
```

- [ ] Record memory pressure and swap for each run.
- [ ] Write `measurements/<date>-phase0-<model>.md`, with the raw JSONL
  beside it. The header needs the model file hash, quantization, runtime
  version, and fixture revision.
- [ ] **Gate:** usable within the configured budgets, responsiveness you
  accept, and no counting or cache surprise. If it fails, lower the working
  budget or choose another model, and start again at step 0.

## 2. Counting and the chat path (T2n, T0)

Required if the model or build changed in step 0. Otherwise optional: it
rechecks the 2026-10-25 result.

```bash
uv run pytest tests/test_llama_compat.py tests/test_provider_compat.py --binding=local
```

- [ ] All pass. On a new model, record the result in `measurements/` and set
  `input_counting = "exact"` citing it.
- [ ] Look at `/apply-template` output for hidden template text. The current
  GGUF inserts a persona and "Reasoning effort is set to xhigh".

## 3. E1: the bare model

Before the harness arms, so they have a baseline from the same model.

- [ ] Check the time-sensitive gold answers first: they are dated
  2026-10-26.

```bash
uv run python -m chat_harness.evaluation run --binding local --arm bare
```

```bash
uv run python -m chat_harness.evaluation judge evals/runs/<run>.jsonl --judge-binding strong_hosted
```

```bash
uv run python -m chat_harness.evaluation report evals/runs/<run>.judged.jsonl
```

- [ ] Note any answer with no text (the model reasoned until the 8192 cap).
  small_hosted had 3 on its first 8192-cap run.
- [ ] Spot-check the judge, as for small_hosted.

## 4. E2: Web Auto and Web On

These also cover two other pending items: T8 live with the 22528 / 18432
limits, and D8 rules 3 (D14, D16) on fresh answers.

```bash
uv run python -m chat_harness.evaluation run --binding local --arm web_auto
```

```bash
uv run python -m chat_harness.evaluation run --binding local --arm web_on
```

- [ ] Judge and report each run as in step 3.
- [ ] Compare the three runs:

```bash
uv run python -m chat_harness.evaluation compare evals/runs/<bare>.judged.jsonl evals/runs/<web_auto>.judged.jsonl evals/runs/<web_on>.judged.jsonl
```

- [ ] If any D8 flag appears, write the labels file and set each `verdict`.
  This is the first chance to see whether D8 catches a real misquote.

```bash
uv run python -m chat_harness.evaluation flags evals/runs/<run>.jsonl
```

## 5. Memory and the interface (T9, T11)

After the evaluations, because those run without memory. This checks the
memory loop and the llama-server parts of the interface, which were seen on
fixtures only.

```bash
uv run python -m chat_harness serve --db ~/chat-harness-qualify.db
```

- [ ] In the page, pick `local`, and save a note in General. Ask something
  that shares a word with it. The summary line names the note it sent.
- [ ] Stop and restart `serve`. Ask again: the note is still recalled.
- [ ] Edit the note. The next turn sends the new revision.
- [ ] Diagnostics: the input count reads `(…, exact)`, and the server
  counters are filled (they were "not recorded" on hosted).
- [ ] Reset cache reports the slot erased. On hosted checks this always said
  "could not connect".
- [ ] Forget the note. The lines say the slot was erased, and the next turn
  sends no note.

## 6. Maintenance (T10a)

Needs a config change. `config.local.toml` has no `[maintenance]` section.

- [ ] Copy `[maintenance]` from `config.example.toml`, with
  `binding = "local"`. Its `max_output_tokens = 512` counts reasoning tokens.
  With this template's "xhigh" reasoning, expect replies cut at the cap. If
  that happens, raising the cap is your policy choice.
- [ ] Live test:

```bash
uv run pytest tests/test_maintenance.py --binding=local -k derive_pass
```

- [ ] In the page (serve restarted), save a Spanish note with no aliases.
  Press Run now. The note gains "English (machine translation)" and "Aliases
  (machine-made)".
- [ ] Undo maintenance restores the earlier revision.
- [ ] Send a chat message while a maintenance call runs. The answer waits for
  that call, not for the whole job.

## 7. Suggested notes (T10b)

- [ ] Copy `[maintenance.extraction]` from `config.example.toml`.
- [ ] Live test:

```bash
uv run pytest tests/test_extraction.py --binding=local -k extraction_pass
```

- [ ] In the page, send a few cue messages: one firm ("From now on, answer in
  Spanish"), one tentative ("maybe I'll switch to tea"), and one in Spanish.
  Run now, then open Suggested notes. Record whether each suggestion keeps
  your words, has the right kind, and leaves out the tentative one.

## 8. Feedback and examples (T12a)

Last, because it builds on everything above. Needs a config change: the
`local` binding has no example allowance, so it sends no examples.

- [ ] Add `exemplar_limit_tokens` under `[bindings.local.execution]`. It is a
  policy value, at most `memory_limit_tokens` (1024). The hosted check used
  512 in UTF-8 bytes; local counts exact tokens, so the same value leaves
  more room.
- [ ] Live test:

```bash
uv run pytest tests/test_exemplars.py --binding=local -k exemplars_completes
```

- [ ] The six steps from the T12a brief:
  1. Correct an answer as an example with a short phrase.
  2. A new conversation with the phrase sends it ("examples sent: …"; in
     Diagnostics, "(example)").
  3. Correct an answer as a note; a later question recalls it.
  4. Mark good on a flagged answer is refused, if one appears.
  5. Forget the example; the next matching question sends none.
  6. With memory off, neither action is shown.
- [ ] **Open question from T12a.** Mark good on a web-cited answer (with
  [S1]…). Then ask a matching question with web off. Does the new answer copy
  the [S1] markers, and get unknown-citation flags?
- [ ] One sample per case is not evidence that examples help. Record the
  answers as given.

## 9. Any local model (T13a)

Done by the agent on 2026-10-31, at your instruction (results in
STATUS.md). Repeat it only for another build or model pair.

Needs two GGUFs, A and B, ideally with different contexts. Use a scratch
config whose local binding sets `detect = true` under
`[bindings.local.model]` (see config.example.toml).
- [ ] Serve A. In the page, the picker names A's file and counts say
  estimate (not verified). Send one turn; diagnostics names A.
- [ ] Press Verify counting (or run
  `uv run python -m chat_harness verify-counting --binding local`). Record
  each probe's numbers and the outcome as given.
- [ ] Stop llama-server and start it with B. Send a turn. It should show
  "llama-server now serves B (was A)" before the answer, and counts should
  say estimate.
- [ ] If B's context is smaller than the profile's working limit, the
  picker shows "cut from". If A and B have the same context, note it.
- [ ] If detection fails, send the error text: it means b11669's `/props`
  lacks `model_path`, which no recorded reply has shown yet.

## 10. Load a model you pick (T13b)

Done by the agent on 2026-11-01, at your instruction (results in
STATUS.md), on a scratch config. Repeat it only for another build.
config.local.toml has `[local_models]` since 2026-11-01.

Needs two GGUFs in a folder you list, and `[local_models]` in
`config.local.toml` (copy it from `config.example.toml`). Its binding needs
`detect = true`, as in step 9. Stop any llama-server you started yourself
first.

- [ ] Run `serve`. The Models panel lists both files with their sizes.
- [ ] Load A. The picker shows A, and a chat turn works.
- [ ] Send a long message, and press Load B while the answer streams: it is
  refused. Load B when idle: A's server stops, B's starts, and the next turn
  runs on B, with the change notice.
- [ ] Stop `serve`, start llama-server yourself on the port, start `serve`
  again, and press Load: it is refused ("stop it yourself first").
- [ ] Stop your llama-server, Load A, then stop `serve` with Ctrl-C: A's
  server stops too (`pgrep -fl llama-server` shows nothing).
- [ ] If a load fails, send its message and log lines. Do not record load
  times or memory use here: those belong in `measurements/` (D5).

## 11. The two-model baseline (T15, D26)

Written 2026-11-06. The first table for "works with any model size and
functions efficiently": bare versus Web Auto on the 40 confirmed D12
questions, per model, plus the packing probe. Required rows, since
2026-11-14 (Angel): `TwIL-8B-Q8_0-verbose.gguf` and
`Qwen3.8-27B-UD-IQ3_XXS.gguf`, in place of the ~9B Q6_K and the 27B Q4_K_M
this was written for. Optional: a Web On arm. One model at a time; the runner stops an arm if the served model changes.

The `local` binding detects its model (T13a), so no config change per model:
load it, and the run records what llama-server reports. Keep the same llama.cpp
build for every row; the header records it.

- [ ] Keys loaded (`set -a; . ./.env; set +a`): Tavily for Web Auto, OpenRouter
  for the judge. Activity Monitor open; note memory pressure if it changes.
- [ ] **Load the model** (Models panel in `serve`, or a manual launch with
  `--alias` and the README flags). Confirm the file in the picker or on
  `/props`.
- [ ] **Trigger off for the baseline rows.** Since T19 Stage B, the `[web]`
  setting `coverage_trigger` defaults to `no_passages`. The T15 rows are the
  baseline Stage B is compared with, so set `coverage_trigger = "off"` in
  `config.local.toml` for this step; step 12 turns it on. The run header
  records the value under `web`; check it before judging. Before a long
  run, `run ... --dry-run` prints the model it reads from `/props` and the
  trigger setting, and stops without writing or sending anything.

**One command instead (plan 2026-11-08, step 2):** `row` runs this whole
step and step 12's `no_passages` run for each model, judges them, and
writes the reports and `measurements/<date>-row-<model>.md`. It sets the
trigger per run itself, so leave `coverage_trigger` as it is. Stop any
llama-server you started by hand first (the row starts its own and stops
it after):

```bash
uv run python -m chat_harness.evaluation row --models TwIL-8B-Q8_0-verbose.gguf Qwen3.8-27B-UD-IQ3_XXS.gguf
```

Then fill each row file's Spot checks section and commit the files. The
manual steps below do the same thing one command at a time.

Per model, in this order (the probe first: it generates nothing and shows the
counting path works):

```bash
uv run python -m chat_harness.evaluation probe --binding local
```

```bash
uv run python -m chat_harness.evaluation run --binding local --arm bare
```

```bash
uv run python -m chat_harness.evaluation run --binding local --arm web_auto
```

```bash
uv run python -m chat_harness.evaluation judge evals/runs/<bare>.jsonl --judge-binding strong_hosted
uv run python -m chat_harness.evaluation judge evals/runs/<web_auto>.jsonl --judge-binding strong_hosted
```

```bash
uv run python -m chat_harness.evaluation probe-report evals/runs/<probe>.jsonl
uv run python -m chat_harness.evaluation compare evals/runs/<bare>.judged.jsonl evals/runs/<web_auto>.judged.jsonl
```

- [ ] The run header's `model.file` names the file you loaded, and every item's
  `model.file` is the same. A `stopped` record means the server changed model
  mid-run: load it again and rerun that arm.
- [ ] `probe-report`: `count_calls` stays within ⌈log₂(N+1)⌉+1 at every N,
  and the monotonicity check says **agree**. If it says DISAGREE, send both
  numbers; it is a result about this tokenizer, not a failure.
- [ ] Read `count_http_requests` and `tokenizer_cache_hits` separately from
  `count_calls`. Preflight traffic is outside the probe rows. Preflight and
  earlier passes can populate the cache, and a hit still renders the prompt
  through `/apply-template`. These are client-side request attempts, including
  failed requests.
- [ ] Then the next model: load it, and repeat from the probe.
- [ ] **Across models:** one compare with all four judged runs (two models ×
  two arms). Columns stay per (model file, arm); nothing is averaged.

```bash
uv run python -m chat_harness.evaluation compare evals/runs/<9b-bare>.judged.jsonl evals/runs/<9b-web_auto>.judged.jsonl evals/runs/<27b-bare>.judged.jsonl evals/runs/<27b-web_auto>.judged.jsonl --out evals/runs/<date>-t15-compare.md
```

- [ ] Spot checks (D12): read every item where the two arms disagree, plus five
  agreements at random, and note where you differ from the judge.
- [ ] Write `measurements/<date>-t15-baseline.md` from the compare and probe
  reports, per model: the four D12 rates for both arms, `Dispatches per turn
  (max)` (expected 1), `Searched, then refused` (expected 0), the median
  `admission_s` / `counting_s` / `first_visible_text_s` / `generation_s`,
  counting traffic and cache hits, and the probe table with the monotonicity
  line. Time to first visible text starts at dispatch and ends at the first
  answer text delta, excluding separate reasoning. Numbers as the reports
  give them.
- [ ] Commit `evals/runs/*.jsonl`, `*.judged.jsonl`, the reports, and the
  measurements file. Databases and flag reviews stay ignored.
- [ ] If a model's slot context cannot hold 80 exchanges (the probe stops
  early or refuses), say so; do not change the sizes to make it pass.

## 12. D9 trigger 2 on the same rows (T19 Stage B, D29)

Written 2026-11-08. One variable against step 11's Web Auto rows: the
coverage trigger. Same model files, same questions, same sampling, same
llama.cpp build. One form per run.

- [ ] Before anything: `coverage-report` on each step-11 Web Auto run (the
  local-row gate the brief proposed; D29 opened Stage B without it, so this
  is the first local look at what the rule fires on):

```bash
uv run python -m chat_harness.evaluation coverage-report evals/runs/<web_auto>.judged.jsonl
```

- [ ] Read "Candidate rules" for r1 against stable and time-sensitive items.
  A stable item firing is a false fire: note its id and anchors.

Per model, with the model loaded as in step 11:
- [ ] Set `coverage_trigger = "no_passages"` in `config.local.toml` (the
  default; the line can be removed instead), then:

```bash
uv run python -m chat_harness.evaluation run --binding local --arm web_auto
uv run python -m chat_harness.evaluation judge evals/runs/<web_auto_np>.jsonl --judge-binding strong_hosted
uv run python -m chat_harness.evaluation coverage-report evals/runs/<web_auto_np>.judged.jsonl
```

- [ ] Optionally, set `coverage_trigger = "boundary"` and run, judge and
  coverage-report once more (`<web_auto_b>`).
- [ ] Compare each against the step-11 rows of the same model:

```bash
uv run python -m chat_harness.evaluation compare evals/runs/<bare>.judged.jsonl evals/runs/<web_auto>.judged.jsonl evals/runs/<web_auto_np>.judged.jsonl
```

- [ ] The compare's `D9 trigger 2 fired` row says how many items fired and in
  which form; the step-11 column shows `0`. The run headers' `web.coverage_trigger`
  differ only in that setting.
- [ ] Spot checks: every item whose outcome differs between the step-11 Web
  Auto column and the trigger column, plus five agreements at random.
- [ ] Write `measurements/<date>-t19-stage-b.md`: per model and form, the
  four D12 rates beside step 11's, the fired count by category (from the
  coverage report), and every false fire by id. The shape looked for, not
  asserted: correct abstention on unanswerable and false-premise items not
  lower; accuracy on stable and time-sensitive not lower; confidently-wrong
  not higher; dispatches per turn still 1. Any direction is a result.
- [ ] Commit the run files, judged files, reports and the measurements file.

## Afterwards

- [ ] Send the agent:
  - each step's outcome;
  - the files written;
  - anything that failed or surprised you.

  The agent updates STATUS.md and fixes what you approve.
- [ ] Decide whether to propose the T0 contract stable (D6). STATUS.md says
  "none yet".

Not on this list:
- T6 (the estimate compared with reported counts) applies to the hosted
  bindings, and their data is already stored.
- T9 with real memory on hosted is excluded by your choice.
