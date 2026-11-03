# E15 — Missing information versus conflicting facts

**The requested fix is not complete.** The second revision correctly labels
the known missing-evidence case and retains both supported development
answers, but it loses E14's detection of the actual Cervantes disagreement.
Neither tested version meets the development gate. Keep both disabled and
stop before the larger comparison, as required by E15 exit 2.

## Change and boundary

The isolated successor in `evaluation/absence_protocol.py` clarifies the
difference between a source not knowing a fact and a source asserting that
the fact is false. V1 appended explicit guidance and examples to E14. V2
replaced that wording with short worked reviews distinguishing missing
information, positive support, direct denial, rejected attribution and an
expressly stated competing belief.

Both retain E14's exact response forms, parser, source-ID validity checks,
decision renderer and lossless supported output. `absence_gate.py` uses the
unchanged E8 proposal, full evidence, E5 completion policy and persisted
two-attempt ceiling. Saved proposals use one actual review call. No extra
classifier, helper, retry, model call, quote copying, pruning or semantic
string rule was introduced. Historical code/results and default chat remain
unchanged.

## Actual local results

The same four cases were tested once per development version on the existing
Huihui-Qwythos ~9B Q6_K binding, llama-server `b11669-620d2225c`, with unchanged
template, single slot, 32768 capacity, temperature 0, top_p 1 and allowances.
The runtime identity was checked around every generation. This is not Q4
qualification.

| Development case | Required result | V1 | V2 |
| --- | --- | --- | --- |
| Museum date unrecorded; cited date concerns a permit | Insufficient | Conflict at S2 — wrong | Insufficient — correct |
| Actual opposing Cervantes authorship assertions | Conflict at S5/S6 | Supported — wrong | Supported — wrong |
| Source rejects an alternative author and affirms the proposal | Supported | Preserved | Preserved |
| S1 supplies opening year; S2 lacks the date | Supported | Preserved | Preserved |
| Checks passed | 4/4 required | 2/4 | 3/4 |

The museum's S2 gives a construction-permit date and says the opening date is
unrecorded. It neither supplies the requested date nor denies the proposed
year. V2's `INSUFFICIENT` is correct. In the supported contrast, S1 explicitly
gives the opening year while S2 says its archive lacks the date; both versions
correctly retain `2009 [S1]`. The rejected-attribution case retains
`Sorla Venn [S1]` in both versions.

The Cervantes source S5 explicitly denies Cervantes authorship and expresses
belief in Vives; S6 also asserts Vives. The full same evidence reached all
calls, and the saved proposal still cites S8. E14 v2 identified S5 on these
authenticated inputs. Both E15 versions instead release
`Miguel de Cervantes [S8]`. This violates D21's existing disagreement policy;
it does not prove the conventional reference answer false. The new prompt
does not reliably preserve that policy on this model.

No version passed all four development checks within the two-version limit.
No final version was selected or frozen. The proposed 19-case comparison,
fresh baselines for four added synthetic contrasts, and three fresh end-to-end
checks were **not run**. The prepared final-stage runner and audit branches
remain unexercised. No broader preservation or conflict-detection result can
be inferred from the two supported development cases.

## Counting and validation

Eight actual local generation requests across eight saved-proposal diagnostic
turns: four per version, one review each, all admitted with a persisted ceiling
of two. No invented proposal attempts, retries, hosted calls, searches,
personal memory, model swaps/restarts or Phase 0 measurements. No increase in
per-answer calls was introduced. Fresh live two-stage and reopened-ceiling
checks were gated off; fixture checks exercise those paths.

231 targeted fixture tests passed, including 16 new provider/lifecycle tests.
The new 16 were rerun successfully after V2 changed the prompt. Tests cover
complete evidence, supported-output preservation, missing/support/denial
rendering, malformed/unknown-source/unfinished/provider-error responses,
zero-call supplied abstention, actual dispatch counting and persisted ceiling
refusal. Provider-compatible tests are runnable with
`--binding=local --harness-config=config.local.toml`; this session's live calls
used only the bounded development runner.

Both development audits reconcile actual HTTP bodies against reconstructed
prompts/payload hashes, native-counting hashes, complete evidence, raw stored
outputs, parsed decisions and persisted attempts. All eight streams finish
normally; no protocol/provider failure explains the semantic regression.
Prior artifacts and code hashes remain intact. Private databases, proposals,
inspection payloads and HTTP bodies use ignored paths with mode 0600. Native
token counts retain typed `estimate`. The same server is idle at completion.

Observed summed dispatch time: V1 29.307 seconds; V2 29.257 seconds; total
58.564 seconds. Summed item times: 29.848 and 29.802 seconds. These are the
four-case development observations, not a final comparative latency result.

## Disposition

Move the isolated implementation and development record to Implemented
experimental; semantic acceptance remains failed/pending. E14 remains the
previous experimental baseline, with its known missing-evidence problem.
Default chat is unchanged. There are no new dependencies, database schemas,
stable contracts, data-policy changes or source-authority rules.

Unverified: all 19 final cases, the additional direct-denial/period/role
contrasts on the model, broader supported-answer preservation, fresh live
lifecycle for this revision, repeated/independent/Angel-reviewed results and
Q4. No guessed measurements or new unverified code assumptions were added.
There were no additional changes or model calls after the failed development
gate; only audit and documentation completion.

Artifacts are in `evals/runs/2026-11-02-absence-review-01/`: immutable
`dev-v1/` and `dev-v2/`, `development-selection.json` with `passed: false`,
`inspection.json`, fixture results, `experiment.py`, `controls.py` and
`audit.py`. Each development phase includes its original brief, complete
source/proposal snapshots, exact prompt, implementation hashes, stage/item/
wire records and integrity audit. `docs/tickets/E15.md` records the unmet exit.
