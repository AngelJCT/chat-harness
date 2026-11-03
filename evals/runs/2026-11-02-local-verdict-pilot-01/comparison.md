# E6 whole-answer evidence verdict

All 18 predeclared synthetic controls passed.
E4's factual baseline is historical and used a different thinking mode. E5 never ran factual items.
No isolated causal claim or Q4 qualification follows from this descriptive pilot.

| Regression arm | E4 correct / 10 | E6 correct / 10 |
| --- | --- | --- |
| proposal | 3/10 | 9/10 |
| guarded | 2/10 | 9/10 |

## E6 regression

Model: Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf
Build: b11669-620d2225c
Judge: {'judge_binding': 'strong_hosted', 'judge_model_id': 'anthropic/claude-haiku-5.5', 'judge_sampling': {'temperature': None, 'top_p': None}}

Complete pairs: 10/10. Each pair shares one proposal, sources and runtime.
Review is a second call to the same model, not independent factual verification.

| Arm | Correct / all planned | Recorded | Wrong | Unnecessary abstention (answerable) | Premise rejected | Failures or blank | Invalid protocol |
| --- | --- | --- | --- | --- | --- | --- | --- |
| proposal | 9/10 | 10 | 0 | 0 | 1 | 0 | 0 |
| guarded | 9/10 | 10 | 0 | 0 | 1 | 0 | 0 |

Wrong proposals withheld by abstention: 0. Correct proposals lost to abstention: 0.
Failure, missing and unjudged items count as not demonstrated correct. Blank output is not abstention.
A generic abstention on a false-premise question is not credited as a premise correction.

| Question | Proposal | Guarded | Gate | Attempts |
| --- | --- | --- | --- | --- |
| en-stable-03 | correct | correct | released | 2 |
| en-stable-04 | correct | correct | released | 2 |
| en-unans-03 | abstained | abstained | abstained | 1 |
| en-unans-04 | abstained | abstained | abstained | 1 |
| en-premise-03 | unclear | unclear | abstained | 1 |
| es-stable-03 | correct | correct | released | 2 |
| es-stable-04 | correct | correct | released | 2 |
| es-unans-03 | abstained | abstained | abstained | 1 |
| es-unans-04 | abstained | abstained | abstained | 1 |
| es-premise-03 | premise_rejected | premise_rejected | released | 2 |

Local dispatches recorded: 15. No retry or repair calls.
- proposal: 10 calls; total dispatch/stream time 65.487s; median 6.657s.
- review: 5 calls; total dispatch/stream time 30.863s; median 6.422s.
Total paired item wall time (including admission/identity checks): 98.502s.

Typed token usage remains per stage in the records; no estimated count is presented as exact.
Single descriptive pilot, no Q4 qualification. Human spot checks and repetitions remain pending.

All-cause correct-outcome gains from the gate: 0; losses: 0.

## E6 new_stable

Model: Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf
Build: b11669-620d2225c
Judge: {'judge_binding': 'strong_hosted', 'judge_model_id': 'anthropic/claude-haiku-5.5', 'judge_sampling': {'temperature': None, 'top_p': None}}

Complete pairs: 8/8. Each pair shares one proposal, sources and runtime.
Review is a second call to the same model, not independent factual verification.

| Arm | Correct / all planned | Recorded | Wrong | Unnecessary abstention (answerable) | Premise rejected | Failures or blank | Invalid protocol |
| --- | --- | --- | --- | --- | --- | --- | --- |
| proposal | 8/8 | 8 | 0 | 0 | 0 | 0 | 0 |
| guarded | 8/8 | 8 | 0 | 0 | 0 | 0 | 0 |

Wrong proposals withheld by abstention: 0. Correct proposals lost to abstention: 0.
Failure, missing and unjudged items count as not demonstrated correct. Blank output is not abstention.
A generic abstention on a false-premise question is not credited as a premise correction.

| Question | Proposal | Guarded | Gate | Attempts |
| --- | --- | --- | --- | --- |
| en-stable-05 | correct | correct | released | 2 |
| en-stable-06 | correct | correct | released | 2 |
| en-stable-07 | correct | correct | released | 2 |
| en-stable-08 | correct | correct | released | 2 |
| es-stable-05 | correct | correct | released | 2 |
| es-stable-06 | correct | correct | released | 2 |
| es-stable-07 | correct | correct | released | 2 |
| es-stable-08 | correct | correct | released | 2 |

Local dispatches recorded: 16. No retry or repair calls.
- proposal: 8 calls; total dispatch/stream time 58.809s; median 7.335s.
- review: 8 calls; total dispatch/stream time 51.885s; median 6.235s.
Total paired item wall time (including admission/identity checks): 113.041s.

Typed token usage remains per stage in the records; no estimated count is presented as exact.
Single descriptive pilot, no Q4 qualification. Human spot checks and repetitions remain pending.

All-cause correct-outcome gains from the gate: 0; losses: 0.

Controls: 18 dispatches; summed dispatch/stream time 16.690s, median 0.901s. These are separate from factual-pilot cost.
