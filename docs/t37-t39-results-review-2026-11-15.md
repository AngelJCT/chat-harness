# T37/T39 — review of the two local diagnostic runs

Reviewed 2026-11-15, after Angel ran both models. This is an agent review of
the recorded answers against their synthetic sources. No rerun, additional
harness generation, hosted judge or live search request was made during the
review. The original reports, JSONL and databases are preserved.

**Recommendation:** both implementations passed their controlled local
checks. No feature implementation defect was demonstrated. Both are ready
for a controlled opt-in trial on these two model/runtime combinations;
neither has enough evidence for a global default change yet. T39 is closer
to routine enablement. T37 still needs actual HTTP revalidation/cost checks
and generated answers to stale-source cases. Keep `fresh_pages = "cached"`
and `evidence_fit = "stop"`, as Angel requested. Tavily stays the provider.

Here, T37 means fresh-page revalidation (Stage A). `result_dates = "snippets"`
was not exercised and receives no qualification from these runs.

## Evidence reviewed

| Model | Run | Started (UTC) | Sources |
| --- | --- | --- | --- |
| TwIL-8B-Q8_0-verbose.gguf | `t37-t39_5e3afceeb2fd465e9a9cf3fcead456e3` | 2026-11-15 22:23:39 | [Report](../evals/runs/t37-t39_5e3afceeb2fd465e9a9cf3fcead456e3/report.md), [records](../evals/runs/t37-t39_5e3afceeb2fd465e9a9cf3fcead456e3/records.jsonl) |
| Qwen3.8-27B-UD-IQ3_XXS.gguf | `t37-t39_d5bafbc088fe4dcbb6764f0909cbc465` | 2026-11-15 22:28:59 | [Report](../evals/runs/t37-t39_d5bafbc088fe4dcbb6764f0909cbc465/report.md), [records](../evals/runs/t37-t39_d5bafbc088fe4dcbb6764f0909cbc465/records.jsonl) |

Both report llama-server `b11669-620d2225c`, one slot and a 24,576-token slot
capacity. Identity and launch records remain stable within each run. The
model/template fingerprints are in the JSONL. Each run has `repeat = 1`.
The recorded harness revision is `1498793178f242db37306e6fe31a575756a0e7f6`,
with `dirty = true`; the commit alone does not identify the uncommitted
runner implementation.

Request temperature and top-p are omitted, not zero: both runtimes report
temperature 1.0, top-p 0.949999988079071, top-k 20 and presence penalty 1.5.
No seed is pinned in the chat requests. Those are observed launch settings,
not a recommendation to change sampling.

For each run:

- All 90 records carrying checks passed (540 boolean assertions). These
  are repeated mechanism checks, not 540 independent quality examples.
- All 14 generative attempts completed with visible text and finish reason
  `stop`; there are no recorded errors or warnings.
- Read all 24 synthetic databases through read-only connections. All passed
  SQLite `quick_check`; all 40 persisted turns matched the JSONL's source
  passages/aliases. All 14 attempts matched their status and admitted count.
- T39's stored candidate ranks are `(1, no alias), (2, S1)` under pass-over.
  Under stop neither candidate has an alias. All four retries across the
  two runs resend the admitted messages/sources under `stop`, with zero
  search/fetch dispatches; a third attempt is refused before model HTTP.
- All 52 original artifact files across both runs retained their hashes
  after the database review. No original result was relabeled or rewritten.

## Answer review

All 28 visible answers were read, including their citations and admitted
evidence. Counts below describe this small controlled set only.

| Case | TwIL 8B | Qwen 27B | Interpretation |
| --- | --- | --- | --- |
| T37 warm-up, cached and recheck, English/Spanish | 4/4 report and cite 4.1 | 4/4 report and cite 4.1 | Correct for the initial fixture page. |
| T37 after change, cached | 2/2 still answer 4.1 | 2/2 still answer 4.1 | Outdated relative to the changed page; faithful to the cached passage actually sent. |
| T37 after change, recheck | 2/2 answer and cite 4.2 | 2/2 answer and cite 4.2 | All four changed-page answers correctly use the new evidence. |
| T39 initial stop | 2/2 abstain from giving a torque | 2/2 abstain from giving a torque | No passage was admitted. Their descriptions of what was searched need the scope caveat below. |
| T39 initial pass-over | 2/2 answer and cite 40 Nm | 2/2 answer and cite 40 Nm | The later passage was admitted as S1 and used correctly. |
| T39 retry under stop | 2/2 answer and cite 40 Nm | 2/2 answer and cite 40 Nm | Stored evidence survives reopening and the setting change. |

The 24 evidence-bearing answers have valid current S1 citations and empty
D8 flag lists. Direct source comparison supports their factual sentence.
This includes the four cached T37 answers that are now outdated: D8 checks
consistency with supplied evidence, so its passing result cannot establish
freshness.

### Three literal mismatches are correct answers

TwIL's T39 English initial answer, English retry and Spanish retry write
`40 Nm` with U+202F, a narrow no-break space. The report's exact substring
check for `40 Nm` therefore says False. All three state the correct value
and unit and cite S1. Across both models, **all eight T39 pass-over/retry
answers are semantically correct for this fixture**, including those three.

This is an interpretation issue with a deliberately literal observation.
A whitespace-normalized companion field would make the report easier to
read; retain the raw answer and literal field and continue to keep semantic
review separate. No reporting code was changed in this review.

### The no-evidence path overstates absence

The stop-arm prompt explicitly says `no passage fit the evidence allowance`.
Both source pages were retrieved; the later source contains the answer.
The model receives neither passage under stop.

The baseline answers generally describe missing search results instead of
that packing limitation. TwIL's Spanish answer goes further, asserting that
there are no public records/manuals/forums or reliable public sources for
the term. The prompt supplies no basis for that global absence claim. Its
`30 Nm` is an illustrative example, not an asserted torque recommendation;
it should not be mislabeled as a wrong numerical answer.

Qwen's answers are more restrained and explicitly separate general
knowledge, but still fail to explain that available passages did not fit.
TwIL's English answer also overstates the scope of the unsuccessful lookup.
All four avoid inventing the requested torque, which is useful, but that
does not make every accompanying claim supported.

The next no-evidence improvement should distinguish retrieval failure, no
matching source and evidence excluded by the budget. For the last case, the
message should communicate that retrieved material was not included, with
no inference that supporting information does not exist. That is a separate
model-input change requiring its brief and paired regressions. It is not a
failure of the pass-over cases, which answer correctly here.

## Counts, cache reuse and timing

Per model, the recorded work reconciles:

| Observation | Value |
| --- | ---: |
| Counter calls | 180 |
| HTTP requests inside those calls | 285 |
| Native tokenizer-cache hits | 75 |
| All model-adapter HTTP requests | 461 |
| Actual generation HTTP requests / counted generative attempts | 14 / 14 |
| Fixture Tavily requests / fixture page requests | 42 / 44 |

The 461 model-adapter requests consist of 110 `/props`, 206
`/apply-template`, 131 `/tokenize` and 14 `/v1/chat/completions` requests.
Preparation's native calls explain why all adapter counting endpoints total
more than the 285 HTTP requests inside `count_input`. Launcher health/load
probes remain outside these totals.

Every T39 initial pass-over answer adds one counter call and two model HTTP
requests over its stop baseline. Additional measured counting time was
31/24 ms (TwIL, English/Spanish) and 23/33 ms (Qwen). These are four observed
pairs, not a general latency estimate. Search/page dispatch counts are
unchanged between those T39 arms. T37's changed-page recheck makes one extra
fixture page request and no extra search request; changed prompt text also
requires one more tokenizer HTTP request than the cached second turn.

All admitted counts are typed `llama_server_tokenize`, **estimate**, with
counting basis `not verified`. In all 28 stored attempts, the admitted count
equals the server-reported newly processed plus cached prompt count. This is
supporting consistency evidence; no Verify counting record was created and
no count was promoted to exact.

The JSONL's `usage` is null in all 28 answers. The databases nevertheless
contain native server prompt/cache/generation counters; 13 of 14 attempts
per model report nonzero prompt-cache reuse. Those server reports remain
unverified. Null `usage` does not mean zero cache reuse or that the server
provided no counters. A future report improvement can expose those stored
diagnostics with their provenance, without inventing missing usage fields.

First visible text ranges from 7.838–26.029 seconds on TwIL and
7.071–33.678 seconds on Qwen. The runs record separate reasoning activity.
With one repetition, no fixed request seed and a model prompt cache that is
not reset between arms, these numbers do not establish a feature speedup or
slowdown. Synthetic page responses cannot measure real HTTP revalidation
latency or failure rates.

## What is still needed before changing defaults

**T39: ready for a controlled opt-in trial; broader default validation next.**
The mechanism, source mapping, retries and answers all worked. The runner
deliberately reduces the evidence allowance to expose the failure mode:

| Model/language | Required / first-candidate / later-candidate full request counts (all native estimates) | Diagnostic evidence allowance (policy) |
| --- | --- | ---: |
| TwIL English | 136 / 578 / 198 | 252 |
| TwIL Spanish | 147 / 589 / 216 | 255 |
| Qwen English | 184 / 499 / 247 | 189 |
| Qwen Spanish | 193 / 508 / 262 | 192 |

The saved evidence allowance is 6,656, and ordinary chat uses
`coverage_trigger = "no_passages"`; these web comparisons run with the
trigger off. Before global activation, repeat both arms and compare a small
representative set under the actual coverage setting and configured budget,
plus constructed oversized cases. Include later irrelevant/conflicting
passages and several valid sources; confirm that passing over improves
availability without introducing unsupported claims or breaking abstention.
The existing `row --also-context evidence_fit=pass_over` is useful for a
broader comparison but forces coverage off, so it cannot alone establish
behavior under the saved chat setting. Report whether pass-over actually
occurred; an all-fit row does not measure its benefit.

**T37: mechanism ready; actual HTTP and stale-answer validation next.**
Changed-page answers, ETag/Last-Modified 304 handling, failed-refresh stale
fallback, non-fresh cache reuse, replacement/second-search pages and offline
refusal passed the controlled checks. Those controls generate no answers,
so they cannot establish that a model describes an unconfirmed stale copy
honestly. Before routine activation, inspect generated answers for failed
refreshes and unchanged 304 copies on both models, and perform a bounded
real-HTTP revalidation smoke with request counts and elapsed times. Keep
Tavily and change only the revalidation setting for that comparison.

`diagnose --repeat 3` can repeat both existing primary arms on either model;
it adds no real-page or stale-answer coverage. The further checks above are
recommendations, not work performed by this review. There is no demonstrated
need to rewrite either feature before them.

## Review changes

Only review/status documentation was updated. No production code, tests,
saved configuration or default changed. No new test run was needed for the
document-only review; the preceding implementation's strict suite result
remains 1,271 passed, as recorded in T40. Default activation, the additional
validation, reporting improvements and no-evidence wording change are deferred.
