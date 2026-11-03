# E11 — Immutable evidence spans, fact scope and failure isolation

Status: in progress, 2026-11-02. Angel said “proceed” after E10's failed
acceptance and its next priorities. Read D17–D25. Do not edit the blueprint.

## Scope

Keep E8 minimal proposals, full original title/body/metadata, E5 inference,
the current local model, and persisted two-attempt ceilings. Review may use a
lossless deterministic span catalog instead of asking the model to copy text.
Require a complete per-source map. For each selected span, assess whether it
addresses the same requested fact before assessing agreement. Only a same-fact
disagreement can be treated as a conflict. Selection and scope judgments remain
fallible model assessments, not independently verified entailment.

Development version 1 completed with 1/18 checks passed. Before version 2,
add a bounded private fact-reading note before the two judgments, plus the
existing local server's request-level JSON output constraint. It requires all
source keys, valid source-owned span IDs and field types; it cannot establish
factual correctness. This stays local-only, adds no stage, and does not alter
the E8 proposal, E9 baseline, hosted judge payload or global server settings.
The installed build's documented schema constraint is not prompt injection;
E5 counting remains ESTIMATE. Preserve and audit version 1 using its own
saved protocol. Source: llama.cpp 620d2225c `grammars/README.md` and server
README. No after-the-fact repair or silent unconstrained fallback.

Development version 2 completed with 5/18 checks passed and 18/18 valid maps.
Before the final development version, replace verdict booleans/private notes
with extracted subject, property, observation time, value and explicit-denial
fields. The harness compares canonical keys and values after Unicode/case/
whitespace normalization. The target subject must occur in the question and
the target value must preserve the original minimal claim. This deterministic
comparison does not verify extraction, aliases, entailment or source truth.
Keep versioned parsing/schema reconstruction for both saved earlier runs.
No new stage, payload policy, dependency or post-freeze tuning.

Validate span ownership and IDs. A broken reference in an entry explicitly
classified as supporting evidence contributes no support, with the rejection
recorded. Other valid original citations may preserve the unchanged answer.
An invalid reported conflict, unknown scope/schema, missing source or malformed
review must not silently disappear: refuse release. Do not rewrite answers,
add citations, retry/repair outputs, change source authority rules, select
lexical thresholds or extend ceilings. Test these isolation boundaries.

New evaluation modules/tests only. Preserve E3–E10 code and artifacts, default
chat/UI, D8/D9, schemas, dependencies, stable contracts and data policy. No
helper/reranker, new search, personal memory, server restart/model swap or
global setting changes. The existing hosted judge receives only the established
public question/reference/final-answer payload.

## Local development and frozen comparison

Use the eighteen known E10 synthetic controls for up to three saved development
versions (at most 54 review calls). Save code/instruction versions, raw private
outputs, decisions, prompts/payload hashes and attempts. Revisions based on
these diagnostics must precede the final freeze. Development is not qualification.

Author six additional synthetic transfer cases before development, and keep
them unused by the model until final evaluation. After selecting a candidate,
freeze it and compare fresh E9 reviews against the candidate on all 24 controls
and all 18 approved E8 factual proposals. E9 is the stronger preservation
baseline; retain E10's existing result for context. Alternate arm order, keep
complete evidence and identical sampling/budgets, and stop on source/runtime/
implementation drift. Five saved abstentions need no call. Only the review
pipeline varies. No tuning after final evaluation starts.

Run one fresh proposal/review live smoke and reopened-ceiling refusal. At most
135 local generative calls across this milestone (54 development, 74 paired
reviews, 2 smoke at the planned maximum), and at most 36 existing-payload judge
calls. Every actual dispatch counts, including failures. No imaginary proposal
attempts for supplied inputs and no retried failed cases.

Final selection before paired evaluation: version 3, unchanged from its saved
development implementation. It passed 11/18 combined checks versus 1/18 and
5/18, preserving 7/9 supported answers with relevant citations versus zero
for both earlier versions. It is not qualified: 2 invalid target extractions,
2 false conflict labels, and only 1/6 genuine disagreeing sources detected.
The final comparison must expose this tradeoff; no further tuning is permitted.

## Acceptance and exits

Targets: all 24 synthetic outcomes valid and correct; all twelve supported
controls kept with only supporting citations; all eight genuine conflicts
detected; all four missing-support cases distinguished. Preserve all twelve
nonconflicting factual answers, including E10's Tajo/dodecagon regressions;
prune Berlin S1 without losing 1989; retain the known authorship-conflict
response. No avoidable reference loss. Authorship abstention is the sole
allowed reference tradeoff. All eighteen cases remain in the denominator.
Do not demand removal of Paris S3: its supplied title includes the event/year.

Implementation exit: fixture/lifecycle/provenance/isolation/counting checks
pass, with successful provider paths supporting opt-in --binding=local.
Experiment exit: documented development, full frozen comparison, applicable
reference grading, complete source/quote/span inspection, artifact/ledger
audits and live smoke. Report acceptance separately; failures forbid default
qualification. Do not change targets after results. Q4 and Angel's independent
checks remain unverified; no Phase 0 results.

## Report

Status; implementation/experiment exits and acceptance targets; actual runtime,
artifacts, comparisons and failure causes; development changes/deviations;
deferred/unverified items; STATUS movement and stable-contract status.
