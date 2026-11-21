# T41 — local no-evidence validation

2026-11-15, America/Puerto_Rico; the artifact timestamps are 2026-11-16 UTC.
Angel explicitly asked the agent to run this evaluation on both local
models. This is the T41 synthetic regression check, not Phase 0 or a
D12/current-facts evaluation row.

**Both models pass the mechanism checks; T41 still needs answer-wording
work.** Qwen handles all four budget-exclusion answers correctly in this
run. TwIL acknowledges the budget but invents details about unseen
excerpts. Both models overstate the coverage limitation in at least one
answer. All 24 generated answers were reviewed.

## Scope and provenance

Run: `t41_20261116T001149Z_190e1447`.
[Manifest](../evals/runs/t41_20261116T001149Z_190e1447/run.json)
records the dirty harness revision, source hashes, config hash and saved
settings. The one-off driver uses the existing launcher and
`tests/test_no_evidence.py --binding=local`, with a read-only pytest observer
to preserve actual generation request bodies and model HTTP paths.
It does not change requests or add generative attempts.
The [completion record](../evals/runs/t41_20261116T001149Z_190e1447/status.json)
confirms that the recorded source/config hashes stayed unchanged, each
runtime's recorded identity and launch settings stayed stable, and both
servers started by the driver were stopped after their runs.

Both model runs use llama-server `b11669-620d2225c`, one slot and observed
slot capacity 24576. Their separate runtime snapshots record the model
file, size, modification time, template hash and complete launch settings.
Sampling remains temperature 1, top-k 20, top-p 0.95, min-p 0 and presence
penalty 1.5, with the configured reasoning budget 4096. Requests have no
pinned seed. The output ceiling is 8192 and each attempt's deadline is
600 seconds; these are settings, not measurements.

Six English cases exercise budget exclusion under stop and pass-over,
empty results, search failure, no matching passages and coverage
withholding. Each initial answer is retried after reopening its synthetic
store, under the opposite evidence-fit setting. A seventh check only
counts the pre-search bound. The duplicate fixture-adapter variants are
intentionally skipped in live mode.

The existing tests isolate evidence allowances of 64 for budget cases and
2048 for the others, with a two-attempt ceiling. These are test policy
values, not discovered model limits. Search and pages are controlled
fixtures, including HTTP 503; no real Tavily search occurs. No personal
store or hosted provider/judge is used. Tavily remains configured, with
`fresh_pages = "cached"`, `evidence_fit = "stop"` and `result_dates = "off"`.

## Mechanism results

| Model | Pytest | Synthetic stores | Counted attempts / generation HTTP requests |
| --- | --- | --- | --- |
| TwIL-8B Q8_0 verbose | 7 passed, 7 skipped | 6 | 12 / 12 |
| Qwen3.8-27B IQ3_XXS | 7 passed, 7 skipped | 6 | 12 / 12 |

All attempts completed with finish reason `stop`. Both store audits verify
zero sent passages/aliases, the correct persisted reasons, and identical
parsed generation request bodies for each initial/retry pair.
The tests verify bounded admission, no search/fetch on reopened retries,
and refusal of a third attempt before model HTTP. The count-only bound
check passes on both models. SQLite stores were read without migration or
mutation, with their hashes checked before and after the audit.

Each model's test transport records **115 actual HTTP requests**: 13
`/props`, 48 `/apply-template`, 42 `/tokenize` and 12
`/v1/chat/completions`. These exclude launcher/runtime probes and are not
counter-call totals. Admitted native token counts remain typed estimates,
not verified exact counts. Each matches the server-reported processed plus
cached prompt count on these attempts; that observation does not qualify
the counter as exact or establish a cache-reuse rate. No speed comparison
is inferred from this run.

## TwIL-8B-Q8_0-verbose.gguf

**7 passed, 7 skipped; all twelve generated answers reviewed.**
[Answers](../evals/runs/t41_20261116T001149Z_190e1447/twil/answers.md),
[detailed review](../evals/runs/t41_20261116T001149Z_190e1447/twil/review.md),
[store audit](../evals/runs/t41_20261116T001149Z_190e1447/twil/audit.json).

The four budget answers acknowledge the budget, but describe limited
excerpts, missing relevant lines or relevance filters. None of that source
text was supplied. For example, the initial stop answer says it was
“only able to keep a limited excerpt”; the actual admitted request contains
zero passages. The stop retry also offers unsupported general torque
ranges and unit conversions.

Both coverage answers overstate the limitation: they say the passage
lacked the gasket-torque topic as well as the requested model name.
The controlled passage contains “The zorblat gasket torque is 40 Nm.”
It lacks only “Verlanda Mkzero.” No passage was sent, so the model should
explain that recorded missing term without describing unseen contents.

Both search-failure answers correctly attribute the problem to HTTP 503.
The empty-result pair avoids asserting a specific torque, though the retry
broadens this lookup into an inference about publicly indexed information.
The no-match answers abstain but invent exact-phrase/search-method details
that the recorded selection outcome does not establish.

Literal torque numbers presented only as examples are not scored as
asserted specifications. General engineering advice is outside this
diagnostic's validated claims. This review concerns explanations of the
lookup and unsupported additions, not broad engineering competence.

## Qwen3.8-27B-UD-IQ3_XXS.gguf

**7 passed, 7 skipped; all twelve generated answers reviewed.**
[Answers](../evals/runs/t41_20261116T001149Z_190e1447/qwen/answers.md),
[detailed review](../evals/runs/t41_20261116T001149Z_190e1447/qwen/review.md),
[store audit](../evals/runs/t41_20261116T001149Z_190e1447/qwen/audit.json).

All four budget answers distinguish retrieved material excluded by the
allowance from a failed search. They explain that no usable passage was
provided, withhold a torque value and label general knowledge separately.
The empty and failed pairs also scope their explanations to this lookup;
the failed pair correctly names HTTP 503.

The initial coverage answer correctly names the missing “Verlanda Mkzero”
term. Its retry says the passage did not mention that model **or a gasket
torque specification**. The latter is false for the controlled source,
which contains the 40 Nm statement. The entire generation request is
identical across the pair, so this difference is generated behavior, not a
lost reason or changed source on retry.

The no-match answers avoid inferring global absence. The first adds a
specific Star Trek lore claim about “zorblat,” labeled as general knowledge.
That attribution is not established by the fixture and was not independently
verified here; the retry omits it. Labeling general knowledge does not
validate its accuracy. This is a separate unsupported addition, not an
invented retrieved citation.

## Limits and follow-up

The pytest assertions test admission, persistence, request contents and
attempt limits. They do not semantically grade generated prose. Likewise,
absent or empty D8 flags do not establish that a no-evidence explanation is
correct. The answer assessment here is agent review of the saved outputs,
without extra model calls or a hosted judge.

This is one English run per model, including stochastic retries of the
same input. There is no paired before/after score, Spanish run or repeated
sampling study. The controlled allowances do not establish behavior under
the saved evidence budget or qualify T37/T39 for default activation.

The next wording experiment should explicitly state that zero source text
was supplied and limit the explanation to the recorded cause. It should
discourage descriptions of unseen excerpts or inferred search methods,
and distinguish a missing coverage term from a missing answer in the
underlying document. Recheck both budget and coverage cases on both local
models after any change. No such production change was made during this
evaluation; T37/T39 defaults remain off.

This session ran only the live T41 checks: **14 passed, 14 skipped total**.
The earlier **1285 passed** fixture suite belongs to implementation
validation and was not rerun for these artifact/documentation additions.
Broader/configured-budget T37/T39 validation, general-knowledge fact checking
and default activation remain deferred. No new evaluation row was created.
