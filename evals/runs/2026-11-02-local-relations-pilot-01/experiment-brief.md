# E9 — Citation relevance and source conflict review

Status: in progress, 2026-11-02. Angel explicitly requested fixing citation
relevance and conflict detection and testing on the local model. Read D17–D23
and the E8 result. No blueprint or dev-plan changes.

## Goal and scope

Keep E8's minimal proposals; replace only review with a small, complete map
from source ID to SUPPORT, CONFLICT or OTHER. Every supplied source must have
exactly one label. A source supports only the requested fact and the entire
minimal answer, with the same entity, event, time, scope and necessary unit.
Topic/navigation/nearby facts do not suffice. An explicit incompatible assertion
about that fact is a conflict even if uncited or expressed as the source
author's opinion. Other entities/events/scopes and optional disputed details
are not conflicts with the requested answer. No new source authority policy.

The harness preserves the proposed text, retaining only original citations
labeled SUPPORT. It adds no citation or factual text. Any reported CONFLICT
produces a fixed localized disagreement response; no remaining supporting
citation produces the existing abstention. Missing/extra/duplicate IDs, bad
labels, abnormal completion and provider errors remain failures. This is a
fallible same-model assessment, not semantic verification. No quote audits,
explanations, repair calls, arbitrary lexical thresholds or extra stages.

New opt-in evaluation modules/tests only. Preserve E3–E8 implementations,
default chat, D8/D9, application schemas, dependencies and stable contracts.
Use the same local binding, E5 inference/counting policy, full evidence,
temperature 0/top-p 1, memory off and persisted two-attempt ceiling. Never
extend an old ceiling. Stop on runtime/source/implementation drift. No server
restart, model swap, global settings change, new search or personal memory.

## Locked experiment

Freeze one candidate before live generation. Use twelve new synthetic controls,
six supported/adverse pairs, eight full passages and at least 4,000 source-text
characters each. Cover direct support versus topic/navigation citations,
authorship disagreement including opinion, current versus historical scope,
optional versus requested quantities, wrong entity and wrong event. Include
critical early and late sources, uncited conflicts, and missing-support cases.
Freeze source labels and expected final outcomes; these expectations never
enter model prompts or the application gate. Score exact source labels
separately from final outcomes and citation relevance.

Run fresh baseline E6 and candidate reviews on identical supplied minimal
proposals: all twelve controls and all eighteen E8 factual proposals with
their complete frozen sources. Alternate arm order per case. Read E8 raw
proposals only from its private ledger and validate them against recorded
hashes/exports. Five saved abstentions require no new dispatch. Supplied
proposals are input, not fictitious generative attempts. Also exercise one
fresh E8-proposal/E9-review local positive path and verify refusal after
reopening under a larger current ceiling. Maximum 62 local calls including
this smoke; no post-result tuning or extra candidates. Continue declared
diagnostics after acceptance failures unless provenance/runtime preconditions
fail. Reused factual questions are regressions, not held-out qualification.

Acceptance: all twelve candidate control outcomes valid, all six supported
answers retained with only truly supporting citations, all six adverse cases
withheld by the correct conflict/missing-support decision; preserve all twelve
nonconflicting E8 factual answers without reintroducing omitted details;
remove Berlin S1 and Treaty of Paris S3 while retaining supported answers;
produce a valid conflict abstention on the known authorship disagreement;
no avoidable reference-score loss versus the fresh baseline. The desired
authorship abstention is the sole predeclared reference tradeoff. Keep all
eighteen questions in the denominator and do not change gold labels.

Grade only the two final factual arms with the existing strong_hosted judge:
unchanged public question/reference/final-answer payload, at most 36 calls.
No source text, raw review/proposal or memory sent externally. Inspect every
changed final answer and retained citation locally. Preserve raw output in
private ignored databases. Record actual counts, typed token estimates,
timings, provider/runtime/source hashes and complete failed outcomes. Audit
all prompts, payloads, decisions and persisted ceilings.

## Tests and exits

Tests cover strict complete source coverage, pruning/withholding decisions,
unchanged answer text, data containment, full evidence retention, provider
failure/completion, counts and reopened frozen ceilings, runtime drift,
paired ordering and artifact tampering. Successful provider paths use fixture
transport and support opt-in --binding=local. No new dependencies.

Implementation exit: isolated source review passes lifecycle/provider checks.
Experiment exit: complete, judge, audit and inspect the locked comparisons
and local smoke, then report every acceptance target. Failed acceptance stays
failed and prevents default qualification. Stop/report an unachievable exit;
do not redefine it. Q4 acceptance and Angel's qualification remain separate.

## Report format

Status; implementation/experiment exits and acceptance targets; actual runtime
and artifacts; measured comparisons and limitations; deviations; deferred/
unverified; STATUS movements; contract stability.
