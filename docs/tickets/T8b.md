# T8b — Remove D8's three measured false-flag sources (DECISIONS D14)

**Status:** DRAFTED by the agent on 2026-10-29, at Angel's request: fix the
false-flag sources that Angel's labels of E2's flags exposed. Before
drafting, Angel chose:
- **Echo rule.** A number echoed from the question or the current-time line
  counts as supported only in a negated sentence. Today's date written as a
  date counts in any sentence.
- **Where the change is recorded.** The agent adds D14 to DECISIONS,
  amending D8.
- **How it is measured.** An offline recheck of the stored E2 answers, not
  a live rerun.

Angel may amend this brief. Implemented the same day, at Angel's request.
The recheck of the three E2 runs left no flags (results in STATUS).

This changes T8's checker. E2 supplies the data. Read before starting:
- DECISIONS D8, D12, and D14;
- the T8 and E2 briefs;
- STATUS, under "E2 harness arms", which has the false-flag result.

## Goal

All 35 D8 flags in E2's three small_hosted runs were false flags. They had
three causes:
- **Source labels read as numbers (10 flags).** In "Source S4 covers…", the
  check took the 4 for a number.
- **Abbreviation cuts (10).** The splitter ended sentences at "a.m.",
  "p. m.", "U.S.", and "«I.". The first half then looked uncited, and the
  fragment after the cut was checked on its own.
- **Echoed numbers (15).**
  - In 14 of them, the sentence said a source lacks a number, and that
    number came from the question or the current-time line ("…not May 9,
    1871").
  - In 1, the sentence dated its claim with today's date ("As of 27
    October 2026, …").

Remove those causes without weakening the check on positive claims. Then
measure what is left on the same answers.

## In scope

1. **Source mentions** (`src/chat_harness/grounding.py`).
   - Outside citation markers, a whole word `S<k>` or `t<n>:S<k>` is a
     source mention, not a number.
   - This holds in cited and uncited sentences, whether or not the alias
     resolves.
   - Other numbers in the same sentence are checked as before.
2. **Splitter.**
   - A `.` right after a single letter does not end a sentence, unless a
     citation marker follows it.
   - "Single letter" means a letter that is not part of a longer word. It
     comes after the start of the line, whitespace, punctuation, an
     opening quote or guillemet, or another single letter and its period.
   - This covers "a.m.", "p.m.", "a. m.", "p. m.", "U.S.", "«I.", "e.g.",
     and "i.e.".
   - Update the module docstring, which today says "U.S." splits.
3. **Echoed numbers** (D14).
   - The check receives two more inputs:
     - the turn's user message;
     - the current-time line its web block showed, rebuilt from the stored
       instant and timezone. A turn with no web block has no line.
   - In a cited sentence that contains a negation word, a number is
     supported if its value appears in the message or the line.
   - The negation words are whole words, in any case:
     - English: not, no, never, none, nor, neither, without, cannot, and
       any word ending in n't;
     - Spanish: no, ni, nunca, jamás, ningún, ninguno, ninguna, sin,
       tampoco, nada.
4. **Today's date** (D14).
   - In any cited sentence, today's date written as a date supports its
     day, month, and year numbers.
   - Today's date means the time line's local date, and its UTC date when
     that differs.
   - These forms count, with full month names in English and Spanish:
     - "27 October 2026";
     - "October 27, 2026";
     - "27 de octubre de 2026";
     - "2026-10-27";
     - "27/10/2026" and "10/27/2026".
   - A month and year alone ("October 2026") are covered only by the
     negation rule.
5. **Rules version.**
   - `grounding.RULES` is 2 after this ticket. The T8 rules are 1.
   - Harness-arm run headers record `d8_rules`, and the report shows it.
   - `compare` names a `d8_rules` difference. A run from before this ticket
     shows "not recorded".
6. **`recheck <run.jsonl>`.**
   - Reruns D8 under the current rules on each completed item's stored
     answer. It uses the run's database for:
     - the passages the turn sent;
     - the user message;
     - the time line.
   - Makes no model call and no search or fetch.
   - Writes `<stem>.d8r<RULES>.jsonl`. When `<stem>.judged.jsonl` exists,
     it also writes `<stem>.d8r<RULES>.judged.jsonl`, with the judge's
     verdicts carried over unchanged, since the answers are the same.
   - The new header:
     - keeps the run's settings and records `d8_rules`;
     - names the source run in `rechecked_from`;
     - has its own run id, so the two runs' labels files cannot be
       confused.
   - Only `harness.check` changes in each item.
   - Refuses:
     - a bare-arm run;
     - a missing database;
     - an existing output file.
   - `flags` and `report` work on the rechecked run as on any run.
   - When `flags` writes the labels file of a rechecked run, a flag that
     matches a labeled flag of the source run starts with that flag's
     verdict and note. A match has the same question, kind, and sentence.
     The note says the verdict was carried over.

## Decisions made in this brief

- **Named T8b:** it changes T8's checker.
- **A source mention is any `S<k>` word, resolved or not.** This is simpler
  and works in any language. Cost: a product name like "Galaxy S4" is not
  checked.
- **One single-letter rule instead of an abbreviation list.** It covers all
  four observed cuts in both languages.
  - Cost: a sentence that really ends in a single letter or in "a.m."
    joins the next one.
  - The joined sentence is still checked against the passages it cites, so
    no number escapes the check. An uncited number may be checked under its
    neighbour's citation instead of being flagged as uncited.
  - A citation marker after the period still ends the sentence, so
    citations keep their sentence.
- **Negation is the signal for "a source lacks it."** It is cheap,
  deterministic, and works in both languages, and all 14 observed cases
  have it. Cost: a negated claim that echoes the question passes, as in
  "did not end until 1945" when the question gave 1945.
- **The rules version is recorded only in eval run headers.** Checks stored
  in the app database keep the rules they were computed under. They are not
  recomputed, and no schema change records their version.
- **`recheck` writes new files.** It never edits a run, a judged file, or a
  labels file.

## Out of scope

- Names and month words as checked specifics.
- Other abbreviations: "Dr.", "St.", "etc.", "No.", and multi-letter roman
  numerals ("II.").
- Sources named without the S form ("source 4", "la fuente 4").
- Echoes in uncited sentences, and echoes from earlier turns.
- Recomputing app-database checks, and adding a rules column there.
- Live reruns of the arms. The local arms are Angel's.
- D9 trigger 2.

## Tests

Use synthetic passages only. No fetched page text goes in a test. The
sentence shapes mirror the observed flags.

- **Each rule clears its observed shape:**
  - a sentence citing "Source S4 covers…";
  - "3:17 a.m. on May 9, 1871";
  - "4:00 p. m. del 2 de febrero de 1888";
  - "the 51st U.S. state";
  - "«I. Sucre…»";
  - a negated echo, in English and in Spanish;
  - "As of 27 October 2026" with a matching time line.
- **The check still flags:**
  - a positive claim whose number comes from the question but is missing
    from the passage;
  - a negated sentence with a number that is in neither the message, the
    line, nor the passage;
  - "October 2026" in a positive sentence;
  - another day's date written as a date;
  - a number next to a source mention.
- **The old behavior.** No current test encodes the "U.S." split. This
  brief supersedes the T8 brief's note that "U.S." splits.
- **Recheck:**
  - recomputes checks with zero dispatches and zero search requests;
  - carries the judge's verdicts and matching labels;
  - refuses an existing output, a bare run, and a missing database;
  - leaves the source files byte-identical.
- **Run headers:** they record `d8_rules`, and `compare` names a
  difference.

## Exit condition

**Implementation exit:** the tests above pass, with the full suite, on
fixtures through a hosted and a llama-server fixture binding.

**Result exit:**
- The agent runs `recheck` and `flags` on the three E2 small_hosted runs.
  This is deterministic and makes no external call.
- None of the 35 labeled flags comes back. That means no flag of the same
  kind on its sentence, or on a joined sentence that contains it.
- A joined sentence can be flagged unsupported where its first half was
  flagged uncited. That is a new flag, and any new flag is listed for Angel
  to label.
- The false-flag rate under rules 2 is pending until Angel labels any new
  flags. With no flags, there is no rate, rather than 0%.
- If one of the 35 comes back, report which one and why. Do not widen the
  rules beyond this brief.

## Report format

Same as T0's.
