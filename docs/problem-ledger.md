# Problem ledger (draft)

**Status: DRAFT, 2026-11-17.** Written by Claude in a claude.ai session, at
Angel's request ("draft the ledger"), from the records each entry names.
Nothing was run. No other file was changed: this file is not in AGENTS.md's
read order, STATUS.md has no row for it and status-history.md has no entry.
Whether it stays, where, and who keeps it are Angel's to decide.

Historical snapshot only: subsequent work such as T44/T45 and T46-T63 is tracked in `STATUS.md`, `docs/DECISIONS.md`, and `docs/status-history.md`, not here.

## What this is

The history is ordered by date and ticket. This file is ordered by problem:
one entry per failure that keeps coming back, with every attempt at it, what
the attempt was expected to change, what was observed, and on which model
file. The format follows the record in arXiv 2611.18856 ("Self-Improvement
Memory"), which found that an optimizer given such a record kept improving a
harness after the model or benchmark changed, and one given the harness alone
often did not.

It is a way in, not a second source of truth. DECISIONS.md, the briefs and
the run records decide; where this file disagrees with them, it is wrong.

## How to keep it (proposed, not adopted)

- An attempt is added when its brief is approved. **Predicted** is filled in
  before any row runs: the question ids expected to change label, and to
  which label. For past attempts "none recorded" is the honest value.
- **Observed** is copied from a run record and names it. What has not been
  measured says "not measured".
- An attempt is never deleted or reworded after its row. One that is
  replaced stays, marked replaced.
- A result is stated with its model file. A result on one file says nothing
  about another (D7, D26).

## Index

| Id | Problem | State |
|---|---|---|
| P1 | An answer is invented when no page mentions what was asked | Open; default mechanism unmeasured |
| P2 | A follow-up with no lookup cites a source never sent | Open; default mechanism unmeasured |
| P3 | An answer says what its sources do not, or misses that they disagree | Closed for same-model review; undetected otherwise |
| P4 | The page was read; the passage with the answer was not sent | Open; no setting fixes the known case |
| P5 | The page with the answer was never read | Open |
| P6 | The answer check flags good sentences and passes wrong ones | Open |
| P7 | A false premise is accepted | Open; nothing aimed at it |
| P8 | With sources, the first text takes over a minute | Open; nothing built |
| P9 | A row cannot show a difference of a few questions | Partly fixed (replay, repeats) |
| P10 | With nothing sent, the answer misdescribes the lookup | Mostly fixed on two models; language open |
| P11 | A saved preference is not sent | Drafted (T44) |
| P12 | A result on one model file is read as a result on another | Open; rule exists, profiles do not |

Model files named below: **9B** = Huihui-Qwythos-9B-Claude-Mythos-5-1M-
abliterated-Q6_K.gguf; **TwIL-8B** = TwIL-8B-Q8_0-verbose.gguf; **27B-IQ3**
= Qwen3.8-27B-UD-IQ3_XXS.gguf. Sets: **D12** = evals/factual/questions.toml
(40); **T38** = evals/current/questions-2026-11.toml (30).

---

## P1 — An answer is invented when no page mentions what was asked

**Evidence**
- Factuality test conversation, 9B: in every turn where the model invented,
  the term that makes the question this question was in 0 of 12 passages
  sent (docs/tickets/T19.md, "Why now").
- D12, 9B, one run each: correct abstention 0/8 bare, 2/6 Web Auto with the
  trigger off (evals/runs/2026-11-11-local-compare-b555a5e9-863ab710.md).
- T38, TwIL-8B, `not_yet`: 1/4 bare; 3/4, 4/4 and 3/4 in three replayed
  baseline runs (measurements/2026-11-17-row-TwIL-8B-Q8_0-verbose-2.md).

**Attempts**
1. **T19 Stage B: coverage trigger, rule r1, form `no_passages`** (D29,
   2026-11-08). Default on since it was built. Rule replaced by attempt 2.
   - Predicted: no question ids. It rested on a lexical table from hosted
     runs: r1 fires on 8/8 unanswerable and 0/38 stable items in three runs
     (D29). The same table shows it firing on 1 of 9 and 1 of 10
     time-sensitive items in two of those runs
     (measurements/2026-11-08-t19-coverage-hosted.md).
   - Observed, D12, 9B: no judged run with the trigger on (the one
     `no_passages` run file on D12, 3ff5563c, is not a full run: 4 lines,
     one turn in the T43 table). Lexically, r1 fires
     on 7 of 8 D12 unanswerable turns in the stored runs
     (measurements/2026-11-17-t43-rule-r5-stored-runs.md).
   - Observed, T38, TwIL-8B, live, 2026-11-15: fired on en-value-01 and
     es-event-03, both correct with it off. Answerable correct 19/22 off,
     17/22 on (measurements/2026-11-15-row-TwIL-8B-Q8_0-verbose.md).
   - Observed, T38, TwIL-8B, on the recording, 2026-11-17: fired on
     es-event-03 (correct to abstained) and es-false-01 (premise rejected to
     unclear). Answerable correct 20/22 off, 19/22 on. It fired on none of
     the four `not_yet` questions (…-verbose-2.md; history 2026-11-17).
2. **T43: rule r5** (D44, 2026-11-17). Default on.
   - Predicted (derived here from the T43 table; the brief states no
     labels): under `no_passages` on the recording, es-event-03 and
     es-false-01 are no longer withheld, so they carry the baseline's labels
     (correct; premise_rejected). en-value-01 no longer fires on the
     2026-11-15 pages. No other T38 question changes. The same 7 D12
     unanswerable turns still fire.
   - Observed: lexical only. Over 246 stored turns r1 fires on 22 and r5 on
     7 (the t43 measurements file). No answer has been generated under r5.
   - Next: the `no_passages` arm again on the recording, on both row models
     (D44).

**Open**
- es-notyet-01 was fabricated in three of four baseline runs on identical
  pages, and in the `no_passages` arm; the trigger does not fire on it.
- The trigger fired on none of T38's unanswerable questions (D44, "not
  decided").
- Whether the default helps is not measured on any model.

## P2 — A follow-up with no lookup cites a source never sent

**Evidence**
- Factuality test, turn 4, 9B: Auto skipped the lookup (the subject was a
  pronoun) and the model wrote a stub-shaped source with an arXiv link that
  was in nothing sent (docs/tickets/T18.md, "Why now").

**Attempts**
1. **T18: no-lookup note, reworded history stub, D8 rule 4 (unsent link)**
   (D28, 2026-11-08). Default on.
   - Predicted: none recorded.
   - Observed: fixtures only. Not measured on a local model.
   - Next: a replay of the factuality test on a local model (STATUS,
     Pending).

## P3 — An answer says what its sources do not, or misses that they disagree

**Evidence**
- The Cervantes authorship case and the E-series controls
  (docs/harness-direction-2026-11-02.md).

**Attempts** (all 2026-11-01 and 2026-11-02, opt-in, never default; E3 to
E10 name the 9B; the E11, E14 and E15 reports name no file. Code at tag
`pre-archive-e-series`.) None recorded a per-question prediction.

| Attempt | What the same model was asked to do | Observed | Record |
|---|---|---|---|
| E3 | Judge sufficiency; map claims to quotes | Correct outcomes of 12: bare 5, replay 5, sufficiency 6, sufficiency with claims 4 | docs/evidence-pilot-2026-11-01.md |
| E4 | Review claims, abstain when unsupported | 3/10 proposals correct, 2/10 after review; seven proposals and one review ran out of output | docs/tickets/E4.md |
| E5 | The same, thinking off | Canaries 3/6: all three wrong claims released; pilot stopped | docs/tickets/E5.md |
| E6 | One verdict: supported, contradicted, insufficient | 18/18 controls; 17/18 in both arms; the review changed no answer | docs/tickets/E6.md |
| E7 | Audit details and source conflicts | 24/42 controls; 0/12 supported long controls kept; 10/18 against E6's 17/18 | docs/tickets/E7.md |
| E8 | Minimal answer, E6 reviewer | 12/12 new controls; 17/18 kept; the authorship disagreement still missed | docs/minimal-pilot-2026-11-02.md |
| E9 | Label every source SUPPORT, CONFLICT or OTHER | Found the authorship disagreement; 12/12 other answers kept; supported control answers released 5/6 to 2/6; reference outcomes 17/18 to 16/18 | docs/relations-pilot-2026-11-02.md |
| E10 | The same, with a verbatim quote per label | Answers kept 10/12 against E9's 12/12; reference outcomes 16/18 to 15/18 | docs/focused-pilot-2026-11-02.md |
| E11 | Select spans; extract subject, period and value | Supported controls with relevant citations 1/12 to 10/12; disagreeing sources detected 7/8 to 1/8; answers kept 12/12 to 5/12 | docs/spans-pilot-2026-11-02.md |
| E14 | SUPPORTED, INSUFFICIENT or CONTRADICTED S<n> | Final version 7/8 controls and 14/15 diagnostic outcomes, against the E6 reviewer's 6/8 and 12/15; the missing-support control called a conflict (0/1) | docs/dispute-review-2026-11-02.md |
| E15 | Tell missing information from contradiction | V1 passed 2/4 and V2 3/4 development checks, 4/4 required; both missed the Cervantes disagreement E14 had caught; stopped | docs/absence-review-2026-11-02.md |

**State**
- Closed for same-model review: plan 2026-11-08 ("What to stop doing"), and
  D31 ("E4-E15 stay ruled out"). A different model as reviewer has not been
  tried and needs a D12 row first (same plan).
- Kept from it: minimal answers as a design starting point (E8);
  independence counted by the controller, never judged by the model (D31).

**Open**
- A wrong claim with no number, no link and no missing key term is detected
  by nothing (T19, "What T19 does not fix").

## P4 — The page was read; the passage with the answer was not sent

**Evidence**
- en-revised-02, T38, TwIL-8B: incorrect in every run. The revised ONS page
  was read (71 passages); the passages stating the 0.5% headline were not
  among the 12 sent. By word match they rank 14th to 31st within the page,
  and the page gets about 3 of the 12 places. The question says "grow"; the
  page says "increased" (history 2026-11-17, two entries).

**Attempts** None recorded a prediction.
1. **E12: title and heading aware selection** (2026-11-02, offline, no
   model). Clearer Berlin and Treaty of Paris passages; removed direct
   support in the Cervantes and Puerto Rico cases. Not enabled
   (docs/evidence-preparation-2026-11-02.md).
2. **E13: neighboring section windows** (2026-11-02). Restored both lost
   passages; a seven-case local comparison gave the same answers in both
   arms, with more model time. Not default
   (docs/section-context-2026-11-02.md).
3. **T23 `selection = "anchors"`** (off). On the recording, no model: a
   median of 5 candidates against 12, and en-value-01's answer text is no
   longer offered. It does not bring in en-revised-02's passage.
4. **T23 `min_passage_words` 8, 15, 25** (off). On the recording, no model:
   changes 19 to 24 of 30 candidate sets; no change in whether the answer
   text is offered.
5. **`max_passages` 16, 20, 30; `passage_words` 120, 400.** Leave the
   passage out. `max_passages = 40` offers it at rank 37 (7,240 words
   offered). Crude stemming made the ranks worse (21st to 42nd).
6. **T39 `evidence_fit = "pass_over"`** (D41, off). Controlled check (T40)
   on TwIL-8B and 27B-IQ3: all four initial answers and all four retries
   cite the right value. On T38 no passage was passed over in either
   2026-11-15 run, so it changes nothing there.

**Open**
- No existing setting fixes en-revised-02.
- Items 3 to 5 were checked with no model; whether any changes an answer is
  a row's to show.

## P5 — The page with the answer was never read

**Evidence**
- es-revised-01, T38, TwIL-8B: incorrect in every run. The revised 1.9% is
  on no page read; one page sent is from 2024 (history 2026-11-17).
- Pages, two live T38 runs, 2026-11-15: of 120 requested, 94 and 100 gave
  text, 17 and 11 were fetched and held none, 9 failed in each (history
  2026-11-15).
- The search query is the whole message (docs/tickets/T19.md).

**Attempts** None recorded a prediction.
1. **T23 `query_form = "stripped"`** (off). Fixtures only; the 40 D12
   queries do not change under it.
2. **T30 `pronoun_subject`** (off). Fixtures only; neither set has a
   follow-up message, so no row can measure it.
3. **T22 `corroboration = "search"`** (D31, off). Fixtures only; the second
   search has not been sent to the live provider.
4. **T36 `unread_page = "next_result"`** (D38, off). Fixtures only.
5. **T37 `fresh_pages = "recheck"`** (D39, off). Controlled pages (T40),
   TwIL-8B and 27B-IQ3: all four rechecked answers cite the new 4.2, all
   four cached controls the old 4.1. T52 (2026-11-25) adds controlled real
   HTTP 200/304/failure checks and one public-site full refresh, and fixes
   missing stale-source caveats on both models. Two live Tavily calls
   exercise `result_dates = "snippets"`. Broader quality, cost and date
   accuracy remain unmeasured; both settings remain off. See the
   [T52 review](../evals/runs/2026-11-25-t52/review.md).
6. **Saved idea, not a brief:** one search per part of the question
   (docs/proposals/2026-11-16-deep-research-loop.md).

**Open**
- es-revised-01.
- One search provider. Tavily was retained on 2026-11-14.

## P6 — The answer check flags good sentences and passes wrong ones

**Evidence**
- Hosted runs: all 35 D8 flags were false flags (Angel's labels,
  2026-10-29; D14).
- T38, TwIL-8B: D8 passed both wrong `revised` answers. The first estimates
  they gave were in the passages sent (history 2026-11-17).

**Attempts** None recorded a prediction.
1. **D14** (negation, today's date, source mentions) and **D16** (headings
   and label lines). Default on. Recheck of the same hosted runs under the
   changed rules: none of the 35 flags came back and no new one appeared
   (status-history.md). A false-flag rate on local runs: not measured.
2. **D28 rules 4 and 5** (unsent link, citation ranges). Default on.
   Fixtures only.
3. **D31 rule 6, `single_source`** (`corroboration = "check"`, off). No row
   has run with it.
4. **T24 `entity_check`** (off). By recheck, 22 flags in 12 of 35 answers
   of the 9B Web Auto run; none labeled. Waits on Angel's labels.

**Open**
- Whether D8 has ever caught a real misquote (STATUS, Pending).
- A figure that is in a source but is the wrong figure passes D8.

## P7 — A false premise is accepted

**Evidence**
- D12, 9B, one run each: premise rejected 3/6 bare and 3/6 Web Auto
  (the 2026-11-11 comparison).
- T38, TwIL-8B: 4/4 bare and 4/4 in all three baseline runs (…-verbose-2.md).

**Attempts**
- None aimed at it. Side effect only: rule r1 withheld es-false-01, which
  turned premise rejected into unclear (P1, attempt 1).

**Open**
- Two sets on two models give opposite pictures. There is no D12 row on
  the row models.

## P8 — With sources, the first text takes over a minute

**Evidence**
- D12, 9B: median time to first answer text 14.8 s bare and 71.2 s Web
  Auto; median reasoning text 1,647 and 6,187 characters
  (docs/tickets/T26.md).
- T38, TwIL-8B: 6.5 s bare; 72.5 s and 75.3 s in the two replayed baseline
  runs made while the Mac stayed awake (…-verbose-2.md).

**Attempts** None recorded a prediction.
1. **T26: thinking on or off, per model.** Draft, 2026-11-11. Nothing built.
2. **T28 `release_model`** (off). By its own brief it does not make one
   conversation faster.
3. **T29 stepped history window and digest** (off). Whether it raises
   llama-server's cached prompt tokens: not verified. Rows record 0
   tokenizer cache hits per turn.
4. **Per-model profiles** (plan 2026-11-08, step 5). Not built.

## P9 — A row cannot show a difference of a few questions

**Evidence**
- Two live Web Auto runs, TwIL-8B, T38, no setting changed: they differ on
  7 of 28 questions, and the pages read differ too (history 2026-11-15).

**Attempts**
1. **`row --repeat N`** (2026-11-15). Reports the spread; averages nothing.
2. **T42 Stage A: record and replay** (D43, 2026-11-17).
   - Predicted: none recorded.
   - Observed, TwIL-8B, T38: four runs on identical pages give the same
     label on 28 of 30 questions. One differs by the model's sampling
     (es-notyet-01), one by a judge reply that did not parse (en-value-01).

**Open**
- The judge is a hosted model. Two replies did not parse; one was valid
  JSON without the `hedged` field (history 2026-11-15). A judge self-test
  is "not decided" (D43); no local judge exists.
- "Answer text sent" reported 22/22 while, for two questions,
  `must_contain` matched other figures (history 2026-11-17). Still so
  after the whole-string rule of 2026-11-21 (D52): both strings stand
  whole in other statements, 22 times and twice in the baseline run.
- No per-question prediction is recorded before a row. Neither set has a
  held-out half: D12's 40 and T38's 30 are tuned on and judged by.
- No D12 row on the row models. The 27B-IQ3 row on the recording was
  stopped and has not run.
- The Mac sleeping made two arms' timings not comparable (history
  2026-11-17).

## P10 — With nothing sent, the answer misdescribes the lookup

**Evidence**
- T40 review: baseline no-evidence answers overstate what was searched or
  absent, most strongly TwIL-8B in Spanish
  (docs/t37-t39-results-review-2026-11-15.md).
- First T41 run: TwIL-8B's four budget answers invent excerpts or filter
  details; both models say a withheld passage lacked the information it
  held (docs/t41-results-review-2026-11-15.md).

**Attempts**
1. **T41: no-evidence wording, revised four times** (2026-11-15). In force.
   - Predicted: none recorded.
   - Observed, TwIL-8B and 27B-IQ3: the first run passed its 7 mechanism
     checks per model with the wording faults listed under Evidence;
     candidates r2 and r3 were rejected for wording; r4 passed 9 checks per
     model, with one broader relevance phrase from TwIL-8B; the last (r5)
     passed 4 focused checks per model, and all eight coverage answers keep
     the count, the missing term and that no text was supplied
     (docs/t41-followup-review-2026-11-15.md). These run names are T41's
     own; they are not the coverage rule r5 of P1.

**Open**
- Both answers withheld on Spanish questions were written in English
  (history 2026-11-17; D44, "not decided").
- One English run per case; no repetitions, no other languages.

## P11 — A saved preference is not sent

**Evidence**
- The note "Please answer in Spanish" was not sent for an unrelated
  question: a note is retrieved only on a shared content word (recorded
  2026-11-14; docs/tickets/T44.md).

**Attempts**
1. **T44: pinned notes.** Draft, 2026-11-17. Nine decisions wait on Angel.
   Nothing built.

## P12 — A result on one model file is read as a result on another

**Evidence**
- The row models changed on 2026-11-14 to TwIL-8B and 27B-IQ3. The only D12
  result is on the 9B; the only full rows are TwIL-8B on T38 (STATUS,
  "Qualified on").
- First T41 run, same wording: TwIL-8B invented excerpts in four budget
  answers; 27B-IQ3's four were correct (history 2026-11-15).
- arXiv 2611.18856: a harness tuned on one model started below the
  untouched harness on another in all four domains tested.

**Attempts**
1. **D7 and D26.** Qualification is per model file, adapter and runtime; a
   run header records the file, build, template hash and launch. In force.
2. **Per-model profiles** (plan step 5). Not built; they wait on rows and
   on thinking control (STATUS).

---

## Not verified

- Most figures are copied from STATUS.md, status-history.md, DECISIONS.md
  and the report each line names. They were not recomputed from run files.
  Opened directly: the 2026-11-11 comparison, the 2026-11-17 replayed row
  file, the T43 table, and the heads of the E-series reports.
- The E11, E14 and E15 reports name no model file; they are listed with the
  9B series on the strength of docs/harness-direction-2026-11-02.md.
- P1 attempt 2's prediction is this draft's reading of the T43 table, not a
  statement in T43.
- Not read: README.md, the blueprint, the bodies of most T briefs, any run
  file or database, any source file.
- Grouping is a judgment. E12 and E13 sit under P4 (selection), not P3
  (review), though they belong to the E series.
