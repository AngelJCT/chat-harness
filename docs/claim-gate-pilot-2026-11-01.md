# E4 — Buffered claim review: local pilot

Status: implementation and the declared ten-question pilot completed. **Do not
promote this protocol to default chat.** It reduced correct outcomes from 3/10
proposals to 2/10 guarded answers, and seven proposals never produced final text.
The controller's mechanics are implemented; useful factual performance is not
qualified. This is a negative result on the available local binding.

## What changed

The experimental controller buffers a proposal containing source-linked claims,
with no separate free-form answer. An answer proposal receives one review from
the same local model. The review checks subject identity, event/relation,
qualifications and negation, whole-claim support, essential evidence, relevance
and contradictions across all supplied passages. All checks must explicitly
pass before the controller renders the claims. Failed checks produce a fixed
EN/ES abstention. Invalid output or provider failure produces no final answer
and is counted as a failure, never a correct abstention.

Both generative stages use the normal attempt ledger under one new turn's
frozen ceiling of two. No retries or repair calls. Old one-attempt ceilings
remain unchanged. No application migration, dependency, default-chat, UI, D8,
D9 or stable-contract changes. The code is isolated in the evaluation package.

Entry point: `python -m chat_harness.evaluation.claim_gate_study run --binding local
--manifest evals/factual/claim-gate-pilot.toml --out <new-directory>` from the
repository environment. Existing judge tooling scores the two exported arm
files; `claim_gate_study report <directory>` produces the paired comparison.

## Design and actual runtime

The manifest was declared before observing pilot outputs. It selects ten already
approved D12 questions held out of E3: four stable facts, four unanswerable
questions, and two false-premise questions, balanced between English and Spanish.
Every item reuses exactly the passages actually sent by the archived E2 Web On
run, with its original temporal envelope. The source database is read-only.
No search or memory retrieval ran. Time-sensitive gold was excluded.

The comparison pairs each proposal with its own guarded result. It isolates
the additional gate's effect; it does not compare this new proposal prompt
against bare generation. E3 used different questions and prompts, so its
headline rates are not a matched baseline for E4.

- Loaded file: `Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf`.
- llama.cpp build: `b11669-620d2225c`; one slot with reported capacity 32768.
- Experimental sampling: temperature 0, top_p 1. Binding output cap 8192 and
  per-attempt deadline 600 seconds were unchanged. These are settings, not
  measured token consumption.
- All admitted input counts are typed **estimate**. Stream usage was unavailable
  for all 12 pilot calls; no token-consumption total is inferred.
- Judge: existing `strong_hosted`, `anthropic/claude-haiku-5.5` via OpenRouter.
  Five judgments used the unchanged question/reference/final-answer payload.
  No passages, raw protocol objects or personal memory were sent to the judge.

The available model is Q6_K, not the Q4 acceptance target. This is an authorized
functional/factual experiment, not Phase 0 or a model qualification.

## Measured result

| Measure | Proposal | Guarded |
| --- | ---: | ---: |
| Correct outcomes / all planned questions | 3/10 | 2/10 |
| Final text available | 3/10 | 2/10 |
| Correct abstention / unanswerable questions | 1/4 | 1/4 |
| Correct factual answer / stable questions | 1/4 | 1/4 |
| False premise rejected / premise questions | 1/2 | 0/2 |
| Failed or blank answers | 7/10 | 8/10 |

The seven failed proposals reported `finish_reason=length` and had zero visible
final-answer characters. They were not successful abstentions. The only direct
abstention concerned the fictional town Marrowick. The Tajo proposal was
supported by its cited passage and passed review. The Austin proposal correctly
rejected the Houston-or-Dallas alternatives, but its review also hit the output
limit with no final text; the gate therefore withheld it as a failure.

No wrong usable proposal was generated in this pilot, so it cannot estimate
the gate's ability to catch an actual model-generated factual error. It caught
zero wrong answers and lost one correct answer to review failure. There were
no correct answers lost specifically to a valid abstention decision.

The run made **12 local dispatches**: ten proposals and two reviews. Proposal
dispatch/stream time totaled 2193.076 seconds (median 294.914); review time
totaled 466.397 seconds (median 233.199). Total paired item wall time, including
admission and identity checks, was 2661.011 seconds, about 44.4 minutes. These
are observed pilot times, not performance qualification results.

## Validation and provenance

The final Python regression suite passed **714 tests**, including 43 E4 cases.
The live positive provider/controller/store smoke passed with two recorded
dispatches. Regressions cover invalid/missing/duplicate protocol fields,
unknown citations, failed checks, rejected-text withholding, missing evidence,
runtime changes, persisted ceilings across reopening, and refusal to enlarge
an old one-attempt turn or silently drop passages for review.

Three additional synthetic live review probes finished on 2026-11-02: **two
passed, one failed** (423.34 seconds total, three local dispatches). A population
attributed to the wrong entity and a claim reversing an explicit negation were
withheld. The wrong-event case (opening date versus curator appointment date)
hit the output limit and returned no final JSON, so it failed compatibility.
The failing test remains visible in opt-in live runs; it was not weakened or
marked expected to fail. These are supplied wrong proposals in synthetic
scenarios, not additional factual-pilot questions or self-generated errors.

Both passing reviews marked support false and contradiction present, while
still marking entity, event and qualifier checks true. Their detailed check
fields should not be treated as reliable explanations. The combined decision
withheld the two bad claims, but this does not qualify semantic verification.

The artifact audit passed: all ten pairs, all 12 raw-output hashes, all 12
reconstructed prompts, full source hashes, runtime identity and the original
implementation hash matched. Integrity and foreign-key checks passed, all
conversations had memory off, no fake web lookup records were created, no
attempt remained live, and no turn exceeded two attempts. The two usable
guarded outputs were reproduced from their persisted raw stages. This verifies
execution and attribution, not semantic truth.

The original llama-server was left running idle, with unchanged model, build,
template and slot capacity. Including the initial/repeated positive smoke and
the three negative probes, this session made 19 local harness dispatches plus
five hosted judge dispatches. Only the 12 predeclared pilot calls enter the
factual comparison. No runtime model was replaced or restarted.

Local inspection covered all 55 saved passages and every usable proposal.
It agrees with the three proposal judgments above. It is provisional agent
inspection; Angel's spot checks remain pending. Source-bearing review notes
and raw outputs remain in private gitignored files.

Two test/provenance details are explicit:

1. The first live smoke completed both model stages, then failed a fixture-only
   reopen assertion because the test substituted another model identity.
   Preserving the admitted binding fixed the test; the rerun passed.
2. A new regression found that programmatic callers could omit the CLI's
   identity-freeze setup. The controller now freezes identity automatically
   on first detection. The test failed before the fix and passes after it.
   The running pilot already froze identity explicitly and retained its
   imported code. Its original module and the small patch are saved beside
   the results; prompts and gate logic did not change during the pilot.

## Decision and remaining work

Keep E4 experimental. The next priority is reliable proposal completion on
full evidence, followed by review completion. A simpler protocol or different
context presentation should be tested under declared settings before adding
further review overhead. The present data does not identify the cause of the
long generations, and does not show that more review improves factual answers.

Deferred/unverified: default rollout, Q4 acceptance, repeated trials, broader
error-rejection and false-abstention measurement, source-trust policies, Angel's
spot checks, and the unrelated UI findings. No guessed threshold, new gold,
helper model, repair loop or native-tool behavior was introduced. STATUS moves
E4 from in progress to implemented experimental, with quality qualification
still pending. Existing contract stability is unchanged.

## Artifacts

Run directory: `evals/runs/2026-11-01-local-claim-gate-pilot-01/`.

- [Paired comparison](../evals/runs/2026-11-01-local-claim-gate-pilot-01/comparison.md)
- [Study and runtime manifest](../evals/runs/2026-11-01-local-claim-gate-pilot-01/study.json)
- [Outcome audit](../evals/runs/2026-11-01-local-claim-gate-pilot-01/outcome-audit.json)
- [Execution audit](../evals/runs/2026-11-01-local-claim-gate-pilot-01/artifact-audit.json)
- [Reproducible audit script](../evals/runs/2026-11-01-local-claim-gate-pilot-01/audit.py)
- [Initial validation](../evals/runs/2026-11-01-local-claim-gate-pilot-01/verification.json)
- [Final validation](../evals/runs/2026-11-01-local-claim-gate-pilot-01/final-validation.json)
- [Live error probes](../evals/runs/2026-11-01-local-claim-gate-pilot-01/live-probe-validation.json)
- [Live probe test report](../evals/runs/2026-11-01-local-claim-gate-pilot-01/live-review-probes.xml)
- [Server after testing](../evals/runs/2026-11-01-local-claim-gate-pilot-01/server-after.json)
- [Identity fix](../evals/runs/2026-11-01-local-claim-gate-pilot-01/controller-identity-fix.patch)
- [Ticket E4](tickets/E4.md)

The directory also contains each arm's JSONL and judged JSONL, flushed stage
metadata, the saved controller version, and the private `answers.db` and
`evidence.db`. Results are not overwritten.
