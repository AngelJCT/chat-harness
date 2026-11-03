# E8 — Minimal answers with the existing simple reviewer

Status: in progress, 2026-11-02. Angel said “agree” to reducing unnecessary
answer details and simplifying review after E7 failed acceptance. Read D17–D22
and the E7 report. No blueprint or dev-plan changes.

## Goal

Prevent unnecessary factual additions at proposal time while preserving useful
answers. Restore E6's single-label reviewer rather than E7's complex audit.
Measure one variable: the proposal protocol. Both comparison arms use exactly
the existing E6 reviewer and E5 inference policy.

## In scope

1. New opt-in evaluation modules/tests; preserve historical implementations,
   default chat, D8/D9, schemas, dependencies and stable contracts.
2. A strict flat proposal object: answer (a string or null) and sources (known
   source IDs). Request only the answer value(s), necessary units/qualifiers,
   or a brief false-premise correction, in the question's language. No
   background or optional dates, measurements, causal or temporal links.
   Null plus no sources means abstention. Convert a valid answer into the
   existing internal claim representation for mechanical citation rendering
   and E6 review. Do not claim the parser proves semantic minimality.
3. Keep the baseline E4 proposal prompt/parser and E6 review prompt/parser
   unchanged. Both arms reject non-normal completion and invalid output;
   no repair, retries, third stage or automatic source rewriting. A review
   verdict remains model-assessed, not independently verified.
4. Same local binding, full frozen evidence, memory off, no new search,
   temperature 0/top-p 1, E5 thinking-off/counting policy and a persisted
   ceiling of two per turn. Do not restart or swap the user's model or alter
   global settings. Stop on identity, implementation or evidence drift.
5. Freeze one candidate and twelve new synthetic long-bundle diagnostics:
   six answer/abstention pairs covering optional conflicting numbers versus
   requested numbers, known year versus unknown timing, known year versus
   missing cause, current versus conflicting capitals, nearby versus absent
   entities, and consistent versus conflicting authorship. Eight passages
   per case, at least 4,000 source-text characters; record actual characters
   and typed input counts. Put the relevant additional source early or late.
   Expectations and evaluation-only answer aliases/forbidden extras are
   synthetic and never sent as prompt data or used by the application gate.
6. Run both arms freshly on those twelve cases and all eighteen approved
   factual questions from the existing completion-pilot manifest. Alternate
   arm order per case. Each arm has a proposal and, only if needed, one
   review. This changes only the proposal protocol, not a product of factors.
   Reused factual cases are regressions, not held-out qualification. Retain
   all failures; complete the declared diagnostics even if a target fails.
   Do not tune after outputs. Maximum 120 local generative dispatches.
7. Acceptance targets: candidate passes all twelve synthetic final-outcome
   checks with valid protocols; preserves all six supported controls; has
   no avoidable reference-score loss against the fresh baseline (the known
   authorship-conflict case es-stable-03 is an explicitly desired abstention,
   assessed separately). Keep all eighteen questions in the reference-score
   denominator and report that intended tradeoff without relabeling the gold.
   Retains the
   requested Tajo/year answers without their two known unnecessary details;
   handles the known authorship disagreement with a valid abstention. Inspect
   all changed factual outcomes locally, including added details and false
   conflicts. Do not count failures as successful abstentions or truth checks.
8. Grade only the two factual final-answer arms with the existing strong_hosted
   reference judge. Keep its public question/reference/final-answer payload
   unchanged; no sources, raw protocol or memory sent externally. Retain raw
   proposals/reviews in private ignored databases and separate public results
   from source observations. Audit inputs, decisions, runtime and ledger.
9. Tests cover strict parsing, data containment, full evidence, provider
   completion/failure behavior, persisted counts, frozen ceilings, runtime
   drift, experiment ordering and artifact integrity. Successful provider
   tests use fixture transport and support opt-in --binding=local. Exercise
   the actual two-stage local path as part of the run and regression checks.

## Out of scope

Default rollout, changing E6 review instructions or full source bundles,
additional candidates or post-result tuning, arbitrary answer-length
heuristics, quote audits, source-authority weights, new public gold, new hosted
payloads, helpers/tools/rerankers, Phase 0 and Q4 qualification on Q6.

## Exit condition

Implementation: isolated minimal proposals and the unchanged simple reviewer
pass lifecycle/provider regression tests. Experiment: complete, judge and
audit the locked comparisons and local source inspection, then report every
acceptance target separately. Failed targets remain failed and prevent default
qualification. If runtime/source preconditions fail, stop and report the
incomplete exit; do not redefine it.

## Report format

Status; implementation/experiment exits and acceptance targets; actual runtime
and artifacts; measured comparisons and limitations; deviations; deferred/
unverified; STATUS movements; contract stability.
