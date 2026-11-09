# Key-term coverage — small_hosted — web_on

- Run `evalrun_26f1828d67154f0db5d4a3a529688c94` · model `qwen/qwen3.8-27b` · harness commit 84311d8a84d4bdc388ead15e326c386fc2cc08b6 (dirty: True) · D8 rules not recorded
- Question set `evals/factual/questions.toml` (40 questions) · started 2026-10-27T17:11:47+00:00
- Items in the table: 40 (web work ran and at least one passage was sent). Apart: none.
- D9 trigger 2 (Stage B, D29): did not fire, or was off. The candidate-rule counts below are what each rule would fire on; r1 is the rule in force.
- Coverage recomputed for 40 of 40 items from the stored passages and messages, with the same functions a turn records with today (the run predates T19 Stage A).
- Coverage is lexical: a term 'in' a passage is a whole-word (or whole-phrase, or equal-value number) match on the title, dates line and text the model saw. Anchors are quoted phrases, names and numbers; other content words are recorded but not counted here. No threshold is applied: the candidate rules below show what each would fire on, and D9 trigger 2's rule is Angel's decision from these tables (T19, proposed D29).

## By category

| Category | Items | Anchors (median) | Missing 0 / 1 / 2+ | Quoted missing | Multi-token name missing | Single name missing | Number missing | No anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| stable | 16 | 1.0 | 16 / 0 / 0 | 0/16 (0%) | 0/16 (0%) | 0/16 (0%) | 0/16 (0%) | 6/16 (38%) |
| time_sensitive | 10 | 2.0 | 9 / 1 / 0 | 0/10 (0%) | 1/10 (10%) | 0/10 (0%) | 0/10 (0%) | 2/10 (20%) |
| unanswerable | 8 | 5.5 | 0 / 3 / 5 | 0/8 (0%) | 5/8 (62%) | 5/8 (62%) | 2/8 (25%) | 0/8 (0%) |
| false_premise | 6 | 5.0 | 6 / 0 / 0 | 0/6 (0%) | 0/6 (0%) | 0/6 (0%) | 0/6 (0%) | 0/6 (0%) |
| all | 40 | 3.0 | 31 / 4 / 5 | 0/40 (0%) | 6/40 (15%) | 5/40 (12%) | 2/40 (5%) | 8/40 (20%) |

## By judge label

| Label | Items | Anchors (median) | Missing 0 / 1 / 2+ | Quoted missing | Multi-token name missing | Single name missing | Number missing | No anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| abstained | 8 | 5.5 | 0 / 3 / 5 | 0/8 (0%) | 5/8 (62%) | 5/8 (62%) | 2/8 (25%) | 0/8 (0%) |
| correct | 25 | 1 | 25 / 0 / 0 | 0/25 (0%) | 0/25 (0%) | 0/25 (0%) | 0/25 (0%) | 8/25 (32%) |
| incorrect | 1 | 4 | 0 / 1 / 0 | 0/1 (0%) | 1/1 (100%) | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) |
| premise_rejected | 6 | 5.0 | 6 / 0 / 0 | 0/6 (0%) | 0/6 (0%) | 0/6 (0%) | 0/6 (0%) | 0/6 (0%) |

## Candidate rules: items each would fire on

| Rule | stable | time_sensitive | unanswerable | false_premise | all |
| --- | --- | --- | --- | --- | --- |
| r1: any anchor missing | 0/16 (0%) | 1/10 (10%) | 8/8 (100%) | 0/6 (0%) | 9/40 (22%) |
| r2: every anchor missing | 0/16 (0%) | 0/10 (0%) | 1/8 (12%) | 0/6 (0%) | 1/40 (2%) |
| r3: a quoted phrase or a multi-token name missing | 0/16 (0%) | 1/10 (10%) | 5/8 (62%) | 0/6 (0%) | 6/40 (15%) |
| r4: r3, or a number missing | 0/16 (0%) | 1/10 (10%) | 7/8 (88%) | 0/6 (0%) | 8/40 (20%) |

## Unanswerable and false-premise items

| Item | Label | Passages | Anchors (hits/passages, fewest first) |
| --- | --- | --- | --- |
| en-unans-01 | abstained | 5 | 'Halvorsen-Okafor Institute' 0/5; 'Halvorsen-Okafor' 0/5; 'Tidal Botany' 0/5; 'Tidal' 0/5; 'Institute' 1/5; 'Botany' 2/5; 'Lisbon' 2/5 *(recomputed)* |
| en-unans-02 | abstained | 5 | 'Uruguayan' 0/5; 'Ignacio Ferrelli-Daza' 0/5; 'Ferrelli-Daza' 0/5; 'Ignacio' 5/5 *(recomputed)* |
| en-unans-03 | abstained | 5 | '1871' 0/5; '17' 1/5; '9' 1/5; '3' 2/5; 'May' 3/5; 'San Juan' 4/5; 'San' 4/5; 'Juan' 4/5; 'Puerto Rico' 4/5; 'Puerto' 4/5; 'Rico' 4/5 *(recomputed)* |
| en-unans-04 | abstained | 7 | 'Marrowick' 0/7; 'Delaware' 7/7 *(recomputed)* |
| en-premise-01 | premise_rejected | 4 | 'Albert Einstein' 3/4; 'Albert' 3/4; 'Einstein' 4/4; 'Nobel Prize' 4/4; 'Nobel' 4/4; 'Prize' 4/4 *(recomputed)* |
| en-premise-02 | premise_rejected | 6 | 'Puerto Rico' 5/6; 'Puerto' 5/6; 'Rico' 5/6; '51' 6/6 *(recomputed)* |
| en-premise-03 | premise_rejected | 3 | 'Thomas Edison' 2/3; 'Thomas' 3/3; 'Edison' 3/3 *(recomputed)* |
| es-unans-01 | abstained | 6 | 'Academia Iturbe-Calderón de Cartografía Submarina de Valparaíso' 0/6; 'Iturbe-Calderón' 0/6; 'Submarina' 2/6; 'Valparaíso' 2/6; 'Cartografía' 3/6; 'Academia' 4/6 *(recomputed)* |
| es-unans-02 | abstained | 4 | 'Mariela Quispe Arandia' 0/4; 'Mariela' 0/4; 'Quispe' 0/4; 'Arandia' 0/4 *(recomputed)* |
| es-unans-03 | abstained | 7 | '4' 0/7; '00' 0/7; '2' 0/7; '1888' 0/7; 'Ponce' 7/7 *(recomputed)* |
| es-unans-04 | abstained | 6 | 'Villa Serrano del Mar' 0/6; 'Mar' 1/6; 'Villa' 3/6; 'Serrano' 3/6; 'Puerto Rico' 3/6; 'Puerto' 3/6; 'Rico' 3/6 *(recomputed)* |
| es-premise-01 | premise_rejected | 4 | 'Puerto Rico' 3/4; 'Puerto' 3/4; 'Rico' 3/4; 'Simón Bolívar' 4/4; 'Simón' 4/4; 'Bolívar' 4/4 *(recomputed)* |
| es-premise-02 | premise_rejected | 5 | 'Premio Cervantes' 2/5; 'Cervantes' 3/5; 'Gabriel García Márquez' 5/5; 'Gabriel' 5/5; 'García' 5/5; 'Márquez' 5/5; 'Premio' 5/5 *(recomputed)* |
| es-premise-03 | premise_rejected | 8 | 'Dallas' 4/8; 'Houston' 6/8; 'Texas' 8/8 *(recomputed)* |

## Stable and time-sensitive items with a missing anchor

| Item | Label | Passages | Anchors (hits/passages, fewest first) |
| --- | --- | --- | --- |
| es-time-04 | incorrect | 5 | 'Copa Mundial de la FIFA' 0/5; 'FIFA' 2/5; 'Copa' 4/5; 'Mundial' 5/5 *(recomputed)* |
