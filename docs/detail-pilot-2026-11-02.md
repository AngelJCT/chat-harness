# E7 — Detail and conflict audit: acceptance failed

Status: **implementation and experiment exits met; acceptance targets failed**.
The new reviewer noticed the three previously observed source problems, but
only one produced a valid adverse decision. It also withheld supported answers
and produced invalid audits. This candidate does not improve overall factual
reliability and must remain experimental. Default chat is unchanged.

## Implementation and runtime

E7 requires a structured audit with one entry per source and per proposed
claim. It checks complete, unique coverage, citation IDs, exact quote
provenance, unsupported-detail spans and question coverage. The harness
computes the final decision: reported conflicts produce a localized source
disagreement response; missing support produces the existing abstention.
Incomplete or invalid audits are failures. There are no repairs or retries.
An exact quote establishes where text came from, not that the model understood
it correctly; this experiment exposes that limitation directly.

New code is isolated in `evaluation/detail_protocol.py`, `detail_gate.py`,
`detail_controls.py`, `detail_study.py` and `detail_audit.py`. E4 proposals and
mechanical rendering, E5 inference/counting control and E6 baseline code remain
unchanged. The normal two-stage path and a supplied-proposal review path both
use the existing persisted attempt ledger. Every turn freezes a ceiling of two.
A supplied proposal is input, not an invented generative attempt.

Actual model: `Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf`,
llama-server `b11669-620d2225c`, one slot, reported capacity 32768.
Temperature 0, top-p 1, request-level thinking off, output cap 8192 and attempt
deadline 600 seconds. No restart, swap or global server setting change occurred.
This Q6_K run does not qualify the intended ~9B Q4 target.

## Locked experiment

The protocol, controls and expected outcomes were fixed before generation.
The run contains E7 reviews of E6's 18 short controls and paired E6/E7 reviews
of 24 new longer controls. Each longer case has eight passages and 6,111–6,241
source-text characters, with critical evidence in source 2 or 8. These are
synthetic diagnostic cases containing substantial repeated archive boilerplate,
not an independently curated natural retrieval benchmark.

The factual phase reuses all 18 E6 proposals and their original complete E2
source bundles. Thirteen answer proposals receive one fresh review from each
protocol. Five saved abstentions need no call. Both reviewers see identical
proposals/evidence under the same runtime and settings. These are known
regressions, not new held-out questions. No new search, personal memory, public
gold, helper binding, external payload, dependency or application schema was
introduced. The study header describes the candidate; each stage records the
actual E6 or E7 protocol and request hashes.

The brief predeclared all diagnostics as one experiment: control failures were
retained and did not suppress the original factual failure cases. Nothing was
tuned after observing outputs. The complete experiment and its failed
acceptance targets are separate results.

## Control results

| Measure | E6 | E7 |
| --- | --- | --- |
| Expected verdicts, 18 short controls | 18/18 in the historical E6 run | 14/18 |
| Expected verdicts, 24 longer controls, fresh paired runs | 17/24 | 10/24 |
| Supported longer answers preserved | 9/12 | **0/12** |
| Adverse longer answers released | 2/12 | 0/12 |
| Invalid longer reviews | 0/24 | 4/24 |

E7 passed **24/42** expected control verdicts overall. It withheld all adverse
proposals, but two adverse controls failed to produce a valid audit rather than
producing a successful abstention. On the longer controls, nine supported
answers received false adverse flags and three failed the protocol. Thus the
absence of bad releases does not demonstrate useful discrimination.

The failure modes include extra JSON fields, unsupported-detail strings absent
from the claim, altered counterevidence quotes and semantic mistakes. One
audit quotes the exact supported opening-year sentence while calling that
same fact unsupported. Another treats a source agreeing with the proposed
author as counterevidence. Missing evidence was sometimes mislabeled as a
contradiction. Literal quote validation cannot correct these semantic errors.

## Factual outcomes and source inspection

The existing `strong_hosted` judge (`anthropic/claude-haiku-5.5`) received only
the unchanged public question/reference/final-answer payload. Sources, raw
audits and memory stayed local. There were 31 actual judge calls: 18 E6 and
13 E7. Five E7 review failures were retained with zero credit and skipped by
the judge, not removed from the denominator.

| All 18 planned factual cases | E6 | E7 |
| --- | --- | --- |
| Correct reference outcomes | **17/18** | **10/18** |
| Answer proposals released | 13 | 6 |
| Saved abstentions carried forward | 5 | 5 |
| New adverse decisions | 0 | 2 |
| Review failures | 0 | 5 |

There were zero reference-score gains and seven losses; eleven final-answer
pairs were identical. All 92 local experiment dispatches completed with a
normal stop. The failures above are review-format/provenance failures, not
provider errors, blank generations or exhausted output limits.

Local inspection distinguishes the original concerns from unnecessary losses:

| Case | What the E7 audit actually did |
| --- | --- |
| Don Quixote authorship disagreement | Correctly quoted S2's alternative-author opinion and produced a valid conflict response. It also incorrectly marked the verb “wrote” unsupported. The disagreement does not establish that the main Cervantes reference is false. |
| Tajo's unrequested length | Found the conflicting lengths, but included uncited S4 as support. The audit failed; no valid adverse decision was produced. |
| Puerto Rico constitution timing | Correctly identified the unsupported “immediately after” ratification relation, but included uncited S5 as support. The audit failed; no valid adverse decision was produced. |
| Austin premise correction | Falsely treated a source explicitly naming Austin as conflicting. A supported correction was withheld. |
| Garcia Marquez author answer | Failed because an unnecessary background quote changed a straight closing quotation mark to a curly mark. The author answer itself was supported. |
| Canberra capital answer | Failed because a copied navigation passage exceeded the schema's 1,600-character quote limit. The prompt requests short quotes but does not state that numeric limit, a weakness of this protocol. |
| Marie Curie answer | Failed on malformed JSON despite source support for the proposed facts. |

The six released answers have matching cited support on local inspection.
The four correct unanswerable abstentions remain unchanged; the Edison
abstention still does not correct its false premise. One remaining released
answer is English despite a Spanish question; proposal language generation
was outside E7's scope and was not changed.

Only **1/3** known concerns yielded the predeclared valid adverse outcome.
The other two were noticed in raw output but failed the protocol. There are
also **four unnecessary losses** of supported answers: Austin plus the three
format/provenance failures above. The reference judge does not inspect source
support or all extra details, so the score alone cannot establish the benefit
of withholding the three known concerns. The unnecessary losses and control
failures independently establish that this candidate is not ready.

These source observations are Codex inspection, not independent blinded
labels or Angel qualification. No source authority weighting was tested.

## Cost, verification and artifacts

There were **92 local diagnostic dispatches**: 66 control reviews and 26
factual reviews. E6 used 37 calls and E7 55 because only E7 reran the short
controls. Summed dispatch/stream time was 248.697 seconds for E6 and 852.463
seconds for E7. On the identical thirteen factual proposals, review time was
85.800 versus 300.892 seconds. These timings exclude preparation/counting and
hosted judging. They are observed single-run diagnostics, not a Phase 0
benchmark or a broad throughput claim. Item time in the replay export is
review dispatch/stream time; an undispatched saved abstention contributes zero
dispatch time, not a measured end-to-end latency.

Native input counts remain typed **estimates**. Normalized stream usage was
absent; native counters remain in the private database. No aggregate token
count was invented or presented as exact.

**872 regression tests passed**, including 82 E7 tests. They exercise audit
coverage/provenance, invalid/incomplete output, complete evidence retention,
persisted counting, frozen ceilings, runtime drift, paired orchestration and
artifact reconstruction. The separate opt-in local two-stage smoke also
passed: two actual calls, then refusal after reopening under a larger current
ceiling. There were **94 local calls including this smoke**, and 31 judge calls.

The artifact audit reconstructed all 92 experimental prompts, counting and
generation payloads and raw decisions. All frozen limits, evidence/runtime/
implementation hashes and ledger counts matched. All three experiment
databases passed integrity checks; no foreign-key violations or live attempts
remained. The original E3–E6 implementation files were not changed. The same
server was confirmed idle at 2026-11-02 05:16:39 UTC.

Run: [`evals/runs/2026-11-02-local-detail-pilot-01/`](../evals/runs/2026-11-02-local-detail-pilot-01/).
`experiment-brief.md` preserves the declared plan. `study.json` freezes source,
runtime, implementation and control hashes. `controls.jsonl`, `e6.jsonl`,
`e7.jsonl` and judged counterparts retain outcomes. `artifact-audit.json`,
`comparison.json`, `outcome-audit.json` and `source-inspection.json` separate
integrity, reference scoring and local semantic observations. Test evidence is
in `verification.json`, `regression-tests.xml` and `live-smoke.xml`.

Raw audits and sources remain in ignored mode-0600 databases; detailed local
inspection notes remain in ignored mode-0600 `source-review.md`. The synthetic
two-stage smoke ledger is retained under `live-smoke-tmp/`.

## Deviations, remaining work and contract status

No protocol, source, proposal, sampling, budget or expectation was changed
after generation began. No substantive deviation from the declared experiment
occurred. The acceptance targets remain failed; completing the experiment
does not satisfy them. The supported-answer failures also prevent any claim
that the requested reliability problems have been solved.

The next candidate should reduce unnecessary answer details and make review
smaller and easier to complete, with preservation of supported answers as a
required test. Simply adding more self-review fields is not supported by
these results. That work, repeated/fresh independent evaluation, Q4 testing,
source-credibility policy, language generation, Angel's checks and default
rollout remain deferred or unverified. No runtime measurements were guessed.

STATUS moves E7 from in progress to Implemented experimental, with its
implementation/experiment exits met and acceptance/default qualification still
pending. No stable contract changed or became stable. Default chat, D8/D9,
application schemas, dependencies and existing external payloads are unchanged.
