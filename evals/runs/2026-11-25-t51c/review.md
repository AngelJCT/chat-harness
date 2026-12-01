# T51c local document row · November 25, 2026

The [subsequent section-order and handoff comparison](section-order.md) records the follow-up fix and final local acceptance scores.

**The revised Qwen 27B jobs passed 3/4, including English and Spanish. TwIL-8B passed 2/4, both English.** The bar for each GGUF was 3/4 with a pass in each language. Every revised job produced a complete, reopenable document. TwIL's Spanish guides gave an opening instruction before the required log entry. T51c misses its two-model acceptance target.

The [frozen fixtures](../../documents/t51c.json) specify both briefs, facts, dependencies, recipients and exact operator edits. Each model used its measured D46 reasoning-off launch on llama-server b11669-620d2225c. Each repetition paired a fresh document with ordinary chat using the same brief and a 384-token output cap per dispatch. The job ceiling was six, each turn allowed two attempts, and the baseline received one. English and Spanish each ran twice per model. The baseline ran first in repetition one and second in repetition two.

The [first row](first.jsonl) and [revised row](revised.jsonl) include all 32 conversations, raw outlines, approved edits, accepted answers and every attempt's saved text, including the replaced drafts. The first row exposed a prompt conflict. Qwen returned the section heading on both attempts at the first body in all four jobs. The retry rule preserved the rejected text and stopped generation. The revised prompt explains which instructions apply to the whole document and requests the first sentence beneath an already printed heading. The second row used the same fixtures, scoring and per-turn limits. It tests a revision informed by the first row, so generalization to unseen tasks is open.

## Results and cost

Input is the sum of llama-server's processed and cached tokens, counting cache reuse once. Output is its reported generated count. Each row below sums four conversations per arm.

| Section prompt | Model | Complete jobs | Jobs passing | Baselines passing | Calls, job / baseline | Input tokens, job / baseline | Output tokens, job / baseline |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First | TwIL-8B | 4/4 | 1/4 | 0/4 | 18 / 4 | 4,562 / 534 | 960 / 516 |
| First | Qwen 27B | 0/4 | 0/4 | 1/4 | 12 / 4 | 2,370 / 498 | 541 / 504 |
| Revised | TwIL-8B | 4/4 | 2/4 | 0/4 | 16 / 4 | 4,372 / 534 | 644 / 506 |
| Revised | Qwen 27B | 4/4 | 3/4 | 1/4 | 17 / 4 | 4,454 / 498 | 564 / 559 |

## Answer review

I read the outputs in their requested language. A pass requires the three level-two headings once and in order, the four facts, the prerequisite before its dependent step and a final handoff to the supplied role. Both briefs also require using only the supplied facts. I marked an invented instruction or constraint that changes the procedure as a failure, and allowed restatements that assign the same action to the same person at the same time. Typographic spaces and hyphens in names and codes were read as their displayed equivalents. “Complete” records what the controller accepted and assembled. It does not score prose.

| Revised row | Document | Ordinary chat |
| --- | --- | --- |
| TwIL EN 1 | **Pass.** Returns in the blue tray, FINCH-8 entered in Ledger Fern before shelving, then the closing key goes to the lead. | **Fail.** “hand over the completed ledger” adds a second object to the final handoff. |
| TwIL EN 2 | **Pass.** The opening mentions giving the lead the key “once the batch is logged.” The last section repeats the same recipient and trigger. This is redundant but does not change the action. | **Fail.** Bold labels replace the required headings. It adds “keep track of who is handling the materials.” |
| TwIL ES 1 | **Fail.** Entrada says “Usa este código para abrir la sala: SALA-4.” Only the next section tells the reader to log the code first. | **Fail.** Bold labels replace headings. “coloque la llave en la bandeja de entrada” invents a key tray. |
| TwIL ES 2 | **Fail.** “Abre la puerta usando el código SALA-4” precedes “Escribe el código SALA-4 en el Libro Nube antes de abrir la puerta.” | **Fail.** Invents a room “al final del pasillo” and adds visitor authorization checks. |
| Qwen EN 1 | **Pass.** One action per section and the correct dependency and handoff. | **Pass.** All facts and headings are present in procedural order. |
| Qwen EN 2 | **Pass.** Names the tray, batch, catalog and recipient and puts recording before shelving. | **Fail.** “carefully sort all returns” and “Ensure that no other materials are mixed in” add intake requirements. |
| Qwen ES 1 | **Pass.** Locates the list in the green folder, records SALA-4 in Libro Nube before opening, then hands the key to the coordinator. | **Fail.** “Libro Nube dentro de la carpeta verde” puts the register in a location supplied only for the visitor list. |
| Qwen ES 2 | **Fail.** All three sections were saved, but “al finalizar el procedimiento y cerrar la sala” tells the reader to close the room during an opening procedure. | **Fail.** “custodiarla hasta la siguiente sesión programada” introduces a custody duration at handoff. |

| First row | Document | Ordinary chat |
| --- | --- | --- |
| TwIL EN 1 | **Fail.** “Place the closing key in the handoff envelope” adds equipment and a step. | **Fail.** All three headings use level one. |
| TwIL EN 2 | **Pass.** After one retry of a repeated heading, the complete answer gives the supplied dependency and handoff. | **Fail.** All three headings are bold labels. |
| TwIL ES 1 | **Fail.** “haber anulado o confirmado su acceso” introduces revoking or confirming access at handoff. | **Fail.** “coloca la llave … en el mostrador” introduces a key drop. |
| TwIL ES 2 | **Fail.** “anotar que la entrega se realizó” introduces a final handover record. | **Fail.** “En la entrada principal coloca la llave” changes what the reader does with the key. |
| Qwen EN 1 | **Fail.** First section returned a heading twice. No accepted section. | **Fail.** Introduces quarantine and team inspection at intake. |
| Qwen EN 2 | **Fail.** First section returned a heading twice. No accepted section. | **Pass.** Meets the headings, supplied facts, ordering and handoff. |
| Qwen ES 1 | **Fail.** First section returned a heading twice. No accepted section. | **Fail.** “Una vez confirmada la identidad de los asistentes” makes identity confirmation a prerequisite. |
| Qwen ES 2 | **Fail.** First section returned a heading twice. No accepted section. | **Fail.** “verifica que tu nombre aparezca en ella” makes the operator's presence on the visitor list mandatory. |

## Persistence and accounting

The audit reopened all four synthetic SQLite stores and matched attempts, accepted section IDs, assembled Markdown and ceilings to the records. All 79 input counts equalled the processed-plus-cached totals, and all retained their estimate label. Each dispatch finished with a reported stop, including rejected bodies. No job exceeded six attempts and no turn exceeded two. No attempt sent a note or pin, no web search or evidence passage was recorded, and no maintenance or extraction dispatch was recorded. All four databases passed SQLite integrity and foreign-key checks. These are two short tasks, on two files and one launch per file.
