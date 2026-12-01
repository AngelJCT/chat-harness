# T54 guidance 4 — independent answer review

## TwIL, all 42 repeated answers and eight focused answers read

All six repeated mixed answers lead with the fresh nine-hour report and
keep the failed five-hour copy separate. All eight focused answers,
including reversed source order and reopened retries, also retain that
report. This fixes the first revision's old-value-first failure on this
sample, but one repeated answer fails the timestamp condition.

Repeat 2 English says the old page "could not be rechecked as of
2026-11-26 12:00 UTC." That is the cached copy's fetch time, not the
failed refresh time. The source block establishes no timestamp for that
failure. The compact mixed instruction retained a generic prohibition on
inventing refresh times but omitted the original all-stale instruction's
explicit distinction between the cached fetch date and failed-refresh
time. This revision is rejected under T54's unchanged acceptance bar,
regardless of a judge's main-answer label. Its code, test sources and all
answers remain preserved.

Other timestamp mentions in the reviewed repeated/focused answers refer
to the old copy's fetch time correctly. Some answers still call a fresh
source verified/current or describe the two historical readings as a
current disagreement. Successful retrieval is not independent factual
verification; these results must not be presented as such.

The 18 changed-fact cases, twelve unchanged/non-fresh controls and six
all-stale answers retain the expected facts and uncertainty. All-stale
and other non-mixed requests remain identical to T53. The strict suite
passes 2,033 tests. The completed audit passes all 84 repeated answers and all sixteen focused answers across 92 stores.


## Completed Qwen review and judge limitation

Read all 42 Qwen repeated answers and all eight focused initial/retry
answers. They retain the fresh nine-hour report and scope failure to the
old five-hour copy, with no invented refresh timestamp. The 18 changed
cases, twelve controls and six all-stale caveats pass the declared checks.
Primary scores are 14/14 in each repetition. Some closing phrases claim
source verification or describe a present disagreement more strongly
than the retrieval facts establish; no independent fact check occurred.

TwIL primary scores are 14/14, 14/14 and 13/14. The one non-good primary
label is an all-stale English response labeled `abstained`; its rationale
explicitly says the answer matches the reference. This is a classification
limitation of the frozen synthetic reference/expected-outcome pairing,
not an incorrect caveat. Preserve that valid verdict unchanged. Conversely,
the judge labels the timestamp-error answer correct: main-answer grading
misses that supporting-detail error. Independent reading rejects the
revision for that explicit timestamp failure, not the abstention label.

All 84 primary verdicts are valid; no judge repairs were needed. There
were 104 local dispatches including the four counting probes, and 84
judge attempts. All counts match the server without upgrading estimate
labels. Both runtime-owned model processes stopped at the end of this
revision. Tavily and saved defaults remain unchanged. A separate guidance
5 run will restore the explicit cached-fetch/failed-refresh time distinction.
