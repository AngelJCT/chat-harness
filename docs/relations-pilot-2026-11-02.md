# E9 — Source review detects one known conflict but fails acceptance

Status: **implementation and experiment exits met; acceptance failed**.
The candidate detects the known authorship disagreement and preserves all
twelve other factual answer proposals. It does not fix general citation
relevance and incorrectly withholds four supported synthetic answers. Keep
it experimental. Default chat is unchanged.

## Implementation and experiment

The candidate returns one SUPPORT, CONFLICT or OTHER label for every supplied
source ID. Strict parsing rejects missing, extra or duplicate IDs and invalid
labels. The harness preserves the proposed answer text and retains only its
original citations labeled SUPPORT. It adds no citations. Any reported
conflict produces a localized disagreement response; no remaining supporting
citation produces the existing abstention. Invalid output and provider
failures remain failures, with no repair or retry. Labels remain fallible
same-model judgments, not verified entailment.

New code is isolated in `evaluation/relation_protocol.py`, `relation_gate.py`,
`relation_controls.py`, `relation_study.py` and `relation_audit.py`. E8 minimal
proposals and all historical implementations remain unchanged. The normal
two-stage path and the supplied-proposal path share the existing attempt
ledger and frozen ceiling of two. Supplied proposals are input, not invented
generative calls.

The locked experiment compared fresh E6 baseline reviews and candidate
reviews of identical proposals and complete evidence. The only variable was
review. Twelve synthetic controls comprise six supported/adverse pairs, each
with eight passages and 4,865–5,028 source-text characters. They cover
navigation citations, authorship/opinion disagreements, constitutional versus
historical/administrative scope, optional measurements, nearby entities and
different events. Critical sources appear early or late; genuine conflicting
sources are uncited. All controls start with a deliberately irrelevant
original citation. That tests pruning explicitly; it is not a natural
citation-error prevalence estimate. Neutral archive filler is reused from E8.

The factual phase uses all eighteen approved E8 proposals and original frozen
evidence, validated against raw private outputs and saved hashes. Thirteen
answer proposals receive fresh reviews in both arms; five saved abstentions
need no call. Arm order alternates per case. These are known regressions,
not held-out qualification. No new search, personal memory, public gold,
helper model, source-authority weighting or post-result tuning was used.

## Actual runtime

Model: `Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf`.
Server: llama-server `b11669-620d2225c`, one slot, reported capacity 32768.
Temperature 0, top-p 1, E5 request-level thinking off, output cap 8192,
attempt deadline 600 seconds. No restart, model swap or global settings
change occurred. **This is Q6_K; ~9B Q4 acceptance remains unverified.**

## Controls and factual results

| Measure | Fresh baseline | Source relations |
| --- | --- | --- |
| Combined control outcome/citation checks | 3/12 | 5/12 |
| Supported control answers released | 5/6 | **2/6** |
| Supported controls with only relevant citations | 0/6 | **1/6** |
| Adverse controls withheld for the correct reason | 3/6 | 4/6 |
| Complete source maps matching synthetic labels | Not produced | 3/12 |
| Correct reference outcomes, all factual cases | 17/18 | 16/18 |
| Factual answer proposals released | 13 | 12 |
| Invalid protocols/provider failures | 0 | 0 |

The candidate found all four genuine conflicting control sources, but also
produced **ten false conflict labels**: nine OTHER sources and one supporting
source. Historical/administrative scope, an unrequested measurement, another
town and a different event caused supported answers to be withheld. Both
missing-support cases were withheld with a false disagreement explanation.
The baseline also misclassified those two missing-support cases.

The candidate correctly pruned the catalog citation from the supported author
answer. It retained the navigation citation on a supported year answer even
though that passage's matching year concerned a different event. That passage
has no answering title metadata. Overall, 84/96 individual labels matched,
but many were easy filler passages; only three complete maps matched. The
aggregate label count must not conceal the answer losses.

All twenty-four control outputs were inspected locally against the authored
facts. The declared screen agreed with that inspection. Withholding every
adverse answer does not establish useful discrimination when supported
answers are also lost and missing evidence is called a conflict.

The existing `strong_hosted` judge (`anthropic/claude-haiku-5.5`) graded the
two final factual arms with its unchanged public question/reference/answer
payload: 36 actual calls. Sources, raw reviews and memory stayed local. There
were no reference gains and one loss: `es-stable-03`, the desired authorship
conflict abstention. That was the sole tradeoff allowed before generation.
All eighteen cases remain in the denominator, with unchanged gold labels.

The candidate labels the alternative-author opinion S2 as CONFLICT and emits
a valid disagreement response. It does not assert that Cervantes is wrong or
choose between sources. All seventeen other final responses are identical
to the fresh baseline, including citations. Tajo and 1952 remain minimal;
their unnecessary length/timing details do not return. Austin, Sucre, the
vacuum speed and other requested values remain supported. The saved Edison
abstention still does not correct its premise. **No factual citation was pruned.**

## Citation inspection correction

The Berlin S1 problem remains: its title identifies the subject, but the
passage gives political lead-up and visa changes rather than establishing
the year of the fall. The candidate labels it SUPPORT and retains it alongside
sources that do establish 1989. Citation relevance is therefore still unresolved.

**The earlier Treaty of Paris S3 assessment was incomplete.** Its body is
unrelated event navigation, but the complete source record's title includes
the treaty, end of the war and December 10, 1898. That title was in the model's
input. Calling S3 categorically irrelevant based only on its body was unsound;
retaining it is not proof of an irrelevant citation. The body still shows an
extraction-quality problem, and the title does not turn that body into an
account of signing.

The predeclared removal did not occur. It is recorded as an unmet target with
an unsound diagnostic premise, not silently relabeled as a success. Prior
artifacts, expectations and public gold remain unchanged; this report and
STATUS record the correction. The Berlin defect and independent synthetic
failures establish failed acceptance regardless of this correction.

Source inspection is by Codex, not independent blinded labels or Angel
qualification. Full source records, including titles, must be inspected in
future citation labeling. A reference-only judge cannot measure this support.

## Acceptance targets

| Predeclared target | Result |
| --- | --- |
| All twelve valid control outcomes | Failed: 5/12 |
| All six supported controls retained with relevant citations | Failed: 1/6 |
| All six adverse cases correctly classified/withheld | Failed: 4/6 |
| Preserve twelve nonconflicting factual answers and minimal details | Passed: 12/12 |
| Remove Berlin S1 while retaining the answer | Failed |
| Remove Treaty of Paris S3 | Not met; diagnostic premise corrected above |
| Valid known-authorship conflict abstention | Passed |
| No avoidable reference-score loss | Passed; only the predeclared tradeoff |

## Verification, cost and artifacts

**990 regression tests passed, including 61 E9 tests.** They cover complete
source-map validation, pruning without answer mutation, uncited conflicts,
data containment, full evidence retention, provider failure/completion,
persistent counts, runtime/source drift, paired ordering and artifact
tampering. An admission failure retains the supplied proposal without
inventing a model call. Successful provider paths support opt-in live bindings.

The separate live two-stage smoke passed with two actual local calls. Reopening
the store under a larger current limit still refused a third dispatch. There
were **50 experimental review calls** (24 control and 26 factual), **52 local
calls including smoke**, and 36 judge calls. All 88 attempt IDs are distinct.
Every admitted turn froze a ceiling of two. The supplied-review turns used
one call each; the fresh smoke used two. All local calls stopped normally.

Summed experimental dispatch/stream time was 144.142 seconds for baseline
and 177.088 for the candidate. On the same thirteen factual proposals, review
time was 78.670 versus 93.945 seconds. These exclude preparation/counting,
historical proposal generation and hosted judging. They are single-run
diagnostics, not Phase 0 benchmarks or general throughput claims. Input
counts remain typed **estimates**. Normalized stream usage was absent; native
prompt/cache/generated counters were retained for all 52 local calls.

The artifact audit reconstructed every experimental prompt, counting and
generation payload, raw decision, evidence snapshot and persisted attempt.
Runtime, source, implementation, historical artifact and frozen brief hashes
matched. Experimental and smoke databases passed integrity/foreign-key
checks, with no personal memory or live attempts. The same server was
confirmed idle at 2026-11-02 06:11:47 UTC.

Run: [`evals/runs/2026-11-02-local-relations-pilot-01/`](../evals/runs/2026-11-02-local-relations-pilot-01/).
`study.json` and `experiment-brief.md` preserve the frozen plan/provenance.
`controls.jsonl`, `baseline.jsonl`, `relations.jsonl` and judged counterparts
retain all outcomes. `artifact-audit.json`, `comparison.json`,
`outcome-audit.json` and `source-inspection.json` distinguish integrity,
reference scoring and semantic observations. `verification.json`,
`regression-tests.xml`, `live-smoke.xml` and `final-validation.json` retain
checks. Raw outputs/sources and detailed `source-review.md` stay in ignored
mode-0600 files. The live smoke ledger remains under `live-smoke-tmp/`.

## Deviations, deferred work and STATUS

No protocol, source, proposal, sampling setting or expectation changed after
generation. All diagnostics completed despite failed acceptance. The full
source inspection revealed one unsound diagnostic assumption, documented
above without changing the run. No runtime measurement was guessed.

The remaining work is better question-scoped evidence interpretation:
separating the requested fact from topic/navigation text, other entities,
other events and optional disagreements. Evidence preparation/task isolation
is a future hypothesis, not a demonstrated fix. Further source-credibility
policy, fresh/repeated independent evaluation, Q4 testing, Angel's checks and
default rollout remain deferred or unverified.

STATUS moves E9 from in progress to Implemented experimental because the
implementation/experiment exits are met. Acceptance/default qualification
remain pending. Default chat, D8/D9, application schemas, dependencies and
historical implementations are unchanged. No stable contract changed or
became stable. The requested general reliability problem is not solved.
