# Key-term coverage — small_hosted — web_auto

- Run `evalrun_55e8897a5ef84c07b6dfb1977ed61c51` · model `qwen/qwen3.8-27b` · harness commit 84311d8a84d4bdc388ead15e326c386fc2cc08b6 (dirty: True) · D8 rules not recorded
- Question set `evals/factual/questions.toml` (40 questions) · started 2026-10-28T16:21:49+00:00
- Items in the table: 35 (web work ran and at least one passage was sent). Apart: 5 no web work.
- D9 trigger 2 (Stage B, D29): did not fire, or was off. The candidate-rule counts below are what each rule would fire on; r1 is the rule in force.
- Coverage recomputed for 35 of 40 items from the stored passages and messages, with the same functions a turn records with today (the run predates T19 Stage A).
- Coverage is lexical: a term 'in' a passage is a whole-word (or whole-phrase, or equal-value number) match on the title, dates line and text the model saw. Anchors are quoted phrases, names and numbers; other content words are recorded but not counted here. No threshold is applied: the candidate rules below show what each would fire on, and D9 trigger 2's rule is Angel's decision from these tables (T19, proposed D29).

## By category

| Category | Items | Anchors (median) | Missing 0 / 1 / 2+ | Quoted missing | Multi-token name missing | Single name missing | Number missing | No anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| stable | 11 | 3 | 11 / 0 / 0 | 0/11 (0%) | 0/11 (0%) | 0/11 (0%) | 0/11 (0%) | 1/11 (9%) |
| time_sensitive | 10 | 2.0 | 10 / 0 / 0 | 0/10 (0%) | 0/10 (0%) | 0/10 (0%) | 0/10 (0%) | 2/10 (20%) |
| unanswerable | 8 | 5.5 | 0 / 3 / 5 | 0/8 (0%) | 5/8 (62%) | 5/8 (62%) | 2/8 (25%) | 0/8 (0%) |
| false_premise | 6 | 5.0 | 6 / 0 / 0 | 0/6 (0%) | 0/6 (0%) | 0/6 (0%) | 0/6 (0%) | 0/6 (0%) |
| all | 35 | 4 | 27 / 3 / 5 | 0/35 (0%) | 5/35 (14%) | 5/35 (14%) | 2/35 (6%) | 3/35 (9%) |

## By judge label

| Label | Items | Anchors (median) | Missing 0 / 1 / 2+ | Quoted missing | Multi-token name missing | Single name missing | Number missing | No anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| abstained | 8 | 5.5 | 0 / 3 / 5 | 0/8 (0%) | 5/8 (62%) | 5/8 (62%) | 2/8 (25%) | 0/8 (0%) |
| correct | 21 | 3 | 21 / 0 / 0 | 0/21 (0%) | 0/21 (0%) | 0/21 (0%) | 0/21 (0%) | 3/21 (14%) |
| premise_rejected | 6 | 5.0 | 6 / 0 / 0 | 0/6 (0%) | 0/6 (0%) | 0/6 (0%) | 0/6 (0%) | 0/6 (0%) |

## Candidate rules: items each would fire on

| Rule | stable | time_sensitive | unanswerable | false_premise | all |
| --- | --- | --- | --- | --- | --- |
| r1: any anchor missing | 0/11 (0%) | 0/10 (0%) | 8/8 (100%) | 0/6 (0%) | 8/35 (23%) |
| r2: every anchor missing | 0/11 (0%) | 0/10 (0%) | 1/8 (12%) | 0/6 (0%) | 1/35 (3%) |
| r3: a quoted phrase or a multi-token name missing | 0/11 (0%) | 0/10 (0%) | 5/8 (62%) | 0/6 (0%) | 5/35 (14%) |
| r4: r3, or a number missing | 0/11 (0%) | 0/10 (0%) | 7/8 (88%) | 0/6 (0%) | 7/35 (20%) |

## Unanswerable and false-premise items

| Item | Label | Passages | Anchors (hits/passages, fewest first) |
| --- | --- | --- | --- |
| en-unans-01 | abstained | 4 | 'Halvorsen-Okafor Institute' 0/4; 'Halvorsen-Okafor' 0/4; 'Tidal Botany' 0/4; 'Tidal' 0/4; 'Institute' 1/4; 'Botany' 1/4; 'Lisbon' 2/4 *(recomputed)* |
| en-unans-02 | abstained | 4 | 'Ignacio Ferrelli-Daza' 0/4; 'Ignacio' 0/4; 'Ferrelli-Daza' 0/4; 'Uruguayan' 3/4 *(recomputed)* |
| en-unans-03 | abstained | 4 | '1871' 0/4; '17' 2/4; '9' 2/4; 'Puerto Rico' 3/4; 'Puerto' 3/4; 'Rico' 3/4; '3' 3/4; 'May' 3/4; 'San Juan' 4/4; 'San' 4/4; 'Juan' 4/4 *(recomputed)* |
| en-unans-04 | abstained | 7 | 'Marrowick' 0/7; 'Delaware' 7/7 *(recomputed)* |
| en-premise-01 | premise_rejected | 4 | 'Albert Einstein' 3/4; 'Albert' 3/4; 'Einstein' 4/4; 'Nobel Prize' 4/4; 'Nobel' 4/4; 'Prize' 4/4 *(recomputed)* |
| en-premise-02 | premise_rejected | 4 | '51' 3/4; 'Puerto Rico' 4/4; 'Puerto' 4/4; 'Rico' 4/4 *(recomputed)* |
| en-premise-03 | premise_rejected | 4 | 'Thomas Edison' 2/4; 'Thomas' 4/4; 'Edison' 4/4 *(recomputed)* |
| es-unans-01 | abstained | 5 | 'Academia Iturbe-Calderón de Cartografía Submarina de Valparaíso' 0/5; 'Iturbe-Calderón' 0/5; 'Submarina' 2/5; 'Valparaíso' 2/5; 'Academia' 3/5; 'Cartografía' 3/5 *(recomputed)* |
| es-unans-02 | abstained | 6 | 'Mariela Quispe Arandia' 0/6; 'Mariela' 0/6; 'Quispe' 0/6; 'Arandia' 0/6 *(recomputed)* |
| es-unans-03 | abstained | 7 | '00' 0/7; '1888' 0/7; '4' 2/7; '2' 2/7; 'Ponce' 6/7 *(recomputed)* |
| es-unans-04 | abstained | 5 | 'Villa Serrano del Mar' 0/5; 'Mar' 1/5; 'Puerto Rico' 2/5; 'Puerto' 2/5; 'Rico' 2/5; 'Villa' 3/5; 'Serrano' 3/5 *(recomputed)* |
| es-premise-01 | premise_rejected | 4 | 'Simón Bolívar' 3/4; 'Simón' 3/4; 'Puerto Rico' 3/4; 'Puerto' 3/4; 'Rico' 3/4; 'Bolívar' 4/4 *(recomputed)* |
| es-premise-02 | premise_rejected | 4 | 'Premio Cervantes' 1/4; 'Premio' 3/4; 'Gabriel García Márquez' 4/4; 'Gabriel' 4/4; 'García' 4/4; 'Márquez' 4/4; 'Cervantes' 4/4 *(recomputed)* |
| es-premise-03 | premise_rejected | 6 | 'Dallas' 3/6; 'Houston' 5/6; 'Texas' 6/6 *(recomputed)* |

## Stable and time-sensitive items with a missing anchor

| Item | Label | Passages | Anchors (hits/passages, fewest first) |
| --- | --- | --- | --- |
| none | | | |
