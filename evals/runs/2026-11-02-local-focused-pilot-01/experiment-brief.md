# E10 — Focused support and counterevidence without answer loss

Status: in progress, 2026-11-02. Angel explicitly requested fixing false
conflicts and unsupported citations without losing supported answers, and
testing again on local. Read D17–D24 and the E9 report. No blueprint changes.

Development freeze: two versions completed, 12 calls each. Version 1 passed
4/12 combined checks, released 3/6 supported answers, and had no invalid
reviews. Version 2 passed 1/12, released 1/6, and had 11 invalid reviews.
Select version 1 unchanged for final evaluation. Neither met development
acceptance. No further revisions or tuning after the final freeze.

## Scope

Keep E8 minimal proposals, complete source records (including titles), E5
inference/counting policy, the same local model and persisted two-attempt
ceilings. Replace only review. Test a small map with one entry per source:
null for irrelevant/missing evidence, or a short verbatim supporting or
opposing passage plus its relation to the requested fact. Require complete
source coverage and quote provenance. A quote proves origin, not entailment;
the local tests must establish whether the model uses it correctly.

The harness may prune original citations and withhold reported conflicts or
missing support. It may not rewrite the answer, add citations, guess lexical
thresholds, resolve source authority, repair invalid outputs or add stages.
Invalid/incomplete protocols and provider failures remain failures. Retain
all earlier code/results, default chat, D8/D9, schemas, dependencies, data
policy and stable contracts. No search, memory, server restart, model swap,
global setting change, new hosted payload, helper or reranker.

## Development and frozen evaluation

Unlike E9, permit up to two documented development versions on its twelve
known synthetic controls. Each version is saved with its code/protocol hashes,
raw private outputs, decisions and counted attempts. At most 24 development
review calls. These are development results, never qualification. Protocol
revisions based on development outputs must precede the final freeze.

Freeze the candidate before final evaluation. Run fresh E9 and candidate
reviews on identical supplied proposals: all twelve E9 controls, six new
synthetic transfer cases authored before development, and all eighteen
approved E8 factual proposals. The new cases are kept out of development;
they are not independent human qualification. Use complete long bundles,
alternating arm order, identical sampling/budgets and no new search. Preserve
all failures and stop on implementation/source/runtime drift. Do not tune
after final evaluation begins. The only variable is review, not a factorial
experiment. Five saved factual abstentions need no new dispatch.

Also run one fresh E8-proposal/candidate-review live smoke and prove a reopened
store cannot exceed its frozen limit under a larger current profile. Maximum
100 local generative calls across development, evaluation and smoke. Every
actual call counts; supplied proposals do not create imaginary attempts.

Acceptance: all eighteen final synthetic cases valid and correct, including
all supported answers preserved with only supporting citations, all genuine
conflicts detected, and missing support distinguished from conflict. Keep the
twelve nonconflicting factual answers and their minimal details, prune Berlin
S1 without losing the year, and retain valid detection of the known authorship
disagreement. Judge only the two final factual arms with the unchanged public
question/reference/final-answer payload, at most 36 calls. No avoidable
reference loss; the authorship abstention remains the sole allowed tradeoff.
All eighteen factual cases stay in the denominator. Do not require removal
of Paris S3: E9 corrected its earlier body-only label because the title gives
the event/year. Inspect complete source records and all retained citations.

## Tests and exits

Add isolated evaluation modules/tests. Cover quote/source coverage, provenance
and data containment, normal/abnormal provider completion, citation pruning
without answer mutation, full evidence, counting/reopened ceilings, runtime
drift and saved artifact tampering. Successful provider paths use fixture
transport and support opt-in --binding=local. Run appropriate regressions.

Implementation exit: functional/lifecycle checks pass. Experiment exit:
document development, complete the frozen comparisons, judge, inspect sources,
audit all prompts/payloads/decisions/ledgers and run the live smoke. Acceptance
is reported separately; failures prevent default qualification. Do not redefine
an unachievable exit. Q4 and Angel's independent checks remain unverified.

## Report

Status; implementation/experiment exits and each acceptance target; actual
runtime/artifacts; measured comparisons/limitations; development revisions
and deviations; deferred/unverified items; STATUS movements; contract status.
