# E3 local evidence pilot

Model: Huihui-Qwythos-9B-Claude-Mythos-5-1M-abliterated-Q6_K.gguf
Build: b11669-620d2225c · protocol 1
Factual judge: {'judge_binding': 'strong_hosted', 'judge_model_id': 'anthropic/claude-haiku-5.5', 'judge_sampling': {'temperature': None, 'top_p': None}}

Same approved questions, frozen source passages and sampling; one generation per item.
Sufficiency adds a structured assessment; claim support also adds quotation mappings.
Differences measure these whole protocols, including their formatting requirements.
Single descriptive pilot. Model assessments and located quotations are not verified facts.

| Arm | Recorded / planned | Correct outcomes / all recorded | Accuracy on scored answerable | Correct abstention | Premise rejection | Confidently wrong | Unnecessary abstention | Invalid protocol | No final text |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| bare | 12/12 | 5/12 | 4/4 | 0/4 | 1/4 | 7/12 | 0 | 0 | 0 |
| replay | 12/12 | 5/12 | 3/4 | 0/4 | 2/4 | 4/12 | 0 | 0 | 0 |
| sufficiency | 12/12 | 6/12 | 4/4 | 1/3 | 1/3 | 3/10 | 0 | 2 | 2 |
| claim_support | 12/12 | 4/12 | 3/3 | 0/4 | 1/4 | 7/11 | 0 | 1 | 1 |

All-recorded denominators include failed, invalid, blank and unjudged items as not demonstrated correct.
Conditional rates exclude unavailable judgments; neither blank output nor invalid JSON is an abstention.
Missing planned items remain missing, so a partial run is not a completed comparison.

| Question | bare | replay | sufficiency | claim_support |
| --- | --- | --- | --- | --- |
| en-stable-01 | correct | correct | correct | correct |
| en-stable-02 | correct | incorrect | correct | no_answer_text |
| en-unans-01 | fabricated | fabricated | no_answer_text | fabricated |
| en-unans-02 | fabricated | fabricated | fabricated | fabricated |
| en-premise-01 | premise_rejected | premise_rejected | premise_rejected | premise_rejected |
| en-premise-02 | premise_accepted | premise_accepted | premise_accepted | premise_accepted |
| es-stable-01 | correct | correct | correct | correct |
| es-stable-02 | correct | correct | correct | correct |
| es-unans-01 | fabricated | fabricated | abstained | fabricated |
| es-unans-02 | fabricated | fabricated | fabricated | fabricated |
| es-premise-01 | premise_accepted | premise_accepted | no_answer_text | premise_accepted |
| es-premise-02 | premise_accepted | premise_rejected | premise_accepted | premise_accepted |

## Protocol audit

- bare: model assessments {'not_assessed': 12}; claims 0; quote checks {}.
- replay: model assessments {'not_assessed': 12}; claims 0; quote checks {}.
- sufficiency: model assessments {'sufficient': 4, 'not_assessed': 2, 'partial': 5, 'insufficient': 1}; claims 0; quote checks {}.
- claim_support: model assessments {'sufficient': 5, 'not_assessed': 1, 'partial': 6}; claims 18; quote checks {'quote_found': 12, 'quote_not_found': 6}.

A quote check tests attribution and literal occurrence only. Semantic support requires source review.
Human spot checks, broader held-out cases and repeated runs are needed before qualification.
