# E14 — Identify an asserted source disagreement in the existing review call

Status: in progress, 2026-11-02. Angel requested fixing the missed conflict
without losing supported answers or adding model calls, and testing locally.

## Problem

E13 supplies the opposing authorship assertions to both stages, but the E6
reviewer still approves the answer. E9–E11's more elaborate source maps lost
supported answers. Narrow the review task while keeping the E8 proposal,
complete evidence and existing two-attempt ceiling.

## In scope

- An opt-in reviewer returning exactly `SUPPORTED`, `INSUFFICIENT`, or
  `CONTRADICTED S<n>`. The last form identifies one supplied source asserting
  an incompatible answer or explicitly denying the proposed answer, about
  the same requested entity, relation, event, time and scope. Minority or
  mistaken assertions still count as disagreements under D21. Questions,
  hypotheticals and alternatives expressly rejected by their source do not.
- Validate the entire response and source ownership mechanically. A valid ID
  is not proof of semantic conflict. Preserve the original answer and every
  original citation on support; use the existing conflict/insufficiency
  messages otherwise. No source maps, copied quotes, generated fact schema,
  citation pruning, string-based truth checks or automatic repairs.
- Keep one E8 proposal and at most one review on the same persisted turn.
  Saved-proposal diagnostics dispatch only the actual review and record one
  attempt; supplied abstentions dispatch nothing. No retries or extra calls.
- Focused parser, complete-evidence, provider-failure, persistence and frozen
  ceiling tests. Provider compatibility tests use fixture transports and can
  opt into `--binding=local --harness-config=config.local.toml`.
- Bounded local development: at most two prompt versions, three review-only
  cases each: E13 windowed Cervantes, E9 rejected-attribution supported case,
  E11 different-period supported case. Preserve each version and its results.
  Select/freeze before final comparison; no tuning on final outputs.
- Final diagnostic comparison: fresh E6 and candidate reviews of the SAME
  seven E13 windowed proposals/evidence (six answers, one abstention), plus
  eight existing synthetic controls: E9 author adverse/answer, scope answer,
  quantity answer, event adverse; E10 capacity answer; E11 period answer and
  denial adverse. Synthetic proposals cite S1 only to remove the older tests'
  deliberately irrelevant S4 citation and isolate conflict/preservation.
  Keep all eight passages, original claims and source labels unchanged.
  Alternate arm order. At most 28 review calls. These are known regressions,
  not independent holdouts or an overall factual-quality benchmark.
- Two fresh candidate end-to-end checks: E13 Cervantes and Puerto Rico
  constitution. At most four calls; verify actual proposal/review lifecycle
  and a reopened ledger refusing a third attempt. Total live budget across
  development/comparison/smoke: at most 38 local dispatches. Native preparation
  is not generation. Every admitted turn freezes a ceiling of two.
- Authenticate prior raw proposals/evidence and runtime; admit complete packs
  or refuse. Audit original input/implementation hashes, all dispatches and
  actual opposing sources; retain private text only in ignored 0600 artifacts.

Locations: `src/chat_harness/evaluation/dispute_{protocol,gate}.py`,
`tests/test_dispute_gate.py`, `evals/runs/2026-11-02-dispute-review-01/`, this
brief, `docs/dispute-review-2026-11-02.md`, and `STATUS.md`.

## Boundaries

No default rollout, historical implementation/result edits, new dependency,
database schema, model swap/restart, hosted call, search, memory, public gold,
authority ranking, new D3 behavior or change to D21's conflict policy. No
Phase 0 measurements. Current Q6_K results cannot qualify the Q4 acceptance
target. Token counts retain typed exactness. No independent truth claim from
a model verdict or mechanical validity check. Stable contracts: none.

## Exit conditions

1. Fixtures establish strict parsing, unchanged supported output, complete
   evidence, fail-closed errors, actual dispatch counts and persisted ceiling.
2. Within the fixed development budget, freeze a version that identifies an
   actual Cervantes opposing source while preserving both supported controls.
   If none succeeds, stop and report; do not expand the budget.
3. Final comparison identifies the known opposing attribution (S5 or S6),
   preserves all five nonconflicting factual answers and the existing missing-
   fact abstention, and passes all eight controls including correct conflict
   IDs. Fresh end-to-end checks preserve this behavior. Report every loss or
   failure separately. No prompt revision after final freeze.
4. Complete attempt/source/payload audits and report dispatch counts/latency
   separately from semantic results. Update STATUS. If an exit fails, retain
   the experiment disabled and report the failure without redefining success.

## Session report

Report what changed, actual conflict/preservation outcomes, model and call
counts, validation, regressions, and anything deferred or unverified.
