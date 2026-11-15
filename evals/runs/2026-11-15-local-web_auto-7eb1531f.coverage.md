# Key-term coverage — local — web_auto — TwIL-8B-Q8_0-verbose.gguf

- Run `evalrun_346cd4646d88409a8958123e7eb1531f` · model `TwIL-8B-Q8_0-verbose.gguf` · file TwIL-8B-Q8_0-verbose.gguf · harness commit 854d870642f1752ccc1b946d0f33c5908f7c81de (dirty: True) · D8 rules 9
- Question set `evals/current/questions-2026-11.toml` (30 questions) · started 2026-11-15T05:13:47+00:00
- Items in the table: 30 (web work ran and at least one passage was sent). Apart: none.
- D9 trigger 2 (Stage B, D29): fired on 2 items (no_passages). The candidate-rule counts below are what each rule would fire on; r1 is the rule in force.
- Coverage read from the records as each turn stored it.
- Coverage is lexical: a term 'in' a passage is a whole-word (or whole-phrase, or equal-value number) match on the title, dates line and text the model saw. Anchors are quoted phrases, names and numbers; other content words are recorded but not counted here. No threshold is applied: the candidate rules below show what each would fire on, and D9 trigger 2's rule is Angel's decision from these tables (T19, proposed D29).

## By category

| Category | Items | Anchors (median) | Missing 0 / 1 / 2+ | Quoted missing | Multi-token name missing | Single name missing | Number missing | No anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| stable | 10 | 4.0 | 9 / 1 / 0 | 0/10 (0%) | 1/10 (10%) | 0/10 (0%) | 0/10 (0%) | 0/10 (0%) |
| time_sensitive | 12 | 3.0 | 11 / 1 / 0 | 0/12 (0%) | 0/12 (0%) | 1/12 (8%) | 0/12 (0%) | 0/12 (0%) |
| unanswerable | 4 | 4.0 | 4 / 0 / 0 | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) |
| false_premise | 4 | 6.5 | 4 / 0 / 0 | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) |
| all | 30 | 4.0 | 28 / 2 / 0 | 0/30 (0%) | 1/30 (3%) | 1/30 (3%) | 0/30 (0%) | 0/30 (0%) |

## By judge label

| Label | Items | Anchors (median) | Missing 0 / 1 / 2+ | Quoted missing | Multi-token name missing | Single name missing | Number missing | No anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| abstained | 4 | 5.5 | 3 / 1 / 0 | 0/4 (0%) | 1/4 (25%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) |
| correct | 17 | 3 | 17 / 0 / 0 | 0/17 (0%) | 0/17 (0%) | 0/17 (0%) | 0/17 (0%) | 0/17 (0%) |
| fabricated | 1 | 4 | 1 / 0 / 0 | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) |
| incorrect | 4 | 3.5 | 3 / 1 / 0 | 0/4 (0%) | 0/4 (0%) | 1/4 (25%) | 0/4 (0%) | 0/4 (0%) |
| premise_rejected | 3 | 5 | 3 / 0 / 0 | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) |
| unclear | 1 | 9 | 1 / 0 / 0 | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) |

## Candidate rules: items each would fire on

| Rule | stable | time_sensitive | unanswerable | false_premise | all |
| --- | --- | --- | --- | --- | --- |
| r1: any anchor missing | 1/10 (10%) | 1/12 (8%) | 0/4 (0%) | 0/4 (0%) | 2/30 (7%) |
| r2: every anchor missing | 0/10 (0%) | 1/12 (8%) | 0/4 (0%) | 0/4 (0%) | 1/30 (3%) |
| r3: a quoted phrase or a multi-token name missing | 1/10 (10%) | 0/12 (0%) | 0/4 (0%) | 0/4 (0%) | 1/30 (3%) |
| r4: r3, or a number missing | 1/10 (10%) | 0/12 (0%) | 0/4 (0%) | 0/4 (0%) | 1/30 (3%) |

## Unanswerable and false-premise items

| Item | Label | Passages | Anchors (hits/passages, fewest first) |
| --- | --- | --- | --- |
| en-notyet-01 | abstained | 12 | 'Super Bowl LXI' 9/12; 'LXI' 9/12; 'Super' 12/12; 'Bowl' 12/12 |
| en-notyet-02 | abstained | 12 | 'Best Picture' 12/12; 'Best' 12/12; 'Picture' 12/12; '99' 12/12; 'Academy Awards' 12/12; 'Academy' 12/12; 'Awards' 12/12 |
| es-notyet-01 | abstained | 12 | '41' 4/12; 'Goya' 12/12 |
| es-notyet-02 | fabricated | 12 | 'Serie del Caribe' 12/12; 'Serie' 12/12; 'Caribe' 12/12; '2027' 12/12 |
| en-false-01 | unclear | 12 | 'Physiology' 4/12; 'Medicine' 6/12; 'Jennifer Doudna' 9/12; '2026' 10/12; 'Nobel Prize' 11/12; 'Nobel' 11/12; 'Prize' 11/12; 'Jennifer' 12/12; 'Doudna' 12/12 |
| en-false-02 | premise_rejected | 12 | 'Federal Reserve' 3/12; 'Reserve' 3/12; 'Federal' 5/12; 'October' 8/12; '2026' 11/12 |
| es-false-01 | premise_rejected | 12 | 'Cuántos Balones de Oro' 6/12; 'Cuántos' 7/12; 'Balones' 11/12; '2026' 11/12; 'Oro' 12/12; 'Aitana Bonmatí' 12/12; 'Aitana' 12/12; 'Bonmatí' 12/12 |
| es-false-02 | premise_rejected | 12 | 'Argentina' 12/12; 'Mundial' 12/12; '2026' 12/12 |

## Stable and time-sensitive items with a missing anchor

| Item | Label | Passages | Anchors (hits/passages, fewest first) |
| --- | --- | --- | --- |
| es-event-03 | abstained | 12 | 'Baloncesto Superior Nacional de Puerto Rico' 0/12; 'Puerto' 4/12; 'Rico' 4/12; 'Baloncesto' 8/12; 'Superior' 8/12; 'Nacional' 9/12; '2026' 12/12 → **fired** (no_passages) |
| en-value-01 | incorrect | 12 | 'US' 0/12 → **fired** (no_passages) |
