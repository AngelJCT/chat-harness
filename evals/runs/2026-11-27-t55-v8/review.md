# T55 guidance 8 — rejected

Adding an explicit unverified qualification did not resolve TwIL's
closing assertions. It passes 18/22 mixed-answer checks: one repeated
Spanish answer and three focused Spanish answers still describe the
read source as verified or valid. One English answer also adds an
unrequested Spanish translation. See [independent review](review-notes.md).
The primary answer score does not override those failures.

The [T55 protocol](../../../docs/tickets/T55.md) and all cases are unchanged
from guidance 7. Only the mixed instruction adds the explicit bilingual
qualification. Strict suite: **2,041 passed**; focused: **54 passed**;
all **28 fixture arms** pass. The next revision will replace accumulated
instructions with two source notes and put a retrieval-only label beside
read web text, preserving source content and timestamps.

The full run is retained here, with [provenance](t37-provenance.json),
[cases](t37-cases.json), [console](console.log), [strict suite log](pytest.log)
and all raw answers, verdicts, synthetic stores and attempt IDs in the
model directories. Completed: Qwen passes 22/22 target mixed answers;
both models score 42/42 on the primary judge. All 116 answers were read,
all 100 synthetic stores audited, and all 120 local dispatches counted.
There are 84 valid judge verdicts and no repairs. The 72 non-mixed requests
and all source records match T54. Both runtimes stopped; configuration
and defaults are unchanged. [Audit](audit.json) · [Retry audit](retry-audit.json) ·
[Completion](completion.json). No setting is promoted.
