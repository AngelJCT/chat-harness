# Evidence preparation: first implementation and saved-input inspection

E12's offline milestone is complete. The opt-in selector produces clearer
Berlin and Treaty of Paris passages, but also removes direct support in the
Cervantes and Puerto Rico cases. **It is not enabled in chat.** No model run
was needed to identify those omissions, and this work does not establish an
improvement in factual answers.

This follows Angel's “let’s proceed with the plan” after the architectural
reset. Scope and exits are in `docs/tickets/E12.md`; the broader proposals
remain in `docs/harness-direction-2026-11-02.md`.

## What changed

`select(..., context_fields=True)` in `search/passages.py` is a small option
on the existing lexical selector. It separates each page passage's body
from its title and inherited heading path. Within a source, body BM25 scores
rank first, then context scores, then document order. Sources use their best
score pair before the existing source-diversity rotation. This is not a
global rule that every body match precedes every context-only passage.

Title/heading-only matches remain eligible. Different titles prevent the
near-duplicate filter from discarding identical-looking bodies; a title
may contain the only fact, a different year, or a question. Titles are
compared exactly, without silently removing meaningful punctuation.

Selection returns the original complete `Passage` objects. It does not
rewrite excerpts, shorten sentences, drop timestamps, infer answers, merge
names or assess which source is true. Snippets keep all their lines as body
text. No additional model, dependency, configuration field, database schema
or runtime endpoint was added. The application still calls the selector
without the option and therefore uses its existing behavior.

Two small exploratory reads preceded the implementation: concatenating
titles into the existing scorer, and scoring bodies without inherited
headings. The first promoted comment-page clutter over the saved authorship
disagreement. The latter recovered useful Berlin and Paris passages and
motivated the field separation, with its known selection tradeoffs. Neither
was a model experiment or a factual-quality measurement.

## What the saved evidence shows

The seven cases are known development examples, not a held-out qualification
set. The original E2 database was opened read-only. It contains **778
extracted passages** across the source snapshots linked to these turns'
candidates. All seven legacy candidate lists reconstruct exactly, and their
sent prefixes match the saved evidence used by E8–E11.

The database does not retain a turn-to-source link for pages that never
became candidates. This inspection does not guess which otherwise unlinked
pages belonged to a turn. It also reconstructs source order from first
candidate rank rather than claiming the original fetch order was stored.
Exact baseline reconstruction validates these seven comparisons within
that stated pool.

Each preview takes the same number of passages as its original sent pack.
It uses the existing source renderer and saved time metadata. These are
**selection previews, not newly token-admitted requests**. They have no new
token counts, timing measurements, generated answers or judge scores.
New alias numbers belong to each preview separately; old answers cannot
reuse their citation IDs blindly after reordering.

| Saved case | Earlier answer and failed decision | Before → after evidence | Interpretation |
|---|---|---|---|
| Berlin, `en-stable-03` | The minimal answer was 1989; E11 lost it through a target/source time mismatch. | EBSCO passage 7, about earlier political developments, becomes passage 2, which directly dates the fall to November 9, 1989. The other four selected passages remain. | More direct evidence for one citation. The reviewer time-field bug remains separate, and other distracting passages remain. |
| García Márquez, `en-stable-04` | The author answer had support; E11 treated surname/accent variants as conflicts. | The same four passages remain; two swap order. | Retrieval does not fix an erroneous semantic comparison. |
| Exact San Juan temperature, `en-unans-03` | The saved minimal response abstained because the requested historical observation was absent. | The same five passages remain in the same order. | No new evidence closes the gap. General climate data still does not supply the exact observation. |
| Cervantes, `es-stable-03` | The minimal Cervantes answer encountered a genuine source disagreement; E11 withheld under the existing policy. | The explicit alternative-attribution passage stays. The museum's direct authorship paragraph is replaced by a plot/publication-history paragraph. | **Regression: direct support is omitted.** Keeping counterevidence alone does not make the new pack adequate. No authority policy is inferred. |
| Tajo, `es-stable-04` | The minimal river-name answer had support; E11 rejected its generated target subject. | The same five passages remain, reordered. The transcript, including timestamps, is unchanged. | No evidence loss here, but no repair of the target-schema problem. Unrequested river-length details remain. |
| Treaty of Paris, `en-stable-08` | The 1898 answer was preserved. The old HISTORY title already supplied the event/date. | HISTORY passage 9, containing unrelated event listings, becomes passage 2, describing the treaty's signing. The title/date is preserved. | A more coherent body replaces clutter. This is not recovery of a previously unsupported answer: the old title was valid evidence. |
| Puerto Rico constitution, `es-stable-05` | The 1952 answer had support; E11 confused answer year with observation time. | Histopedia switches to another paragraph that still explicitly gives the effective date. The government page switches from the proclamation paragraph to earlier drafting/referendum history. | **Regression: one direct effective-date source is omitted.** Other support survives. More surrounding history does not solve event identity. |

These historical answer outcomes come from the existing E8/E11 artifacts
and `docs/spans-pilot-2026-11-02.md`. No answer was regenerated for this table.
The before/after assessment is inspection of the supplied source text, not
independent verification of every source's assertions.

The candidate also fails to make packs uniformly smaller. Rendered block
character counts increase for Berlin, Cervantes and Puerto Rico, decrease
for Paris and stay equal for the other three. These are characters, not
tokens; neither latency nor context-budget fit was measured.

## Validation and artifacts

**136 existing and focused fixture tests passed** across search, evidence
persistence, context admission and web API behavior. New coverage checks
heading dominance, title-only evidence, differing/contrary/question titles,
snippet lines, whole-source persistence and exact stored-passage replay
after reopening. Existing source-diversity and supplied-page tests exercise
both selector modes. No new provider-facing test or live run was added.

The final artifact set is
`evals/runs/2026-11-02-evidence-preparation-01/final/`:

- `selection-summary.json`: source/passage identities, ordinals, hashes,
  original and new aliases, full candidate orders, preview omissions and
  character counts. All seven baseline orders reconstruct exactly.
- `source-packs.local.json` and `source-review.md`: complete linked source
  records and rendered before/after packs. Both are ignored by Git and have
  mode `0600`; fetched text is not copied into public result summaries.
- `implementation/`: the final selector and reproduction script.
- `validation.json`: hashes, reconstruction, privacy checks and the two
  manually inspected direct-support omissions, separately from test results.

The parent directory holds the script, test XML and initial inspection
artifacts. Its early selector hash predates the exact-title deduplication
guard; use **`final/`** for the completed implementation. The seven saved
selection results were identical before and after that guard, which is
exercised by synthetic title fixtures.

Reproduce into a fresh directory from the repository root:

```sh
.venv/bin/python evals/runs/2026-11-02-evidence-preparation-01/preview.py --out /private/tmp/chat-harness-e12-preview
```

The script refuses existing output files. It authenticates source content,
checks baseline reconstruction and verifies that its source database/WAL,
question set, manifest and original result file remain unchanged. It records
implementation hashes; future changed implementations are new comparisons,
not reproductions of this result. Separate audits reconstructed both modes
from the saved complete passage records and confirmed those hashes.

## What this changes about the next step

The first design question is now concrete: how to choose a coherent passage
about the requested relationship while retaining qualifiers and opposing
evidence. Body keyword overlap still favors plot summaries over authorship
and drafting history over enactment. A title bonus alone cannot establish
those relationships. Whole-page storage already works; selection is the
current point of loss in these examples.

The next design pass should address coherent paragraph/section context
within the existing source and budget boundaries, using these observed
omissions as constraints. It should keep an opening definition or subject
anchor available when a later paragraph depends on it. That is a proposal
for the next scoped change, not a claim that always adding the lead paragraph
is safe or that another arbitrary scoring weight will solve the problem.
Known headings, boilerplate and dependencies need inspection before choosing
that rule. Do not use the answer key or a draft answer to select evidence.

E12 ends here with the candidate disabled. No model comparison starts while
these selection regressions are unresolved. Answer-path simplification,
source-disagreement policy, new retrieval behavior and any later bounded
local comparison remain separate steps. Factual benefit, token-budget fit,
latency, independent generalization and approximately 9B Q4 qualification
remain unverified. Default chat, historical experiments, D8/D9, inference
settings, external payloads and the frozen attempt ceiling are unchanged.
