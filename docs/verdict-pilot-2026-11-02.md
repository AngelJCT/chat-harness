# E6 — Single evidence verdict: completed experimental pilot

Status: **implementation and result exits met**. The simplified reviewer
passed all 18 predeclared controls, and the frozen 18-question factual pilot,
judging, artifact audit and local source inspection completed. Completion and
reference-match outcomes improved over E4's historical setup. An additional
factual benefit from the review call itself is **not demonstrated**: proposal
and guarded answers were identical in all 18 pairs. Keep this experimental.

## Change and actual runtime

The reviewer now returns exactly `SUPPORTED`, `CONTRADICTED` or
`INSUFFICIENT` for the whole proposed answer. Only the first releases the
proposal; adverse verdicts yield the existing fixed abstention. Extra text,
malformed output, non-normal completion and provider failure remain failures.
There are no repair/retry calls or filled-out approval examples.

E4's proposal prompt/parser and answer rendering remain unchanged. E5's
local thinking-off adapter, renderer preflight, counting policy and runtime
guards are reused. No existing E4/E5 module was edited; their recorded
implementation hashes still match. The new controller uses the existing
admission, persistence and frozen-ceiling mechanisms. Default chat/UI, D8/D9,
schemas, dependencies and external judge payloads are unchanged.

Actual local model: `Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf`.
Runtime: llama-server `b11669-620d2225c`, one slot, reported capacity 32768.
Temperature 0, top-p 1; output cap 8192 and attempt deadline 600 seconds.
Every admitted turn freezes a ceiling of two. Review-only controls consume
one actual attempt, without an invented proposal dispatch. The pilot uses
the same model for both stages, synthetic conversations, memory off and
read-only E2 evidence snapshots; there was no new search.

## Predeclared controls

| Controls | Result |
| --- | --- |
| Original E5 six: entity, event, negation | 6/6 expected verdicts; E5 previously passed 3/6 |
| Twelve new: Spanish entity/negation, event, missing support, multiple claims, uncited conflict | 12/12 expected verdicts |
| Correct proposals preserved | 9/9 |
| Contradicted proposals withheld | 8/8 |
| Missing-support proposal withheld | 1/1 |

All three false claims that E5 approved were now rejected; all three original
correct claims were preserved. All controls completed normally with valid
labels. The 18 calls took 16.690 seconds of summed dispatch/stream time,
median 0.901 seconds. This excludes control admission/counting overhead.
Controls were locked before generation; no tuning followed the outputs.
They are author-defined synthetic controls, not a blind independent test set.

## Factual outcomes and cost

The existing `strong_hosted` judge (`anthropic/claude-haiku-5.5`) graded the
unchanged public question/reference/final-answer payload. It received no
source passages, raw stage protocol or memory. All 36 judge calls produced
valid judgments, with matching labels for each identical answer pair.

| Cohort / setup | Proposal correct outcomes | Guarded correct outcomes |
| --- | --- | --- |
| Ten regression questions, historical E4 | 3/10 | 2/10 |
| Same ten questions, E6 | 9/10 | 9/10 |
| Eight previously unused stable facts, E6 | 8/8 | 8/8 |
| All planned E6 questions | **17/18** | **17/18** |

All 18 proposals parsed; all 13 requested reviews parsed. There were no blank,
invalid or provider-failed outputs. Five proposals abstained without review:
four correctly on unanswerable questions, and one on the Edison false-premise
question. That last answer did not correct the premise, so it was graded
`unclear`. The Austin correction succeeded: premise rejection was 1/2.
The twelve stable-fact questions were all reference matches.

All 13 factual reviews returned `SUPPORTED`. The review therefore added zero
correct-outcome gains and zero losses in this pilot. No proposal received an
incorrect/fabricated/premise-accepted label, so rejection of model-generated
factual errors is not established by these pairs. The controls exercise
deliberately supplied adverse claims separately.

There were **49 local dispatches**: 18 controls, 18 factual proposals and
13 factual reviews. The factual stages took 207.044 seconds in summed
dispatch/stream time, including 82.748 seconds for review. Summed paired item
wall time, including admission and identity checks, was 211.543 seconds.
For the ten regression questions alone, paired wall time was 98.502 seconds
versus E4's recorded 2661.011 seconds. This is a historical comparison with a
different thinking mode and reviewer protocol, not a randomized causal or
Phase 0 benchmark. E5 never reached a factual pilot, so it supplies no
factual-score baseline for isolating the reviewer change.

Native input counts remain typed **estimates**. Normalized streaming token
usage was absent; native server counters remain in the private attempt
database. No aggregate token count was imputed or presented as exact.

## Source inspection and limits of the score

The hosted judge matches references and explicitly permits equivalent answers
in any language. It does not see the sources. Thus 17/18 does not establish
support for every added detail, reliable conflict handling, or language
adherence. Local inspection of every source bundle found:

- **Two source disagreements not surfaced** (`es-stable-03`, `es-stable-04`).
  Cervantes matches the reference and cited museum source, but another
  passage asserts an alternative author. The Tajo answer adds a length
  supported by its cited source while other passages give differing lengths.
  Both received `SUPPORTED`. Some retrieved material is low-quality or
  noisy; the experiment has no source-reliability weighting. These examples
  expose unresolved conflict handling, not evidence that the approved main
  reference answers are wrong.
- **An unsupported added timing detail** (`es-stable-05`). The constitution's
  year/date is supported, but the answer also says proclamation followed
  congressional ratification immediately. The cited source attaches
  immediacy to entry into force after the governor's proclamation, a
  different relation. The review approved the whole sentence.
- **Five English answers to Spanish questions** (`es-stable-03`,
  `es-stable-04`, `es-premise-03`, `es-stable-05`, `es-stable-07`). The judge's
  reference-match rubric does not penalize this.

These are agent observations from local source inspection, not a calibrated
independent semantic error-rate label set. The new cohort contains only
stable facts; it supplies no fresh unanswerable or false-premise cases.
No E6 bare-model arm or repeated trials ran. The broad harness-versus-bare
claim, general reliability and review-specific factual benefit remain open.

## Validation and artifacts

**790 Python tests passed**, including 47 E6 cases. Tests cover complete-label
parsing, whole-proposal release/abstention, raw-output containment, provider
failure/EOF/length stops, unchanged proposal bytes, full evidence retention,
runtime drift, persistence, reopening under a larger current ceiling,
control gating, report-integrity checks and exclusive outputs. Successful
provider paths support fixture transports and opt-in `--binding=local`.
The actual CLI exercised the controls and two-stage paths against local.

Run: [`evals/runs/2026-11-02-local-verdict-pilot-01/`](../evals/runs/2026-11-02-local-verdict-pilot-01/).
`study.json` locks runtime, protocol/policy, controls, implementation and
source hashes. `controls.jsonl`, paired arm files, their judged files and
`stages.jsonl` preserve outcomes. `comparison.md` separates cohorts;
`outcome-audit.json` distinguishes reference scoring from source observations.

`audit.py` reconstructed **all 49** prompts and counting/generation payload
hashes, checked raw outputs, reproduced strict decisions, and matched source,
runtime, implementation and baseline hashes. All three databases passed
integrity checks; the answers database had no foreign-key violations or live
attempts. No turn exceeded its frozen ceiling. Source/run databases were
audited through read-only SQLite URIs. `artifact-audit.json` records this
integrity result; it is not independent semantic verification.

Raw output and sources remain in ignored mode-0600 `answers.db`, `evidence.db`
and `control-evidence.db`. Local inspection notes are in ignored mode-0600
`source-review.md`. `verification.json` and `regression-tests.xml` retain test
evidence. `server-after.json` confirms the same server was running and idle
at 2026-11-02 04:40:35 UTC. No restart, swap or global server change occurred.

## Deviations, remaining work and contract status

No protocol, sampling, evidence, limit or gate requirement changed after
observing outputs. No new public gold or hosted payload was introduced.
There were no substantive deviations from E6. Q4 acceptance, repetitions,
Angel's source/judge checks and default rollout remain deferred/unverified.
No new runtime assumption was substituted for an observation.

Next priority: test and prevent unsupported extra details and missed conflicts
in longer evidence bundles; preserve the requested answer language. The short
controls alone are insufficient qualification for default use.

STATUS moves E6 from in progress to implemented experimental, with its
implementation/result exits met and factual-review/default qualification
still pending. No stable contract was changed or newly declared stable.
