# E11 — Immutable spans and scoped fact extraction

Status: completed experimentally, 2026-11-02. **Acceptance failed.**
Implementation and experiment exits are met. Default rollout remains deferred.
Ticket: [E11](tickets/E11.md); decision D25. This is an opt-in experiment.

## What changed

The E11 reviewer receives every original title/body character in a lossless,
addressable span catalog, with original metadata. It selects source-owned span
IDs, avoiding E10’s quote-copy failures. The selected version extracts subject,
property, observation period, value and explicit denial. The harness compares
canonical keys and values using Unicode, case and whitespace normalization.
The target subject must occur in the question, and its value must preserve the
original minimal claim. These checks protect provenance and answer identity;
they do not verify extraction, aliases, entailment or truth.

Only original citations with model-assessed support survive. An invalid
reference classified as support removes that support alone; another valid
original citation can preserve the unchanged answer. Invalid counterevidence,
missing sources, unknown structure or changed targets block release. The
review cannot add a citation or rewrite an answer. There are no repair calls.

Local review requests use JSON output constraints for complete source maps,
source-owned addresses and field types. The installed runtime documents this
as an output constraint, not prompt injection; input counts retain E5’s typed
ESTIMATE status. Both constrained versions were exercised on the local server.
See the [installed-revision grammar documentation](https://github.com/ggml-org/llama.cpp/blob/620d2225c/grammars/README.md#json-schemas--gbnf)
and [server documentation](https://github.com/ggml-org/llama.cpp/blob/620d2225c/tools/server/README.md).
The constraint does not establish factual correctness.

Implementation lives in new `src/chat_harness/evaluation/span_*.py` modules
with `tests/test_span_*.py`. E3–E10 implementations and results, default chat/UI,
schemas, dependencies, stable contracts, D8/D9 and source-authority policy are
preserved. No new search, personal memory, helper or reranker was used.

## Runtime and comparison design

The existing local binding serves Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated
**Q6_K**, build **b11669-620d2225c**, one slot with capacity **32,768** read from
server metadata. This is not the approximately 9B Q4 acceptance target.
Temperature 0, top-p 1, output ceiling 8,192, deadline 600 seconds; working limit
22,528, soft limit 18,432, safety margin 512, evidence allowance 6,656, memory
allowance 1,024. These are runtime/configuration values, not measured quality
claims. E5 thinking-off rendering/counting policy and frozen two-attempt
ceilings remain unchanged. No server restart, model swap or global setting
change occurred.

Three development versions used only the eighteen known E10 controls. Six
additional transfer controls were authored before development and first sent
to the model in the final comparison. Their pairs cover transcript timestamps,
observation periods, and rejected attribution versus explicit denial.

The final candidate was selected before evaluation. Fresh E9 and E11 reviews
receive the same supplied E8 minimal proposals and complete evidence, with
alternating arm order. There are 24 synthetic controls and all 18 factual
regressions per arm. Five saved abstentions per arm require no generation.
Only the review pipeline varies; supplied proposals do not invent a counted
proposal dispatch. The existing reference judge receives only the established
public question/reference/final-answer payload, never source text or reviews.

## Development results and selection

| Version | Combined checks /18 | Valid reviews /18 | Supported answers released /9 | With relevant citations /9 | Actual disagreeing sources detected /6 | False conflict labels |
|---|---:|---:|---:|---:|---:|---:|
| v1: span plus two verdict flags | 1 | 11 | 6 | 0 | 1 | 2 |
| v2: fact note and constrained flags | 5 | 18 | 5 | 0 | 5 | 9 |
| v3: explicit fact fields and code comparison | 11 | 16 | 7 | 7 | 1 | 2 |

All three runs used exactly 18 review calls. Earlier code snapshots, prompts,
raw private outputs and decisions remain reproducible by versioned audits.
Version 2 removed structural/ID errors but often contradicted its own accurate
fact notes in the subsequent verdict flags. Version 3 improved citation pruning
and preservation. It still misattached negation to affirmative alternatives,
wrongly denied a positive authorship conclusion, and produced two invalid
target extractions. One conflict outcome passed by withholding for the wrong
source; outcome correctness and actual conflict-source detection are distinct.

Version 3 was selected unchanged for its higher combined checks and clean
supported-answer retention. The selection explicitly records the conflict
regression. No tuning is allowed after the frozen comparison begins.

## Final results and acceptance

The frozen comparison did not improve factual answers. It improved several
synthetic citation/scope outcomes while sharply reducing genuine conflict
detection and losing seven supported factual answers.

| Measure | E9 baseline | E11 v3 |
|---|---:|---:|
| Combined synthetic checks | 8/24 | 15/24 |
| Supported controls released | 2/12 | 10/12 |
| Supported controls with relevant citations | 1/12 | 10/12 |
| Genuine conflict cases withheld with conflict reason | 7/8 | 2/8 |
| Actual disagreeing sources detected | 7/8 | 1/8 |
| Missing-support cases correctly distinguished | 0/4 | 3/4 |
| False conflict labels across controls | 19 | 2 |
| Exact complete source maps | 4/24 | 14/24 |
| Nonconflicting factual answers preserved | 12/12 | 5/12 |
| Reference-correct outcomes (all cases retained) | 16/18 | 9/18 |
| Invalid reviews, controls plus factual | 0/42 | 6/42 |
| Actual review calls | 37 | 37 |
| Sum of observed review dispatch time | 289.256 s | 708.365 s |

All dispatched provider calls completed normally. Candidate invalid reviews
comprise two controls and four factual cases, not provider failures. The five
saved abstentions in each factual arm made no call. Four failed candidate
factual reviews were not sent to the judge, but remain in the denominator of
18. There were no reference gains and seven avoidable losses. These are one
run’s observed durations, not Phase 0 measurements or a performance guarantee.

The six previously unused transfer controls passed 4/6 for E11 versus 2/6 for
E9. E11 kept all three supported transfer answers with relevant citations and
correctly rejected the wrong observation period. It missed both new genuine
conflicts, including an explicit denial with unidentified authorship.

The apparent 2/8 conflict-withholding result overstates detection: in the
capital control, E11 withheld for a false conflict at S4 while missing the
actual disagreement at S8. Only the prize-year control’s disagreeing source
was correctly detected. In other cases, it attached `denies=true` to the
asserted alternative instead of the denied value. In the explicit-denial
transfer case, it extracted the value “unidentified” instead of the denied
author. Those errors made real counterevidence disappear from comparison.

### Factual source inspection and losses

Complete title/body records, all candidate fact fields and selected spans,
and both final answers were inspected locally for every factual pair.

| Lost answer | Observed cause |
|---|---|
| Berlin, 1989 | Source time fields become 1989 while target time is empty, removing genuine support along with unrelated citations. S1 still misreads visa-policy history as the fall. |
| García Márquez | Surname-only and unaccented variants are treated as different values and therefore false author conflicts. |
| Tajo | The extracted subject is the answer, absent from the question, so the review is rejected. The transcript span itself correctly preserves timestamps. |
| Austin | The model translates the target subject into English, violating the exact phrase required from the Spanish question. |
| Exact speed of light | The target phrase omits the article “a” in “in a vacuum,” failing the question-substring check. Equivalent number/unit notations also remain unnormalized in source values. |
| Puerto Rico, 1952 | The answer year is incorrectly used as an observation time, losing direct effective-year support. |
| Sucre | An English target paraphrase is absent from the Spanish question, so valid constitutional-capital evidence is rejected. |

E11 preserves Canberra, Marie Curie, Paris 1898, dodecagon 12 and El Bosco with
supporting original citations. Dodecagon recovers from E10’s false conflict;
Tajo still fails, now for a different reason. Both arms correctly report the
known Cervantes source disagreement under the unchanged source-authority
policy. This does not dispute the conventional reference attribution.

Berlin S1 disappears only because the entire answer is withheld; the target
of pruning it **without losing 1989 is not met**. The only released factual
answer with pruned citations is Canberra: E11 removes S3/S4 even though both
support the answer, while retaining valid S1/S2. There is no demonstrated
removal of an unsupported citation from a released factual answer.

Paris S3 remains relevant because its supplied title states the event and
1898; E11 selects that title correctly. Paris S5’s selected fragment is only
“Dec.”, though the complete source supports the answer. Curie’s uncited S2
question is incorrectly labeled support. These show why a valid span address
and canonical key equality cannot be treated as entailment verification.
No live invalid-span support rejection occurred; isolation was exercised by
fixture tests, while constrained live output used valid span IDs.

The predeclared targets for all 24 outcomes, all 12 clean supported controls,
all eight genuine conflicts, all four missing-support cases, factual
preservation, Berlin pruning and no avoidable reference loss failed. The
known authorship-conflict response and dodecagon recovery succeeded. Overall
acceptance remains failed; E11 must stay opt-in and experimental.

## Validation and limits

The full fixture regression suite passed **1,183 tests**, including **121 E11**
tests. Coverage includes lifecycle/persistence/counting, full-evidence delivery,
provider payload compatibility, source ownership, local support failure
isolation, invalid counterevidence, scope/time differences, denial, target
identity and audit tampering. Successful provider paths are runnable with
`--binding=local --harness-config=config.local.toml`.

The fresh local proposal/review smoke passed, with exactly two actual
attempts. Reopening the turn after increasing the configured limit to nine
still refused a third attempt before provider dispatch. Read-only audits
reconstructed all development and paired review prompts/payloads, raw results,
source catalogs, gate outcomes and ledger entries. Historical implementation
and artifact hashes are unchanged. Database integrity, foreign keys, private
file permissions/ignore rules and whitespace checks passed.

Actual totals: **54 development + 74 paired + 2 smoke = 130 local calls**;
**32 hosted judge calls** (18 baseline, 14 candidate), **162 distinct attempts**.
All local turns retained a frozen ceiling of two. Native counter records are
present for all 130 local attempts; admitted input counts remain ESTIMATE.
The same Q6_K runtime was idle at the final metadata check.

Automatic approval initially blocked candidate hosted grading because it
could not verify authorization or public-only contents. Read-only inspection
of the existing serializer and all 14 outbound prompts confirmed public
questions/references/grading notes and final answers only. The original
unchanged command was then approved. No private source/review data was sent,
no workaround was used, and the rejected process made no dispatch.

STATUS moves E11 from in progress to **Implemented experimental** because the
implementation and experiment exits are met; semantic acceptance remains
**Pending qualification**. Default behavior and stable contracts are unchanged.
The next priority is preventing target-schema failures and wrong
negation/value bindings without changing supported answers. Any further
candidate needs a new, separately frozen experiment covering multilingual
paraphrases, aliases, units and explicit denial. This run was not retuned.

Q4 acceptance, repeated-run stability and Angel’s independent spot checks
remain unverified. Reused factual cases and known development controls are
regressions, not independent qualification. Source inspection by Codex is not
an independent or blinded judgment. No Phase 0 benchmarks or measurements were
produced. No new code assumptions marked UNVERIFIED were introduced.

Artifacts: `evals/runs/2026-11-02-local-spans-dev-{01,02,03}/` and
`evals/runs/2026-11-02-local-spans-pilot-01/`. Source-bearing databases and
`source-review.md` are private ignored files with mode 0600.
