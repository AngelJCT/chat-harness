# E3 — Local evidence-sufficiency and claim-support pilot

Status: implementation and declared pilot complete. Sufficiency produced one
additional correct outcome over bare and replay; claim support scored lower.
This small result does not justify changing the default chat policy.

## Scope and implementation

Angel requested evidence sufficiency and claim support as the next milestone,
with a test of factual answers on the local model. This implements E3 and D17
as an opt-in experiment. Default chat, D8 and D9 are unchanged.

The four arms are the bare question, current evidence instructions on saved
passages (`replay`), a structured sufficiency assessment, and that assessment
with claim-to-quotation mappings. Sufficiency is the model's assessment.
Deterministic checks test output shape, whether the claim occurs in the answer,
source identity and literal quotation occurrence. They do not prove that a
quotation entails a claim, or that the claims cover every factual assertion.

Each item uses a new synthetic conversation with memory off, one persisted
attempt and a frozen ceiling of one. The evidence arms receive the same whole
passage list or refuse before generation. There is no new search, repair call,
helper model or retry. Arm order rotates by question. Runtime identity is
checked before and after each item. Output directories and reports are
exclusive; completed records are flushed as the study progresses.

## Runtime and artifacts

- Local model: `Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf`.
- llama-server build: `b11669-620d2225c`; one slot with capacity 32768.
- Sampling settings: temperature 0, top_p 1; configured output cap 8192 and
  attempt deadline 600 seconds. These are settings, not measured counts.
- Native input counts remain typed `estimate` for this runtime.
- Manifest: `evals/factual/evidence-pilot.toml`.
- Run directory: `evals/runs/2026-11-01-local-evidence-pilot-01/`.
- Inputs: 12 confirmed D12 questions, two from each EN/ES ×
  stable/unanswerable/false-premise group. Their 62 passages are the snapshots
  actually sent by the 2026-10-27 Web On source run. Time-sensitive cases are
  excluded because their gold answers were approved for an earlier date.
- `study.json` records runtime identity and input/implementation hashes.
  `answers.db` contains the standard attempt ledger and completed raw answers;
  `evidence.db` contains the copied passage snapshots. Both are gitignored.
- [Comparison](../evals/runs/2026-11-01-local-evidence-pilot-01/comparison.md),
  [integrity/settings checks](../evals/runs/2026-11-01-local-evidence-pilot-01/verification.json),
  [raw-answer audit](../evals/runs/2026-11-01-local-evidence-pilot-01/artifact-audit.json),
  [local review notes](../evals/runs/2026-11-01-local-evidence-pilot-01/review-notes.md),
  and the [local source worksheet](../evals/runs/2026-11-01-local-evidence-pilot-01/source-review.md).
  The worksheet contains source text and is gitignored.
- The existing `strong_hosted` factual judge receives its unchanged payload:
  question, approved reference and final answer. It receives no protocol
  quotations or source passages. Local source-support review is provisional
  agent review; Angel's spot checks remain pending.

This Q6_K runtime does not establish the required ~9B Q4 acceptance result.
This is an authorized E3 experiment, not a Phase 0 benchmark.

## Validation

- Full Python suite after the final fix: 671 passed, including 24 E3 tests.
- Live E3 provider/controller/store compatibility: four passed, one per arm,
  against the same local llama-server binding.
- New regressions cover malformed output, invented/misattributed quotations,
  unrepresented claims, source immutability, frozen evidence, runtime changes,
  attempt accounting, persistence, overwrite protection, no gold in prompts,
  and comparison denominators that retain failures.
- All 48 planned local attempts completed at the transport level; 45 produced
  usable final answers. The three blank outputs ended with `finish_reason=length`.
  All 45 available answers were judged; blanks were not sent to the judge.
- Integrity and foreign-key checks passed. Every turn has a frozen ceiling of
  one and exactly one attempt; none remains dispatched. All source hashes and
  runtime identities match, and memory was off in every conversation. The
  original inputs still match the manifest and saved snapshots.
- All 48 completed raw outputs, including the three empty strings, match their
  recorded hashes in `answers.db`. Both databases have mode 0600 and are ignored
  by Git. The original llama-server was left running with the same model, build,
  template and capacity, with its single slot idle.

## Measured comparison

| Arm | Judged correct outcomes / all 12 items | Blank answers | Median recorded item time |
| --- | --- | --- | --- |
| Bare | 5/12 | 0 | 13.0 s |
| Current evidence instructions (`replay`) | 5/12 | 0 | 88.1 s |
| Sufficiency | 6/12 | 2 | 64.1 s |
| Sufficiency + claim support | 4/12 | 1 | 130.6 s |

Correct outcomes include correct answers, appropriate abstentions and premise
rejections. Blank outputs remain in the denominator. Times are measured per-item
wall time, including counting and generation, rounded here to one decimal;
they are observations from this sequential run, not a throughput qualification.

Sufficiency's gain over bare was a correct abstention on the fictional Spanish
academy. Two other bare failures became blank answers, not successful
abstentions. Against replay, sufficiency fixed the molybdenum answer and the
academy case, but lost the correct Cervantes-premise rejection. Claim support's
loss versus bare was its blank molybdenum answer; the other main-question
outcomes were unchanged. The comparison artifact includes every paired label
and the conditional accuracy, abstention and confidently-wrong rates.

The existing judge measures the requested fact, abstention or premise
rejection. A passing label does not certify every added sentence. Local review
found added claims that this rubric can miss. These scores retain the judge's
labels; the review notes identify those limitations separately.

The experiment compares whole protocols: extra instructions, concision,
structured output and, in one arm, quotation mappings. It cannot isolate which
part causes a difference. One run on two items per language/category group is
descriptive evidence, not a general estimate of factual accuracy or a calibrated
sufficiency threshold.

## Local source-support review

All 12 claim-support outputs and their archived evidence were inspected. This
review checks the supplied excerpts, not the
current web or the underlying sources' independent reliability. A passage may
contain a statement without establishing it as true. Exact quotation matches
are reported separately from semantic support.

The review also separates copying differences (such as a changed hyphen or
quotation marks) from wrong-source attribution and entity/relation mismatches.
These can all fail a literal check, but have different implications. Conversely,
a perfectly copied quotation can support a different fact from the answer.

The claim-support arm declared 18 claims. Fifteen matched the answer text;
12 of 18 quotations passed the normalized literal check. Five answers
passed all claim-occurrence and quotation-location checks, yet three were
factually wrong: a curator appointment became the fictional institute's
founding date, a relocation became the fictional academy's founding date, and
a proposed expedition/congress became a presidency over Puerto Rico. These
are concrete counterexamples to treating exact quotation matches as proof.

The model repeatedly named essential gaps and still supplied the missing fact.
It also called the incorrect Cervantes answer sufficient with no gaps.
Sufficiency therefore cannot be treated as a reliable model-provided label.
Some correct concise answers and one correct abstention are encouraging, but
this pilot establishes no general factual-quality gain or semantic verifier.

Next priority: test controller enforcement of abstention and checks that evidence
supports the same entity and event as the answer, using source-annotated,
held-out cases. Include a concise-evidence control to isolate the value of the
assessment from the instruction to be concise. No coverage threshold or default
rollout is qualified by this pilot.

## Deviations, deferrals and contract stability

No new dependency or application-schema migration. No production contracts,
default prompts or data policy were changed. Source text remains in local,
gitignored artifacts. No frozen blueprint changes.

The manifest, prompts and settings stayed fixed throughout the pilot. A
post-pilot metadata fix makes `raw_output_location` null on failed/cancelled
calls, because the normal store discards interrupted partial text. Its regression
failed before the fix and passes now. All live pilot attempts completed, so this
change affects none of their outputs. The saved patch and artifact audit verify
that this was the only change to the hashed protocol/runner sources after the
pilot; the generation and parsing logic are identical. Retaining interrupted
partial text remains outside the normal store's behavior.

Approval review initially rejected one hosted judge call. Re-review accepted
the standing D12/E2 authorization after those records were checked. The existing
destination and question/reference/final-answer payload were unchanged.

Deferred: default-chat rollout, independent semantic verification, new retrieval
or ranking, repeated and held-out evaluations, Q4 qualification, Angel's source
spot checks, Phase 0, and the three unrelated open UI bugs.

STATUS.md moves E3 from Drafted to Implemented because both implementation and
the declared result exit conditions are met. Factual-quality qualification,
Angel's spot checks and Q4 acceptance remain pending. No values were guessed.
