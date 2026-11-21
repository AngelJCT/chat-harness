# T41 follow-up candidate 1 — Qwen

All fourteen answers reviewed against the frozen [criteria](../review-criteria.md).
[Saved answers](answers.md), [requests](requests.jsonl), [audit](audit.json).

Mechanisms pass: 9 tests passed, 9 intentional duplicate-adapter skips,
fourteen completed attempts. Seven synthetic lifecycle stores retain the
recorded reasons and no sent aliases. Initial/retry generation bodies
match; no retry retrieval or third dispatch occurs.

- All four budget answers correctly distinguish retrieved material excluded
  by the evidence budget from failed retrieval. They do not invent retained
  excerpts, document contents or torque values.
- Empty and failed pairs correctly report no results and HTTP 503,
  respectively, without asserting global absence or guessing values.
- The first no-match answer reports only the lack of supplied text, omitting
  the recorded word-match reason. Its retry includes that reason accurately.
- Both model-name coverage answers limit the explanation to the missing
  “Verlanda Mkzero” term. Neither claims that the passage lacks torque
  information or that zero passages were checked.
- Both numeric coverage answers preserve the missing “9.4” term. The initial
  answer explicitly recognizes one reviewed passage. Its refusal to report
  a documented value is scoped to the requested version, rather than a claim
  that the underlying passage contains no torque information.

No unrelated lore or unsupported numeric torque ranges appear in this run.
The first no-match answer still omits its specific reason. More importantly,
TwIL's [review](../twil/review.md) rejects the shared candidate: success on
Qwen does not establish acceptance across the local target models.

This is one English run with unchanged sampling and no pinned seed, reviewed
by the agent without a hosted judge. It is not a broad accuracy score or
evidence to enable T37/T39 defaults.
