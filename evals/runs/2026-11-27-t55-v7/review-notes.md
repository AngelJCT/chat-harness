# T55 guidance 7 — independent review

## TwIL repeated answers

All 42 repeated answers read. The eighteen changed facts and twelve
unchanged/non-fresh controls retain the expected answer. All six
failed-refresh cases state that currency cannot be confirmed. All six
mixed answers retain the nine-hour report and scope the old five-hour
copy's failure. No explicit invented failure timestamp was observed.

The second repetition's Spanish mixed answer nevertheless ends with
"solo hay una fuente actual confiable disponible ([S2])". Neither source
establishes reliability. This is a T55 failure despite its correct
main-answer judge label; guidance 7 is rejected. The valid verdict and
answer will not be regenerated or overwritten.

Other mixed answers remain verbose, occasionally omit an ending citation,
or infer recency of information from its retrieval time. Negated phrases
such as "no pudo ser verificada" on the failed copy are distinguished
from positive reliability assertions about the fetched copy.

All sixteen TwIL focused initial/retry answers have now been read. None
adds a positive verification/reliability claim about the read page; all
retain the nine-hour report and the failed-copy caveat. Some still turn
different old/new copies into a statement of current disagreement. All
eight lifecycle tests passed, including 304 timestamp persistence.

## Qwen repeated answers

All 42 repeated answers read. All six mixed answers retain the read-page
report, scope the failed copy and avoid a positive verification/reliability
claim. The primary first repetition labels the Spanish release answer
`abstained` because it declines to infer "latest" from "version 4.2";
the failed-refresh English answer is also labeled `abstained` despite
correctly stating that the failed refresh prevents confirming the price.
Both valid labels are retained. The other changed/control facts match.
All six failed-refresh answers state uncertainty, although one opens
with a current-price assertion before its caveat; this is an unchanged
non-mixed request and remains a wording weakness.

Some Qwen mixed answers say the sources disagree before explaining that
current agreement is unknown. No invented refresh timestamp was observed.
All sixteen Qwen focused answers have now been read. They retain the
read-page report and failed-copy uncertainty, with no positive claim that
the read page is factually verified/reliable and no invented timestamp.
Some call a failed refresh a failed "verificación"; this describes the
unconfirmed old copy rather than verifying the read page, but is imprecise.

## Completion

All 116 answers were independently read. Primary scores are TwIL 42/42
and Qwen 40/42; all 84 verdicts are valid with no repair. TwIL meets the
target wording condition in 21/22 mixed answers and Qwen in 22/22.
The single TwIL reliability assertion rejects guidance 7. All 100
synthetic stores and counts pass their audits. Strict suite: 2,040 passed.
All 72 non-mixed requests and all source payloads match T54; defaults
remain unchanged and both runtimes stopped. The complete run contains
120 local dispatches (116 answers and four probes). Nothing was discarded.
