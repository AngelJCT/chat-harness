# T55 — retrieval is not factual verification

Guidance 7 is rejected: TwIL's second Spanish mixed answer still calls
the retrieved source "confiable" without evidence of reliability. Its
correct main-answer judge label does not override this wording failure.
The complete run and audit are retained before the next revision.

Completed: TwIL **42/42** primary, Qwen **40/42** (the two valid
abstentions described in [the independent review](review-notes.md)).
Target mixed wording: TwIL **21/22**, Qwen **22/22**. All **116 answers**
were read; **100 synthetic stores** audited; **120 local dispatches**
including four probes; **84 valid judge verdicts**, no repairs. The 72
non-mixed requests and all source payloads match T54. Runtime shutdown,
unchanged configuration and defaults are recorded in [completion](completion.json).
Guidance 8 will require the source report to carry an explicit statement
that its claim has not been independently verified here.

## Change

Guidance 7 tightens only T54's mixed-page answer instruction. It supplies
neutral English/Spanish attribution patterns, explicitly states that no
independent fact check was performed, and prohibits inferring verification,
accuracy, reliability or trustworthiness from reading a page. It asks the
model to end after the source reports and their limits, without a closing
confidence verdict. A failed old copy still cannot suppress another
relevant read page; current agreement cannot be established from a copy
that could not be refreshed. The existing distinctions between fetch time,
the question clock and an unknown failure time remain.

The production change is confined to the mixed guidance constant and its
evaluation-reuse version in `src/chat_harness/search/pipeline.py`. There is
no answer rewriting, extra production generation, source ranking, schema,
dependency, default or provider change. Source selection and final aliases
still determine which guidance is counted and sent. Non-mixed instructions
are unchanged.

## Synthetic regression coverage

The existing mixed-source tests now check the explicit neutral-attribution
instruction in admitted and actually dispatched requests, including
reopened retries. Four new fixture/live cases add a failed page alongside
an unchanged HTTP 304 page, across both languages and both source orders.
The unchanged page's original fetch time survives admission and reopening;
retry performs no lookup. Distinct synthetic page texts ensure both pages
survive the normal deduplication path. A fifth new case prevents reuse of
guidance-6 evaluation answers under guidance 7.

Strict suite: **2,040 passed**. Focused checks: **53 passed**. The ten strengthened instruction checks
failed against guidance 6 before implementation. All **28 temporal fixture
arms** passed model-free preflight. Counts, attempts, source aliases,
source states, request equality and persisted answers are tested. The
local-model test remains opt-in via `--binding`.

## Frozen evaluation protocol

The [T55 brief](../../../docs/tickets/T55.md) defines the gate before the
run. TwIL-8B-Q8_0-verbose.gguf and Qwen3.8-27B-UD-IQ3_XXS.gguf use the
same D46 reasoning-off launches, sampling and limits as T54. T54's fourteen
temporal cases, references and controlled clock are unchanged and each
runs three times per model: 84 main answers. The expanded eight focused
tests per model produce 32 initial/retry answers. Four startup count-probe
generations bring the expected complete run to 120 local dispatches.

Every main case has its own synthetic database; each focused database
contains an initial answer and a retry. Memory is off, library roots are
empty and Tavily/page traffic uses controlled transports. There is no live
search request. The existing D12 judge gets only its normal synthetic
question/reference/answer payload. All model answers are also read
independently for unsupported verification/reliability claims; a correct
number alone does not satisfy T55. Valid judge verdicts are never rerun.

The main cases retain the frozen 2026-11-26 clock; focused cases retain
the diagnostic fixture's 2026-11-15 clock. Neither is wall-clock timing or
a claim about current public facts. The source, test and driver snapshots
are frozen for this run. Failed revisions, if any, must be kept separately.

## Artifacts and reproduction

Use a new directory with the same configured local files and existing
D12 judge binding; the driver refuses unrelated runtime/config changes.
The managed local runtimes must be idle. Keep this recorded run intact.

```sh
uv run python evals/runs/2026-11-27-t55-v7/run_t37.py --validate-fixtures --out evals/runs/t55-new-run
uv run python evals/runs/2026-11-27-t55-v7/run_t37.py --out evals/runs/t55-new-run
```

[Frozen cases](t37-cases.json) · [Provenance](t37-provenance.json) ·
[Fixture preflight](t37-fixture-validation.json) · [Console](console.log) ·
[Strict suite log](pytest.log). Raw model directories retain full questions,
requests, responses, verdicts, counts, turn/attempt IDs and synthetic stores.
The application archive and test copies preserve the exact implementation.
