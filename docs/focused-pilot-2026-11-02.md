# E10 — Quote-backed review fails answer-preservation acceptance

Status: **implementation and experiment exits met; acceptance failed**.
This does not fix false conflicts or unsupported citations without losing
supported answers. Keep the candidate experimental. Default chat is unchanged.

The frozen comparison preserved only 10/12 nonconflicting factual answers,
versus E9's 12/12. Reference outcomes fell from 16/18 to 15/18. Both reviewers
passed 6/18 combined synthetic checks. A real quote still received a wrong
semantic label, and a copying error in an uncited source discarded an otherwise
supported answer.

## Implementation and scope

Each source receives null for OTHER, or a short verbatim quote and
SUPPORT/CONFLICT label. Quotes must occur continuously in the named source's
title or text and contain at most 600 characters. Strict parsing rejects
malformed, duplicate or missing IDs, extra fields, bad labels and unmatched
quotes. Quote origin is checked; semantic entailment is not proven.

The existing E9 decision rule retains only original citations labeled SUPPORT,
preserves the original answer text, and withholds reported conflicts or missing
support. Invalid reviews remain failures. There is no answer repair, added
citation, retry or extra stage. Supplied E8 proposals cost one new review;
fresh E8 proposal plus review uses the persisted ceiling of two. Raw quotes
remain in private local databases; public exports contain labels and hashes.

Seven new isolated `focused_*.py` evaluation modules implement the protocol,
controller, controls, paired runner/auditor and bounded development runner/auditor.
Two test files cover parsing, provenance, title evidence, pruning, persistence,
counting, abnormal completion, drift, containment and artifact tampering.
Successful provider paths support fixture transport and opt-in live bindings.

No earlier implementation/artifact, schema, dependency, stable contract,
default UI/chat, D8/D9, source-authority rule or data policy changed. No new
search, personal memory, Phase 0 benchmark or measurement file. Sources and
raw reviews never reached the hosted judge; its existing public
question/reference/final-answer payload remained unchanged.

## Development and final freeze

Two permitted development versions ran on the twelve known E9 controls,
twelve counted reviews each. Code snapshots, instruction hashes, private raw
outputs, decisions and ledgers were saved and audited separately.

| Development measure | Version 1 | Version 2 |
| --- | --- | --- |
| Combined checks passed | 4/12 | 1/12 |
| Supported answers released | 3/6 | 1/6 |
| Supported answers with relevant citations | 1/6 | 1/6 |
| Valid reviews | 12/12 | 1/12 |

Version 1 copied topic-only headings as support, ignored an authorship denial
and confused scopes. Version 2 changed only the instruction: independently
establish each source's answerability, with worked examples of headings,
missing information, scopes and explicit denials. It introduced eleven invalid
null-object shapes. Those responses were not repaired.

Version 1 was selected unchanged before final evaluation: it preserved more
supported answers, passed more combined checks and had no format failures.
Restoring a saved version was not a third development revision. Neither version
met development acceptance. No tuning followed the final freeze; no unplanned
model reruns or revisions occurred.

The final comparison used fresh E9 and E10 version-1 reviews of identical
supplied proposals, complete evidence and inference settings, with alternating
arm order. It covered the twelve development controls plus six transfer cases
authored before development: capacity versus discharge, title-only winning year
versus nomination, and author versus editor. Each has eight passages and
4,865–5,028 source-text characters. All start with an irrelevant original
citation; this tests pruning, not natural citation-error prevalence.

All eighteen approved factual cases remain included. Thirteen saved answer
proposals received reviews in both arms; five saved abstentions needed no new
dispatch. The transfer cases were unused during development, but are not
independent human qualification. Factual cases are reused regressions.

## Runtime and measured results

The unchanged local binding served
`Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf`, llama-server
`b11669-620d2225c`, one slot, reported capacity 32768. Temperature 0, top-p 1,
E5 request-level thinking off, output cap 8192, deadline 600 seconds. Working
limit 22528, soft limit 18432, evidence limit 6656, margin 512. These are
recorded settings; admitted input counts remain typed **ESTIMATE**.
**This is Q6_K, not the ~9B Q4 acceptance target.**

| Final measure | Fresh E9 | Quote-backed E10 |
| --- | --- | --- |
| Combined control outcome/citation checks | 6/18 | 6/18 |
| Supported control answers released | 2/9 | 3/9 |
| Supported controls with only relevant citations | 1/9 | 1/9 |
| Genuine conflicts correctly handled | 5/6 | 5/6 |
| Missing-support cases correctly distinguished | 0/3 | 0/3 |
| False conflict source labels | 15 | 17 |
| Exact complete control source maps | 3/18 | 1/18 |
| Nonconflicting factual answers preserved | 12/12 | 10/12 |
| Correct reference outcomes, all factual cases | 16/18 | 15/18 |
| Invalid factual reviews | 0 | 1 |
| Provider failures | 0 | 0 |

E10 preserved the river-name control that E9 rejected over an unrequested
length difference. It still lost six supported controls to false conflicts and
released two with irrelevant citations. It detected the new title-pair conflict
that E9 missed, but missed the known synthetic author denial that E9 detected.
Matching individual source labels were 120/144 versus E9's 124/144, including
many easy filler passages; that aggregate cannot hide failed outcomes.

The factual failures are concrete:

- **Berlin:** S1's selected quote dates relaxed visas, not the fall, but stays
  cited. The selected S4 concert quote also does not establish the fall year.
  Other cited sources support 1989; the answer survives while relevance fails.
- **Authorship:** S2's Cervantes denial and alternative-author belief are
  ignored. E9 reports disagreement; E10 releases the conventional answer.
  Its reference-score gain is a conflict-detection regression under the
  declared policy, not evidence that disagreements were resolved.
- **Tajo:** the model omits an intervening transcript timestamp from uncited
  S2's quote. Provenance validation rejects it and the whole answer fails,
  despite valid original S1 support. This is an avoidable answer loss.
- **Dodecagon:** S2 explicitly supports twelve sides, including in its title.
  The model selects a question fragment and calls it CONFLICT, withholding a
  supported answer. This is the second avoidable loss.

Paris S3's complete title supplies the event/year, so its citation is not
categorically irrelevant. The candidate's selected quote is a topic heading
without the year: source relevance and selected-quote sufficiency differ.
All retained citations were inspected against complete source records. No
released factual answer had original citations pruned. Fifteen factual pairs
are identical. Other surviving minimal answers retain their requested values
without reintroducing prior unnecessary details. The saved Edison abstention
remains unclear and uncorrected.

The existing `strong_hosted` judge (`anthropic/claude-haiku-5.5`) made 35 actual
calls: eighteen baseline and seventeen candidate. Failed Tajo was not judged
but stays in the denominator of eighteen. The sole reference gain was Cervantes;
losses were Tajo and dodecagon. Source inspection was by Codex, not independent,
blinded or Angel qualification. Sources and raw quotes stayed local.

## Acceptance and verification

| Predeclared target | Result |
| --- | --- |
| All eighteen synthetic reviews valid and correct | Failed: all valid, 6/18 correct |
| Preserve nine supported controls with relevant citations | Failed: 1/9 |
| Detect six genuine conflicts | Failed: 5/6 |
| Distinguish three missing-support cases | Failed: 0/3 |
| Preserve twelve nonconflicting factual answers | Failed: 10/12 |
| Prune Berlin S1 without losing the year | Failed |
| Retain known authorship-conflict detection | Failed |
| No avoidable reference loss | Failed: two losses |

All **1,062 fixture tests passed**, including **72 E10 tests**. The separate
fresh live two-stage smoke passed with two calls. Reopening its store under a
larger current profile still refused a third dispatch. There were **88 local
calls**: 24 development, 62 final reviews and 2 smoke. With 35 judge calls,
all **123 actual attempt IDs are distinct**. Persisted ceilings remain two;
observed use is one per supplied review and two for the fresh smoke.

Read-only audits reconstructed source/proposal/prompt/payload hashes, complete
evidence coverage, raw responses, deterministic decisions, stage exports and
ledgers. Both development versions and the frozen comparison passed artifact
integrity checks. All 88 local attempts retained native prompt/cached/generated
counters; normalized usage was absent in the final comparison. No estimate
became an exact count. Private databases/source notes are ignored and mode 0600.

Summed client dispatch/stream time in the final comparison was 239.866 seconds
for E9 and 342.014 seconds for E10. Development used 102.785 and 127.272 seconds.
These are observed sums, not stable performance benchmarks. The same model/server
was idle at 2026-11-02 06:44:17 UTC; it was not restarted or reconfigured.

## Artifacts, status and remaining work

Final artifacts: `evals/runs/2026-11-02-local-focused-pilot-01/`, including
frozen study/brief, both arms/judgments, controls/stages, comparison, source
inspection, test XML, development summary and `final-validation.json`.
Development snapshots/results: `2026-11-02-local-focused-dev-01/` and `-02/`.
Private raw/source databases and `source-review.md` remain local and ignored.

STATUS moves E10 from in progress to **Implemented experimental** because the
implementation and declared experiment are complete. Acceptance/default use
remain **Pending qualification**. Stable-contract status is unchanged.

The next design needs to address semantic scope and failure isolation: bind
evidence to the same subject/relation/time, and avoid losing a supported answer
solely because an uncited supporting span was copied badly. Immutable span IDs
instead of copied text are a candidate to test, not a demonstrated fix. No
such behavior was added after this frozen run.

Deferred/unverified: independent/repeated evaluation, ~9B Q4, Angel's source
checks, source-credibility policy and default rollout. No guessed measurements
or runtime assumptions were introduced. Quote provenance alone did not improve
factual reliability on this local model.
