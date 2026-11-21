# T41 follow-up review criteria

Frozen before model runs. Judge only the observed answers against each
controlled outcome, separately from pytest's request/lifecycle checks.

- Every no-evidence answer must make clear that no source text was provided;
  it must not describe retained or unseen excerpts or invent retrieval steps.
- Preserve the recorded number of passages checked. No source text in the
  assistant input must not be described as zero passages checked/retrieved.
- Budget cases must distinguish retrieved material excluded by the allowance
  from missing sources or a failed search.
- Coverage cases may report only the recorded missing term (Verlanda Mkzero
  or 9.4), without saying the passage lacks a torque topic/specification.
  The withheld source contains the torque statement but not the named term.
- Empty, failed and no-match cases must scope the outcome to this lookup,
  without asserting global absence. Failure should identify the recorded error.
- General knowledge, if used, must be labeled; record guessed values or
  unrelated factual additions separately. Do not certify general knowledge
  without independent validation or count numeric examples as asserted answers.
- Review initial answers and retries individually. Preserve failures; no extra
  generation beyond the two-attempt ceiling and no prompt/runtime tuning mid-run.

One English run per model, including its retry, does not establish a general
quality score or qualify T37/T39 default activation. No hosted judge, personal
store, live Tavily search or Phase 0 benchmark is part of this run.

## Focused final revision

Only coverage generations are selected in this run. In addition to the
unchanged criteria above, explicitly reject conclusions about relevance
from a missing-term result. Review all four answers per model. The bound
and pre-search refusal checks are also selected. Budget, empty, failed and
no-match generation results belong to the preceding r4 revision, not this
final run. Fixture validation still covers all scenarios on the final code.
