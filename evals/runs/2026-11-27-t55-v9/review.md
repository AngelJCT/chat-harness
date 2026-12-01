# T55 — distinguish page retrieval from factual verification

Guidance 9 is rejected under the preservation gate. TwIL avoids unsupported
verification/reliability claims in all 22 mixed answers, but one focused
Spanish 304 case incorrectly says the old page refreshed successfully.
The persisted outcome is failure, and the answer then contradicts itself
by saying its current status is unknown. The complete mixed-condition
score is therefore 21/22 for TwIL. [Independent review](review-notes.md).
Qwen passes all 22 mixed conditions. Both primary scores are 42/42,
but the TwIL preservation failure rejects this revision. All 116 answers
were read, all 100 synthetic stores audited and all 120 local dispatches
counted, including four probes. All 84 judge verdicts are valid; no repairs.
[Completion and unchanged defaults](completion.json) · [Audit](audit.json) ·
[Retry audit](retry-audit.json). Both runtimes stopped.

## Change

Mixed-page answers are instructed to give two concise source notes in the
question's language: the non-failed page's relevant report, attributed
without a truth guarantee, then the old copy's report and failed-refresh
limitation. The instruction ends there, without a separate confidence
assessment. It asks the model to distinguish reading from checking truth.
A retrieval-only qualifier appears beside each admitted non-failed read
web page, outside its stored text. Snippets, files and failed copies do
not receive that qualifier. Admitted aliases determine both labels and
guidance; normal counting includes everything sent.

The explicit old-copy/reference-clock/unknown-refresh-time safeguards
remain. Non-mixed instructions, fetched content and source timestamps are
unchanged. There is no extra production generation, answer postprocessing,
schema, dependency, provider, routing, selection or default change.
Evaluation instruction version 9 prevents reuse of older-policy answers.

## Tests

- **56 focused checks passed**, covering admission, source kind/order,
  exclusion, coverage, counting, HTTP refresh and reopened retries.
- Four new fixture/live cases exercise a failed refresh beside an
  unchanged HTTP 304 page in both languages and both source orders.
  Initial and retry requests match; unchanged pages retain their original
  fetch time and retry performs no source I/O.
- A new mixed-kind admission case verifies that only the final aliases
  for read web pages get the retrieval qualifier. Stored text remains
  unmodified. Three additional old-guidance reuse cases cover versions
  6–8. Together these add **eight cases** over the 2,035-test baseline.
- All **28 temporal fixture arms** pass preflight without a model call.
  Strengthened instruction/metadata regressions failed before the
  corresponding changes; the logs are retained.
- Strict suite: **2,043 passed**. Scoped Ruff retains the eight existing
  pipeline findings and adds none; the changed test files are clean.

## Local protocol and preserved failures

The [T55 brief](../../../docs/tickets/T55.md) fixes the acceptance rules.
Each revision uses TwIL-8B-Q8_0-verbose.gguf and
Qwen3.8-27B-UD-IQ3_XXS.gguf on the unchanged D46 reasoning-off launches,
sampling and limits. T54's fourteen temporal cases run three times per
model (84 answers), followed by eight initial/retry tests per model
(32 answers) and four startup counting probes: **120 local dispatches**
for a complete revision. Every main case has its own synthetic store;
each focused store contains two attempts. Memory is off, library roots
empty, source traffic controlled through the existing Tavily/page clients.

The existing D12 judge receives its usual synthetic question/reference/
answer payload. Independent reading of every answer checks verification
and reliability wording beyond the primary fact. Valid verdicts are not
rerun; malformed/failed replies may receive one separately saved repair.
No local answer is regenerated to replace its score. Code, tests, driver,
cases and configuration are frozen during each revision.

| Preserved revision | Primary score, TwIL / Qwen | Target mixed wording, TwIL / Qwen | Decision |
|---|---|---|---|
| [7](../2026-11-27-t55-v7/review.md) | 42/42 / 40/42 | 21/22 / 22/22 | Reject: TwIL still calls the read source reliable. |
| [8](../2026-11-27-t55-v8/review.md) | 42/42 / 42/42 | 18/22 / 22/22 | Reject: qualification followed by contradictory verified/valid claims; one unwanted translation. |

The two rejected runs retain all 232 answers, eight probes, 200 audited
synthetic stores and 168 valid judge verdicts. Nothing was overwritten.
Guidance 9 changes the response structure and puts retrieval status next
to the relevant page instead of adding more bilingual prohibitions.

## Reproduction and records

Use a new output directory with the same configured local models and
existing judge binding. Managed runtimes must be idle. The driver checks
model identity and the original configuration; keep recorded runs intact.

```sh
uv run python evals/runs/2026-11-27-t55-v9/run_t37.py --validate-fixtures --out evals/runs/t55-new-run
uv run python evals/runs/2026-11-27-t55-v9/run_t37.py --out evals/runs/t55-new-run
```

The main cases intentionally retain T54's 2026-11-26 source clock; focused
cases retain the diagnostic fixture's 2026-11-15 clock. Those are
controlled synthetic dates, not wall-clock timings or current public facts.

[Provenance](t37-provenance.json) · [Cases](t37-cases.json) ·
[Fixture preflight](t37-fixture-validation.json) · [Console](console.log) ·
[Strict suite](pytest.log). The source archive, test copies and raw model
directories retain requests, source records, answers, verdicts, counts,
turn/attempt IDs, runtime logs and synthetic databases.
