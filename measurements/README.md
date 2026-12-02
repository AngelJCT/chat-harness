# Measurements

Recorded results only. Angel runs and owns model benchmarks: Phase 0A
artifacts and local model-quality `row` runs. Coding agents never fabricate,
edit, or summarize those results into this folder. Separately, an agent may
run a tool-generated Step 0 browser or diagnostic probe into `measurements/`
only on Angel's explicit instruction (D53, D57, D58, D63, D64). No record in
this folder is edited after it is written (AGENTS.md, DECISIONS D5).

## T59a diagnostic checkpoint (D63, not Phase 0)

Angel authorized the agent-run Linux CPU-only experiment and guest dependencies
on 2026-11-28. The `2026-11-28-t59a-*` files preserve tool-written capability,
image preparation, resource-admission and session records, plus the official
image metadata. The resource gate refused the first attempts. A later live guest
booted, then the guard stopped trusted provisioning at 9% reported availability.
Its `2026-11-28-t59a-live-*` records preserve that incomplete attempt and the
separate shutdown-log regression results. These files contain no WebGL/performance
success, model dispatch or model-quality qualification.
The later `2026-11-28-t59a-host-only-session.json` and companion JUnit XML
record VM-free implementation and 114 synthetic regressions, not VM/browser
performance. Python stand-in processes in those tests are not guest launches.
Records were preserved without editing; the analysis is in
[the checkpoint report](../docs/t59a-feasibility-2026-11-28.md).

## Interactive preview check (T59 Step 0, D64)

- `2026-11-29-t59-interactive-libs-step0.json` records the real-Chrome check
  of the hardened interactive preview, including offline Three.js, Chart.js,
  Mermaid, KaTeX, p5.js, iframe isolation, CSP egress blocking, exact source
  lines, pause/resume, and revocation.
- New checks use `uv run python tools/preview_interactive_step0/run.py --out
  <path>`; the tool refuses to overwrite an existing record. These are
  browser/diagnostic records, not model-quality rows.

## Phase 0A artifact (D5)

- `measurements/<date>-phase0-<model>.md`: the report.
- Raw JSONL from `tools/phase0` runs, alongside it with the same stem.

The report header carries the model file hash, quantization, runtime commit or
version, and fixture revision. Unknown fields stay unknown; they are not
filled with typical values.

This artifact is what permits blueprint v0.3.

## Rows (plan 2026-11-08, step 2)

- `measurements/<date>-row-<model file stem>.md`: one model's row, written
  by `python -m chat_harness.evaluation row` when Angel runs it, from the
  run records it lists (in `evals/runs/`). The **Spot checks** section is
  Angel's to fill. Agents still create no result here: the command writes
  the row, and only Angel runs it on his models.
- `measurements/<date>-all-rows.md`: `compare --all-rows`, one table across
  the latest row of each model file, listing the row files it read.

TwIL-8B has a [T38 row](2026-11-15-row-TwIL-8B-Q8_0-verbose.md) and
[rows on the recorded web responses](2026-11-17-row-TwIL-8B-Q8_0-verbose-2.md).
The D12 baseline is pending.

## MLX probe (T47 Step 0, D53)

- `measurements/<date>-mlx-probe-<model folder name>.json`: what an MLX
  server answered to the fixed requests of `tools/mlx_probe.py`, written
  by that command when Angel runs it. Field names, shapes and the counts
  the server reports; no timings. Agents create no result here, and the
  command never overwrites a file.
- The three files of 2026-11-22 were written by the command in a run
  the agent made on Angel's instruction ("You run it"), an exception to
  the rule above, as on 2026-10-25. None was edited afterwards.

## Preview sandbox check (T51a Step 0)

- `measurements/<date>-t51a-step0-<browser>-<major version>.json`: what
  one browser did with the preview route T51a proposes, line by line as
  held, failed or not seen, with the raw observations each reading
  rests on. No timings. The file names the browser build, the policies
  served, the fixture and what the observer could and could not see.
- The file of 2026-11-24 was written by a scratch driver in a run the
  agent made on Angel's instruction ("Run it"), an exception to the
  rule above, as on 2026-11-22. It was not edited afterwards. The
  driver, harness, fixture and observer were scratch files outside the
  repository; the route it exercised is not in the repository either.
- Later records come from `uv run python tools/preview_step0/run.py
  --record`, run by the agent on Angel's instruction each time (D57).
  The command writes the file and never overwrites one.
- `2026-11-24-t51a-step0-chrome-158-2.json` was written by that command
  in a run the agent made on Angel's instruction ("Run it"). It is the
  revised design's record (a cleaned copy of each block), not edited.
- Two limits of the first file (`…-chrome-158.json`), found the same day in a scratch probe: its
  fixture held no `rel=prerender` link, which does send a request, and
  it does not say whether the page was visible (Chrome treats a covered
  window as hidden). See docs/tickets/T51.md.

## Continuation probe (T51b Step 0, D58)

- `measurements/<date>-continue-probe-<model file stem>-<launch>.json`:
  what llama-server did with a forced cut-off and with the two
  continuation forms, written by `tools/continue_probe.py`. The
  harness's count beside the server's input total, the raw texts, a
  mechanical reading of each join, the model file's identity and the
  full command the server was started with. No timings. The command
  checks all configured local runtimes under the Models panel's switch
  lock before launch. For an authenticated llama-server, set the
  binding's `connection.api_key_env` to `LLAMA_API_KEY` and supply the
  value in the environment. The probe refuses inline API keys and Hub
  tokens before launch. It stops its own server and writes each run
  to a new file.
- The first four files of 2026-11-25 were written by the command in runs the
  agent made on Angel's instruction ("You run Step 0 for T51b"), an
  exception to the rule above. None was edited afterwards.
- The [TwIL-8B](2026-11-25-continue-probe-TwIL-8B-Q8_0-verbose-config-2.json)
  and [Qwen 27B](2026-11-25-continue-probe-Qwen3.8-27B-UD-IQ3_XXS-config-2.json)
  follow-up records use each model's own visible cutoff on the config launch.
  The probe wrote both under D58.
