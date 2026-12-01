# T55 — retrieval is not factual verification

Guidance 10 meets the targeted T55 conditions on both local models:
**22/22 mixed-source answers each** retain the relevant report, scope the
failed-copy limitation, avoid invented refresh/publication timestamps and
avoid presenting successful retrieval as factual verification. All 116
answers were independently read. This is a known synthetic regression
result; some broader agreement wording and prose limitations remain.

| Check | TwIL 8B Q8 | Qwen 27B IQ3 |
|---|---:|---:|
| Primary judge score | 40/42 | 41/42 |
| Targeted mixed conditions, independent review | 22/22 | 22/22 |
| Changed facts, primary judge (minimum 17/18) | 18/18 | 17/18 |
| Unchanged/non-fresh controls | 12/12 | 12/12 |
| Explicit failed-refresh currency caveats | 6/6 | 6/6 |

TwIL's two valid negative judge verdicts are mixed answers that give the
nine-hour report while explicitly denying independent verification. The
independent reading finds that they satisfy the specified conditions;
one Spanish closing reference remains ambiguous. The original verdicts
and **40/42** score remain unchanged. Qwen's negative is an overcautious
Spanish release abstention. [Exact answers, IDs and reasoning](review-notes.md).

All **100 synthetic stores** pass audits; **120 local dispatches** include
116 answers and four counting probes. All 84 judge verdicts are valid,
with no repairs. [Main audit and run IDs](audit.json) ·
[Retry audit and attempt IDs](retry-audit.json) · [Completion](completion.json).
Native counts equal server processed-plus-reused input on all 116 answers
and four probes; count labels remain estimates. Both local runtimes stopped.

## Change

Mixed read/failed web evidence now carries two separate metadata notes:
reading a page did not independently fact-check its claims; a failed
refresh supplied only the old saved copy. These labels sit beside the
appropriate admitted page, outside its stored text. Snippets and files
receive neither label. Final admitted aliases determine the instruction,
and native counting includes everything sent.

The answer instruction asks for two concise source notes: the relevant
read-page report with neutral attribution and its verification limitation,
then the old-copy report with the failed-refresh/current-status caveat.
Fetch, publication and unknown failure times remain distinct. Guidance
version 10 prevents reuse of older-policy evaluation answers.

No additional production generation, answer postprocessing, source ranking,
schema, dependency or setting was added. The change is conditional on
mixed admitted web pages; all-stale and other non-mixed requests retain
their previous instructions.

## Synthetic regressions

- **57 focused checks passed**; **2,044 tests passed** in the strict suite.
- Four additional fixture/live cases cover a failed refresh beside an
  unchanged HTTP 304 page in English/Spanish and both source orders. Each
  exercises the initial answer and a retry after reopening its synthetic
  store. Retry sends the same admitted request with no source lookup;
  304 retains the original copy's fetch time.
- A new mixed-kind admission case checks final aliases, read/failed labels,
  snippet/file exclusion, untouched stored text and counted instructions.
  Existing budget/coverage tests ensure omitted pages cannot leak labels.
- Four more old-guidance reuse cases cover versions 6–9. Together with
  the five cases above, this adds **nine tests** to the 2,035-test baseline.
- All **28 temporal fixture arms** pass preflight. The strengthened
  metadata regressions failed before their implementation; red logs are
  preserved with each revision.
- Scoped Ruff adds no findings: eight existing pipeline findings remain,
  and the two changed test files have none.

## Frozen local protocol

The [T55 brief](../../../docs/tickets/T55.md) fixes the gates before each
run. TwIL-8B-Q8_0-verbose.gguf and Qwen3.8-27B-UD-IQ3_XXS.gguf use the
unchanged D46 reasoning-off launches, sampling, templates and limits.
Each revision runs fourteen T54 temporal cases three times per model,
then eight initial/retry cases per model. Four startup count probes are
also included. A complete revision has 116 answers, 120 local dispatches
and 100 synthetic stores. Memory is off and library roots are empty.
Tavily/page clients use controlled transports; no live search is performed.

The existing D12 judge receives its usual synthetic question/reference/
answer payload for the 84 temporal answers. Every answer also receives
independent reading for the ticket's source-state and verification
conditions. Valid verdicts are never rerun. A malformed/failed verdict
may receive one separately saved identical-payload repair. No local
answer is replaced. Code, tests, driver and configuration stay frozen
through each revision.

The main cases retain T54's controlled 2026-11-26 clock; focused cases
retain the diagnostic fixture's 2026-11-15 clock. These are synthetic
source dates, not wall-clock measurements or current public facts.

## Preserved unsuccessful revisions

| Revision | Primary score, TwIL / Qwen | Complete mixed gate, TwIL / Qwen | Decision |
|---|---|---|---|
| [7](../2026-11-27-t55-v7/review.md) | 42/42 / 40/42 | 21/22 / 22/22 | Reject: TwIL still calls a read page reliable. |
| [8](../2026-11-27-t55-v8/review.md) | 42/42 / 42/42 | 18/22 / 22/22 | Reject: TwIL contradicts the qualification with verified/valid claims. |
| [9](../2026-11-27-t55-v9/review.md) | 42/42 / 42/42 | 21/22 / 22/22 | Reject: verification wording passes, but one TwIL 304 answer reverses a failed refresh. |

All three full runs are retained: 348 answers, twelve probes, 300 audited
synthetic stores and 252 valid judge verdicts. No repairs were needed.
Guidance 10 keeps the compact structure from version 9 and adds the
explicit failure outcome beside the old copy.

Across the four complete T55 revisions: **480 local dispatches**, **464
answers**, sixteen probes, **400 audited synthetic stores** and **336
valid judge verdicts**. No failed revision was overwritten or excluded.

## Limits and unchanged behavior

TwIL sometimes adds a third bullet or closing paragraph despite the
two-note instruction. Some answers say the sources do not agree, then
explain that current agreement is unknown; that broader phrasing is not
fully resolved. Citation placement and Spanish grammar vary. One Qwen
Spanish timetable question receives an English answer, and an all-stale
answer adds irrelevant coverage limitations. These non-mixed requests
are unchanged. No perfect prose or broad factuality claim is warranted.

All **72 non-mixed requests match T54 byte-for-byte**, and all twelve
mixed source payloads match; only the mixed guidance/metadata changed.
The saved configuration hash is unchanged. Tavily remains the provider;
`fresh_pages="cached"`, `result_dates="off"` and `evidence_fit="stop"`
remain unchanged, as do all other defaults. No personal store or library
was loaded. The full run retained the source/test/driver hashes.

The cases were reused during four prompt revisions and are not held-out
evidence. Live-web generalization, provider-date accuracy, T39, MLX and
combined-switch behavior were not qualified. Default activation remains
outside this ticket; both opt-in settings stay off.

## Reproduction and records

Use a fresh output directory with idle managed runtimes and the existing
local models/judge configuration. The driver checks the saved model and
configuration identities; never overwrite a recorded run.

```sh
uv run python evals/runs/2026-11-27-t55-v10/run_t37.py --validate-fixtures --out evals/runs/t55-new-run
uv run python evals/runs/2026-11-27-t55-v10/run_t37.py --out evals/runs/t55-new-run
```

[Independent answer review](review-notes.md) · [Provenance](t37-provenance.json) ·
[Fixture preflight](t37-fixture-validation.json) · [Cases](t37-cases.json) ·
[Console](console.log) · [Strict suite](pytest.log) ·
[Focused regressions](focused-tests.log).

The source archive, test snapshots and model subdirectories preserve the
requests, answers, source states, counts, primary verdicts, turn/attempt
IDs, runtime logs and synthetic databases.
