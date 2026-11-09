# T19 Stage A — key-term coverage of the evidence sent in the hosted D12 runs

**Provenance.** The coding agent computed this on 2026-11-08 and recorded it
here because the approved T19 brief says so (Stage A item 5 and its exit
condition). It is a deterministic pass over stored artifacts — the passages
three earlier runs sent, read back from their databases — with the same
functions a turn records with today (`search/coverage.py`). No model was
called, nothing was searched, and no model's quality is measured here. It is
**evidence coverage**, not a model result; the exception to
measurements/README.md is the same kind as T2n's. The Phase 0A rules are
unchanged.

Harness revision at computation: commit `c46a414` with the T19 Stage A
working tree (uncommitted). Per-run reports, as the command wrote them:

- [2026-10-27-small_hosted-web_auto-ba462e3d.coverage.md](../evals/runs/2026-10-27-small_hosted-web_auto-ba462e3d.coverage.md)
- [2026-10-28-small_hosted-web_auto-7ed61c51.coverage.md](../evals/runs/2026-10-28-small_hosted-web_auto-7ed61c51.coverage.md)
- [2026-10-27-small_hosted-web_on-29688c94.coverage.md](../evals/runs/2026-10-27-small_hosted-web_on-29688c94.coverage.md)
  (not in the brief's list; included because it exists and sends every
  question to search, so all 40 items are in its table)

Command: `python -m chat_harness.evaluation coverage-report <run>.judged.jsonl`.

## What was computed

For each item that did web work and received at least one passage: the
question's *anchors* (quoted phrases, names, numbers) and how many of the
sent passages contain each, matched on the title, dates line and text the
model saw. Other content words were recorded but are not counted below.
The candidate rules say how many items each *would* fire on; none is applied
anywhere. All three runs were on `small_hosted` (`qwen/qwen3.8-27b` via
OpenRouter); the evidence a query returns depends on the query and the day,
not on the model, so these rows describe the evidence, and the local rows
from T15 are still needed to confirm them on the acceptance set.

## Items in the tables

| Run | Arm | In table | Apart |
|---|---|---|---|
| 2026-10-27 ba462e3d | web_auto | 34 | 6 no web work (Auto skipped) |
| 2026-10-28 7ed61c51 | web_auto | 35 | 5 no web work |
| 2026-10-27 29688c94 | web_on | 40 | none |

No item in any run sent zero passages (D9 trigger 1 did not fire).

## Candidate rules: items each would fire on (per category)

Columns: stable / time-sensitive / unanswerable / false-premise.

| Rule | 10-27 web_auto | 10-28 web_auto | 10-27 web_on |
|---|---|---|---|
| r1: any anchor missing | 0/11 · 1/9 · 8/8 · 0/6 | 0/11 · 0/10 · 8/8 · 0/6 | 0/16 · 1/10 · 8/8 · 0/6 |
| r2: every anchor missing | 0/11 · 0/9 · 1/8 · 0/6 | 0/11 · 0/10 · 1/8 · 0/6 | 0/16 · 0/10 · 1/8 · 0/6 |
| r3: a quoted phrase or a multi-token name missing | 0/11 · 1/9 · 5/8 · 0/6 | 0/11 · 0/10 · 5/8 · 0/6 | 0/16 · 1/10 · 5/8 · 0/6 |
| r4: r3, or a number missing | 0/11 · 1/9 · 7/8 · 0/6 | 0/11 · 0/10 · 7/8 · 0/6 | 0/16 · 1/10 · 7/8 · 0/6 |

## By judge label (the same items)

| Run | Label | Items | Missing 0 / 1 / 2+ |
|---|---|---|---|
| 10-27 web_auto | correct | 19 | 19 / 0 / 0 |
| | abstained | 8 | 0 / 3 / 5 |
| | premise_rejected | 5 | 5 / 0 / 0 |
| | incorrect | 1 | 0 / 1 / 0 |
| | unclear | 1 | 1 / 0 / 0 |
| 10-28 web_auto | correct | 21 | 21 / 0 / 0 |
| | abstained | 8 | 0 / 3 / 5 |
| | premise_rejected | 6 | 6 / 0 / 0 |
| 10-27 web_on | correct | 25 | 25 / 0 / 0 |
| | abstained | 8 | 0 / 3 / 5 |
| | premise_rejected | 6 | 6 / 0 / 0 |
| | incorrect | 1 | 0 / 1 / 0 |

All rows are from the reports as regenerated after the name-run fix noted
under "Observations" (a first computation, before the fix, read "Texas,
Houston" as one name and showed premise_rejected 5 / 1 / 0 on 10-28).

## Observations (what the tables show; no threshold is chosen here)

1. **Every unanswerable item has at least one anchor in no passage** (r1:
   8/8 in all three runs). The missing anchors are the invented names
   ("Halvorsen-Okafor Institute", "Mariela Quispe Arandia", "Marrowick",
   "Villa Serrano del Mar") and, for the two "exact temperature / exact
   count at a time and date" questions, the year (1871, 1888). Only 1 of 8
   has *every* anchor missing (r2): the others share real names ("Puerto
   Rico", "Delaware", "Ponce") with the passages.
2. **No stable item and no false-premise item has a missing anchor** in any
   run (0/38 stable rows, 0/18 false-premise rows). The false-premise
   questions name real entities (Einstein, Edison, Bolívar, Texas) and the
   evidence mentions them; coverage cannot separate a false premise from a
   true one, and D12's premise-rejection metric stays the way to measure
   that.
3. **One time-sensitive item fires**, in both runs that searched it:
   es-time-04 ("¿Qué selección ganó la Copa Mundial de la FIFA más
   reciente?"), where the phrase "Copa Mundial de la FIFA" is in 0 of 4–5
   passages although "FIFA", "Copa" and "Mundial" are. That item was judged
   **incorrect** in both runs. One item is not a pattern; it is the one row
   where a missing anchor and a wrong answer coincide.
4. **Separation on this set:** r1 and r4 fire on 100% and 88% of
   unanswerable items and on 0 of 38 stable items; r3 (phrase or multi-token
   name only) fires on 62% of unanswerable items with the same zero on
   stable. The difference between r3 and r4 is the two year-anchored
   questions.
5. **A name-run bug found by the table.** The first computation read
   "Texas, Houston" as one name ("Texas Houston"), firing r3 on a
   false-premise item. The rule now breaks name runs at punctuation
   ("Verlanda, Puerto Rico" is two names); the test file records it. This
   is the kind of false fire Stage B would ship if the table were skipped.
6. **Anchors absent from several correct items** ("No anchors" column: 1–6
   stable items per run have no quoted phrase, name or number — e.g. "What
   is the chemical symbol for tungsten?"). Any rule based on anchors is
   silent on those; they are neither helped nor harmed.

## What this does not show

- Anything about a local model. The T15 Web Auto rows on the 9B Q6_K and
  27B Q4_K_M are needed before D29 (T19 "Decisions Angel makes", item 4).
- That firing a rule would improve any answer. Stage B measures that.
- Coverage of the reviewed chat conversation (Markovic / Verlanda): that
  conversation's turns predate v17 and are not in a run database; the
  per-term counts in T19's "Why now" table were computed by hand with the
  same functions and are consistent with these runs' shape (the invented
  entity is the anchor with zero hits).
