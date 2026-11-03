# E13 — Preserve neighboring section context

Status: in progress, 2026-11-02. Angel said “proceed” after E12's report
identified lost direct support and made coherent passage context the next
priority. This ticket scopes that step of the accepted harness plan.

## Problem

E12's lexical selector can choose a paragraph about a novel's plot while
omitting the immediately preceding authorship statement, or choose drafting
history while omitting the following effective-date statement. Saved page
snapshots retain heading paths and passage order, but not original HTML
paragraph boundaries. Do not invent those boundaries or semantic labels.

## In scope

- Add an opt-in section-window utility using the unchanged E12 selected
  passages. Include the immediate predecessor and successor only when they
  belong to the same source snapshot and have the same heading path. Do not
  expand snippets or cross section/source/metadata boundaries. One neighbor
  on either side is a bounded design choice, not a measured optimum.
- Merge overlapping windows in document order, keeping each original passage
  once. Preserve the priority of the earliest selected focus in each merged
  window. Every selected focus remains present; neighbors do not need to
  match the query or agree with an answer. No text rewriting or near-duplicate
  deletion inside a window. Validate focus ownership rather than accepting
  equal-looking passages from another snapshot.
- Inspect the same seven approved public E2 cases used in E12. Keep E12's
  original focus count per case and its ranking unchanged. Retain complete
  source records, stable IDs, window ordinals, omitted passages and hashes.
- Verify that both E12 support omissions are restored, the known authorship
  disagreement remains, Berlin/Paris gains remain, and original source text
  and metadata are intact. Other changed context requires inspection too.
- Use the existing E8 minimal proposal/E6 reviewer, E5 completion policy,
  source renderer, complete-evidence admission and persisted attempt ledger
  for a **bounded seven-case paired local comparison only if preflight passes**.
  Baseline = E12 field-selected passages; candidate = those same passages
  plus section neighbors. Fresh proposals in both arms; no reuse of old
  citation IDs. Model, prompts, sampling and allowances remain identical.
  Alternate arm order. At most 14 turns and 28 generative dispatches; every
  turn freezes a ceiling of two. No retries, tuning on outputs or extra runs.
- Before generation, require each complete prepared pack to fit the existing
  local proposal allowance and the original 12-passage candidate cap. Never
  truncate a window or drop a focus/source to force acceptance. Review also
  uses the existing all-passages-or-refuse guard. Record any refusal.
- Focused synthetic tests for neighbor boundaries, overlapping windows,
  ownership, preservation of contrary qualifiers, admission/persistence and
  replay. Reuse provider compatibility paths rather than add a new framework.

Locations: `src/chat_harness/search/windows.py`, focused tests in
`tests/test_search_windows.py`, existing context/evidence tests as needed,
`evals/runs/2026-11-02-section-context-01/`, this brief,
`docs/section-context-2026-11-02.md`, and `STATUS.md`.

## Boundaries

No default rollout, E12 implementation/result edits, new dependency, database
schema, model swap, server restart, hosted judging, new search, public gold,
memory behavior, authority rule, answer/reviewer prompt or release-policy
change. No D3 exception or Phase 0 measurements. The candidate is not wired
into `WebSearch.run`. There are no stable contracts in STATUS.

The comparison is diagnostic on known examples. Report observed answers,
citation support, conflict handling, abstentions, failures and latency
separately. Manual inspection against existing references is not a new
independent qualification or a substitute for D12's headline judge/human
checks. The loaded binding must be identified; a Q6 result cannot qualify Q4.
Counts keep their typed exactness. Private fetched text stays ignored and
mode `0600`; public result files contain no raw source/review payloads.

## Exit conditions

1. Context expansion restores the two known support omissions while retaining
   every E12 focus, the known disagreement and the Berlin/Paris passages,
   with full provenance and no source mutation.
2. Fixture checks cover boundaries, ownership, overlap, complete admission
   and stored replay. Existing default behavior and E12 hashes remain intact.
3. A frozen before/after artifact records all seven cases and preflight
   outcomes. If every pair passes, run the single bounded local comparison
   and audit counts/results. If preflight or an exit is unachievable, stop
   and report it; do not expand budgets or redefine the target.
4. Update STATUS and report implementation separately from factual benefit,
   any regressions and default/Q4 qualification.

## Session report

Report what changed; whether support/context was retained; observed local
outcomes if the preflight permitted generation; validation; and anything
deferred or unverified. Do not hide regressions in an aggregate score.
