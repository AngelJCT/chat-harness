# T51c document entries and heading retries

The [subsequent premature-check comparison](premature-check.md) follows up on the remaining TwIL catalog-check failure.

**The final comparison passed three of four jobs on TwIL-8B and four of four on Qwen 27B.** Both TwIL Spanish guides entered only SALA-4 in Libro Nube before opening the door and handed the key to the coordinator. Qwen produced twelve usable section bodies on their first attempts. An English TwIL guide still added a catalog check. The same heading feedback also recovered all five naturally rejected Qwen sections across the two development comparisons. [Final answers and attempt IDs](entries-and-retries.jsonl)

The previous comparison exposed two failures. TwIL added a name to an entry that required only an opening code. Qwen twice printed the first heading and exhausted that section's turn. The two comparisons below use the same English seed-library handover and Spanish room-opening guide, the same approved outlines, and the same D46 reasoning-off GGUF launches as that earlier run. Each model wrote each document twice and answered the same brief twice through ordinary chat, in fresh synthetic conversations. [Frozen tasks](../../documents/t51c.json) · [Previous answers and scoring](section-order.md)

The pass criteria require all three level-two headings in order, four correct facts, the prerequisite before its dependent action, and the handoff to the correct person. An extra operation that changes what the volunteer must do fails the answer. I scored the saved prose in its requested language. A job can assemble successfully and still fail that review.

## First comparison

The first change told the writer to record only explicitly requested fields. An explicit retry after a heading rejection identified the formatting error and asked for a replacement paragraph. The rejected body stayed visible in its saved attempt. TwIL omitted the actual code in one Spanish document and introduced a conflicting order in the other. The second comparison therefore put completed excerpts before the original brief, labeled their role, and asked for the field's supplied value and destination. [First comparison, all attempts](entry-scope.jsonl)

| Case | Document job | Ordinary chat |
| --- | --- | --- |
| TwIL EN 1 | Pass. The tray, code, catalog, dependency and recipient are present. | Fail. Adds dates, quantities, storage conditions and a shift summary. |
| TwIL EN 2 | Pass. Records FINCH-8 in Ledger Fern before shelving and gives the key to the lead. | Fail. Uses bold labels and introduces observations and checks at handoff. |
| TwIL ES 1 | Fail. “Registra el código de apertura” leaves out the value SALA-4. | Fail. Adds the exact time and omits the required ordering before opening. |
| TwIL ES 2 | Fail. “antes de localizar o utilizar la lista de visitantes” contradicts locating the list in Entrada. | Fail. Requires entering both the visitor's name and their arrival time. |
| Qwen EN 1 | Pass. All supplied actions and facts appear in order. | Pass. Includes the tray, ledger entry before shelving and handoff. |
| Qwen ES 1 | Pass. The retry produced a body for Entrada. The resulting guide logs the code before opening and ends at the handoff. | Fail. Requires an identity check and directs the volunteer to unlock the room before the log entry. |
| Qwen EN 2 | Pass. Both Intake and Record needed a heading retry. Each produced a usable paragraph, and the job completed on its sixth dispatch. | Fail. Uses plain titles in place of level-two headings. |
| Qwen ES 2 | Pass. Includes the list, literal code, register, dependency and final recipient. | Fail. Requires the reader to verify that their own name appears on the list. |

## Comparison with the brief after earlier excerpts

Both TwIL Spanish sections now carried the supplied code and its destination without adding another field. One final section omitted the coordinator. I retained the miss and added a reminder to carry both the item and the recipient into a final handoff. [Second comparison, all attempts](entry-order.jsonl)

| Case | Document job | Ordinary chat |
| --- | --- | --- |
| TwIL EN 1 | Pass. Intake previews the batch and catalog. Record repeats the same instruction with the same timing. | Pass. The opening “Welcome volunteers” reads as a greeting. The required fields, sequence and handoff follow. |
| TwIL EN 2 | Pass. Places the returns in the tray, enters the named batch in the catalog before shelving, and gives the key to the lead. | Fail. Uses bold labels and adds packet inspections, a date, quality observations and cleaning the tray. |
| TwIL ES 1 | Pass. “Anota el código SALA-4 en el Libro Nube antes de abrir la puerta.” The visitor list stays in Entrada. | Fail. Requires the date, time and name of the person making the entry. |
| TwIL ES 2 | Fail. The log entry is correct, but “Entrega entrega la llave al cerrar el procedimiento” omits the named recipient. | Fail. Requires the responsible person's name and time of entry, and invents the room's location. |
| Qwen EN 1 | Pass. The tray, ledger entry before shelving, and final recipient are correct. | Fail. Directs a volunteer to sort the returns and invokes unspecified library standards. |
| Qwen EN 2 | Pass. Gives each section's action with the required names and dependency. | Pass. I read “upon their arrival at the station” as the point of intake. The volunteer receives no additional action or destination. |
| Qwen ES 1 | Pass. Entrada and Entrega each needed one heading retry. The saved guide contains all four facts in order. | Fail. Makes inclusion on the visitor list a condition of access and puts the folder near the entrance. |
| Qwen ES 2 | Pass. Logs only SALA-4 in Libro Nube before opening and ends at the coordinator handoff. | Fail. Adds an authorization check and locates the register inside the room. |

## Final comparison

| Case | Document job | Ordinary chat |
| --- | --- | --- |
| TwIL EN 1 | Pass. Intake and Record repeat the same entry with the same timing. The handoff names the key and the lead. | Fail. Uses bold labels and adds a check at handoff that all returns were logged. |
| TwIL EN 2 | Fail. “check that the Ledger Fern catalog is updated” adds a catalog check at intake before the recording step. The brief only asks volunteers to enter the batch before shelving. | Fail. Uses bold labels and directs volunteers to mark the code on each packet. |
| TwIL ES 1 | Pass. Writes only SALA-4 in Libro Nube before opening and gives the key to the coordinator. | Fail. Adds the visitors' names and requires the entry on a particular page. |
| TwIL ES 2 | Pass. The final sentence repeats the handoff of the same key to the same coordinator. Registro contains the literal code and its destination and gives the correct order. | Fail. Instructs the volunteer to move the folder, record the time and operator, and close the door. |
| Qwen EN 1 | Pass. Uses the specified tray, names the batch and ledger before shelving, and gives the closing key to the lead. | Fail. Adds incoming supplies and a requirement to account for and group every packet. |
| Qwen ES 1 | Pass. Locates the list, enters SALA-4 in Libro Nube before opening, and gives the key to the coordinator. | Fail. Adds a separate check that the access code is available. |
| Qwen EN 2 | Pass. Keeps the batch and catalog together, followed by shelving and the handoff. | Pass. Includes all four facts, the requested order and the final recipient. |
| Qwen ES 2 | Pass. Names the list location, register, code, dependency and recipient. | Fail. Checks whether the opening code is available before logging it. |

## Cost and storage checks

Each row gives totals for four jobs and four ordinary chats, respectively. Input adds llama-server's processed and cached tokens once. Output is the generated token count it reported. Each dispatch reserved 384 output tokens and reported a stop. The job ceiling was six dispatches, the per-turn ceiling was two, and each ordinary chat received one.

| Comparison | Model | Passes, job / chat | Dispatches, job / chat | Input tokens, job / chat | Output tokens, job / chat |
| --- | --- | ---: | ---: | ---: | ---: |
| Field instruction | TwIL-8B | 2 / 0 | 16 / 4 | 5,379 / 534 | 553 / 488 |
| Field instruction | Qwen 27B | 4 / 1 | 19 / 4 | 6,403 / 498 | 511 / 468 |
| Brief after excerpts | TwIL-8B | 3 / 1 | 16 / 4 | 5,619 / 534 | 602 / 537 |
| Brief after excerpts | Qwen 27B | 4 / 1 | 18 / 4 | 6,246 / 498 | 540 / 546 |
| Final | TwIL-8B | 3 / 0 | 16 / 4 | 5,682 / 534 | 613 / 497 |
| Final | Qwen 27B | 4 / 1 | 16 / 4 | 5,418 / 498 | 517 / 446 |

I reopened all six synthetic stores. All 125 admitted input counts matched the server totals and retained their `estimate` label. The saved request fingerprints matched the reconstruction for each document attempt, including the five corrected retries. I checked the original rejected texts, accepted sections, assembled Markdown, turn and job ceilings, SQLite integrity and foreign keys. No notes or pins were sent, no search or evidence passages were recorded, and no maintenance or extraction calls ran.

## Qwen retry on the final version

The four final Qwen jobs never needed Retry. In a separate synthetic English job I deliberately asked Qwen to emit a Markdown heading on its first Intake attempt. It emitted all three headings with paragraphs. The document paused and retained that draft. The normal Retry action then received the shipped request and Qwen returned “Place returned packets in the blue tray.” The completed document contained each heading once and met the English rubric. All five dispatches, including the deliberately elicited failure, used the real model. The first draft, corrected paragraph, initial challenge instruction and request fingerprints are in the record. [Controlled recovery record](qwen-heading-challenge.jsonl)

This separate job used 1,479 server-reported input tokens and 164 output tokens. All five admission counts matched, all five dispatches stopped normally, and the job reopened with the accepted bodies. Its results are excluded from the paired scores above.

These fixtures informed the prompt revisions. The results establish the local acceptance bar for these two briefs and launches. Unseen briefs and long documents remain unmeasured.
