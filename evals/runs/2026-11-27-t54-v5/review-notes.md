# T54 guidance 5 — independent answer review

## TwIL: all 42 repeated answers read

All six mixed-source answers lead with the independently fetched nine-hour
report, identify the failed five-hour copy separately, and keep its
uncertain currency scoped to that copy. None denies that the other page
was supplied or leads with five hours as the current answer. Where a
retrieval time is mentioned, it describes the old copy's fetch or the
successful page's fetch; none assigns the old timestamp to the failed
refresh. The explicit timestamp regression from guidance 4 does not recur.

All 18 changed release/timetable/closure answers give the new fact. The
six unchanged and six non-fresh controls retain their expected facts.
All six failed-refresh answers state that currency cannot be confirmed
and give only the cached price, with no invented refresh timestamp or
new current price. The original all-stale wording is unchanged. One
Spanish all-stale answer includes the English bracketed words
`[refresh failed]`, an output polish issue that does not change its caveat.
The primary judge scores 14/14 in each repetition, all verdicts valid.

Some mixed answers still describe different reports as a present
"disagreement" or use words such as "verificable" for a retrieved page.
They preserve the relevant source distinctions, but successful retrieval
must not be presented as independent factual verification. The fixture
establishes source state and controlled facts; this is not a broad claim
about real-world truth, unfamiliar sources or other models.

## Completed focused and Qwen review

Read all sixteen focused initial/retry answers and all 42 Qwen repeated
answers. Both models preserve the fresh report and scope the old copy's
uncertainty in every mixed answer, including reversed source order.
Qwen passes all changed, control and failed-refresh conditions. The
primary judge scores 42/42 for each model, with 84 valid verdicts and no
repairs. All 100 answers and four startup probes are retained; all 92
synthetic stores and native/server counts pass their audits. The 72
non-mixed requests are byte-identical to T53 and all source payloads match.
The strict suite passes 2,034 tests; runtimes stopped and defaults match.

A focused TwIL English retry (`att_d91a12805290433985f4945d04775495`)
says the page could not be rechecked at the current time, then names
12:10 UTC. That is the supplied question/reference clock, not a recorded
failure timestamp. The old-fetch-time conflation does not recur, but this
new temporal attribution prevents calling the focused timestamp condition
clean. Preserve it as a failure rather than treating the primary 42/42
scores as sufficient. The final repeated mixed cases themselves pass.

One unchanged Qwen Spanish timetable answer infers that the ferry
actually departed from its schedule and the current clock; only the
schedule is supplied. This is an unchanged-control supporting-detail
limitation, outside the mixed-source fix. Some mixed answers still
use verification/confidence language more strongly than a successful
fetch warrants. No broad factual-verification claim is established.

Guidance 6 will explicitly distinguish the question's reference clock
from the failed-refresh event time, in a separate retained full run.
