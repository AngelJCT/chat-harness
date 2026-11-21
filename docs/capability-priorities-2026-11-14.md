# Current-capability priorities — 2026-11-14

**Follow-up, 2026-11-15:** the first two implementation recommendations below
are now built as opt-in features: [T37](tickets/T37.md),
`web.fresh_pages = "recheck"`, and [T39](tickets/T39.md),
`context.evidence_fit = "pass_over"`. The review found no blocking defect in
those paths: 206 targeted Python tests, 24 frontend tests and six additional
synthetic probes passed. Both settings remain off in the defaults and the
saved local config; runtime switch overrides were not inspected. The
additional interaction regressions were added later on 2026-11-15 (eight
cases). The [T40](tickets/T40.md) opt-in diagnostic runner is now built and
both local runs have been [reviewed](t37-t39-results-review-2026-11-15.md).
Their controlled mechanisms and source-backed answers pass; real-page and
broader/default-setting validation remain. Both defaults are still off.
The dated assessment below is preserved as the rationale for that work.

Angel deferred E16 implementation and desktop packaging to improve the existing
app. For search, the priorities are **current facts/news** and **comparisons and
multi-source research**. This is an assessment and proposed order of work, not
an implementation brief or a decision to change defaults.

The React interface and Python backend remain reusable for a later desktop
package. Bundling dependencies, starting/stopping processes, updates and
installation still need engineering and acceptance checks.

**Keep Tavily as the baseline.** The code currently hardcodes basic/general
search in `src/chat_harness/search/tavily.py`. Improving evidence acquisition,
freshness and selection should precede a provider replacement. Whether any
change improves local-model answers remains to be measured.

## Findings and recommended work

| Order | Observed behavior | Recommended change and acceptance example |
| --- | --- | --- |
| 1 | `route.fresh` bypasses the search-result cache, but `Fetcher.fetch` still returns a page within its TTL. A synthetic latest-update request fetched a changed page only once across two search requests and retained its earlier text. | Define freshness through the entire pipeline. A fresh lookup should revalidate relevant page copies under bounded deadlines; failed revalidation must preserve the existing honest stale/failure labels. Keep publication, modification, retrieval and revalidation times distinct. |
| 2 | `pack_context` stops at the first passage that exceeds an allowance. In a synthetic fixture, a long candidate followed by a short candidate sent neither; the same short candidate alone fit. This is the documented current policy, not a newly introduced regression. | Try later useful candidates within a bounded selection/counting budget. Preserve supplied-file behavior, ranking and typed counts. A comparison must not lose all usable evidence merely because its first candidate is too large. |
| 3 | Every search uses `topic="general"` and `search_depth="basic"`. The normal path searches once. T22 can repeat the same query excluding one origin's domains, but does not target missing comparison dimensions. | Add explicit, bounded news/date-aware retrieval and missing-dimension follow-up. For a comparison, collect evidence for each requested option and criterion; expose missing cells as unknown. Start with explicit or deterministic routing. Any model-assisted planning needs its own budget and compatibility assessment. |
| 4 | Independence grouping and near-duplicate handling already exist. Coverage checks primarily track terms; D8's checks do not establish semantic truth. Multiple origins can still repeat a claim or discuss different dates/scopes. | Build on the existing provenance controls. Keep dates, units and scope attached to evidence; make unresolved disagreement visible. Do not equate source count or keyword coverage with corroboration, introduce automatic domain authority weights, or revive the ruled-out model-review experiments. |
| 5 | Web fetch accepts HTML/plain text, not PDF. Web extraction still flattens code blocks; T35's preservation is for local/attached files. Local PDF extraction has a byte ceiling but no page/extracted-text ceiling. | Bound PDF processing first, then assess web PDF support for reports and announcements. Preserve the surrounding qualifications, rows and sections needed to interpret extracted facts. Web code preservation is a lower priority under Angel's selected use cases. |

Relevant code: `search/pipeline.py` (`WebSearch.run`, `_prepare`, `_search`),
`search/fetch.py` (`Fetcher.fetch`, `_TYPES`), `context.py` (`pack_context`),
`search/coverage.py`, `search/passages.py`, and `search/library.py` (`_pdf_page`).

Tavily documents news searches, publication-window controls, publication-date
metadata and cached-copy freshness controls. Publication windows can exclude
continuously updated pages, and its inferred dates are not guaranteed original
publication dates. Parameters should follow the question's temporal needs and
be verified against the binding before rollout.
[Tavily Search documentation](https://docs.tavily.com/documentation/api-reference/endpoint/search).

## Provider comparison

| Option | Proposed role |
| --- | --- |
| Tavily | Retain the baseline and first improve its use. The documented allowance is 1,000 free credits/month; basic search costs one credit and advanced costs two. A deeper search is a candidate to test, not an automatic improvement. [Pricing](https://docs.tavily.com/documentation/api-credits). |
| Brave Search | First alternative to evaluate for web/news retrieval. It offers its own index; search is documented at $5 per 1,000 requests with $5 monthly free credits. No superiority is established for this harness. [Index](https://brave.com/search/api/), [pricing](https://api-dashboard.search.brave.com/documentation/pricing). |
| Exa | An additional candidate if search with extracted contents/highlights helps the research cases. Defer integration until the baseline exposes a retrieval gap worth testing. [Search API](https://exa.ai/docs/reference/search). |

Documentation checked 2026-11-14. No live comparison or search-provider calls
were made through the harness. The assistant's own research workflow combines
queries, opening sources and follow-up investigation; replacing a search API
alone cannot establish the same answer quality. OpenAI's documented web-search
tool is integrated with hosted models, which would introduce a hosted-model
dependency if used for generation here.
[OpenAI web-search documentation](https://developers.openai.com/api/docs/guides/tools-web-search).

## Other existing features worth improving

- **Memory that consistently applies explicit preferences.** Current retrieval
  is lexical, including preferences. A synthetic stored preference, “Please
  answer in Spanish,” was not retrieved for a reverse-proxy question, but was
  retrieved for a question mentioning answering in Spanish. This checks
  retrieval, not the language an actual model would choose. Consider a small,
  explicitly pinned preference/project-constraint budget with edit, supersede
  and forget behavior; ordinary factual notes can remain retrieved on demand.
- **Useful local-document context.** Search currently returns matching chunks.
  Evaluate bounded neighboring sections so a procedure or comparison keeps
  its qualifications. T33 and T35 are already built but off; qualify those
  existing options before adding overlapping features.
- **Conversation continuity.** The optional history digest preserves openings
  of earlier user messages, not a durable record of agreed constraints or
  current decisions. Explicit user-controlled project/conversation context
  deserves evaluation before another automatic summary mechanism.
- **Recovery and everyday reliability.** SQLite backup already exists and can
  be reopened. Exercise restoration, offline startup, runtime disappearance,
  cancellation and retries with synthetic stores, addressing observed failures.
  The known PDF processing bound is the clearest existing robustness gap.
- **Qualification of what is already built.** Several options have fixture
  coverage but no qualifying local-model rows. Test one variable at a time
  across Angel's chosen models/quantizations before changing defaults.

## Proposed next work and verification

Start with separate briefs for **fresh-page revalidation** and **evidence
selection after an oversized candidate**, accompanied by fixture regressions.
Then assess news-aware retrieval and comparisons using a small fixed English/
Spanish task set. Include revised announcements, missing dates, continuously
updated pages, mismatched regions/units, conflicting reports, syndicated
copies, one-sided comparison results, cache reuse and failed fetches.

Use synthetic transports/stores for deterministic regressions and separately
frozen public-source cases for answer-quality evaluation. Measure whether the
needed evidence was found, read, admitted and used correctly. Report actual
search/page HTTP requests, provider credits where known, cache reuse and time
to first visible text separately. A larger source count is not a success
criterion. Provider trials should share downstream reading/selection policies;
local-model comparisons should share evidence when isolating model behavior.

This session made no application or configuration changes. No pytest suite,
live model run, hosted judge or provider benchmark ran; there are no run/row
IDs. Manual synthetic probes covered routing, web code extraction, memory
retrieval, evidence packing and page-cache freshness. Recommendations and
expected benefits remain hypotheses until the relevant local checks pass.
