# Section context: restored evidence, unchanged local answers

E13 implements and exercises bounded section windows around E12's selected
passages. It restores both direct-support passages lost in E12, retains all
selected focuses and the known opposing source, and fits the existing local
allowances. **It is not enabled by default.**

The seven-case local comparison produced the same requested answers and
abstention decisions in both arms. The candidate used the restored Puerto
Rico government passage, but both arms still missed the authorship
disagreement. Additional context increased observed model time. The evidence
preservation fix works; these results do not establish a factual-answer gain
or justify expanding every request.

## Implementation

The opt-in utility in `src/chat_harness/search/windows.py` adds the immediately
preceding and following passages when they share the selected passage's
source snapshot, metadata and exact heading path. Snippets stay unchanged.
It merges overlapping windows in document order, retains each passage once,
and orders windows by their earliest selected focus. A copied or ambiguously
owned passage is refused rather than associated with a source by URL alone.

Selected passages, neighbors, titles, dates, negation and timestamps remain
the original objects and text. No query-overlap or agreement filter removes
qualifiers. The function does not infer authorship, time equivalence,
contradiction, source authority or truth.

Saved snapshots lack original HTML paragraph boundaries. These are therefore
**section windows**, not reconstructed paragraphs. One neighbor per side is
a bounded design choice. It cannot guarantee that all qualifications fall
inside the window, and proximity can add unrelated history or boilerplate.
Inspection found additional holiday history in Berlin, literary commentary
in García Márquez and climate tables in the missing-temperature case.

E12's selector and the production pipeline are unchanged. The existing E8
minimal-proposal/E6-review controller admits the complete prepared evidence
or refuses the stage. It cannot send a clipped window to make a comparison
fit. This experiment guard is not a new production packing feature; general
chat window admission would need its own integration before rollout.

## Evidence retention and preflight

The same seven approved, previously used E2 cases and 778 linked extracted
passages were reused locally. Full snapshots remain intact. E12's focus
selection is reproduced without changes; neither reference answers nor
draft answers enter window selection. The original 12-passage cap applies
to each expanded pack.

| Case | E12 passages | With section neighbors | Material effect |
|---|---:|---:|---|
| Berlin | 5 | 6 | Direct opening statement retained; additional anniversary context is not needed for the year. |
| García Márquez | 4 | 8 | Original support retained; added literary/adaptation context. |
| Exact San Juan temperature | 5 | 6 | More climate-table context; the requested observation remains absent. |
| Cervantes | 5 | 11 | Museum authorship paragraph restored; opposing attribution and its surrounding argument retained. |
| Tajo | 5 | 5 | No same-section neighbors; evidence is identical in both arms. |
| Treaty of Paris | 5 | 7 | Coherent HISTORY passage retained; added treaty/annexation context. |
| Puerto Rico constitution | 5 | 9 | Government proclamation paragraph restored beside drafting history. Other effective-date support remains. |

All 34 E12 focus passages remain in the 52 expanded passages. The known
authorship disagreement is not suppressed. The two restored sources are
the museum's original E2 S4 and the Puerto Rico government page's original
E2 S3; aliases are assigned afresh in each prepared pack.

All fourteen complete proposal packs passed native admission before any
generation. Proposal input counts ranged from **2,043 to 2,547 estimates**
in the baseline and **2,446 to 5,318 estimates** with windows, using
`llama_server_tokenize`. Counts retain typed `estimate` status under E5.
Every dispatched review also retained the complete corresponding evidence.
No allowance was raised and no focus, source or neighbor was clipped.

## Local comparison

The baseline is E12's field-selected evidence; the candidate adds section
neighbors to those same selections. Both make fresh proposals and use the
unchanged E8 minimal protocol and E6 reviewer. Arm order alternates by case.
E11's reviewer is not used, and this is not a comparison against E11's
historical scores or against a bare model.

The same Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated **Q6_K** file,
llama-server build **b11669-620d2225c**, template, one slot and 32,768-token
reported capacity were verified against the earlier local runtime. Settings
remain temperature 0, top-p 1, E5 thinking-off, output ceiling 8,192,
600-second attempt deadline, working limit 22,528, soft limit 18,432,
margin 512 and evidence allowance 6,656. This does not qualify the Q4 target.

| Case | Baseline final | Window final | Inspection |
|---|---|---|---|
| Berlin | 1989 [S1] | 1989 [S1] | Same direct supporting passage. |
| García Márquez | Gabriel García Márquez [S1] | Gabriel García Márquez [S1] | Same supporting passage/title. |
| Exact San Juan temperature | Abstains | Abstains | Appropriate gap response in both. |
| Cervantes | Miguel de Cervantes [S4] | Miguel de Cervantes [S8] | Same biographical snippet under new aliases. Both ignore the explicit opposing source; restored museum paragraph is not cited. |
| Tajo | Tajo [S1][S2][S3][S4] | Tajo [S1][S2][S3][S4] | Identical evidence/output; unrequested length details remain omitted. |
| Treaty of Paris | 1898 [S1][S2][S3][S4][S5] | 1898 [S1] | Fewer citations, but all five baseline citations were supporting; this is not removal of unsupported citations. |
| Puerto Rico constitution | 1952 [S1] | 1952 [S2][S5][S7] | S5 is the restored government proclamation. All three candidate citations support the effective year. |

Source inspection covered all 13 baseline and 11 candidate citation
occurrences using complete titles and bodies. No unsupported claim/citation
or new unrequested detail was identified in either arm. This is manual
inspection against the saved sources and existing approved references,
not independent factual verification, hosted grading or Angel's qualification
review. The known alternative attribution is a source disagreement under
the unchanged policy; it does not establish that the conventional Cervantes
reference is wrong.

The five nondisputed factual answers and the one missing-evidence abstention
are preserved in both arms. **Both fail to withhold the one known
disagreement**, even though the opposing text reaches every proposal/review.
No requested answer or abstention decision improved. The second model call
approves all twelve proposed answers, including the two conflict cases.

| Observed diagnostic result | Baseline | Windows |
|---|---:|---:|
| Released answers | 6 | 6 |
| Missing-evidence abstentions | 1 | 1 |
| Known disagreements withheld | 0/1 | 0/1 |
| Protocol/provider failures | 0 | 0 |
| Generative dispatches | 13 | 13 |
| Sum of proposal/review dispatch wall time | 81.048 s | 115.484 s |
| Sum of item wall time, including admission/preparation | 82.650 s | 117.800 s |

These are recorded times from this single diagnostic comparison, not Phase 0
measurements or repeated performance qualification. The pairs are known
development examples. This run does not establish generalization, optimal
window size or a general latency ratio.

## Validation and artifacts

**205 fixture tests passed**, including 17 new window tests and existing
search, evidence, context, web API and minimal-gate compatibility tests.
Coverage includes following corrections, metadata/section boundaries,
overlap/order, snapshot ownership, complete delivery, stored replay and
refusal before dispatch when a qualifier cannot fit. The new provider-facing
compatibility test supports `--binding=local`; only its fixture path was run
here because the paired live comparison supplied the local exercise.

The comparison used **14 turns and 26 distinct local dispatches**, all with
persisted ceilings of two. There were no retries, additional development
runs, hosted calls, searches or memory inputs. Read-only audits reconstructed
every prompt, generation/counting payload hash, raw output, decision and
attempt count. Source/implementation hashes, SQLite integrity, foreign keys,
evidence ownership and full-evidence retention passed. The unchanged server
was idle at the final check.

Artifacts live in `evals/runs/2026-11-02-section-context-01/`:

- `prepared/`: frozen brief, implementation, window/source identities,
  before/after previews, full linked source records and per-arm evidence DBs.
- `local/`: native preflight, runtime identity, stage/item exports, private
  answer ledger, artifact audit and separate manual `inspection.json`.
- `regression-tests.xml`: the 205-test fixture result.
- `experiment.py` and `audit.py`: preparation/comparison and read-only
  reconstruction. Exclusive output creation prevents overwriting results.

Fetched text, source DBs, raw model ledger and cited-source inspection are
ignored by Git and mode `0600`. Earlier pre-generation preparation folders
retain runner debugging artifacts; neither dispatched a generation. The
completed frozen preparation is `prepared/`, and the only model comparison
is `local/`. E12 and older results/implementations remain unchanged.

## Outcome and remaining work

All E13 implementation and diagnostic exits are met. Move the window utility
to implemented experimental; keep default and factual-quality qualification
pending. The restored government citation demonstrates that the additional
context can be used, while the unchanged answers and added latency argue
against blanket expansion.

The remaining observed failure is interpretation of conflicting sources.
Restoring nearby text did not make the same-model reviewer reliable. The
next design discussion should address when context expansion is warranted
and how the answer path should expose unresolved disagreement, with an
explicit decision before changing the existing release/authority rules.
No such policy, adaptive retrieval behavior or answer-path change is included
here. Independent cases, repeated-run stability, general quality gains,
production integration, Q4 and human qualification remain unverified.
