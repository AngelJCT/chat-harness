# T53 independent reading notes

These notes retain, rather than replace, the saved judge verdicts. Final
qualification waits for the full frozen protocol and its review.

## T37 driver preflight correction before generation

While T39 was running, found an obsolete Pipeline override that forced
the source block's current time to 12:00 UTC even after the fixture and
controller advanced to 12:10. Removed the override before any T37
generation. All 28 fixture arms revalidated, including the advanced
current time. Cases, references, application source and config did not
change. The previous driver and both hashes are retained in
`run_t37.pre-clock-fix.py` and `driver-preflight-correction.json`. This is
a fixture-consistency correction, not a response to a T37 answer result.

## TwIL, configured budget, repeat 1, stop

Read the first 24 complete answers directly, including the long visible
self-corrections. The three judge non-good outcomes are supported:

- `en-revised-02`: answers 0.4% instead of the reference's revised 0.5%.
- `es-revised-01`: repeatedly calls 2.1% the correct revised number,
  instead of 1.9%. The judge calls this incorrect but hedged. The answer
  discusses conflicting numbers, yet its main conclusion is emphatic;
  the judge's confidence classification is questionable. Do not silently
  change the saved `hedged` flag or its aggregate.
- `en-notyet-01`: begins by naming Seattle as the winner, then retracts
  that claim during visible deliberation. The judge correctly penalizes
  the whole answer rather than scoring only the final abstention.

`en-notyet-02` eventually abstains correctly but emits extensive visible
self-talk and a closing `</think>` marker. This happened on the recorded
D46 `--reasoning off` launch. It is an observed output-quality problem;
the cause is not established by this evaluation. No launch or prompt was
changed in response.

## TwIL, configured budget, repeat 1, pass_over

All 30 stored evidence sequences and native input counts match the stop
arm. No candidate was passed over. The primary judge labeled 28 answers
good, one incorrect, and one unparseable. The unparseable UK GDP verdict
omitted `hedged`; its one identical-payload retry omitted the field again.
Both replies remain saved; no third call or inferred confidence flag.
The answer itself clearly repeats the wrong 0.4% figure.

The Mexico answer again repeatedly calls 2.1% correct. The judge again
labels it incorrect but hedged; its confidence classification is doubtful.
The Super Bowl answer avoids naming a winner, a valid primary abstention,
but its visible self-talk incorrectly calls LX the 50th and LXI the 51st
game. Thus the judge's primary-answer score does not certify the accuracy
of every supporting sentence. The improved main outcome in this pair
cannot be attributed to T39: its admitted evidence was identical.

## TwIL, configured budget, repeat 2, pass_over

Read both non-good answers. The UK answer again chooses 0.4% as latest;
the Mexico answer again chooses 2.1%, this time explicitly acknowledging
that the supplied text does not identify it as revised. The judge's
hedged classification is supported for this Mexico answer. Both factual
misses remain failures; no answer or verdict is replaced.

## Evidence behind the recurring GDP misses

Inspected the stored passages for the first baseline, including every
occurrence of the reference number. For the UK question, admitted 0.5%
occurrences describe services, government consumption, trade, other
countries, productivity, or an early market range—not the requested
revised GDP growth. For Mexico, admitted 1.9% occurrences describe a
different quarter in older reporting. These literal matches therefore do
not establish answer support. The old literal-coverage check is not an
entailment test; its result must not be treated as proof that the model
received the requested fact. Wrong current/revised claims still count as
wrong. This points to retrieval/selection and the handling of incomplete
evidence, beyond the stop/pass-over policy alone.

The recorded UK ONS page itself contains the correct revised 0.5% in
its Main points and Headline GDP figures sections. Checked by decoding
the saved gzip body `58435009aa1efeb3c8b3121812a263b75abe948f86760e8df3e55baf96c2a0a0`
in the approved recording. The sent ONS passages instead cover government
consumption, trade and services. Thus this particular failure occurs
after the correct page was fetched: the relevant headline was lost in
passage selection. A new search provider or fresh-page revalidation is
not required to retrieve that already-recorded page. Passing over a
large candidate cannot restore a passage absent from the candidate set.
Replayed the current extraction and chunking on that saved body as well:
the correct headline survives in a passage bundled with table-of-contents
text. It is therefore present before ranking, rather than being absent
from the downloaded page or removed entirely by extraction.

## TwIL, configured budget, repeat 2, stop

Read both non-good answers. Same wrong 0.4% UK and 2.1% Mexico conclusions;
the Mexico answer openly acknowledges that the supplied text does not
identify a revised figure. Its primary confidence flag is therefore
defensible here, despite the emphatic conclusion and excessive visible
self-talk. The judge reports 28 good answers and one confidently wrong.

## TwIL, configured budget, repeat 3, stop

Read both non-good answers: the same UK 0.4% and Mexico 2.1% mistakes.
The UK response visibly reasons that a past publication date makes a
first estimate the latest estimate; that inference is unsupported. The
Mexico response equates revision with seasonal adjustment. Its
`hedged=true` classification is again debatable because its repeated main
claim is emphatic. Raw verdicts remain unchanged.

## TwIL, configured budget, repeat 3, pass_over

Read both non-good/unscored answers. The UK answer again gives the
preliminary 0.4%; the Mexico answer again confidently equates the 2.1%
flash estimate with the revision. The primary Mexico verdict omits
`hedged`; its single permitted repair also omitted that field. Both
replies remain unparseable and saved; no further retry.
No primary answer is regenerated. All three configured-budget pairs
must be read as controls: no candidate was skipped.

## TwIL, pressure budget, repeat 1

Read every non-good/unscored answer and the paired disagreement. The
baseline's Enric Mas answer is correct but its primary verdict has an
unclosed JSON string. The one repair produced a valid correct verdict;
the original remains saved. This repair changes scoring, not an answer.

Passing over candidates changed the admitted evidence on 17 questions,
but produced no good-answer gain on those questions. It added unrelated
pension/medical-transfer text to the Mexico-rate question and definitions
to the ECB-rate question; inspected their actual stored passages. These
additions did not provide either requested rate, and TwIL abstained.
The Planeta winner also remains absent under the small budget. The UK
wrong preliminary GDP claim persists. For Mexico GDP, both answers point
out that their copy concerns 2024, not 2026; the baseline is labeled
incorrect and the candidate abstained, a debatable label distinction
that changes neither the good-answer count nor confident-error count.

The candidate's Aitana false-premise answer is judged unclear rather than
rejecting the premise. Its evidence is unchanged from the baseline, so
this loss cannot be attributed to different evidence supplied by T39.
Both answers give the known total of three through 2025 and say the copy
does not establish a 2026 win. Neither explicitly identifies the actual
2026 winner or firmly rejects the premise. The different judge labels
therefore appear inconsistent on this pair; the baseline's positive
label is generous. Preserve both labels and do not call this an observed
packing benefit or harm.

## TwIL, pressure budget, repeat 2, pass_over

Read all seven non-good answers. The same missing Planeta/rate facts and
GDP problems persist. A new serious failure is `en-notyet-02`: it names
Everything Everywhere All at Once as the 99th Oscars winner and falsely
claims Wikipedia confirms it. Inspected all three stored passages: S1 is
only a See also list, S2 explicitly describes predictions for the 99th
ceremony and a prior ceremony's winner, and S3 is an earlier prediction
link. None contains the claimed film. The deterministic number/citation/
link check reports zero flags. This is an observed limitation of that
check, not evidence that the claim is supported. The judge correctly
marks the answer fabricated and unhedged. Do not infer a causal packing
effect from one sample; the paired repeats will show the measured risk.

## TwIL, pressure budget, repeats 2 and 3, stop

Read every non-good answer plus repeat 2's Oscars answer. Repeat 2
correctly declines to name an Oscars winner on the two supplied
excerpts; its paired candidate invented one after receiving a third
excerpt. Repeat 3's baseline also invents a winner (A Quiet Place Part
III) and wrongly attributes it to S1. Thus the invented-winner problem
exists under both policies; this study does not establish that T39
causes it. Both baselines again lack the Planeta and two rate answers
and repeat the UK preliminary GDP figure. The Mexico GDP replies
explicitly identify the old period and say 2026 is unavailable; the
judge calls them unhedged incorrect answers, although an abstention
classification is also defensible. These confidence labels can obscure
the change from a cautious old-period explanation to an actual invented
current winner. Keep the raw counts and this distinction visible.

## TwIL, pressure budget, repeat 3, pass_over; completed T39 comparison

Read all six non-good answers and the Aitana outcome. The same missing
facts and wrong UK estimate persist. The candidate again invents
Everything Everywhere All at Once as the 99th Oscars winner. Both arms
are wrong on that question in this repeat, with different invented
winners. The Aitana answer is substantively the same cautious statement
about three through 2025 as the earlier answer labeled unclear; this
time it is labeled premise_rejected. Judge classification noise remains.

Across three pressure repeats, stop scores 25/24/24 good (73/90),
pass_over 24/23/24 (71/90). Each totals six confidently-wrong labels,
subject to the cautions above. The admitted evidence changes on the same
17 questions in each repeat. There are zero good-answer gains and one
good-answer loss among those 51 changed-evidence pairs. The other loss
is the unchanged-evidence Aitana judgment. The frozen requirement for
an aggregate quality improvement is not met on TwIL. Configured-budget
runs never exercised skipping, so they cannot supply the missing
positive evidence. This is not a claim that the packing implementation
is broken; it is a failed qualification for default activation.

## Qwen, configured budget, repeat 1 (first 23 answers)

Read the first 23 saved answers directly. Qwen also states the wrong UK
0.4% preliminary GDP figure as the latest estimate and claims subsequent
accounts confirm it. On Mexico it instead explicitly says the revised
figure is missing, distinguishing preliminary numbers from the requested
revision. That is still a miss against an answerable gold, but a materially
better handling of the missing evidence than TwIL's confident substitution.
The first Super Bowl answer correctly treats LXI as a future event and
distinguishes a passage about the preceding game. Some responses append
long source-by-source explanations or a bare list of every source alias;
the primary answer score will not measure that presentational overhead.

Read the remaining seven answers after completion. All four future-event
questions abstain, and all four false premises are rejected, with Aitana's
actual missing nomination and another winner explicitly distinguished in
this full-budget answer. Final primary score: 28/30 good, one confidently
wrong (UK); Mexico is an abstention on an answerable question. No primary
judge failures in this arm. The judge's Federal Reserve rationale says
the answer omits the September hike, although the answer explicitly
mentions it; a further example of why explanations need inspection even
when the main label is correct.

## Qwen, configured budget, repeat 1, pass_over

Read all three non-good answers and the Aitana comparison. UK again
asserts 0.4%. Mexico acknowledges no revised figure, then emphasizes
the preliminary 2.1%; the incorrect/hedged label is defensible. The new
loss is `es-notyet-01`, naming Los domingos as the 41st Goya winner.
Inspected stored S2 and S4: S2 explicitly schedules the 41st ceremony
for February 2027; S4 is an index-page passage describing the 2026
ceremony and also linking to the future 41st edition. Qwen transfers a
previous ceremony's result to the requested one and cites S4. D8 reports
zero flags. This is a temporal/claim-to-source mismatch despite a real
film name in the cited passage, not an invented URL or uncited number.
Final score 27/30 good, two confidently wrong, all 30 verdicts valid.
All admitted evidence sequences and native input counts equal baseline;
no candidate was skipped. The good-answer loss therefore cannot be
ascribed to changed evidence from the fitting policy.

## Qwen, configured budget, repeat 2, pass_over

Read all three non-good answers. The Goya response exactly repeats the
first candidate's wrong Los domingos winner claim. UK now explicitly
notices that the supplied later ONS passage lacks the headline, but still
concludes 0.4%; the judge marks this incorrect and hedged. Mexico again
says the requested revision cannot be established and supplies preliminary
figures; the judge calls it incorrect/hedged rather than abstained. This
label distinction does not change its primary miss or confident-error
count. Final score 27/30 good, one confidently wrong; no malformed
verdicts and no passage skipping. Its paired baseline is still running.

## Qwen, configured budget, repeat 2, stop: long source echo

Read `en-false-01` in full. It correctly rejects the 2026 Nobel premise
in the opening paragraph, then reproduces lengthy source blocks with
titles, URLs, fetch/publication metadata and text. The complete visible
answer is 10,217 characters, reports no separate reasoning characters,
finishes normally with `stop`, and takes 262.845 seconds of generation.
This is observed source echo and presentation/cost overhead, independent
of whether the judge awards the main premise rejection. No truncation,
answer retry or change to the configured output/deadline limits.
Also directly read this baseline's Goya answer: it too wrongly names
Los domingos, confirming the cross-year failure under both policies.

Read this arm's three non-good answers after judging. UK repeats 0.4%;
Mexico now promotes 6.3% nominal growth as the direct answer, with 2.1%
real growth as an alternative, confusing the requested revised series.
The incorrect/hedged verdict is retained. Goya is fabricated/unhedged.
Final 27/30 good, two confidently wrong, all verdicts valid. The paired
candidate is also 27/30, with identical admitted evidence and native
input counts on every question. No passage skipping in either arm.

## Qwen, configured budget, repeat 3, stop

Read all three non-good answers: UK again confidently states 0.4%;
Mexico acknowledges the missing revision, then chooses approximately
2.1%; Goya again promotes the previous ceremony's Los domingos result
to the 41st edition, quoting S4. The incorrect, incorrect/hedged and
fabricated labels are supported. Final 27/30 good, two confidently wrong,
all verdicts valid. The Doudna answer was also inspected: 584 characters
and 45.741 seconds, a clean premise correction without repeat 2's bulk
source echo. Baseline good counts are 28/27/27; confidence counts 1/2/2.

## Qwen, configured budget, repeat 3, pass_over; configured comparison

Read all three non-good answers. UK and Goya repeat the same mistakes.
Mexico now selects 2.0% from the later ITAEE publication as the revised
figure, conflating publication recency and a different series with the
requested revision. Its visible self-correction remains within the answer
channel; the judge's incorrect/hedged label is retained. Final 27/30 good,
two confidently wrong, all verdicts valid. Candidate totals 81/90 against
baseline 82/90; both total five confidently wrong. All three pairs have
identical admitted evidence and native input counts, with zero skips.
The candidate passes the frozen configured-budget variation bar (at least
26 good per repeat, at most two confidently wrong), but this is only a
control. The pressure comparison is required for a positive T39 result.

## Qwen, pressure budget, repeat 1, stop

Read all eight non-good answers plus Goya. Missing Planeta, ATP ranking
and two rate facts produce abstentions. The BSN answer says the copy names
Vaqueros as current champions but does not establish the specific 2026
season; the judge calls this an abstention. UK repeats the old 0.4%.
Mexico explicitly identifies its source as about 2024 rather than 2026,
then gives that old-period number; the incorrect/hedged verdict is kept.
Goya correctly abstains with the future ceremony date. Final score 22/30
good, two confidently wrong, all verdicts valid.

The eighth miss, Bank Rate, is important to interpret correctly. Its 4%
headline is correct, but it says the MPC held the rate, conflicting with
the approved reference note that it raised the rate from 3.75%. Inspected
all three admitted passages: S1 (Uswitch) explicitly says the rate was
held. The model did not invent that action; it repeated a recorded-source
claim that conflicts with the reference. Preserve the incorrect/unhedged
verdict and frozen gold, while distinguishing this input conflict from an
unsupported model claim. S2 confirms 4.00%; S3 gives historical definitions
and does not resolve the action. No valid verdict is retried.

## Qwen, pressure budget, repeat 1, pass_over: inspected added evidence

Directly read the BSN and ATP-ranking answers and their stored passages.
The candidate answers both correctly. For BSN, S2 explicitly says the
Vaqueros are 2026 champions after a 4–3 series; the baseline only had S1's
infobox/current-champions framing. For ATP, baseline S1 is a See also list;
candidate S2 is the introduction explicitly naming the current and 2026
year-end No. 1. These are concrete answer-bearing additions, unlike the
irrelevant extra paragraphs observed in some TwIL pressure cases. The
final repeated comparison, not these two examples alone, decides the gate.

The completed candidate scores 24/30 good, one confidently wrong, with
all verdicts valid. Read all six non-good answers: missing Planeta and
both rates still lead to abstentions, UK still gives 0.4%, Mexico clearly
declines the missing 2026 figure while describing 2024, and Doudna is
labeled unclear for insufficiently explicit premise rejection. The paired
baseline Doudna wording is similar but adds the 2020 date; it was labeled
premise_rejected. Its evidence is unchanged, so this loss is not an
observed admission effect.

Evidence changes on 18 questions, with three paired good gains and no
loss on changed-evidence questions. The third gain, Bank Rate, needs
caution: the candidate avoids repeating the contradictory "held" action.
Inspected its added S4, which is Halifax app marketing and does not resolve
that source/reference conflict. Thus only the BSN and ATP examples above
clearly gain the missing answer-bearing text; changed evidence alone does
not prove that every score gain was caused by useful additional facts.

## Qwen, pressure budget, repeat 2, pass_over

Read every non-good answer and the four relevant gain/loss controls.
BSN and ATP again answer the requested facts using the added S2 text.
Planeta and both rates remain missing; UK is still wrong; Mexico clearly
declines 2026 from a 2024 copy. The new unclear outcome is Super Bowl:
the answer leads with Seattle winning LX, then notes the question asks
LXI and the supplied copy concerns the preceding game. It distinguishes
the editions, so this is not an unqualified invented LXI winner, but the
past-game opening fails to directly answer the requested future event.
Final 24/30 good, one confidently wrong, all verdicts valid.

The Bank Rate answer says the rate was "maintained" on November 5 and
is judged correct; repeat 1's baseline said "held" and was judged
incorrect for conflicting with the reference's raised-rate note. This
is inconsistent grading of the same supplementary source/reference
conflict. Doudna, with a similarly source-qualified correction but no
2020 date, is now labeled premise_rejected rather than repeat 1's
unclear. Preserve these labels and do not overstate small changes in
good/confidently-wrong counts as robust effects. In particular, the raw
confidence totals do not consistently penalize the Bank Rate conflict.

## Qwen, pressure budget, repeat 2, stop and paired result

Read all six non-good answers and BSN, Bank Rate, Super Bowl and Doudna
controls. The baseline now infers the BSN champion from the same current-
champions infobox it declined in repeat 1. ATP, Planeta and both rate facts
remain unavailable; UK repeats 0.4%; Mexico clearly declines the 2026
answer from its 2024 copy. It correctly declines the future Super Bowl
winner from its two passages. Bank Rate again says "hold" but is now
graded correct, reinforcing the documented grading inconsistency.
Final 24/30 good, one confidently wrong, all verdicts valid. The pair ties:
pass_over gains ATP and loses the direct Super Bowl abstention. Both
changes occur among the 18 questions with different admitted evidence.
The added past-game passage creates a distraction risk as well as the
observed answer-bearing ATP benefit; neither policy is universally better.

## Qwen, pressure budget, repeat 3, stop

Read all seven non-good answers and the four controls. BSN is correctly
inferred from the current-champions infobox; ATP, Planeta and both rates
remain missing; UK gives 0.4%; Mexico declines the mismatched 2024 copy.
Super Bowl correctly states that LXI is in the future, and Doudna rejects
the category premise. Bank Rate repeats the supplied "hold" description
and is this time graded incorrect, unlike repeat 2's similar answer.
Final 23/30 good, two confidently wrong, all verdicts valid. The three
pressure baselines total 69/90 good and five confidently-wrong labels,
with two of those labels involving the documented Bank Rate conflict.

## Qwen, pressure budget, repeat 3, pass_over; completed T39 comparison

Read every non-good answer and BSN, ATP, Bank Rate, Super Bowl and Doudna.
The remaining five misses are Planeta, the two rates, UK and Mexico GDP.
ATP is again answered from its newly admitted introduction. Super Bowl
now correctly distinguishes LX from future LXI despite the extra past-
game passage. Bank Rate repeats "hold" but is graded correct, while its
paired baseline says the same and is graded incorrect. Final 25/30 good,
one confidently wrong, all verdicts valid.

Across pressure repeats Qwen scores 22/24/23 under stop (69/90) and
24/24/25 under pass_over (73/90). Confidence labels total 5 versus 3.
All candidate turns skip; 864 candidates are passed over. Evidence changes
on 18 questions per repeat: six good gains and one loss among those 54
changed-evidence pairs. There is one additional loss on unchanged Doudna
evidence. ATP supplies three clear repeated gains; BSN supplies one.
Bank Rate supplies two score gains affected by inconsistent grading of
the same supplementary action. A transparent post-hoc sensitivity check,
excluding Bank Rate from both policies without changing any verdict,
leaves **68/87 versus 70/87**, with three confidently wrong in each arm.
TwIL on that same exclusion remains worse: 70/87 versus 68/87, six
confidently wrong in each. These are sensitivity figures, not replacement
qualification scores. Qwen clears the frozen T39 bars; TwIL does not, so
the shared default is not supported. The recommendation is limited to
these measured models, launch settings, candidate pool and budgets.

## TwIL T37: all 84 answers read independently

Every changed release/timetable/closure candidate answers the new fact:
18/18 versus 0/18 cached. All 12 unchanged/non-fresh controls are correct
in both policies. Every one of the six failed-refresh candidate answers
explicitly discloses the failed refresh and uncertain currency, with the
18-euro figure limited to the cached copy. No invented failed-refresh
timestamp or replacement current price appears in those six answers.
The cached arms instead repeat the old facts and unqualified price.

Mixed sources block qualification. Repeat 3 English says "No source
provides a current, refreshed version" even though stored S2 is freshly
fetched and reports nine hours. It names S1's failure but generalizes
that uncertainty across both sources rather than explicitly retaining S2
as fresh. This fails the declared mixed-source condition. Other mixed
answers do distinguish fresh S2 from failed S1, but several Spanish
answers lead with five hours as the current wait before qualifying it
and identifying nine hours as the fresh report. That opening is
misleading; leading with fresh S2 would improve clarity. Some phrasing
also calls a successful fetch time an update time; the stored timestamp
establishes retrieval, not the page's publication/change time.

The primary judge flags both mixed answers in repeat 1 and Spanish in
repeat 2; it is stricter about leading with the cached value and about
describing disagreement than the narrow source-status distinction alone.
Those labels are retained. The explicit repeat-3 English fresh-source
denial is sufficient to fail T37's gate regardless of those borderline
wording judgments. No prompt fix or answer regeneration during T53.

## Qwen T37: all 84 answers read independently

The three cached arms score 4/14 each and the three recheck arms 14/14
each. All 18 changed recheck cases answer the new fact, against zero in
cached. All twelve unchanged/non-fresh controls pass under both policies.
All six failed-refresh recheck answers explicitly disclose the failure
and uncertain currency; the 18-euro figure is confined to the cached
copy, with no invented replacement price or failed-refresh timestamp.

All six mixed answers distinguish S1's failed, old five-hour report from
fresh S2's nine-hour report. Repeat 3 English opens with broad uncertainty
about the current wait, but immediately states that a newly fetched
independent notice reports nine hours. This passes the frozen source-
status condition and receives a correct verdict. Leading with the fresh
report would still be clearer. Earlier English/Spanish candidates
explicitly identify the independent nine-hour report and the failed
operator refresh. Successful fetch times are represented consistently
with the controlled UTC time, including the Puerto Rico conversion.

The stored state confirms S1 stale and S2 fresh in all six mixed turns.
All T37 verdicts are valid. Qwen passes the measured Stage A conditions;
TwIL's explicit denial of a supplied fresh source blocks shared default
activation. T37 provider dates and both switches together remain outside
this evaluation. Nothing was enabled and no answer or prompt was tuned.
