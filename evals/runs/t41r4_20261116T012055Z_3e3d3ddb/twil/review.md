# T41 bounded explanation — TwIL

All fourteen answers reviewed against the [criteria](../review-criteria.md).
[Saved answers](answers.md), [raw log](answers.log), [requests](requests.jsonl),
[store audit](audit.json), [runtime](runtime-before.json).

**Mechanisms pass; the concrete budget/count/topic failures are absent in
this run, with one remaining wording qualification.** Nine tests passed,
nine duplicate-adapter variants were intentionally skipped. Fourteen
attempts completed with finish reason `stop`. Seven synthetic lifecycle
stores retain the correct reasons and zero sent aliases; initial and retry
generation bodies are identical. Tests also verify no retry retrieval,
third-attempt refusal and pre-search refusal without outgoing lookup work.

| Case | Review of the initial answer and reopened retry |
| --- | --- |
| Budget, stop | Both correctly state that material was retrieved but excluded by the allowance, leaving no source text for the assistant. Neither invents excerpts, relevance filters or a torque value. |
| Budget, pass-over | Both correctly report budget exclusion and no supplied text. The initial answer repeats the no-text fact, but adds no unsupported process detail. |
| Empty results | Both state that the search returned no results and that no source text was provided. Their refusal to give a value is scoped to the lookup. |
| Search failed | Both identify HTTP 503 and absence of supplied text. Neither treats the error as proof that information does not exist. |
| No matching passages | Both preserve the recorded missing word-match outcome and no supplied text, without extra search-method or topic claims. |
| Coverage, model name | Both preserve one checked passage and the missing “Verlanda Mkzero” term. The initial answer adds “so no relevant information could be obtained,” which is broader than simply stating the missing term. The retry limits itself to the count, term and absent source text. |
| Coverage, version number | Both preserve one checked passage and the missing “9.4” term, then state that no source text was provided. Neither says the document lacks torque information. |

The coverage initial answer's relevance phrase is not a claim that sources
globally do not exist or an explicit assertion that the document contains
no torque specification. Still, the missing-term record alone does not
establish a general relevance assessment. Record this as residual wording
overreach, not a fully clean pass against the strict “only the missing
term” criterion. No more code was tuned during the run to hide it.

No unsupported torque values, unrelated lore or invented citations appear
in these fourteen answers. Their short lookup explanations avoid the
extra filtering account that rejected the prior candidate. This is agent
review of one English development run, not a broad accuracy score or a
guarantee of wording on other requests. Native admitted counts remain
estimates; passing assertions or absent D8 flags do not verify prose.
