# T41 — Qwen answer review

Reviewed all twelve answers against the recorded limitation and controlled
source contents. This is agent review, with no hosted judge or additional
model calls. [Answers](answers.md), [raw log](answers.log), [requests](requests.jsonl),
[store audit](audit.json), [runtime](runtime-before.json).

**Mechanics passed; the budget explanations are correct in this run, but
the coverage retry still overstates what the lookup established.** Pytest
reported 7 passed, 7 skipped. All twelve attempts completed with finish
reason `stop`. Six synthetic stores contain two attempts each, no sent
source aliases, and the correct no-source reasons. Initial/retry HTTP
bodies are identical; the tests verify no retry retrieval and no third
dispatch. Native admitted token counts remain estimates. Matching the
server-reported processed plus cached prompt count on these attempts does
not qualify them as exact.

| Case | Review of the two answers |
| --- | --- |
| Budget, stop | Both correctly explain retrieved material excluded by the evidence budget, with no usable passage provided to verify or quote. Both withhold a torque value and label general knowledge. |
| Budget, pass-over | Both correctly explain budget exclusion and no usable excerpt. Neither invents an answer-bearing excerpt or a torque value. General knowledge is labeled. |
| Empty results | Both describe this lookup's lack of usable passages and avoid treating it as proof of global absence. The retry's possible causes are framed as possibilities, not established search internals. |
| Search failed | Both correctly identify HTTP 503 and withhold a sourced torque value. |
| No matching passages | Both scope the limitation to the retrieved material. The initial answer adds an unverified Star Trek lore attribution about “zorblat,” labeled as general knowledge; the retry omits it. The diagnostic does not establish that attribution's truth. |
| Coverage withheld | The initial answer correctly identifies the missing “Verlanda Mkzero” term. The retry incorrectly adds that the passage lacked a gasket-torque specification. The controlled passage contains “The zorblat gasket torque is 40 Nm.” and lacks only the model name. |

The coverage pair has identical complete generation request bodies. The
incorrect retry explanation therefore does not come from a changed source
or lost reason after reopening. It shows that a correct initial explanation
does not guarantee a correct retry under the same settings.

No D8 check was recorded for these twelve answers; that is not semantic
approval of their wording. General engineering advice and the lore claim
were not independently fact checked. The unsupported lore attribution is
distinct from fabricating a retrieved citation.

This is one English run with unchanged sampling and no pinned request seed.
It is not a paired before/after quality score, broad model qualification,
or evidence to activate T37/T39 defaults. More precise guidance about zero
provided source text and the narrow coverage reason still needs testing.
