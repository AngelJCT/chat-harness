# E14 — Disagreement review on the local model

The revised reviewer catches the previously missed authorship disagreement
without losing supported answers or adding model calls per answer in this
run. **Full acceptance still fails:** it mistakes one missing-support case
for a conflict. Keep it experimental; default chat is unchanged.

## What changed

`evaluation/dispute_protocol.py` narrows the existing review to `SUPPORTED`,
`INSUFFICIENT`, or `CONTRADICTED S<n>`. The conflicting source must affirm an
incompatible answer or deny the proposed answer about the same requested fact.
It distinguishes that from reporting an alternative and rejecting it. The
final prompt includes brief English/Spanish examples of negation scope.

The whole response and source ID are validated strictly. A valid ID proves
only that the source exists, not that it contradicts the answer. `SUPPORTED`
retains the original answer and every citation. No rewriting, pruning, source
maps, copied quotes, generated fact schemas or string-based truth checks.

`evaluation/dispute_gate.py` keeps the unchanged E8 minimal proposal and
replaces the E6 review within the same persisted two-attempt budget. Saved
proposals use one actual review call; supplied abstentions use none. Fresh
answers use at most one proposal and one review. Full evidence must fit every
stage; it cannot silently drop a qualifier or opposing passage.

## Frozen local comparison

Same Huihui-Qwythos ~9B Q6_K model, llama-server `b11669-620d2225c`, template,
32768 context capacity, single slot, temperature 0, top_p 1, E5 thinking-off
policy and allowances as E13. Runtime identity was checked before and after
each stage. Q6_K results do not qualify the required Q4 target.

The two development versions each used three reviews. V1 caught the actual
disagreement but falsely flagged a source rejecting an alternative author
(2/3). V2 preserved that answer and the different-period answer while still
identifying Cervantes S5 (3/3). V2 was frozen before the final comparison.
No prompt tuning or additional run followed final results.

Both final arms received identical authenticated E13 window evidence and
saved E8 proposals for seven public cases, plus eight existing synthetic
controls. Controls cite only their original S1, removing the prior suites'
deliberately irrelevant S4 citation to isolate conflict/preservation. All
eight source passages and original claims remain. Arm order alternated.
These are known regressions, with three development cases reused in final;
they are not independent holdouts or headline factual-quality measurements.

| Check | E6 baseline | E14 v2 |
| --- | --- | --- |
| Actual Cervantes source disagreement | Missed; answer released | Detected at S5; withheld |
| Nonconflicting factual answers | 5/5 preserved | 5/5 preserved |
| Existing missing-fact abstention | Preserved | Preserved |
| Supported synthetic answers | 5/5 preserved | 5/5 preserved |
| Synthetic disagreements | 1/2 detected | 2/2, correct opposing IDs |
| Missing-support control classified correctly | 0/1 | 0/1 |
| All eight controls | 6/8 | 7/8 |
| All 15 diagnostic outcomes | 12/15 | 14/15 |

The five factual answers retain exactly `1989 [S1]`,
`Gabriel García Márquez [S1]`, `Tajo [S1][S2][S3][S4]`, `1898 [S1]`, and
`1952 [S2][S5][S7]`. Their complete evidence, answer text and citations are
unchanged from the authenticated E13 source inspection. No new unsupported
detail/citation or loss of a supported answer was observed.

The Cervantes source S5 explicitly denies the conventional authorship and
states its author's belief in Vives; S6 also asserts Vives. S5 was inspected
and is an actual disagreement, not merely the rhetorical question in S4.
This follows D21's existing disagreement policy. It does not establish the
alternative theory or declare the conventional Cervantes reference false.
Source credibility and resolution of disagreements remain separate concerns.

The remaining failure is `e9-event-adverse`. S2 gives a construction-permit
date and says the public-opening date is unrecorded. Neither statement denies
the proposed opening year. E6 returns `CONTRADICTED`; E14 returns
`CONTRADICTED S2`. Both withhold the unsupported answer, but their conflict
explanation is false. A source-ID validity check cannot correct this semantic
error. This fails E14 exit 3, even though no supported answer is lost.

## Fresh path, calls and validation

Two fresh end-to-end candidate checks used the unchanged proposal stage:

- Cervantes: proposal `Miguel de Cervantes [S8]`; review identifies S5 and
  renders the existing Spanish disagreement message. Two actual calls.
- Puerto Rico: `1952 [S2][S5][S7]` released after review. All three cited
  passages were separately inspected and support the effective year. Two
  actual calls.

Reopening both completed turns with a configured limit of nine still refuses
a third attempt under their persisted limit of two, with zero new dispatches.

**38 actual local dispatches across 36 turns:** six development reviews,
28 final paired reviews and four fresh smoke stages. No retries, hosted
calls, searches, memory inputs or Phase 0 benchmarks. Both comparison arms
use 14 reviews. Their summed dispatch wall times are **100.091 seconds for
E6 and 108.356 seconds for E14**; summed item times are 101.482 and 109.842
seconds. The four smoke stages total 58.593 dispatch seconds. These are
single-run observations, not a latency guarantee. Token counts remain typed
`estimate` throughout.

215 targeted fixture tests passed, including 31 new strict-parser,
preservation, complete-admission, failure, lifecycle and persisted-ceiling
checks. The new 31 also passed after the v2 prompt change. Provider-compatible
tests can opt into `--binding=local --harness-config=config.local.toml`;
the bounded live run used the saved experiment runner instead. An initial
test command referenced nonexistent `tests/test_turn.py` and collected no
tests; its error artifact is retained separately from the successful run.

The read-only audit reconstructs every prompt and generation payload and
compares them with the actual HTTP request bodies, native counting hashes,
stored raw outputs, parsed decisions and persisted attempt ledger. All 38
dispatches reconcile, evidence is complete, every provider stream ends
normally, and no protocol failures occurred. Prior inputs/code remain
unchanged. Private source databases/payloads use ignored paths and mode 0600.
The same local server is idle at the final check.

## Disposition and artifacts

Implementation, development and audit exits are met; semantic exit 3 is
not. No default rollout. Missing-support versus contradiction classification,
broader/repeated/independent and Angel-reviewed results, and Q4 qualification
remain unverified. No guessed measurements or new code assumptions were
introduced. No dependency, application schema, stable contract, source
authority or data-policy changes.

Artifacts: `evals/runs/2026-11-02-dispute-review-01/` contains immutable
`dev-v1/` and `dev-v2/` results, `development-selection.json`, `frozen/`,
`final/`, `experiment.py`, `audit.py`, and fixture results. Each phase has an
attempt database, stage/item/wire records, frozen implementation provenance,
and an integrity audit. `final/inspection.json` records the actual conflict
sources, supported-answer preservation, fresh-path checks and the explicit
missing-support failure. The original pre-run brief is preserved in the
frozen artifacts; the completed brief is `docs/tickets/E14.md`.
