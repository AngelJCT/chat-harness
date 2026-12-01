# T37 and T39 — local diagnostics and validation

**Repeated model/judge evaluations paused by Angel, 2026-11-27.** The
remaining T55 prose limitations do not block other development. Keep
the provider/defaults unchanged and use fixture regressions for current
reliability work; the commands below remain available for a later
explicitly resumed evaluation.

2026-11-15. The interaction regressions and the opt-in diagnostic runner
([T40](tickets/T40.md)) are implemented. Angel ran both current local models;
the [results and answers were reviewed](t37-t39-results-review-2026-11-15.md).
The controlled checks passed. The
[2026-11-26 repeated quality evaluation](../evals/runs/2026-11-26-t53/review.md)
covered both models: Qwen passed the measured T37 freshness and T39
criteria, while TwIL failed mixed-source wording and pressure-budget
improvement respectively. The [T54 follow-up](../evals/runs/2026-11-27-t54-v6/review.md)
fixes the observed mixed-source suppression: both models pass all six
repeated mixed cases and eight focused initial/retry answers, with scoped
caveats and no invented refresh timestamp. The
[T55 follow-up](../evals/runs/2026-11-27-t55-v10/review.md) distinguishes
retrieval from factual verification: both models pass 22/22 targeted
mixed-source conditions, including 200/304 initial/retry cases. Primary
scores remain TwIL 40/42 and Qwen 41/42, with valid negative verdicts
preserved and explained. These are known synthetic regressions; broader
agreement wording, extra closing text and grammar remain limitations.
T39's result is unchanged. Shared default activation remains unsupported.
Tavily remains the provider. The saved config and
defaults stay `web.fresh_pages = "cached"`, `context.evidence_fit = "stop"`
and `web.result_dates = "off"`. Test alternatives in isolated runs only.

The no-evidence wording identified in that review was revised in
[T41](tickets/T41.md), then tightened after the
[initial local answer review](t41-results-review-2026-11-15.md).
The [follow-up results](t41-followup-review-2026-11-15.md) record 1289 passing
fixture tests, a complete live matrix with 9 passed/9 skipped per model,
and a final focused coverage revision with 4 passed/4 skipped per model.
All eight final coverage answers preserve the checked-passage count, name
only the missing term and state that no source text was provided. TwIL
retains minor pronoun/grammar awkwardness. Other generated scenarios belong
to the preceding complete-matrix revision. These English development runs
do not qualify default activation. Original artifacts remain unchanged.

Use the current row models, one at a time: `TwIL-8B-Q8_0-verbose.gguf` and
`Qwen3.8-27B-UD-IQ3_XXS.gguf`, then any other model/quantization Angel wants
to qualify. Record the actual model identity, runtime build, template,
capacity and sampling settings. Unknown values stay unknown. Counts retain
their exact/estimate label; loading a model does not verify its counter.

## Run on each local model

From the repository root, with the current `config.local.toml`:

```bash
uv run python -m chat_harness.evaluation diagnose --model "TwIL-8B-Q8_0-verbose.gguf"
uv run python -m chat_harness.evaluation diagnose --model "Qwen3.8-27B-UD-IQ3_XXS.gguf"
```

Run one command at a time. The existing Models launcher finds the file under
`local_models.folders` and uses the configured llama-server flags. A matching
already-loaded server is reused and left running; a server started by this
command is stopped on completion or interruption. If a different model is
already serving, unload/stop it first. `--replace` permits replacement only
when an earlier chat-harness process owns that server; it never stops an
unowned server. To use a model you loaded yourself without the launcher:

```bash
uv run python -m chat_harness.evaluation diagnose --binding local
```

`--config PATH` selects another config. `--repeat 3` repeats **both primary
arms**, in both languages, three times. Each repetition makes 14 generative
attempts: eight T37 turns and six T39 attempts (two include the persistence
retry). The cache and packing controls use counting/admission only, with no
additional generation. Counts/requests depend on the actual runtime and are
recorded, not predicted. There is no hosted judge or Tavily key requirement.

Artifacts go to a new `evals/runs/t37-t39_<id>/` folder (or `--out-dir PATH`):
`report.md`, flushed `records.jsonl`, and fresh synthetic `.db` stores. The
retry reopens its own store; no personal conversation or counting-verification
store is opened. Interrupted/failed runs retain their records. Exit code 0
means the mechanism/dispatch checks passed; 2 means failed/stopped; 130 means
interrupted. Answers still need review even when the exit code is 0.

The equivalent provider-facing regression is fixture-only unless opted in:

```bash
uv run pytest -q tests/test_local_diagnostics.py::test_diagnostics_on_fixture_or_opt_in_local_binding -p no:cacheprovider -W error --binding=local
```

That command uses whichever model is already loaded and temporary synthetic
stores. Use `diagnose` for persistent artifacts and an explicit model choice.

## What the controlled checks establish

Keep the Tavily and page transports synthetic so their contents can change
deterministically. Connect only the generation/counting adapter to the local
llama-server. Use a fresh synthetic store and fixed English/Spanish tasks;
do not load personal memory or the user's library. Keep every other setting
and the model fixed between the baseline and candidate of each pair.

`test_fresh_pages.py` and `test_evidence_fit.py` still use fixed fixture
transports/counters. Adding `--binding=local` to those files does not turn
them into live tests. The new runner and `test_local_diagnostics.py` exercise
the real local adapter when explicitly selected.

Each baseline/candidate gets its own pipeline and synthetic store. T37 warms
and revisits that pipeline using separate conversations, so a prior answer
cannot leak the fixture fact into the next question. T39 fixes the extracted
candidate order, derives a smaller evidence allowance from complete native
request counts, and uses that identical allowance in both arms. This isolates
packing; it does not evaluate ranking or change a configured limit. No native
counter, no usable gap, or a changed model/build/template/capacity stops the
diagnostic with an explanation. Counts in these fresh stores remain estimates
unless independently qualified; the runner never declares them verified.

The runner sets its own controlled web bounds, turns coverage gating off for
the web comparisons, and leaves unrelated optional features off. Controls
explicitly exercise T36, T22 and the attachment exemption. All settings used
are recorded per session. Synthetic dates and cache elapsed time are fixture
inputs; wall-clock and first-visible-text timings use the real monotonic clock.

| Change | Controlled comparison | Required observations |
| --- | --- | --- |
| T37 | Within one pipeline instance, ask a fresh question, change its fixture page from release 4.1 to 4.2 while the cache entry remains unexpired, and ask again. Repeat the sequence with `cached` and `recheck`, starting with a clean cache for each. | The candidate's second admitted request contains 4.2 and its stored source matches. The baseline still contains 4.1. Inspect the actual answers separately: the candidate should report and cite the updated fixture fact. |
| T37 failure/control cases | Unchanged ETag/Last-Modified copies, failed refresh, non-fresh questions, replacements, second-search pages and offline mode. Admission only, without generation. | Conditional requests and HTTP counts are correct; 304 keeps original fetch time; failed refresh is labeled stale; non-fresh cache reuse and offline refusal remain intact. These controls do not qualify the model's wording about stale sources. |
| T39 | With the loaded model's counter, establish an allowance under which the first synthetic passage does not fit and a later answer-bearing passage does. Run the same candidate order under `stop` and `pass_over`. | The candidate admits the later passage within the unchanged limits and labels it S1. The baseline stops. Check the model's answer and citations against the synthetic fact, separately from checking the admitted request. Do not assume fixture word counts are real model token counts. |
| T39 controls and persistence | Native packing controls: all candidates fit; none fits; whole and partial attached files. A generated candidate is retried after reopening its store with the runtime setting back at `stop`. | Whole files retain file order and the attachment exemption. Stored ranks and sent aliases remain consistent. A retry resends the admitted passages with no new search/fetch. After two attempts, a third retry is refused before model HTTP. |

Capture request contents, stored evidence, count exactness, counter calls,
model-adapter HTTP requests, fixture search/fetch dispatches, generative attempts
and time to first visible text. Label fixture dispatches separately; they do
not measure live Tavily/page traffic or latency. Never fill missing timings
or token counts with estimates presented as observations. Repeat controlled
pairs with fixed evidence to expose answer variability; all attempts,
including retries, count.

Model-adapter totals include preparation, counting, refresh and generation;
launcher health/load probes are outside those totals. Tokenizer cache hits
are separate from server-reported cached prompt tokens (`usage.cached_input`,
with its exactness). Literal answer/fact matches and an `[S1]` marker are
observations only. The report also says whether the expected literal was
actually admitted. For T37 the second question's current fixture fact is 4.2
under both arms; the baseline still sends 4.1. For T39 the baseline has no
source for the fixture fact and should say it could not find one. Review
unsupported claims and actual citation support separately.

## Broader answer-quality comparison

Completed results and reproduction are in the
[T53 report](../evals/runs/2026-11-26-t53/review.md): 888 answers across
three repeats of both policies on each model, with original recordings,
controlled temporal cases and retained judge failures. Qwen's result
supports an isolated opt-in trial. [T54](../evals/runs/2026-11-27-t54-v6/review.md)
subsequently fixed TwIL's observed mixed-source suppression and reran the
same T37 candidate cases three times on both models, with added retry
checks. T39's TwIL pressure-budget failure is unchanged. Shared defaults
stay off; provider-date accuracy, held-out and combined-switch quality
remain untested.

After the controlled cases work, compare T39 using the existing
`evaluation row --also-context evidence_fit=pass_over` arm on a confirmed
question set. Check time-sensitive gold before running; T38 supports
`--max-gold-age-days 7`. Preserve existing runs. Baseline repetition is
available through `--repeat N`; that flag repeats only the baseline, so it
does not supply repeated candidate results automatically.

A row with one independent lookup per question cannot establish T37's
warm-cache behavior. Likewise, a T39 row where every candidate fits exercises
no pass-over event. Report whether each feature actually acted before
attributing an answer-quality or timing difference to it. Fresh live Tavily
retrieval introduces changing evidence and should be reported separately
from the controlled comparisons.

Required mechanisms must pass on each tested model, with no lost evidence,
broken citation mapping, extra retry dispatch or admission-limit violation.
Then review answer correctness, unsupported claims and measured cost/latency
against the matched baseline. A fixture pass or a single better answer does
not establish a general improvement. Default activation remains deferred.
