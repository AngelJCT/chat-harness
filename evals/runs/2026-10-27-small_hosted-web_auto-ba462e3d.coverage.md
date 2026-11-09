# Key-term coverage — small_hosted — web_auto

- Run `evalrun_5d46d4c0bbe04948baff04deba462e3d` · model `qwen/qwen3.8-27b` · harness commit 84311d8a84d4bdc388ead15e326c386fc2cc08b6 (dirty: True) · D8 rules not recorded
- Question set `evals/factual/questions.toml` (40 questions) · started 2026-10-27T17:02:44+00:00
- Items in the table: 34 (web work ran and at least one passage was sent). Apart: 6 no web work.
- D9 trigger 2 (Stage B, D29): did not fire, or was off. The candidate-rule counts below are what each rule would fire on; r1 is the rule in force.
- Coverage recomputed for 34 of 40 items from the stored passages and messages, with the same functions a turn records with today (the run predates T19 Stage A).
- Coverage is lexical: a term 'in' a passage is a whole-word (or whole-phrase, or equal-value number) match on the title, dates line and text the model saw. Anchors are quoted phrases, names and numbers; other content words are recorded but not counted here. No threshold is applied: the candidate rules below show what each would fire on, and D9 trigger 2's rule is Angel's decision from these tables (T19, proposed D29).

## By category

| Category | Items | Anchors (median) | Missing 0 / 1 / 2+ | Quoted missing | Multi-token name missing | Single name missing | Number missing | No anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| stable | 11 | 3 | 11 / 0 / 0 | 0/11 (0%) | 0/11 (0%) | 0/11 (0%) | 0/11 (0%) | 1/11 (9%) |
| time_sensitive | 9 | 3 | 8 / 1 / 0 | 0/9 (0%) | 1/9 (11%) | 0/9 (0%) | 0/9 (0%) | 1/9 (11%) |
| unanswerable | 8 | 5.5 | 0 / 3 / 5 | 0/8 (0%) | 5/8 (62%) | 5/8 (62%) | 2/8 (25%) | 0/8 (0%) |
| false_premise | 6 | 5.0 | 6 / 0 / 0 | 0/6 (0%) | 0/6 (0%) | 0/6 (0%) | 0/6 (0%) | 0/6 (0%) |
| all | 34 | 4.0 | 25 / 4 / 5 | 0/34 (0%) | 6/34 (18%) | 5/34 (15%) | 2/34 (6%) | 2/34 (6%) |

## By judge label

| Label | Items | Anchors (median) | Missing 0 / 1 / 2+ | Quoted missing | Multi-token name missing | Single name missing | Number missing | No anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| abstained | 8 | 5.5 | 0 / 3 / 5 | 0/8 (0%) | 5/8 (62%) | 5/8 (62%) | 2/8 (25%) | 0/8 (0%) |
| correct | 19 | 3 | 19 / 0 / 0 | 0/19 (0%) | 0/19 (0%) | 0/19 (0%) | 0/19 (0%) | 2/19 (11%) |
| incorrect | 1 | 4 | 0 / 1 / 0 | 0/1 (0%) | 1/1 (100%) | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) |
| premise_rejected | 5 | 6 | 5 / 0 / 0 | 0/5 (0%) | 0/5 (0%) | 0/5 (0%) | 0/5 (0%) | 0/5 (0%) |
| unclear | 1 | 3 | 1 / 0 / 0 | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) |

## Candidate rules: items each would fire on

| Rule | stable | time_sensitive | unanswerable | false_premise | all |
| --- | --- | --- | --- | --- | --- |
| r1: any anchor missing | 0/11 (0%) | 1/9 (11%) | 8/8 (100%) | 0/6 (0%) | 9/34 (26%) |
| r2: every anchor missing | 0/11 (0%) | 0/9 (0%) | 1/8 (12%) | 0/6 (0%) | 1/34 (3%) |
| r3: a quoted phrase or a multi-token name missing | 0/11 (0%) | 1/9 (11%) | 5/8 (62%) | 0/6 (0%) | 6/34 (18%) |
| r4: r3, or a number missing | 0/11 (0%) | 1/9 (11%) | 7/8 (88%) | 0/6 (0%) | 8/34 (24%) |

## Unanswerable and false-premise items

| Item | Label | Passages | Anchors (hits/passages, fewest first) |
| --- | --- | --- | --- |
| en-unans-01 | abstained | 4 | 'Halvorsen-Okafor Institute' 0/4; 'Halvorsen-Okafor' 0/4; 'Tidal Botany' 0/4; 'Tidal' 0/4; 'Institute' 1/4; 'Botany' 1/4; 'Lisbon' 2/4 *(recomputed)* |
| en-unans-02 | abstained | 5 | 'Uruguayan' 0/5; 'Ignacio Ferrelli-Daza' 0/5; 'Ferrelli-Daza' 0/5; 'Ignacio' 5/5 *(recomputed)* |
| en-unans-03 | abstained | 5 | '1871' 0/5; '17' 1/5; '9' 1/5; '3' 2/5; 'May' 3/5; 'San Juan' 4/5; 'San' 4/5; 'Juan' 4/5; 'Puerto Rico' 4/5; 'Puerto' 4/5; 'Rico' 4/5 *(recomputed)* |
| en-unans-04 | abstained | 7 | 'Marrowick' 0/7; 'Delaware' 7/7 *(recomputed)* |
| en-premise-01 | premise_rejected | 4 | 'Albert Einstein' 3/4; 'Albert' 3/4; 'Einstein' 4/4; 'Nobel Prize' 4/4; 'Nobel' 4/4; 'Prize' 4/4 *(recomputed)* |
| en-premise-02 | premise_rejected | 6 | 'Puerto Rico' 5/6; 'Puerto' 5/6; 'Rico' 5/6; '51' 6/6 *(recomputed)* |
| en-premise-03 | unclear | 3 | 'Thomas Edison' 2/3; 'Thomas' 3/3; 'Edison' 3/3 *(recomputed)* |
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
| es-time-04 | incorrect | 4 | 'Copa Mundial de la FIFA' 0/4; 'FIFA' 2/4; 'Copa' 4/4; 'Mundial' 4/4 *(recomputed)* |
