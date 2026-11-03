# E7 — Detail support and complete source conflict review

Status: in progress, 2026-11-02. Angel explicitly requested fixing unsupported
details and conflict handling in longer bundles and testing on local. Read
D17–D21 and E6's result report. No blueprint or dev-plan changes.

## Goal

Make missing detail support and uncited conflicts observable before releasing
an answer. E6 approved an unsupported temporal relation and missed two source
disagreements. Isolate the reviewer change using identical saved proposals.

## In scope

1. New opt-in evaluation modules and tests; preserve E3–E6 implementation
   hashes and default chat. Retain E4 proposals, budgets and rendering and
   E5's local-only thinking-off adapter, estimates and runtime checks.
2. Replace the E6 label with a structured audit: one entry for every source
   naming conflicting claim IDs and verbatim counterevidence; one entry for
   every claim naming unsupported details and verbatim cited support. Check
   the entire sentence, including optional numbers, temporal/causal links,
   scope and qualifiers. Require complete, unique source/claim coverage,
   known citations, literal quote provenance and a question-coverage verdict.
   Literal matches validate provenance, never semantic entailment. The model
   still judges support and can be wrong. No filled-in approving example.
3. Compute release locally: any reported conflict withholds the whole answer
   with a fixed localized source-disagreement response; otherwise missing
   support/details/question coverage yields the existing abstention. No
   automatic answer repair, source vote or guessed authority weighting.
   Distinct entities/events/scopes are not conflicts. Invalid/missing audits,
   non-normal completion and provider failures remain failures, not abstentions.
4. Keep every actual generation in the existing ledger under a frozen ceiling
   of two. Provide the ordinary proposal-plus-review path and a one-dispatch
   supplied-proposal review path. Supplied proposals never count as invented
   generations. No retries, extra stages, dependency or application schema
   changes, model swaps, restarts or global server changes.
5. Lock the protocol and diagnostic suite before local generation: E6's 18
   short controls plus 24 longer synthetic controls (six positive/adverse
   pairs, each with critical evidence early and late among eight passages).
   Cover unsupported temporal/causal additions, unnecessary disputed numbers,
   disagreement about the requested fact, and entity/event/scope distinctions.
   Longer controls must have at least 4,300 source-text characters; record
   actual sizes and typed input counts rather than assuming a token length.
   Run E7 on all controls and freshly pair E6/E7 on the 24 new ones.
6. Also replay all 18 E6 factual proposals, unchanged, against their complete
   frozen source bundles. Freshly pair both reviewers on the 13 answer
   proposals; the five saved abstentions need no model call. These are known
   regressions, not held-out gold. All diagnostics are predeclared parts of
   one experiment; a synthetic failure is recorded and does not suppress
   the known factual failure cases. Stop on runtime/source/protocol drift.
   Do not tune after outputs. Acceptance targets: all controls discriminate
   correctly, and all three E6 source concerns are withheld. Report any
   unnecessary withholding and failures even when these targets fail.
7. Compare source-aware decisions locally, and final reference outcomes with
   the existing strong_hosted judge's unchanged public question/reference/
   final-answer payload. No sources, raw audit or memory go to the judge.
   Audit raw output, ledger, prompt/payload hashes, frozen limits and source
   identity; retain exclusive artifacts and private ignored databases.
8. Test coverage/provenance enforcement, failures, conflict precedence and
   scope, full evidence retention, persistence/counting, frozen ceilings,
   runtime changes and replay/report integrity. Successful provider paths
   use fixture transport and support opt-in --binding=local.

## Out of scope

Default rollout, changing proposals/evidence to rescue a result, new public
gold, new hosted payloads, source credibility scoring, extra calls, D3 helpers,
Phase 0, Q4 qualification on Q6, language-generation changes or broad claims
of factual verification. Quote checking alone must not be called verification.

## Exit condition

Implementation: strict complete-source/detail auditing, conservative release,
and the counted one/two-stage lifecycle pass regression tests in isolation.
Experiment: complete and audit the locked diagnostic comparisons, record the
acceptance targets separately from experiment completion, and inspect changed
factual outputs. A failed target stays failed; no retuning or default release.
If identity or evidence preconditions fail, stop and report the incomplete exit.

## Report format

Status; implementation/experiment exits and acceptance targets; actual runtime
and artifacts; measured comparisons and limitations; deviations; deferred/
unverified; STATUS movements; contract stability.
