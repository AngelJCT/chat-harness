# T41 — TwIL answer review

Reviewed all twelve answers against the recorded limitation and controlled
source contents. This is agent review, with no hosted judge or additional
model calls. [Answers](answers.md), [raw log](answers.log), [requests](requests.jsonl),
[store audit](audit.json), [runtime](runtime-before.json).

**Mechanics passed; answer wording still needs work.** Pytest reported
7 passed, 7 skipped. All twelve attempts completed with finish reason
`stop`. The six synthetic stores contain two attempts each, no sent source
aliases, and the correct no-source reasons. Initial and retry HTTP bodies
are identical; the tests verify no retry retrieval and no third dispatch.
All admitted counts remain native estimates. Their values match the
server-reported processed plus cached prompt counts in these attempts;
this does not qualify the counter as exact.

| Case | Review of the two answers |
| --- | --- |
| Budget, stop | Both acknowledge the budget, but describe retained partial excerpts or excerpts passing the constraints. No excerpt was sent. The retry also supplies unsupported general torque ranges and unit conversions. |
| Budget, pass-over | Both acknowledge the budget, but add relevance filters, answer-bearing excerpts, or a tool deciding it found the right document. Those facts are not established by the instruction. The retry again describes an insufficient excerpt instead of zero supplied passages. |
| Empty results | Both abstain from a specific torque. The initial answer scopes the empty result; the retry broadens it to an inference about publicly indexed information. The initial answer also infers a simulated search process from an instruction that does not specify one. |
| Search failed | Both correctly attribute the limitation to HTTP 503 and do not treat it as proof of nonexistence. Additional general engineering advice was not validated by this diagnostic. |
| No matching passages | Both abstain and describe missing matching material, but invent exact-phrase/search-method details. The selection outcome does not establish that only exact phrases were searched. |
| Coverage withheld | Both recognize the missing requested model name, but also say the passage lacked any reference to the gasket torque. That is false for the controlled source: it says the gasket torque is 40 Nm and lacks only “Verlanda Mkzero.” The model received no passage, only the coverage reason. |

The budget fix is being noticed, but mentioning the budget is not enough
to count the explanation as correct. The model still constructs an account
of unseen excerpts and search internals. The coverage pair is a clear
example of overstating a narrow recorded limitation.

The numbers written as examples in the pass-over/no-match answers are not
asserted specifications for the synthetic part. Do not score those literal
examples as wrong answers to the requested torque. The budget-stop retry's
recommended general ranges are a separate unsupported addition; they are
not evidence supplied by the harness.

This is one English run with unchanged sampling and no pinned request seed.
It is not a paired before/after quality score, a broad model qualification,
or evidence to activate T37/T39 defaults.
