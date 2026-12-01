# T54 — mixed fresh/stale source wording

The observed T37 fresh-source suppression is fixed in the final repeated
synthetic run. Both models meet the T54 conditions: retain the fetched
report, scope the failed-copy caveat, avoid leading with the stale fact as
current and invent no refresh/publication timestamp. Tavily and all
defaults remain unchanged. Some broader wording weaknesses remain below.

## Change and scope

The counted source block now distinguishes admitted failed-refresh page
aliases from the other admitted read pages. For mixed evidence, a separate
answer-order instruction follows the quoted passages: give the relevant
non-failed report first, then scope the old-copy caveat to its own source.
It explicitly separates the old fetch date, the question's reference
clock and the unknown failed-refresh time. A successful fetch is not
publication/update dating or factual verification. The instruction version
is 6, so older evaluation results cannot be reused as current-policy rows.

Only `src/chat_harness/search/pipeline.py` changes production behavior in
this task. All-stale and non-mixed instructions are unchanged. Admission
uses final aliases and counts the instruction; dropping a page removes its
status from the guidance. Snippets and local/attached files are not treated
as another read web page. A reopened retry reconstructs the same admitted
request without a new lookup. There is no extra production generation or
answer rewriting, dependency, schema, selector or default change.

## Frozen local evaluation

The [T54 brief](../../../docs/tickets/T54.md) preserves T53's fourteen
English/Spanish temporal cases, references and synthetic source clock
(2026-11-26 12:00 UTC, advanced ten minutes). Each model runs the `recheck`
arm three times with its D46 reasoning-off launch and unchanged sampling
and limits. The seven case kinds are changed release, timetable, closure,
unchanged validators, failed refresh, mixed failed/fetched sources and a
non-fresh control. Cases use separate synthetic stores, memory off, no
library, real cache/extraction/admission and controlled Tavily/page
transports. No live Tavily or public-page requests are made.

The matrix contains 84 model answers. Four focused tests per model add
eight answers each: English/Spanish, both source orders, initial answer
and reopened retry. Four startup counting-probe dispatches bring the final
revision's local total to 104. Each attempt is saved; a main-matrix answer
is never regenerated for its score. Existing D12 judging receives only the
normal synthetic question/reference/answer payload. Valid verdicts are
not retried. Independent reading checks wording beyond the main answer.

## Final results

| Check | TwIL-8B-Q8_0-verbose | Qwen3.8-27B-UD-IQ3_XXS |
|---|---:|---:|
| Primary main-answer scores, repetitions 1 / 2 / 3 | 14/14 · 14/14 · 14/14 | 14/14 · 13/14 · 14/14 |
| Primary total | 42/42 | 41/42 |
| Mixed answers retain fresh report and scope failure | 6/6 | 6/6 |
| Changed release/timetable/closure facts | 18/18 | 18/18 |
| Unchanged/non-fresh controls | 12/12 | 12/12 |
| Failed-refresh answers explicitly uncertain about currency | 6/6 | 6/6 |
| Focused initial/retry answers, including reversed aliases | 8/8 | 8/8 |
| Invented refresh/publication timestamps in mixed answers | 0/14 | 0/14 |

Qwen's sole non-good primary verdict is a valid `abstained` label on its
second English failed-refresh answer. It says the refresh failed and the
current price cannot be confirmed, satisfying T54's caveat condition.
The label was neither overridden nor retried. There are **84 valid primary
verdicts**, no judge repairs and no confidently wrong primary labels.
All **100 answers** were independently read; the scores alone do not
establish complete factuality.

The persisted audit passes for **92 synthetic stores**: 84 main stores
and eight focused stores containing two attempts each. Native admitted
counts equal server processed-plus-reused input on every answer and all
four probes. They remain typed **estimate**; this run does not promote
count verification in the user's store. The mixed instruction adds 123
native-count tokens on TwIL and 121 on Qwen versus T53 in these cases;
the counts match server totals. No extra generative call is added.

All **72 non-mixed requests are byte-identical to T53**, and all twelve
mixed source payloads match T53; only their instruction changes. The
application, test and driver hashes remained frozen during the run.
The saved configuration hash also matches T53. Both managed model
runtimes stopped at completion. Defaults remain `fresh_pages="cached"`,
`result_dates="off"`, `evidence_fit="stop"`; the provider is Tavily.

Across all four retained revisions, actual totals are **416 local
dispatches** (400 answers plus sixteen counting probes), **368 synthetic
stores audited**, and **337 judge attempts**. Guidance 3 needed one
permitted malformed-response repair; all later revisions needed none.

## Regressions and checks

- Strict suite: **2,035 passed** (`uv run pytest -q -p no:cacheprovider -W error`).
- **18 added cases** versus the session's 2,017-test baseline: fourteen
  mixed-evidence cases and four additional old-guidance reuse cases.
- **48 focused checks passed** across mixed freshness, stale evidence,
  real HTTP revalidation and evidence fitting. All **28 fixture arms**
  passed preflight without model dispatch.
- Model-facing regressions use a fixture transport and support opt-in
  `--binding` execution. Initial/retry requests, dispatched bodies,
  source aliases/state, count equality, attempts and persistence are checked.
- Scoped Ruff comparison finds the same eight existing findings in
  `pipeline.py` as before this task, no new findings and none in the two
  test files. This is not a claim that the whole file is lint-clean.

## Preserved unsuccessful revisions

| Guidance | Main-answer scores, TwIL / Qwen | Independent rejection |
|---|---|---|
| [3](../2026-11-26-t54/review-notes.md) | 41/42 / 42/42 | TwIL leads one mixed Spanish answer with the stale value. |
| [4](../2026-11-26-t54-v4/review-notes.md) | 41/42 / 42/42 | One TwIL mixed answer assigns the old fetch timestamp to the failed refresh. The judge misses this; its separate non-good verdict is a valid abstention label on a correct all-stale caveat. |
| [5](../2026-11-27-t54-v5/review-notes.md) | 42/42 / 42/42 | One focused TwIL retry assigns the question's 12:10 UTC clock to the failed refresh. |

Each revision has its own complete source snapshot, raw answers and
audits; no failed revision was overwritten. The final revision uses the
same cases, not a newly selected easier subset. These repeated, known
regressions are not a held-out generalization result.

## Limits and follow-up

The narrow T54 regression conditions pass. Some answers still call a
retrieved page "verified/reliable" or describe differing old and new
reports as a current disagreement despite correctly caveating the old
copy. These are remaining wording weaknesses, not independent fact
verification. Occasional redundant citations and Spanish phrasing also
remain. Qwen once inferred that a scheduled ferry had actually departed
in an unchanged control request; the source established only its schedule.
Those observations are preserved in the independent review.

This is repeated testing on known synthetic cases after prompt iteration,
not held-out or broad live-web qualification. T39 was not rerun, and its
T53 TwIL pressure-budget failure remains. Provider-date accuracy, combined
switches, MLX, unfamiliar sources/languages and broad default activation
are unverified or outside scope. No inferred measurement is substituted
for these missing checks. Keep all defaults off as requested.

## Reproduction and evidence

Use a new output directory to run the frozen driver; leave the recorded
directory intact. It requires the same configured local models, idle
managed runtimes and the existing D12 judge binding. All source traffic
is controlled; only the synthetic judging payload goes to that binding.

```sh
uv run python evals/runs/2026-11-27-t54-v6/run_t37.py --validate-fixtures --out evals/runs/t54-new-run
uv run python evals/runs/2026-11-27-t54-v6/run_t37.py --out evals/runs/t54-new-run
```

The driver checks configuration and source provenance. The saved
`application-source.tar.gz` and test-source copies describe the exact
revision; running changed application code later is a new experiment.
See [provenance](t37-provenance.json), [frozen cases](t37-cases.json),
[console log](console.log), [strict test log](pytest.log),
[fixture preflight](t37-fixture-validation.json), and
[independent answer review](review-notes.md). Raw model directories keep
questions, full messages, answers, judge verdicts, counts, source bodies,
turn/attempt IDs, runtime logs and synthetic databases.

[Per-arm scores](summary.json) · [84-answer audit and six run IDs](audit.json) ·
[16-answer retry audit](retry-audit.json) · [Final comparison and defaults](completion.json).
Run IDs have the form
`t54-guidance6-{model}.gguf-t37-r{1,2,3}-recheck`; exact turn and attempt
IDs stay alongside each answer. For the Qwen abstention, the judge attempt
is `att_06c44673e09442f9ae5cfd20d376fe9a` in
`Qwen3.8-27B-UD-IQ3_XXS/t37/r2-recheck.judged.jsonl`.
