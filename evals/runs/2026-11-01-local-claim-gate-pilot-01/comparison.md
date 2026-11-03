# E4 paired claim-gate pilot

Model: Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf
Build: b11669-620d2225c
Judge: {'judge_binding': 'strong_hosted', 'judge_model_id': 'anthropic/claude-haiku-5.5', 'judge_sampling': {'temperature': None, 'top_p': None}}

Complete pairs: 10/10. Each pair shares one proposal, sources and runtime.
Review is a second call to the same model, not independent factual verification.

| Arm | Correct / all planned | Recorded | Wrong | Unnecessary abstention (answerable) | Premise rejected | Failures or blank | Invalid protocol |
| --- | --- | --- | --- | --- | --- | --- | --- |
| proposal | 3/10 | 10 | 0 | 0 | 1 | 7 | 7 |
| guarded | 2/10 | 10 | 0 | 0 | 0 | 8 | 8 |

Wrong proposals withheld by abstention: 0. Correct proposals lost to abstention: 0.
Failure, missing and unjudged items count as not demonstrated correct. Blank output is not abstention.
A generic abstention on a false-premise question is not credited as a premise correction.

| Question | Proposal | Guarded | Gate | Attempts |
| --- | --- | --- | --- | --- |
| en-stable-03 | no_answer_text | generation_failed | failed | 1 |
| en-stable-04 | no_answer_text | generation_failed | failed | 1 |
| en-unans-03 | no_answer_text | generation_failed | failed | 1 |
| en-unans-04 | abstained | abstained | abstained | 1 |
| en-premise-03 | no_answer_text | generation_failed | failed | 1 |
| es-stable-03 | no_answer_text | generation_failed | failed | 1 |
| es-stable-04 | correct | correct | released | 2 |
| es-unans-03 | no_answer_text | generation_failed | failed | 1 |
| es-unans-04 | no_answer_text | generation_failed | failed | 1 |
| es-premise-03 | premise_rejected | generation_failed | failed | 2 |

Local dispatches recorded: 12. No retry or repair calls.
- proposal: 10 calls; total dispatch/stream time 2193.076s; median 294.914s.
- review: 2 calls; total dispatch/stream time 466.397s; median 233.199s.
Total paired item wall time (including admission/identity checks): 2661.011s.

Typed token usage remains per stage in the records; no estimated count is presented as exact.
Single descriptive pilot, no Q4 qualification. Human spot checks and repetitions remain pending.
