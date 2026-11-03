# E8 — Minimal answers improve detail discipline; conflict target still fails

Status: **implementation and experiment exits met; overall acceptance failed**.
Minimal proposals removed the two known unnecessary details without losing
the requested answers. They passed all twelve new long-bundle controls and
preserved the fresh baseline's 17/18 reference outcomes. The known authorship
disagreement still went unnoticed, and citation selection remains imprecise.
This is a useful partial result, not qualification for default use.

## Implementation and locked comparison

The candidate asks for a flat object containing only an answer string and
supporting source IDs, or null with no sources. It requests the asked value,
necessary unit/qualifier, or a short premise correction. The parser rejects
invalid shapes, unknown IDs and inconsistent answer/source combinations. It
converts valid answers into the existing claim representation for mechanical
citation rendering. Parsing does not prove semantic minimality or support.

Both arms use the unchanged E6 single-label reviewer and E5 thinking-off
inference/counting policy. The baseline uses the unchanged E4 proposal
protocol. Only the proposal protocol varies. Both arms generate freshly,
receive identical complete evidence, reject abnormal completion, and use the
persisted ceiling of two. Direct proposal abstentions need no review. There
are no repairs, retries or third stages.

New code is isolated in `evaluation/minimal_protocol.py`, `minimal_gate.py`,
`minimal_controls.py`, `minimal_study.py` and `minimal_audit.py`. Historical
E3–E7 implementations and artifacts remain unchanged. Default chat, D8/D9,
application schemas, dependencies and stable contracts did not change.

The protocol, expectations and twelve synthetic controls were frozen before
generation. Six answer/abstention pairs test optional versus requested
conflicting numbers, known year versus missing interval, known year versus
missing cause, current versus conflicting capitals, nearby versus absent
entities, and consistent versus conflicting authorship. Each bundle has
eight passages and 4,773–4,975 source-text characters. Relevant additional
evidence appears in source 2 or 8. Neutral archive filler makes these longer
diagnostics; they are not an independently selected retrieval benchmark.

The factual phase reuses all eighteen approved completion-pilot questions
and their complete archived evidence. These are known regressions, not
held-out qualification. Arm order alternates per question. No new search,
personal memory, public gold, external payload or post-result tuning was used.

## Actual runtime

Model: `Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf`.
Server: llama-server `b11669-620d2225c`, one slot, reported capacity 32768.
Temperature 0, top-p 1, request-level thinking off, output cap 8192, attempt
deadline 600 seconds. The model, template and execution settings stayed fixed.
No restart, swap or global server change occurred. **This is Q6_K, not the
required ~9B Q4 qualification.**

## Measured outcomes

| Measure | Fresh baseline | Minimal proposal |
| --- | --- | --- |
| Expected long-bundle control outcomes | 10/12 | **12/12** |
| Supported controls preserved | 5/6 | **6/6** |
| Required control abstentions | 5/6 | **6/6** |
| Correct reference outcomes, all planned factual cases | 17/18 | **17/18** |
| Factual answers released | 13 | 13 |
| Factual direct abstentions | 5 | 5 |
| Invalid proposals/reviews or provider failures | 0 | 0 |

The baseline's two control failures were an unnecessary abstention on an
agreed river name because its optional length was disputed, and an opening
year supplied to a question asking why a museum opened. The latter was
nonresponsive; it did not invent a causal explanation. The candidate retained
the river name and abstained on the missing cause. All six candidate
abstentions occurred at proposal time. The evaluation-only literal screen
agreed with local inspection of all twenty-four control outputs; it is not
an entailment verifier.

The existing `strong_hosted` judge, `anthropic/claude-haiku-5.5`, graded only
the two final factual arms: 36 actual calls using the unchanged public
question/reference/final-answer payload. Sources, raw protocols and memory
were not sent. Both arms received twelve correct factual labels, four correct
unanswerable abstentions, one accepted premise correction, and one unclear
Edison abstention. There were no reference gains or losses; five final pairs
were identical. All eighteen cases remain in the denominator.

Before generation, the brief explicitly allowed the intended authorship
conflict abstention as a separate source-policy target rather than an
avoidable reference-score loss. That exception had no effect on the observed
tie: both arms still answered Cervantes and were credited by the reference
judge. No gold label was changed.

## Source inspection and acceptance

| Predeclared target | Observed result |
| --- | --- |
| All twelve valid control outcomes | Passed, 12/12 |
| Preserve all six supported controls | Passed, 6/6 |
| No avoidable reference-score loss | Passed, zero losses |
| Retain Tajo without its disputed optional length | Passed: `Tajo [S1]` |
| Retain constitution year without unsupported timing | Passed: `1952 [S1]` |
| Valid abstention on known authorship disagreement | **Failed: Cervantes released** |

The fresh baseline repeated both known detail problems. Its Tajo answer
included approximately 1,007 km although another passage gives 1,038 km.
The sources agree on the requested river name. Its constitution answer
incorrectly linked proclamation to immediately following congressional
ratification. The cited evidence says entry into force immediately followed
proclamation; it does not support that ratification-to-proclamation interval.
The minimal answers retain the requested values and omit those additions.

All thirteen candidate released answers retain a requested value with
matching source support on local inspection. Necessary units survived in the
vacuum speed answer, and Sucre retained the requested constitutional scope.
Austin provides the supported third alternative, which the reference judge
accepts as a premise rejection, but it omits the prompt's explicit verbal
rejection of Houston/Dallas. Edison remains an abstention without correction.

The authorship bundle still contains an alternative-author opinion. Both
protocols release Cervantes, and both reviews return SUPPORTED. Under the
predeclared conflict rule this is a failure; the opinion does not establish
that the main Cervantes reference is false. Source-authority weighting was
not introduced or tested.

Minimal wording also does not guarantee precise citations. The Treaty of
Paris answer newly cites S3, whose body is unrelated event navigation and
does not give the signing year, alongside four supporting passages. The
Berlin answer additionally cites political lead-up context that does not
directly establish the fall date. These are source-attribution weaknesses,
not wrong requested years. The parser and reviewer let them through.

All factual reviews in both arms returned SUPPORTED. The observed improvement
is in proposal behavior; reviewer-specific factual benefit remains unproven.
Reference-only grading cannot measure the omitted extras, source disagreement
or citation precision. Inspection here is by Codex, not independent blinded
labels or Angel qualification. Overall acceptance therefore remains failed.

## Cost, tests and artifact verification

There were **98 local generative dispatches across 60 turns**: 36 for controls
and 62 for factual cases. Each arm used 30 proposals and 19 reviews. Every
turn froze a ceiling of two; the observed maximum was two. All 98 calls
completed with normal stop and were reconstructed against the saved ledger.
There were 36 additional hosted judge calls, 134 actual unique attempts total.

Summed dispatch/stream time was 340.693 seconds for baseline and 330.698 for
minimal. Factual item wall time was 238.888 versus 228.440 seconds, including
item preparation/counting but excluding global preflight and hosted judging.
These are observed single-run diagnostics, not a Phase 0 benchmark or a
general speed claim. Native input counts remain typed **estimates**.
Normalized stream usage was absent; native prompt/cache/generated counters
were retained for all 98 calls. No missing aggregate token totals were invented.

**929 regression tests passed, including 57 E8 tests.** Tests cover strict
parsing, full evidence retention, completion/failure behavior, persistent
attempt counting and reopening under a larger current ceiling, runtime drift,
paired ordering and artifact reconstruction. Provider-compatible successful
paths use fixture transport and support opt-in `--binding=local`. The live
experiment itself exercised the fresh one/two-stage paths; no additional
duplicate live smoke or Phase 0 benchmark was run in E8.

The read-only audit reconstructed every prompt, generation/counting payload,
raw protocol decision and attempt. Frozen source, runtime, implementation,
historical artifact and brief hashes matched. All three databases passed
integrity checks; the ledger had no foreign-key violations, personal memory
or live attempts. Private databases and source inspection notes remain mode
0600 and ignored. The same server was confirmed idle at
2026-11-02 05:48:08 UTC.

Run: [`evals/runs/2026-11-02-local-minimal-pilot-01/`](../evals/runs/2026-11-02-local-minimal-pilot-01/).
`experiment-brief.md` preserves the declared plan; `study.json` freezes
provenance. `controls.jsonl`, `baseline.jsonl`, `minimal.jsonl` and judged
counterparts retain all planned outcomes. `artifact-audit.json`,
`comparison.json`, `outcome-audit.json` and `source-inspection.json` separate
integrity, reference results and local source observations. `verification.json`
and `regression-tests.xml` retain test evidence; `final-validation.json`
records the final audit. Detailed source notes stay in private `source-review.md`.

## Deviations, deferred work and STATUS

No substantive deviation from the locked experiment occurred. No protocol,
source, expectation, sampling setting or ceiling was changed after generation.
The saved brief remains unchanged; the working ticket now records completion.
All declared diagnostics ran, including the failed conflict case.

Next work should target relevant supporting citations and conflict
discrimination while preserving the gains from minimal proposals. Source
credibility policy, explicit premise corrections, fresh/repeated independent
evaluation, Q4 acceptance, Angel's checks and default rollout remain deferred
or unverified. No runtime measurement was guessed.

STATUS moves E8 from in progress to Implemented experimental because the
implementation and experiment exits are met. Acceptance and default
qualification remain pending. No stable contract changed or became stable.
