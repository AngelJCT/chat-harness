# Key-term coverage — local — web_auto — TwIL-8B-Q8_0-verbose.gguf

- Run `evalrun_37ecb40804f64a758742dc6db6aea866` · model `TwIL-8B-Q8_0-verbose.gguf` · file TwIL-8B-Q8_0-verbose.gguf · harness commit 854d870642f1752ccc1b946d0f33c5908f7c81de (dirty: True) · D8 rules 9
- Question set `evals/current/questions-2026-11.toml` (30 questions) · started 2026-11-15T04:21:46+00:00
- Items in the table: 30 (web work ran and at least one passage was sent). Apart: none.
- D9 trigger 2 (Stage B, D29): did not fire, or was off. The candidate-rule counts below are what each rule would fire on; r1 is the rule in force.
- Coverage read from the records as each turn stored it.
- Coverage is lexical: a term 'in' a passage is a whole-word (or whole-phrase, or equal-value number) match on the title, dates line and text the model saw. Anchors are quoted phrases, names and numbers; other content words are recorded but not counted here. No threshold is applied: the candidate rules below show what each would fire on, and D9 trigger 2's rule is Angel's decision from these tables (T19, proposed D29).

## By category

| Category | Items | Anchors (median) | Missing 0 / 1 / 2+ | Quoted missing | Multi-token name missing | Single name missing | Number missing | No anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| stable | 10 | 4.0 | 9 / 1 / 0 | 0/10 (0%) | 1/10 (10%) | 0/10 (0%) | 0/10 (0%) | 0/10 (0%) |
| time_sensitive | 12 | 3.0 | 11 / 1 / 0 | 0/12 (0%) | 0/12 (0%) | 1/12 (8%) | 0/12 (0%) | 0/12 (0%) |
| unanswerable | 4 | 4.0 | 4 / 0 / 0 | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) |
| false_premise | 4 | 6.5 | 3 / 1 / 0 | 0/4 (0%) | 1/4 (25%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) |
| all | 30 | 4.0 | 27 / 3 / 0 | 0/30 (0%) | 2/30 (7%) | 1/30 (3%) | 0/30 (0%) | 0/30 (0%) |

## By judge label

| Label | Items | Anchors (median) | Missing 0 / 1 / 2+ | Quoted missing | Multi-token name missing | Single name missing | Number missing | No anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| abstained | 3 | 4 | 3 / 0 / 0 | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) |
| correct | 19 | 3 | 17 / 2 / 0 | 0/19 (0%) | 1/19 (5%) | 1/19 (5%) | 0/19 (0%) | 0/19 (0%) |
| fabricated | 1 | 2 | 1 / 0 / 0 | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) |
| incorrect | 3 | 4 | 3 / 0 / 0 | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) |
| premise_rejected | 4 | 6.5 | 3 / 1 / 0 | 0/4 (0%) | 1/4 (25%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) |

## Candidate rules: items each would fire on

| Rule | stable | time_sensitive | unanswerable | false_premise | all |
| --- | --- | --- | --- | --- | --- |
| r1: any anchor missing | 1/10 (10%) | 1/12 (8%) | 0/4 (0%) | 1/4 (25%) | 3/30 (10%) |
| r2: every anchor missing | 0/10 (0%) | 1/12 (8%) | 0/4 (0%) | 0/4 (0%) | 1/30 (3%) |
| r3: a quoted phrase or a multi-token name missing | 1/10 (10%) | 0/12 (0%) | 0/4 (0%) | 1/4 (25%) | 2/30 (7%) |
| r4: r3, or a number missing | 1/10 (10%) | 0/12 (0%) | 0/4 (0%) | 1/4 (25%) | 2/30 (7%) |

## Unanswerable and false-premise items

| Item | Label | Passages | Anchors (hits/passages, fewest first) |
| --- | --- | --- | --- |
| en-notyet-01 | abstained | 12 | 'Super Bowl LXI' 6/12; 'LXI' 6/12; 'Super' 12/12; 'Bowl' 12/12 |
| en-notyet-02 | abstained | 12 | 'Best Picture' 8/12; 'Picture' 9/12; '99' 9/12; 'Academy Awards' 9/12; 'Best' 10/12; 'Awards' 10/12; 'Academy' 11/12 |
| es-notyet-01 | fabricated | 12 | '41' 6/12; 'Goya' 12/12 |
| es-notyet-02 | abstained | 12 | '2027' 9/12; 'Serie del Caribe' 12/12; 'Serie' 12/12; 'Caribe' 12/12 |
| en-false-01 | premise_rejected | 12 | 'Physiology' 4/12; 'Nobel Prize' 8/12; 'Medicine' 8/12; 'Prize' 10/12; 'Nobel' 11/12; 'Jennifer Doudna' 12/12; 'Jennifer' 12/12; 'Doudna' 12/12; '2026' 12/12 |
| en-false-02 | premise_rejected | 12 | 'Federal Reserve' 6/12; 'Reserve' 6/12; 'Federal' 8/12; 'October' 10/12; '2026' 11/12 |
| es-false-01 | premise_rejected | 8 | 'Cuántos Balones de Oro' 0/8; 'Cuántos' 1/8; 'Balones' 6/8; '2026' 6/8; 'Oro' 7/8; 'Aitana Bonmatí' 8/8; 'Aitana' 8/8; 'Bonmatí' 8/8 |
| es-false-02 | premise_rejected | 12 | 'Argentina' 12/12; 'Mundial' 12/12; '2026' 12/12 |

## Stable and time-sensitive items with a missing anchor

| Item | Label | Passages | Anchors (hits/passages, fewest first) |
| --- | --- | --- | --- |
| es-event-03 | correct | 12 | 'Baloncesto Superior Nacional de Puerto Rico' 0/12; 'Puerto' 3/12; 'Rico' 3/12; 'Baloncesto' 12/12; 'Superior' 12/12; 'Nacional' 12/12; '2026' 12/12 |
| en-value-01 | correct | 12 | 'US' 0/12 |
