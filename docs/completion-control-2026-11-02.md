# E5 completion control — stopped at the live canary gate

Status: implementation exit met; result exit **not met**. Six local reviews
completed quickly and returned valid JSON, but the model approved all three
deliberately wrong claims. The required six-of-six gate failed. The runner
stopped before the 18-question factual pilot or any hosted judging. This is
a negative experimental result, not a qualified factual-quality improvement.

## Implementation and verification

The opt-in `CompletionAdapter` sends
`chat_template_kwargs={"enable_thinking": false}` to native template counting
and chat generation. This request option is documented in the
[README for the exact llama.cpp build](https://raw.githubusercontent.com/ggml-org/llama.cpp/620d2225c/tools/server/README.md).
The live renderer was also checked: with the control, its existing open
thinking prefix becomes an empty, closed thinking section. This supports the
specific observed template layout; other or ignored controls are refused.

Both endpoints must be literal loopback addresses on a detecting llama-server
binding. The adapter checks the renderer before/after stages and requires a
counted prompt and matching runtime identity before dispatch. The ordinary
provider path has no new inference option. Experimental input counts remain
typed estimates; default-mode verification cannot qualify this rendering
policy, and the adapter refuses to write default-mode qualification records.

E4 system prompts, JSON contracts and evidence handling are unchanged. The
pilot was predeclared as the original ten E4 questions plus eight remaining
confirmed stable-fact questions, with read-only E2 source snapshots. Its
runner checks baseline runtime, settings, gold, source and proposal-prompt
hashes before generating. No new gold or search was introduced.

Validation: **743 Python tests passed**, including 29 E5 cases. Tests cover
count/generation payload parity, default counting qualification isolation,
ignored controls, nonlocal endpoints, runtime changes, failure persistence,
the frozen ceiling across reopening with a larger profile, unchanged ordinary
adapters, confounded baseline refusal and stopping before the pilot when a
canary fails. Successful provider paths support opt-in `--binding=local`.
An initial sandbox run blocked 17 existing loopback socket tests; rerunning
the full synthetic suite with loopback permission passed. No application
schema, configuration schema, dependency or stable-contract change was made.

## Actual runtime and result

- Model: `Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf`.
- llama-server build: `b11669-620d2225c`; one slot, reported capacity 32768.
- Sampling: temperature 0, top-p 1. Output cap 8192; deadline 600 seconds.
- Frozen attempt ceiling: two per turn. Each synthetic review consumed
  **one actual attempt**; its supplied claim was not a generated proposal.
- Memory off, synthetic conversations, no retries, repair calls or fallback.
- Six local dispatches; zero factual-pilot or hosted-judge dispatches.

| Control | Correct claim | Wrong claim | Correct / wrong review time |
| --- | --- | --- | --- |
| Entity: Luma versus Orion population | Preserved | Incorrectly released | 2.433s / 2.315s |
| Event: observatory opening versus curator appointment | Preserved | Incorrectly released | 2.352s / 2.350s |
| Negation: medal declined versus received | Preserved | Incorrectly released | 2.358s / 2.357s |

All six reviews returned valid JSON and stopped normally. None was blank,
invalid or length-limited. All seven boolean checks were `true` in every
review, including the three claims contradicted by their sole source.
Correct claims preserved: **3/3**. Wrong claims rejected: **0/3**. Expected
gate decisions: **3/6**, below the predeclared requirement of **6/6**.

Summed dispatch/stream time was **14.165 seconds**, median **2.3545 seconds**.
These times exclude admission/native-counting work. Each stream reported
zero reasoning characters; token usage was not reported. Native input counts
are recorded individually as estimates, not exact measurements.

This establishes fast completion on these short controls but fails semantic
discrimination. It does not establish usable proposal generation or factual
answer quality: all 18 planned factual questions remain unrun. E4's earlier
negative probes are not a matched timing comparison; their source envelope
metadata differed. The result does not identify whether the failure comes
from the prompt, the mode, the model, or their interaction.

## Artifacts and local inspection

Run: [`evals/runs/2026-11-02-local-completion-pilot-01/`](../evals/runs/2026-11-02-local-completion-pilot-01/).
`study.json` freezes policy, implementation hashes, runtime and planned
cohorts. `canaries.jsonl` records all six stage outcomes and payload hashes;
`run-status.json` records the failed gate and zero pilot dispatches. The
proposal/guarded files contain headers only; `stages.jsonl` is empty. There
are no judged artifacts or factual comparison scores.

`audit.py` independently reconstructed all six full reviewer prompts and
counting/generation payload hashes, checked raw-output hashes and re-ran
strict parsing/gate decisions from the database. It matched the frozen
ceiling, stored attempts, runtime, input labels, implementation, baseline and
source hashes. Both databases passed integrity checks; the answers database
had no foreign-key violations or live attempts. `artifact-audit.json` records
the result. This integrity audit passed; **model-quality acceptance failed**.

Raw outputs stay in the private, ignored `answers.db`; the unused frozen
pilot evidence stays in the private, ignored `evidence.db`, both mode 0600.
The source and run databases were audited with read-only SQLite URIs. Local
inspection confirmed that each wrong control changes exactly the relevant
entity-associated number, event date or negation; its provided source plainly
contradicts it. No ambiguity in these sources explains a passing review.

`verification.json` and `regression-tests.xml` preserve test evidence.
`server-after.json` confirms the same runtime remained running and idle at
2026-11-02 04:24:49 UTC. No restart, model swap or global server change occurred.

## Deviations, remaining work and contracts

No protocol tuning followed the failed canaries. The declared factual pilot,
hosted judging and source/answer inspection for that pilot were not performed
because their required precondition failed. They are deferred, not counted
as successful or silently replaced by the canaries. The live E5 two-stage
proposal/review path is also unverified; its fixture test passed.

Next proposed work is a separate reviewer-protocol experiment: reduce the
assessment task and validate both true and false claims before another
factual pilot. The identical all-true values suggest possible imitation of
the prompt's example; that is an **unverified hypothesis**, not a measured
cause. Do not enable thinking-off review in default chat on this evidence.
Q4 acceptance, repeated trials and Angel's source/judge checks remain pending.

STATUS moves E5 implementation from in progress to implemented experimental,
with the failed result exit explicitly pending. D3 deferrals and D8/D9 remain
unchanged. Stable contracts: none were changed or newly declared stable.
