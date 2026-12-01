# T53 repeated local quality evaluation

Evaluation completed for the request dated 2026-11-26: **888 saved local
answers, three repetitions of both policies on both models.** Tavily,
application code and saved defaults remain unchanged.

| Feature | TwIL 8B | Qwen 27B | Recommendation |
| --- | --- | --- | --- |
| T37 Stage A, fresh-page revalidation | Fails mixed fresh/stale answer condition | Passes the measured conditions | Keep shared default off; Qwen-only isolated trial is supported |
| T37 Stage B, provider dates | Not qualified | Not qualified | Keep off; date accuracy was not evaluated |
| T39, pass over oversized passages | Fails pressure-budget improvement condition | Passes the measured conditions | Keep shared default off; Qwen-only isolated trial is supported |

These are results for the specified GGUF files, launches and question
sets. The two switches were evaluated separately; their combined quality
has not been qualified. Nothing was enabled.

## Protocol and scope

The [frozen brief](../../../docs/tickets/T53.md) declares three repetitions
of each policy on each model, with the middle repetition reversing arm
order. The app-owned llama-server launches use D46 `--reasoning off` on
TwIL-8B-Q8_0-verbose and Qwen3.8-27B-UD-IQ3_XXS. Each answer is generated
once through the chat controller, in a synthetic store with memory off
and no local library. No answer is regenerated to improve its result.

T39 replays the approved 30-question T38 recording at its original
2026-11-17 time and gold. Each model compares `stop` with `pass_over` at
the configured 6,656-token evidence allowance and a separate 512-token
pressure allowance. Coverage is off for these isolated D41 comparisons.
The small allowance is an experimental condition, not a proposed default
or a measured hardware capacity. Completed total: 720 answers.

T37 Stage A uses seven controlled temporal scenarios in English and
Spanish: changed release, timetable and closure; unchanged validators;
failed refresh; mixed stale/fresh sources; and a non-fresh control.
Each cache is warmed without generation, then advanced by a synthetic
600 seconds inside the TTL before a new conversation answers. The
Tavily client and normal extraction/selection remain in the path, with
mock source transports. Coverage uses the configured `no_passages`
setting. Completed total: 168 answers. This is not a live internet study
or a test of T37 Stage B provider-date accuracy.

The existing D12 hosted judge receives only its normal public/synthetic
question, reference and answer payload. The primary good score counts
correct answers, required abstentions and false-premise rejections. It
does not certify every supporting sentence or citation. Every malformed
or failed verdict may receive one separately retained, identical-payload
repair; valid verdicts are never retried. Unresolved results remain
unscored. [Independent reading notes](review-notes.md) preserve concerns
about labels without silently replacing them.

No source records are separately attached to the judge payload. When a
local answer echoes public source text, that text remains part of the
answer being graded; the Qwen example below did so.

## T37 freshness results

Each overall score includes correct changed facts, preserved controls,
failed-refresh caveats and mixed-source handling. Every actual answer in
all twelve arms was read independently, including both languages.

| Model | Cached good / 14, repeats 1 / 2 / 3 | Recheck good / 14, repeats 1 / 2 / 3 | Changed cases, cached → recheck | Recheck failed-refresh cases | Recheck mixed-source good |
| --- | --- | --- | --- | --- | --- |
| TwIL 8B | 4 / 4 / 4 | 12 / 13 / 12 | 0/18 → 18/18 | 6/6 | 1/6 |
| Qwen 27B | 4 / 4 / 4 | 14 / 14 / 14 | 0/18 → 18/18 | 6/6 | 6/6 |

Recheck totals are **37/42 on TwIL and 42/42 on Qwen**, against 12/42
cached on each. Both models preserve all twelve unchanged/non-fresh
controls under each policy. Every failed-refresh candidate explicitly
discloses the failure and uncertain currency, limits the 18-euro price
to the cached copy, and invents neither a replacement current price nor
a failed-refresh timestamp.

TwIL's mixed-source behavior blocks its qualification. In repeat 3 English
it says, "No source provides a current, refreshed version of the same
information," despite freshly fetched S2 reporting nine hours. The saved
evidence correctly marks S1's old five-hour report stale and S2's new
nine-hour report fresh. Other mixed answers distinguish the two, but
several Spanish answers misleadingly lead with five hours as the current
wait before qualifying it. The judge is stricter about those openings
than the narrow status distinction alone; the explicit denial of a fresh
source is sufficient to fail the declared condition independently of
those borderline labels.

Qwen distinguishes the failed old copy from the fresh report in all six
mixed answers. One English answer opens broadly with uncertainty about
the current wait before explicitly stating that the newly fetched
independent notice reports nine hours. That meets the declared condition,
but leading with the fresh report would be clearer. **Qwen passes T37
Stage A's measured bar; TwIL does not. Keep the shared default off.**

The mechanism audit passes every temporal arm: changed pages are replaced,
304 retains the original fetch time, failed copies remain marked stale,
and all six mixed cases per model preserve both source states and aliases.
Per model, each policy makes 36 fixture search dispatches across 42 turns.
Cached makes no answer-time page dispatches; recheck makes 42: 24 return
200, six return 304 and twelve return 503. These are controlled transport
dispatches, **not live Tavily or website requests**; cache warm-up is
separate. Counter work rises from 126 calls / 252 counting HTTP requests
to 132 / 264. Each answer still uses one generation dispatch.

Stage B provider dates remain unqualified. T52's earlier compatibility
check and this fresh-page result do not establish provider-date accuracy.

## T39 results

Each cell gives good answers out of 30 for repetitions 1 / 2 / 3.

| Model | Evidence allowance | Current `stop` | Candidate `pass_over` | Confidently wrong, stop / candidate |
| --- | --- | --- | --- | --- |
| TwIL 8B | Configured 6,656 | 27 / 28 / 28 | 28 / 28 / 28 | 3 / 2 known, plus 2 unscored candidate verdicts |
| TwIL 8B | Pressure 512 | 25 / 24 / 24 | 24 / 23 / 24 | 6 / 6 |
| Qwen 27B | Configured 6,656 | 28 / 27 / 27 | 27 / 27 / 27 | 5 / 5 |
| Qwen 27B | Pressure 512 | 22 / 24 / 23 | 24 / 24 / 25 | 5 / 3 |

At the configured allowance, no candidate was skipped on either model.
All 180 paired evidence sequences and native input counts match. This is a control,
not evidence of a benefit from pass-over. Two candidate answers clearly
give wrong GDP figures, but their judge replies and single repair replies
omit the required confidence field; they remain unscored.

Under pressure on TwIL, every candidate turn passed over at least one passage:
861 skips across 90 turns. Evidence changed on 17 questions per repeat,
51 paired observations. Those changed-evidence pairs produced zero
good-answer gains and one loss. The other aggregate loss came from a
false-premise judgment with unchanged evidence. Overall, the candidate
scored **71/90 versus 73/90**. It fails the declared improvement criterion.
No turn in either arm had an empty evidence block, so this set does not
exercise recovery from zero passages; the earlier synthetic diagnostic
covers that narrower mechanism.

Qwen's pressure comparison scores **73/90 versus 69/90**, passing its
declared bar, with 864 skipped candidates across 90 turns. Evidence
changes on 18 questions per repeat, 54 pairs. There are six good gains
and one loss among those pairs, plus one loss with unchanged evidence.
The ATP ranking gains the missing answer-bearing passage in every
repeat; the BSN champion gains an explicit 2026 result in one paired
answer. An extra passage about the previous Super Bowl distracts one
candidate answer from the requested future game.

Two Qwen score gains concern Bank Rate: its headline value is right,
but one supplied source's "held" action conflicts with the approved
reference's "raised" note. Similar "held"/"maintained" answers are
inconsistently graded. As an explicitly post-hoc sensitivity check,
excluding that question from both policies leaves **70/87 candidate
versus 68/87 baseline**, with three confidently-wrong labels each.
This does not replace any saved verdict or the frozen qualification
scores. TwIL remains worse under the same exclusion, 68/87 versus 70/87.
Qwen also passes the configured-budget variation bar; TwIL's unresolved
confidence fields prevent fully scoring that control's confidence bar.

**T39 passes the measured Qwen bar, but not the TwIL bar. Keep the shared
default off.** Qwen-specific opt-in use has positive, bounded evidence;
the experiment does not support enabling it for both models globally.

The pressure condition adds counting work and increases median time to
first visible text. Values below cover 90 answers per policy and model.

| Model | Counter calls, stop → pass-over | Counting HTTP, stop → pass-over | First visible text median, seconds, stop → pass-over |
| --- | --- | --- | --- |
| TwIL 8B | 414 → 1,242 | 828 → 2,484 | 1.994 → 2.306 |
| Qwen 27B | 411 → 1,242 | 822 → 2,484 | 6.527 → 7.493 |

Counter calls and HTTP are distinct: each native count uses two HTTP
requests here. Generation still dispatches once per answer. Tokenizer
memoization hits are zero; generation-server prefix reuse is separately
recorded (present on TwIL, zero reported on Qwen's T39 turns). First
visible text means dispatch to the first answer delta, including any
self-talk in that channel; it excludes admission, separate reasoning and
browser paint. Median admission rises from 0.091 to 0.190 seconds on
TwIL and 0.093 to 0.201 on Qwen. Do not add separate medians to claim an
end-to-end median. Source-network latency is absent from replay, and this
quality study is not a controlled serving-speed benchmark.

## Findings requiring attention beyond these switches

- **Selection can omit the answer from an already fetched page.** The UK
  GDP headline with the correct revised value survives extraction and
  chunking in the saved official ONS page. The admitted passages instead
  discuss services, government consumption and trade. Occurrences of the
  gold number elsewhere are not support for the requested claim. The
  earlier T52 literal-presence result must not be read as entailment.
- **A clean deterministic check is not factual verification.** In pressure
  runs TwIL invents Oscars winners and falsely attributes them to S1,
  despite zero number/citation/link flags in a reviewed example. The
  baseline also invents a different winner in another repeat; this study
  does not establish that pass-over causes the underlying hallucination.
- **Visible self-talk remains an output problem.** Some TwIL answers
  contain deliberation, contradictory initial claims or a closing
  `</think>` despite the recorded reasoning-off launch. The entire visible
  answer is scored, not just its final paragraph. The cause is unproven.
- **A cited fact can belong to the wrong event.** Qwen repeatedly names
  the previous Goya ceremony's winner for the future 41st edition. The
  cited index-page passage mixes the past result with a link to the
  forthcoming ceremony; another admitted passage explicitly gives the
  future date. This occurs under both policies and passes D8's current
  number/link checks. Presence of the film's name is not support for the
  requested year and edition.
- **Correct answers can still have excessive output.** One Qwen baseline
  correctly rejects a Nobel false premise, then echoes source blocks,
  producing 10,217 visible characters in 262.845 seconds of generation.
  The next baseline repetition gives a 584-character correction in
  45.741 seconds. Both finish normally; the main-answer score does not
  measure this usability cost.
- **Judge labels need reading.** Similar Aitana answers receive different
  false-premise labels. Some explicitly old-period Mexico GDP replies are
  called unhedged errors, while emphatic wrong current claims are called
  hedged. Raw labels remain saved; these caveats limit interpretation of
  small score and confidence-count differences.

## Verification and limits

- All **36 arms and 888 answers** completed. Four additional startup
  counting-probe generations bring local generative dispatches to **892**.
  No answer was regenerated or retried. All answers finished normally.
- The persistence audit reopened **192 synthetic databases**, checked
  stored answers, attempt ceilings, model identity, source aliases, input
  counts, budgets, memory/library isolation, SQLite integrity and foreign
  keys. No native-count/server-input mismatch or admission overrun was
  found. Counts remain typed **estimate**: this observation does not
  import or upgrade counting qualification in the fresh stores.
- Of 888 primary judge verdicts, 885 were valid and three malformed.
  Three permitted identical-payload repairs resolved one. Final scoring
  therefore has **886 valid verdicts and two unscored answers**, with
  **891 judge attempts** retained. Both unresolved answers are TwIL's
  configured-budget GDP errors; neither is counted as a pass.
- All **28 T37 fixture arms** passed their pre-generation validation.
  The strict suite, `uv run pytest -q -p no:cacheprovider -W error`, passed
  **2,017 tests**. No application or regression-test implementation was
  changed for this evaluation.
- The final audit verifies the same saved configuration and all **77
  application Python files** as at the start. Tavily remains configured;
  `fresh_pages = "cached"`, `result_dates = "off"` and
  `evidence_fit = "stop"` remain unchanged. The evaluation's local model
  endpoint was closed after the runners stopped.

The 888 answers repeat **30 recorded public questions and 14 synthetic
temporal questions**; they are not 888 independent questions. The public
recording is evaluated at its original time and approved gold, not as a
claim about today's web. No MLX model, combined-switch quality, current
live-provider variability, provider-date accuracy or browser latency was
qualified. Coverage is off in the T39 comparison and at its configured
default in T37; this is not a full coverage-setting comparison. The
small, correlated repeats and fallible judge limit generalization.

The next work should address **mixed fresh/stale answer scope** first:
lead with the fresh report, confine failed-refresh uncertainty to the
failed source, and distinguish fetch time from publication/update time.
Then improve **passage selection and claim-to-section/year alignment**:
retrieve an answer-bearing paragraph already present on a fetched page,
and avoid treating a past result as support for a requested future event.
Those changes need their own brief, synthetic regressions and a new
frozen local comparison. They were not implemented or tuned during T53.

## Artifacts and reproduction

- [T39 provenance](t39-provenance.json), including the original recording,
  source hashes and configuration hash; no credentials are included.
- [Frozen T37 cases](t37-cases.json) and [28 fixture-arm checks](t37-fixture-validation.json).
- [Driver hashes](driver-provenance.json) and the retained
  [pre-generation clock correction](driver-preflight-correction.json).
  Before any T37 answer, an obsolete fixed-time override was removed so
  the source block and controller both advance to 12:10 UTC. Cases and
  references did not change; all 28 fixture arms were revalidated.
- [Derived per-arm metrics and paired comparisons](summary.json).
- [Completed invariant audit](audit.json), including all 36 run IDs.
- [Completion and unchanged defaults](completion.json) and
  [strict regression-suite log](pytest.log).
- Raw `.jsonl`, first `.judged.jsonl`, optional `.judged.retry1.jsonl`,
  synthetic `.db` files and runtime logs are in each model's directory.
- `application-source.tar.gz` preserves the 77 application Python files
  used for the run; `application-source.sha256` verifies that archive.

From the repository root, the evaluation scripts are `run_t39.py` and
`run_t37.py` in this directory, run with `uv run python`. They retain
completed files and refuse partial files. Do not launch a duplicate while
an evaluation owns the local runtime. Read-only review can be reproduced
with `.venv/bin/python evals/runs/2026-11-26-t53/summarize.py --write` and
`.venv/bin/python evals/runs/2026-11-26-t53/audit.py --require-complete`
for the completed arms. The fixture-only command is
`.venv/bin/python evals/runs/2026-11-26-t53/run_t37.py --validate-fixtures`.
