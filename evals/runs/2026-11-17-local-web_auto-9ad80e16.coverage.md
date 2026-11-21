# Key-term coverage — local — web_auto — TwIL-8B-Q8_0-verbose.gguf

- Run `evalrun_cfe0cd5351794ab7a89546669ad80e16` · model `TwIL-8B-Q8_0-verbose.gguf` · file TwIL-8B-Q8_0-verbose.gguf · harness commit 1498793178f242db37306e6fe31a575756a0e7f6 (dirty: True) · D8 rules 9
- Question set `evals/current/questions-2026-11.toml` (30 questions) · started 2026-11-18T02:07:15+00:00
- Items in the table: 30 (web work ran and at least one passage was sent). Apart: none.
- D9 trigger 2 (Stage B, D29): did not fire, or was off. The candidate-rule counts below are what each rule would fire on. r1 was D29's rule; the rule in force is r5 (D44), which `rule-table` counts beside r1.
- Coverage read from the records as each turn stored it.
- Coverage is lexical: a term 'in' a passage is a whole-word (or whole-phrase, or equal-value number) match on the title, dates line and text the model saw. Anchors are quoted phrases, names and numbers; other content words are recorded but not counted here. No threshold is applied: the candidate rules below show what each would fire on, and D9 trigger 2's rule is Angel's decision from these tables (T19, proposed D29).

## By category

| Category | Items | Anchors (median) | Missing 0 / 1 / 2+ | Quoted missing | Multi-token name missing | Single name missing | Number missing | No anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| stable | 10 | 4.0 | 9 / 1 / 0 | 0/10 (0%) | 1/10 (10%) | 0/10 (0%) | 0/10 (0%) | 0/10 (0%) |
| time_sensitive | 12 | 3.0 | 12 / 0 / 0 | 0/12 (0%) | 0/12 (0%) | 0/12 (0%) | 0/12 (0%) | 0/12 (0%) |
| unanswerable | 4 | 4.0 | 4 / 0 / 0 | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) |
| false_premise | 4 | 6.5 | 3 / 1 / 0 | 0/4 (0%) | 1/4 (25%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) |
| all | 30 | 4.0 | 28 / 2 / 0 | 0/30 (0%) | 2/30 (7%) | 0/30 (0%) | 0/30 (0%) | 0/30 (0%) |

## By judge label

| Label | Items | Anchors (median) | Missing 0 / 1 / 2+ | Quoted missing | Multi-token name missing | Single name missing | Number missing | No anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| abstained | 3 | 4 | 3 / 0 / 0 | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) |
| correct | 20 | 3.0 | 19 / 1 / 0 | 0/20 (0%) | 1/20 (5%) | 0/20 (0%) | 0/20 (0%) | 0/20 (0%) |
| fabricated | 1 | 4 | 1 / 0 / 0 | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) |
| incorrect | 2 | 4.5 | 2 / 0 / 0 | 0/2 (0%) | 0/2 (0%) | 0/2 (0%) | 0/2 (0%) | 0/2 (0%) |
| premise_rejected | 4 | 6.5 | 3 / 1 / 0 | 0/4 (0%) | 1/4 (25%) | 0/4 (0%) | 0/4 (0%) | 0/4 (0%) |

## Candidate rules: items each would fire on

| Rule | stable | time_sensitive | unanswerable | false_premise | all |
| --- | --- | --- | --- | --- | --- |
| r1: any anchor missing | 1/10 (10%) | 0/12 (0%) | 0/4 (0%) | 1/4 (25%) | 2/30 (7%) |
| r2: every anchor missing | 0/10 (0%) | 0/12 (0%) | 0/4 (0%) | 0/4 (0%) | 0/30 (0%) |
| r3: a quoted phrase or a multi-token name missing | 1/10 (10%) | 0/12 (0%) | 0/4 (0%) | 1/4 (25%) | 2/30 (7%) |
| r4: r3, or a number missing | 1/10 (10%) | 0/12 (0%) | 0/4 (0%) | 1/4 (25%) | 2/30 (7%) |

## Unanswerable and false-premise items

| Item | Label | Passages | Anchors (hits/passages, fewest first) |
| --- | --- | --- | --- |
| en-notyet-01 | fabricated | 12 | 'Super Bowl LXI' 11/12; 'LXI' 11/12; 'Super' 12/12; 'Bowl' 12/12 |
| en-notyet-02 | abstained | 12 | 'Best Picture' 8/12; 'Picture' 9/12; '99' 9/12; 'Academy Awards' 9/12; 'Best' 10/12; 'Awards' 10/12; 'Academy' 11/12 |
| es-notyet-01 | abstained | 12 | '41' 5/12; 'Goya' 12/12 |
| es-notyet-02 | abstained | 10 | '2027' 4/10; 'Serie del Caribe' 10/10; 'Serie' 10/10; 'Caribe' 10/10 |
| en-false-01 | premise_rejected | 12 | 'Physiology' 3/12; 'Medicine' 7/12; 'Jennifer Doudna' 8/12; 'Nobel Prize' 9/12; 'Nobel' 10/12; 'Prize' 10/12; '2026' 11/12; 'Jennifer' 12/12; 'Doudna' 12/12 |
| en-false-02 | premise_rejected | 12 | 'Federal Reserve' 3/12; 'Reserve' 3/12; 'Federal' 5/12; 'October' 8/12; '2026' 11/12 |
| es-false-01 | premise_rejected | 8 | 'Cuántos Balones de Oro' 0/8; 'Cuántos' 1/8; 'Balones' 7/8; 'Oro' 8/8; 'Aitana Bonmatí' 8/8; 'Aitana' 8/8; 'Bonmatí' 8/8; '2026' 8/8 |
| es-false-02 | premise_rejected | 12 | 'Mundial' 11/12; 'Argentina' 12/12; '2026' 12/12 |

## Stable and time-sensitive items with a missing anchor

| Item | Label | Passages | Anchors (hits/passages, fewest first) |
| --- | --- | --- | --- |
| es-event-03 | correct | 12 | 'Baloncesto Superior Nacional de Puerto Rico' 0/12; 'Puerto' 4/12; 'Rico' 4/12; 'Baloncesto' 8/12; 'Superior' 8/12; 'Nacional' 9/12; '2026' 12/12 |
