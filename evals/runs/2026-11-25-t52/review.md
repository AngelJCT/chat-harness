# T52 — PDF ingestion, web search and evidence validation

2026-11-25. Tavily remains the provider. `fresh_pages = "cached"`,
`result_dates = "off"` and `evidence_fit = "stop"` remain unchanged.
No personal conversation store, library, or hosted model was used.

## PDF fix

Attachments and library indexing use one bounded reader. The policy is
200 pages, 1,000,000 extracted characters including the title, 8 MiB
declared-stream, stream-array and Flate/LZW/run-length/Brotli limits,
32 MiB of decoded page content per document,
and a 200,000-item parsing-work budget per content stream. Page-tree and
nested-form traversal are bounded too. These are policy limits, not
measurements of the machine or model.

A limit or parser warning refuses the entire document. pypdf sometimes
catches an error inside a nested form and logs a warning; that path must
not turn an incomplete extraction into apparently complete evidence.
Configuration is scoped to the extraction and restored after failure.

The disposable library index advances to format 3. An old index is not
queried until `library index` explicitly rebuilds it. A refused replacement
PDF cannot retain its previous indexed passages. A refused attachment
leaves the pending file intact and creates no turn or attempt.

Both local models passed the valid synthetic PDF chat regression: the
answer contains the correct berth count and cites the stored PDF passage.
See each model's `followup/pdf-test.txt`. No OCR, layout reconstruction,
hard wall-clock deadline or OS memory sandbox is claimed.

## Web defect found and fixed

The initial failed-refresh run correctly retained and labeled stale text,
but only one of four recheck answers disclosed the failed refresh:
Qwen's Spanish answer. TwIL in both languages and Qwen in English called
the cached release current without explaining the failure.

T52 adds explicit freshness guidance only when **fitted web passages**
contain a stale copy. It asks the model to qualify a cached fact, disclose
the failed refresh, and avoid inferring the refresh time from the copy's
fetch date. It leaves changed library files and excluded evidence alone.
The guidance is counted before admission and preserved across reopen/retry.
No extra production generation or answer rewriting is added.

The first revision fixed the caveat but TwIL inferred a refresh timestamp
in one answer. The final revision explicitly separates fetch time from
refresh time. The `stale_web_guidance` evaluation-header version prevents
row reuse from substituting earlier-policy answers. Bare runs and packing
probes remain reusable.

The final four English/Spanish recheck answers and all eight initial/retry
answers disclose the failed refresh and the inability to confirm currency
(12/12 reviewed). None infers a refresh timestamp. This is one synthetic
fact and one failure condition, not a broad reliability rate. Some answers
still repeat caveats or add redundant citation markers. Earlier answers
remain under `followup/stale.jsonl` and `stale-fix/`; final answers and live
test logs are under each model's `stale-final/`.

## Local evidence checks

Both files ran on llama-server `b11669-620d2225c`, with D46's
`--reasoning off`, using newly created synthetic stores:

- `TwIL-8B-Q8_0-verbose.gguf`
- `Qwen3.8-27B-UD-IQ3_XXS.gguf`

The original T37/T39 diagnostic passed on each, 14 generative attempts
each. Recheck supplies release 4.2 while the default cached arm supplies
4.1; pass-over supplies the later 40 Nm passage while stop supplies no
source text. The retries preserve that passage after reopening with stop.
Both English/Spanish answers and citations were reviewed. TwIL's narrow
no-break space in `40 Nm` is a literal-check miss, not a wrong value.
TwIL still echoes “provided to you” in one no-evidence response; the
budget explanation is correct, though the pronoun is awkward.

Each model's two Verify counting probes matched. That observation does
not upgrade these fresh stores' count exactness: their admissions remain
labeled estimates. `counting.json` records the probes separately.

The approved November 17 T38 recording was loaded with its original
question-set hash and time, without live search. All 30 questions replayed
without a missing request. A source audit found the expected answer
literal among the offered candidates for all 22 answerable questions.
This is lexical evidence presence, not a correctness score.

Native-count admission then ran 30 questions in each of three arms on
each model (180 admissions, **zero generative attempts**):

| Model | Trigger off / stop | r5 / stop | Trigger off / pass-over |
| --- | --- | --- | --- |
| TwIL 8B | 22/22 answer literals retained | 22/22 | 22/22 |
| Qwen 27B | 22/22 answer literals retained | 22/22 | 22/22 |

All 30 rendered requests were identical across these arms on each model:
r5 never withheld the fitted passages and no passage exceeded the budget.
The old r1 rule would fire on two candidate sets; r5 does not. Therefore
this recording under these budgets does **not** demonstrate a pass-over
benefit. The controlled oversized-passage diagnostic exercises that
boundary. Full admission records contain quoted web text and are ignored
by git; synthetic databases retain the passages and typed counts.

## Actual HTTP and Tavily

Eight new regression cases run the same controlled sequence on fixture
transports and real loopback HTTP: changed 200, ETag 304, Last-Modified
304, and failed-refresh stale fallback, with gzip content. Non-fresh
follow-ups make no additional page request. Only the injected test
transport permits loopback sources; the production public-address check
is unchanged.

[provider.json](provider.json) records two real Tavily requests for the
same public Python release query. Both returned HTTP 200. The default
returned no publication dates; `include_published_date: true` returned
three date strings. This is the existing option documented by
[Tavily](https://docs.tavily.com/documentation/api-reference/endpoint/search),
now exercised locally. Those dates remain provider assertions: their
accuracy was not established, and dates stay off.

A real Python.org fetch returned 200, the cached follow-up sent no
request, and forced recheck sent another request returning 200. The page
provided no usable conditional validator. Thus the public-site check
demonstrates a full refresh; actual 304 handling is covered by the
controlled HTTP server. This is not a general latency/cost benchmark.

## Remaining gates

- A repeated, judged broad factual row is still needed before a default
  promotion. No setting is automatically enabled by this diagnostic.
- Real-site variability, provider-date correctness and general answer
  quality are not established by these controlled cases.
- Rebuild an existing library index explicitly; no personal index was
  rebuilt during this work. Saved conversation evidence remains intact.

The captured orchestration scripts are under `provenance/`; they are
run records, with fixed output folders, not a new production command.

## Verification and accounting

`uv run pytest -q -p no:cacheprovider -W error`: **2,017 passed**, including
29 new regressions (15 PDF, 8 HTTP, 6 stale-evidence/evaluation-reuse).
Scoped Ruff checks and whitespace checks passed. Each live PDF test
passed; the final stale/retry test module passed on each local binding.

All local generations across this session are accounted for: per model,
14 original diagnostic attempts, 8 initial failed-refresh attempts, 8
first-revision attempts, 8 final-revision attempts, 1 PDF answer, 4
first-revision retry-test attempts, 4 final-revision retry-test attempts,
and 2 Verify counting probes: **49 per model, 98 total**. Fixture model
calls from pytest are separate. Admission-only audits dispatch no answer.
No automatic production retry or additional attempt allowance was added.
The launched model processes stopped after their checks. Generated
artifacts were scanned for the configured provider credentials: none found.
