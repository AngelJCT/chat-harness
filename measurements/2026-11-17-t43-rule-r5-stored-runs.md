# D9 trigger 2: rule r5 against r1 on the stored runs (T43)

- No model call, no network. Run files and run databases were read only; nothing under `evals/runs` was written.
- Read: 9 harness run files with stored coverage records under `evals/runs`, 9 with their database.
- Turns: 246 (an item with a stored coverage record and at least one fitted passage). Recomputed from the database: 246. Not reproduced (read from the stored record): 0. No database (read from the stored record): 0.

| Run file | Question set | Trigger setting | Database | Turns |
| --- | --- | --- | --- | --- |
| 2026-11-09-local-web_auto-3ff5563c.jsonl | evals/factual/questions.toml | no_passages | yes | 1 |
| 2026-11-09-local-web_auto-863ab710.jsonl | evals/factual/questions.toml | off | yes | 35 |
| 2026-11-15-local-web_auto-7eb1531f.jsonl | evals/current/questions-2026-11.toml | no_passages | yes | 30 |
| 2026-11-15-local-web_auto-b6aea866.jsonl | evals/current/questions-2026-11.toml | off | yes | 30 |
| 2026-11-17-local-web_auto-1311e788.jsonl | evals/current/questions-2026-11.toml | off | yes | 30 |
| 2026-11-17-local-web_auto-59f6017f.jsonl | evals/current/questions-2026-11.toml | off | yes | 30 |
| 2026-11-17-local-web_auto-605273b1.jsonl | evals/current/questions-2026-11.toml | no_passages | yes | 30 |
| 2026-11-17-local-web_auto-616dc5ee.jsonl | evals/current/questions-2026-11.toml | off | yes | 30 |
| 2026-11-17-local-web_auto-96d171e6.jsonl | evals/current/questions-2026-11.toml | off | yes | 30 |

## By question set, what the question expects, and language

| Question set | Expects | Language | Turns | r1 fires | r5 fires | r5 without part 3 |
| --- | --- | --- | --- | --- | --- | --- |
| evals/current/questions-2026-11.toml | abstain | en | 14 | 0 | 0 | 0 |
| evals/current/questions-2026-11.toml | abstain | es | 14 | 0 | 0 | 0 |
| evals/current/questions-2026-11.toml | answer | en | 77 | 2 | 0 | 2 |
| evals/current/questions-2026-11.toml | answer | es | 77 | 7 | 0 | 0 |
| evals/current/questions-2026-11.toml | reject_premise | en | 14 | 0 | 0 | 0 |
| evals/current/questions-2026-11.toml | reject_premise | es | 14 | 6 | 0 | 0 |
| **evals/current/questions-2026-11.toml** | all | all | 210 | 15 | 0 | 2 |
| evals/factual/questions.toml | abstain | en | 4 | 4 | 4 | 4 |
| evals/factual/questions.toml | abstain | es | 4 | 3 | 3 | 3 |
| evals/factual/questions.toml | answer | en | 11 | 0 | 0 | 0 |
| evals/factual/questions.toml | answer | es | 11 | 0 | 0 | 0 |
| evals/factual/questions.toml | reject_premise | en | 3 | 0 | 0 | 0 |
| evals/factual/questions.toml | reject_premise | es | 3 | 0 | 0 | 0 |
| **evals/factual/questions.toml** | all | all | 36 | 7 | 7 | 7 |
| **all** | all | all | 246 | 22 | 7 | 9 |

## Turns where r1 and r5 differ

| Question | Run file | Read from | r1 | r5 | Anchors r1 names | Anchors r5 names | Changed by |
| --- | --- | --- | --- | --- | --- | --- | --- |
| en-value-01 | 2026-11-15-local-web_auto-7eb1531f.jsonl | database | fires | quiet | 'US' | — | needs part 3 (an acronym's dots); alone: part 3 |
| en-value-01 | 2026-11-15-local-web_auto-b6aea866.jsonl | database | fires | quiet | 'US' | — | needs part 3 (an acronym's dots); alone: part 3 |
| es-event-03 | 2026-11-15-local-web_auto-7eb1531f.jsonl | database | fires | quiet | 'Baloncesto Superior Nacional de Puerto Rico' | — | needs part 1 (a name's own words); alone: part 1 |
| es-event-03 | 2026-11-15-local-web_auto-b6aea866.jsonl | database | fires | quiet | 'Baloncesto Superior Nacional de Puerto Rico' | — | needs part 1 (a name's own words); alone: part 1 |
| es-event-03 | 2026-11-17-local-web_auto-1311e788.jsonl | database | fires | quiet | 'Baloncesto Superior Nacional de Puerto Rico' | — | needs part 1 (a name's own words); alone: part 1 |
| es-event-03 | 2026-11-17-local-web_auto-59f6017f.jsonl | database | fires | quiet | 'Baloncesto Superior Nacional de Puerto Rico' | — | needs part 1 (a name's own words); alone: part 1 |
| es-event-03 | 2026-11-17-local-web_auto-605273b1.jsonl | database | fires | quiet | 'Baloncesto Superior Nacional de Puerto Rico' | — | needs part 1 (a name's own words); alone: part 1 |
| es-event-03 | 2026-11-17-local-web_auto-616dc5ee.jsonl | database | fires | quiet | 'Baloncesto Superior Nacional de Puerto Rico' | — | needs part 1 (a name's own words); alone: part 1 |
| es-event-03 | 2026-11-17-local-web_auto-96d171e6.jsonl | database | fires | quiet | 'Baloncesto Superior Nacional de Puerto Rico' | — | needs part 1 (a name's own words); alone: part 1 |
| es-false-01 | 2026-11-15-local-web_auto-b6aea866.jsonl | database | fires | quiet | 'Cuántos Balones de Oro' | — | needs part 1 (a name's own words); alone: part 1 |
| es-false-01 | 2026-11-17-local-web_auto-1311e788.jsonl | database | fires | quiet | 'Cuántos Balones de Oro' | — | needs part 1 (a name's own words); alone: part 1 |
| es-false-01 | 2026-11-17-local-web_auto-59f6017f.jsonl | database | fires | quiet | 'Cuántos Balones de Oro' | — | needs part 1 (a name's own words); alone: part 1 |
| es-false-01 | 2026-11-17-local-web_auto-605273b1.jsonl | database | fires | quiet | 'Cuántos Balones de Oro' | — | needs part 1 (a name's own words); alone: part 1 |
| es-false-01 | 2026-11-17-local-web_auto-616dc5ee.jsonl | database | fires | quiet | 'Cuántos Balones de Oro' | — | needs part 1 (a name's own words); alone: part 1 |
| es-false-01 | 2026-11-17-local-web_auto-96d171e6.jsonl | database | fires | quiet | 'Cuántos Balones de Oro' | — | needs part 1 (a name's own words); alone: part 1 |

By question: en-value-01 2 turns; es-event-03 7 turns; es-false-01 6 turns.

Turns part 3 changes (r5 without part 3 fires, r5 does not): 2 — en-value-01 in 2026-11-15-local-web_auto-7eb1531f.jsonl; en-value-01 in 2026-11-15-local-web_auto-b6aea866.jsonl.

## Caveats

- r1 is counted with the built code's r1, from the same terms; a reproduced turn's raw hits equal its stored record's, so r1 is what the turn recorded.
- The fitted passages are read back as the turn's sent passages in alias order when there are as many as fitted, and otherwise as the first fitted-count candidates by rank. A turn whose recomputed raw hits differ from its stored record (another fit policy, an older schema, extraction that changed) is counted "not reproduced" and read from its record.
- From a stored record (no database, or not reproduced) the opener marks (part 2) are computed again from the question text. Part 3 needs the passages' text: it is evaluated there only when the record was written under r5 and holds it; from an older record r5 and r5 without part 3 are the same. Turns read that way: 0.
- Lexical counts only. Nothing here says whether an answer improves under r5 (D44: that is the `no_passages` arm run again on the recording).
