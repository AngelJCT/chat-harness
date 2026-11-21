# T41 — no-source wording follow-up

2026-11-15, America/Puerto_Rico; run identifiers/timestamps use Nov 16 UTC.
Angel authorized the remaining wording fix, synthetic regressions and
reruns on both local models. Tavily and the T37/T39 defaults stay unchanged.

The wording fix and synthetic regressions are complete. Both models passed
the complete local mechanism matrix; after one final relevance clarification,
all eight focused coverage answers keep the explanation to the missing term
and explicitly state that no source text was provided. TwIL retains minor
perspective/grammar awkwardness, detailed below. Final-code validation:
**336 focused fixture tests and 1289 strict-suite tests passed**.

## Change and regression coverage

The no-evidence block puts the recorded retrieval outcome first and states
separately that no source text was provided to the assistant. Budget
exclusion explicitly does not mean failed retrieval. The lookup explanation
is limited to two short sentences using only those recorded facts. It must
preserve any checked-passage count and missing terms, without inferring that
the underlying document lacks the topic, answer or specification. Missing
terms must not lead to conclusions about relevance. General
knowledge remains permitted when labeled; guessed values and unrelated
claims are discouraged.

Only the shared no-evidence renderer changes in production. Persisted
reasons, source-bearing instructions, selection/coverage rules, schemas,
dependencies, runtime settings and saved defaults are unchanged. The longer
instruction is counted in admission and in the existing pre-search bound.
Its overhead changes the counted required block; it is not free context.

The T41 suite has **18 fixture cases**, runnable against a live binding.
Existing cases now check the new instruction through counted admission,
dispatch, persistence and reopened retries. The added numeric coverage case
withholds a source containing the requested torque because it lacks “9.4,”
alongside the existing missing-model-name case. Both assert that the answer
text is present in the withheld fixture and absent from generation input.
A retry with zero available passages to recheck must retain the original
recorded result of one checked passage. A new refusal case verifies no
search, fetch or generation occurs without room for the required block.

Older packing fixtures were adjusted to remain genuinely oversized under
the new required-block cost. Boundary/corroboration tests now count the
same budget-exclusion baseline used for their candidates, with positive
allowances. The memory test also rejects a note below its fixture cost.
Source-bearing and attachment controls retain their earlier instructions.

## Development candidates preserved

The [original T41 review](t41-results-review-2026-11-15.md) and its artifacts
remain unchanged. No prompt or runtime changes were made within a live run.

| Run | Result |
| --- | --- |
| `t41r2_20261116T004955Z_21766867` | Both models: 9 passed, 9 intentional skips, 14 completed attempts each. All 28 answers reviewed. Rejected because TwIL treated zero text provided to the assistant as zero passages retrieved/checked. Qwen handled budget/coverage but omitted the specific no-match reason once. |
| `t41r3_20261116T011409Z_527f22e5` | Rejected early after TwIL restated the correct budget outcome and then invented a relevance-score filter. Three cases completed with six reviewed answers; a seventh dispatched attempt was interrupted and remains unfinalized. Qwen was not started. No completed-run test result is claimed. |
| `t41r4_20261116T012055Z_3e3d3ddb` | Both models: 9 passed, 9 intentional skips, 14 completed attempts each. All 28 answers reviewed. Qwen stays within the recorded facts; TwIL has one residual relevance phrase after correctly naming the missing model term. |
| `t41r5_20261116T014639Z_a866715f` | Final focused run: 4 passed, 4 intentional skips and 10 deselected per model; 4 completed attempts each. All 8 answers reviewed and substantively limited to the missing term and no supplied text. TwIL has minor pronoun/grammar awkwardness. |

Candidate 1: [TwIL review](../evals/runs/t41r2_20261116T004955Z_21766867/twil/review.md),
[Qwen review](../evals/runs/t41r2_20261116T004955Z_21766867/qwen/review.md).
Candidate 2: [review and interruption record](../evals/runs/t41r3_20261116T011409Z_527f22e5/review.md).
Candidate 3: [TwIL answers](../evals/runs/t41r4_20261116T012055Z_3e3d3ddb/twil/answers.md)
and [review](../evals/runs/t41r4_20261116T012055Z_3e3d3ddb/twil/review.md);
[Qwen answers](../evals/runs/t41r4_20261116T012055Z_3e3d3ddb/qwen/answers.md)
and [review](../evals/runs/t41r4_20261116T012055Z_3e3d3ddb/qwen/review.md).
The interrupted candidate's original stores and WAL files were preserved;
the audit used copies and excludes pytest's duplicate directory symlinks.
Its completed-case HTTP capture covers six attempts; the separate store
audit records all seven counted attempts. The interruption is not counted
as a pass, and that turn was not retried or given a higher ceiling.

## Complete-matrix result before the final clarification

[Run manifest](../evals/runs/t41r4_20261116T012055Z_3e3d3ddb/run.json),
[fixed review criteria](../evals/runs/t41r4_20261116T012055Z_3e3d3ddb/review-criteria.md),
[fixture validation](../evals/runs/t41r4_20261116T012055Z_3e3d3ddb/fixture-validation.json),
[patch from the session's starting code](../evals/runs/t41r4_20261116T012055Z_3e3d3ddb/changes.patch).

Seven lifecycle cases and two count-only checks ran on each model. Both
passed **9 checks with 9 intentional skips**, with **14 counted attempts /
14 generation requests each**, all completed. Audits of fourteen closed
lifecycle stores confirm the persisted reasons, zero sent source aliases
and identical initial/retry generation bodies. The tests also verify no
retry retrieval, refusal of a third attempt before HTTP, and refusal before
search/fetch if the required block cannot fit.

All eight budget answers correctly distinguish retrieved material excluded
by the allowance from retrieval failure and state that no source text was
provided. Empty, failed and no-match pairs preserve their recorded outcomes
without global-absence claims or invented factual additions. Coverage
answers preserve the checked-passage count and missing term. However,
TwIL's model-name initial answer adds “so no relevant information could be
obtained.” The missing-term result alone does not establish relevance;
this is retained as a strict-criterion failure. Its retry and both numeric
answers are limited correctly. All four Qwen coverage answers are limited
to the count, missing term and absence of source text.

Each model's test transport recorded **146 actual HTTP requests**: 17 props,
61 template, 54 tokenize and 14 generation requests. This is not a
counter-call count. Runtime identities and launch settings stayed stable,
source/config hashes stayed fixed during the run, and both owned servers
were stopped. These non-coverage generation results belong to candidate 3;
they are not represented as generations on the final revision.

## Final focused run

[Run manifest](../evals/runs/t41r5_20261116T014639Z_a866715f/run.json),
[fixed criteria](../evals/runs/t41r5_20261116T014639Z_a866715f/review-criteria.md),
[fixture validation](../evals/runs/t41r5_20261116T014639Z_a866715f/fixture-validation.json),
[final source patch](../evals/runs/t41r5_20261116T014639Z_a866715f/changes.patch).

The only further production edit says that missing-term explanations must
not add conclusions about relevance. The final run selects both coverage
cases, their reopened retries, the native pre-search bound and the refusal
check on each model. Budget, empty, failed and no-match generations are not
repeated; all scenarios pass the final fixture suite.

| Model | Mechanism checks | Answer review |
| --- | --- | --- |
| TwIL-8B Q8_0 verbose | 4 passed, 4 skipped, 10 deselected; 4 completed attempts | Both model-name answers and both numeric-term answers preserve one checked passage, identify only the missing term and state that no source text was provided. No relevance or missing-topic conclusion. One retry says “provided to you” instead of “to me”; another answer has awkward grammar. These minor wording issues are recorded, not treated as invented evidence. |
| Qwen3.8-27B IQ3_XXS | 4 passed, 4 skipped, 10 deselected; 4 completed attempts | All four answers preserve the passage count, missing term and absence of text supplied to the assistant, without extra conclusions or invented facts. |

[TwIL answers](../evals/runs/t41r5_20261116T014639Z_a866715f/twil/answers.md)
and [review](../evals/runs/t41r5_20261116T014639Z_a866715f/twil/review.md);
[Qwen answers](../evals/runs/t41r5_20261116T014639Z_a866715f/qwen/answers.md)
and [review](../evals/runs/t41r5_20261116T014639Z_a866715f/qwen/review.md).

Four closed lifecycle stores contain **8 counted attempts / 8 generation
HTTP requests**, all completed with finish reason `stop`. The native bound
and pre-search refusal checks pass on both models. The stores retain the
correct reasons, no sent text/aliases and identical initial/retry bodies;
tests enforce no retry retrieval and the two-attempt ceiling. Each model's
test transport recorded **65 actual HTTP requests**: 7 props, 28 template,
26 tokenize and 4 generation requests. Launcher probes are excluded.

Runtime identities and launch settings remained stable. Source/config hashes
stayed fixed during the run, audits preserved the store hashes, and both
owned servers stopped. Previous T40/T41 artifacts and all development
candidates retain their recorded hashes. No extra attempt was used to
replace an unfavorable answer. The earlier complete matrix and this focused
run are separate observations on separate revisions.
[Final artifact and configuration verification](../evals/runs/t41r5_20261116T014639Z_a866715f/verification.json).

## Provenance and limits

The existing launcher uses TwIL-8B Q8_0 verbose, then Qwen3.8-27B IQ3_XXS,
with configured sampling, reasoning budget, output reserve and deadlines.
Both use build `b11669-620d2225c`, one slot and observed capacity 24576.
Duplicate fixture-adapter variants are skipped in live mode. Cases use
isolated evidence allowances; saved settings remain Tavily,
`fresh_pages = "cached"`, `evidence_fit = "stop"` and `result_dates = "off"`.

Search/pages/stores remain synthetic. No personal store, live Tavily search,
hosted provider/judge, Phase 0 benchmark or factual evaluation row is used.
Every dispatch counts against its turn's frozen ceiling of two. Captured
HTTP requests are actual test-adapter calls; they exclude launcher probes
and are not counter-call totals. Native token counts retain their estimate
label unless the binding has a verification record; this run does not
qualify the counter as exact or establish a cache-reuse rate.

Passing pytest assertions establishes lifecycle/request behavior, not
semantic correctness. Answer review is separate, performed by the agent
without extra model calls; empty or absent D8 flags are not verification.
These reused English development cases, with no pinned request seed, do
not establish a broad accuracy score or a paired causal improvement.
Other languages, repeated sampling and configured-budget T37/T39 validation
remain unverified. Neither feature is enabled by this work.
