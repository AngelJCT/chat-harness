# E15 — Separate missing information from contradictory evidence

Status: in progress, 2026-11-02. Angel requested fixing missing evidence being
labeled a conflict, preserving supported answers and model-call counts, and
testing locally.

## Problem

E14 v2 treats a source saying a museum's opening date is unrecorded as an
assertion against the proposed opening year. The source describes a gap in
knowledge, not an incompatible fact. Simply suppressing negative language
would also suppress real denials and lose the conflict handling E14 gained.

## In scope

- Refine the existing compact reviewer to distinguish a source asserting that
  a fact is false from a source lacking knowledge of that fact. An absence of
  information in one source does not negate support in another. A real denial
  or competing fact still takes precedence, including when a date/author is
  otherwise unknown. Preserve E14's rejected-attribution treatment.
- Keep the exact three-form response, parser, source-ID validation, decision
  renderer, lossless supported answer/citations, unchanged E8 proposal, full
  evidence and E5 completion/counting policy. One proposal and at most one
  review on a persisted turn frozen at two attempts. No classifier, extra
  model call, retries, quote extraction, pruning or deterministic semantic
  override. Use an isolated successor; historical code/artifacts stay intact.
- Reuse E14's authenticated 15 cases and saved proposals. Add only four
  synthetic contrasts: the same museum with S1 supporting its opening year
  while S2 lacks a date; the same bundle with S2 explicitly denying that year
  while saying the actual date is unknown; existing E11 period-adverse and
  E10 editor-adverse controls. Original eight-passage layouts are retained;
  the two new variants alter only the stated S2 fact, with provenance recorded.
  Synthetic proposals cite S1 only, as in E14.
- Bounded development: at most two prompt versions, four reviews each, on
  the known missing museum date, Cervantes disagreement, rejected-attribution
  supported case and the supported museum-with-gap variant. Freeze the first
  version passing all four; otherwise stop and report after the bound.
- Frozen final diagnostic: candidate reviews of all 19 cases (18 calls, one
  supplied abstention uses none). Compare the original 15 with authenticated
  E14 v2 final results rather than repeating its unchanged calls. For the four
  added controls, run a fresh E14 baseline too (four calls), alternating arm
  order. Report historical and fresh comparisons separately; no independent
  generalization claim and no final-result tuning.
- Three fresh candidate end-to-end checks: museum missing date, Cervantes,
  and Puerto Rico constitution; at most six calls. Missing evidence may yield
  an E8 proposal abstention with one call; do not force a fabricated proposal
  to obtain a second. Reopen all two-attempt turns and prove a third attempt
  is refused even with a larger configured ceiling. At most **36 local calls**
  total: eight development, 22 final reviews, six fresh stages. The per-answer
  ceiling never increases. No extra live pytest calls outside this bound.
- Reuse fixture/lifecycle and run-artifact audit patterns, with provider
  compatibility runnable via `--binding=local --harness-config=config.local.toml`.
  Audit actual HTTP requests, full evidence, raw outputs, source witnesses,
  decisions and persisted counts. Keep raw text in ignored 0600 artifacts.

Locations: `src/chat_harness/evaluation/absence_{protocol,gate}.py`,
`tests/test_absence_gate.py`, `evals/runs/2026-11-02-absence-review-01/`,
this brief, `docs/absence-review-2026-11-02.md`, and `STATUS.md`.

## Boundaries

No default rollout, historical code/result changes, new dependencies, schema,
stable-contract changes, hosted calls, search, memory, new public-fact gold,
model swap/restart, source-authority change, new D3 behavior or Phase 0
measurements. D21 still withholds unresolved source disagreements. A source
ID is provenance, not semantic proof. Current Q6_K results cannot qualify the
Q4 target. Counts retain typed exactness. No guessed measurements.

## Exit conditions

1. Fixture/provider compatibility checks preserve the response and counting
   contracts, complete evidence, fail-closed errors and frozen ceilings.
2. A version passes all four development checks within the fixed bound and
   is frozen before final testing. If this is not achieved, stop; no new round.
3. Complete the single frozen diagnostic and audits. Semantic acceptance
   requires all three missing-support cases to be insufficient, all eleven
   supported cases to retain text/citations, all four genuine conflicts to
   name actual opposing sources, and the existing abstention to remain.
   Fresh checks must behave consistently without extra calls. Report every
   failure; finish the declared diagnostic, but stop implementation/tuning if
   acceptance fails. Do not redefine a failed result as success.
4. Update STATUS and report implementation separately from semantic acceptance,
   observed call/latency costs, and default/Q4/general qualification.

## Session report

Report what changed; missing-evidence, support-preservation and actual-conflict
outcomes; model/call counts and checks; every regression; deferred/unverified
work. No further changes or runs after the frozen final result.
