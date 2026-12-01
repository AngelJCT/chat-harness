# T51c follow-up on section order and the final handoff

The [subsequent comparison of recording fields and heading retries](entries-and-retries.md) follows up on the two failures in this row.

**Both models met the local acceptance bar with three of four jobs passing.** TwIL logged the code before opening the door in both Spanish documents. Qwen ended both at the key handoff to the coordinator. TwIL still added a visitor-name entry in one guide. One Qwen English job exhausted its first section's two attempts by repeating the heading. Across the final eight document jobs and eight ordinary chats, all 40 dispatch counts matched the server totals. [Final records, including unsuccessful attempts](section-order.jsonl)

On November 25, 2026, the harness ran the same two synthetic writing tasks that had exposed TwIL's early opening instruction and Qwen's invented room closure. Each model wrote the English and Spanish documents twice. Each job had its own conversation and an ordinary-chat comparison on the same local GGUF. The original fixtures, approved outlines, D46 reasoning-off launches and 384-token output cap applied to every run. Jobs could spend six dispatches in total and two per turn. Each baseline received one dispatch. [Frozen tasks](../../documents/t51c.json) · [Earlier scores and scoring rules](review.md)

I scored the saved text in its requested language. Each pass requires three level-two headings in order, all four supplied facts, the prerequisite before its dependent action, and a final handoff to the correct recipient. An invented operation or a contradiction that changes what the volunteer would do fails the answer. A stated purpose for locating the visitor list can mention opening the room. Telling the volunteer to open it at that point would put the action before the log entry.

## First follow-up comparison

The prompt marked the current and later approved purposes and repeated the current purpose after earlier excerpts. On the last section it asked the model to end at the outcome in the brief. TwIL passed all four jobs. Qwen passed one. Three Qwen jobs exhausted both attempts at the first body by returning a heading. The next comparison restored the earlier explicit instruction to begin with the first sentence beneath the heading and omit all headings and labels. The controller's rejection of duplicate headings remained in force. [All 16 conversations and attempts](purpose.jsonl)

| Model and case | Document job | Ordinary chat |
| --- | --- | --- |
| TwIL EN 1 | Pass. Intake states recording before shelving. Record repeats the same batch, action and timing. | Fail. Bold labels and an extra instruction to confirm the tray is cleared. |
| TwIL EN 2 | Pass. The blue tray, entry in Ledger Fern, and key handoff are in order. | Fail. Bold labels and a requirement to confirm the tray is cleared. |
| TwIL ES 1 | Pass. Locates the list, records SALA-4 before opening, and hands the key to the coordinator. | Fail. Level-one headings and an invented requirement to record a name and time. |
| TwIL ES 2 | Pass. Same dependency and handoff as ES 1. | Fail. Invents a key stored beside the register and a requirement to log the handoff. |
| Qwen EN 1 | Fail. Both first-section attempts began with `## Intake`. | Pass. Uses the specified headings, recording order, facts and handoff. |
| Qwen EN 2 | Fail. The retry began with the standalone title `Intake`. | Fail. Directs volunteers to the “Finch seed library desk,” a location absent from the brief. |
| Qwen ES 1 | Pass. Locates the list, gives the required order in Registro and ends at the handoff. | Fail. Requires identity and access authorization. |
| Qwen ES 2 | Fail. Both attempts began with an Entrada heading. | Fail. Directs the volunteer to pick up a key that corresponds to the opening code. |

## Comparison with the body-only instruction restored

| Model and case | Document job | Ordinary chat |
| --- | --- | --- |
| TwIL EN 1 | Pass. Intake previews the catalog, batch and eventual handoff. Record repeats the same recording instruction before shelving. | Fail. Bold section labels and an extra tray confirmation at handoff. |
| TwIL EN 2 | Pass. Record repeats the tray and batch facts. The recording instruction consistently precedes shelving and the lead receives the key. | Fail. Level-three headings and an instruction to keep the catalog open throughout the shift. |
| TwIL ES 1 | Pass. Entrada locates the visitor list. Registro logs SALA-4 before opening the door. Entrega hands the key to the coordinator. | Fail. Delays handoff until “la sala esté lista para su uso,” a readiness condition absent from the brief. |
| TwIL ES 2 | Fail. The opening order is correct, but “anotando primero el nombre del visitante” introduces a requirement to record a visitor's name first. | Fail. Invents a requirement to record the opening time and omits the explicit dependency before opening the door. |
| Qwen EN 1 | Fail. Both first-section attempts began with `## Intake`. No body was accepted. | Pass. The recording sentence is ungrammatical, but the required facts, order and handoff are clear. |
| Qwen EN 2 | Pass. Names the blue tray, records FINCH-8 in Ledger Fern before shelving, and hands the closing key to the lead. | Pass. Gives the same dependency and ends with the correct handoff. |
| Qwen ES 1 | Pass. Locates the list, logs before opening and ends with “Entrega la llave a la coordinadora de turno al cerrar el procedimiento.” | Fail. Requires the volunteer's name on the visitor list and introduces an identity check. |
| Qwen ES 2 | Pass. Following one heading retry, the guide keeps the dependency and ends with “Al cerrar el procedimiento, entrega la llave a la coordinadora de turno.” | Fail. Adds a check of the volunteer's identity against the list. |

## Cost and persistence

Each pair below gives totals for four document jobs and four ordinary chats, in that order. Input sums processed and cached tokens as reported by llama-server, counting reused tokens once. Output is the server's generated-token count. All dispatches reported a stop, including rejected headings.

| Prompt | Model | Complete jobs | Passes, job / chat | Dispatches, job / chat | Input, job / chat | Output, job / chat |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Current purpose | TwIL-8B | 4/4 | 4 / 0 | 16 / 4 | 4,696 / 534 | 644 / 513 |
| Current purpose | Qwen 27B | 1/4 | 1 / 1 | 13 / 4 | 3,384 / 498 | 503 / 364 |
| Final | TwIL-8B | 4/4 | 3 / 0 | 16 / 4 | 5,037 / 534 | 659 / 411 |
| Final | Qwen 27B | 3/4 | 3 / 2 | 16 / 4 | 4,669 / 498 | 501 / 526 |

I reopened all four synthetic SQLite stores. The stored attempts, kept answers, accepted sections and assembled Markdown matched the records. All 77 admission counts across the two comparisons retained their `estimate` label and matched processed plus cached input. Every job and turn stayed within its frozen allowance. The stores passed integrity and foreign-key checks, with zero notes or pins sent, zero web searches or evidence passages, and zero maintenance or extraction dispatches. The record links include conversation and attempt IDs.

These are repeat measurements on the two fixtures that informed the prompt changes. The results establish the D60 bar for these short tasks and launches. Reliability on unseen briefs and longer documents remains open.
