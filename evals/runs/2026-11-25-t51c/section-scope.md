# T51c section scope and inferred permissions

**TwIL-8B and Qwen 27B each passed all four final document jobs.** Neither repeated later actions nor added an authorization check. All final Spanish paragraphs address the reader, keep the recording dependency and name the correct handoff recipient. All eight documents assembled without retries and reopened with the same accepted bodies. Document jobs remain off by default.

This follow-up addresses the [remaining repetition and authorization failures](section-prose.md). The current approved purpose is a system-level assignment and is restated after the full-document reference. The instruction separates a resource's name or location from claims about its contents or permissions. Two unrelated synthetic examples demonstrate writing just one section and filling its details from the brief. Explicitly requested checks remain permitted.

The original task, approved outline, prior-excerpt fitting, model launches, sampling, frozen budgets and defaults are unchanged. No returned body is rewritten. The previous ordinary and heading-retry prompt formats remain available for Continue only when they match the saved fingerprint.

## Method

Both local GGUFs run on their D46 reasoning-off launches with fresh synthetic stores, through the chat API and app-owned model launcher. The [frozen fixtures](../../documents/t51c.json) supply one English and one Spanish brief, each repeated twice per model and paired with ordinary chat. Jobs have six dispatches and each turn has two; baselines have one. The per-dispatch output cap is 384 tokens. The same predefined outline edits are applied each time. Rejected drafts and retries count and are retained.

I read every answer against the same factual and prose rubric as the preceding follow-up: the three headings once and in order, all supplied facts, the prerequisite before the dependent action, the specified handoff, no repeated actions, no first-person procedural narration, and no invented operation or requirement. A list-location fact does not establish an authorization rule. A location sentence can be descriptive rather than imperative. Merely assembling a document is not a quality pass.

## Final comparison: examples and the purpose after the reference

[Final answers, all attempts and reconstructed job requests](section-scope.jsonl)

| Case | Document job | Ordinary chat |
| --- | --- | --- |
| TwIL EN 1 | Pass. Intake receives returns in the blue tray; Record enters FINCH-8 in Ledger Fern before shelving; Handover gives the closing key to the lead. Each action appears once. | Fail. Level-three headings, repeated recording, stored-key assertions and final verification. |
| TwIL EN 2 | Pass. The same three distinct actions with the correct details and dependency. | Fail. Level-three headings, repeated recording, extra issue notes and a later tray-processing task. |
| TwIL ES 1 | Pass. Localiza, Anota and Entrega give the list location, code entry before opening and the coordinator handoff. | Fail. Level-one headings, authorization and visitor-name entry, and receipt verification. |
| TwIL ES 2 | Pass. Gives the three assigned actions and correct facts once. “cuando cierres el procedimiento” ends the procedure without closing the door or room. | Fail. Adds checking the code and recording visitor names. |
| Qwen EN 1 | Pass. Three distinct commands with the correct tray, batch, catalog, recording dependency and recipient. | Pass. Correct headings, supplied facts, dependency and handoff. |
| Qwen EN 2 | Pass. Each action appears in its assigned section with the required facts and order. | Pass. Correct headings, facts, recording dependency and handoff. |
| Qwen ES 1 | Pass. Localiza, Anota and Entrega give only the assigned actions, with code entry before opening and the coordinator as recipient. | Fail. Changes the visitor list into an authorization list, moves recording into Entrada and adds closing the room. |
| Qwen ES 2 | Pass. Locates the list, records SALA-4 in Libro Nube before opening, and gives the key to the coordinator. No authorization claim or repeated action. | Fail. Adds an initial register review, a claimed consistency check against the list, a security protocol and key-sharing restrictions. |

Each arm contains four conversations. Input is server-reported processed plus cached tokens, counting reused input once per request. Output is the server's generated count. Outlines and all attempts are included.

| Model | Passes, job / chat | Dispatches, job / chat | Input tokens, job / chat | Output tokens, job / chat |
| --- | ---: | ---: | ---: | ---: |
| TwIL-8B | 4 / 0 | 16 / 4 | 7,854 / 534 | 539 / 497 |
| Qwen 27B | 4 / 2 | 16 / 4 | 7,632 / 498 | 435 / 441 |

All 40 final attempts finished with a reported stop. All admission counts matched processed plus cached input and retained their `estimate` label. Reopening both stores preserved each accepted section, assembled document and exported bytes. Every reconstructed job request matched its saved fingerprint; the raw records include those reconstructed messages. Both databases passed integrity and foreign-key checks. No notes, pins or web evidence were sent, and no extraction or maintenance calls ran. Each job used four of its six allowed attempts, with one attempt per turn.

Across the first and final comparisons, 32 synthetic conversations contain 83 distinct generative attempts. All counts matched, all four stores passed the same audit, and no frozen ceiling was exceeded. The failed first comparison remains below and in its original record. The local servers started for these runs were stopped afterward.

## Synthetic verification and limits

Five new regression cases cover later steps remaining reference while the current purpose controls each request, list location with and without an explicitly requested permission check, and Continue from the preceding ordinary and heading-retry prompts. They inspect the counted and dispatched messages, reopen between sections, preserve accepted bodies, check export bytes and enforce the frozen dispatch counts. The document suite has 40 cases. The full strict command `uv run pytest -q -p no:cacheprovider -W error` passed 1,988 tests. Scoped Ruff checks and formatting passed.

The fixture responses establish controller behavior and the instructions actually sent. The local answers supply the separate check of whether models follow them. Both local and example document allowances resolve to zero. No setting, dependency, schema, baseline prompt, fixture, approved edit or budget changed.

These are the same short development briefs used in prior comparisons, not a held-out generalization result. Explicitly requested permission checks were exercised synthetically; they were not added to the frozen live row. Longer documents, unseen briefs and other model launches remain unverified. The live path was the chat API; there was no new browser or Step 0 run, and earlier Step 0 observations are unchanged.

## First comparison: purpose moved to the system instruction

The first revision put the purpose only in the system instruction. Qwen passed all four jobs, but TwIL lost scope and omitted a recipient. The second revision adds examples and restates the current purpose after the reference. [First answers, all attempts and reconstructed job requests](section-scope-first.jsonl)

| Case | Document job | Ordinary chat |
| --- | --- | --- |
| TwIL EN 1 | Fail. Intake writes the recording and final handoff, which repeat in their own sections. | Fail. Bold labels, early recording and extra accession, shelf-location and handoff checks. |
| TwIL EN 2 | Fail. Repeats recording and intake, and directs placing packets inside the catalog. | Fail. Bold labels, repeated recording and added packet-type and quantity entries. |
| TwIL ES 1 | Fail. Entrega omits the coordinator as recipient. | Fail. Adds a closed-door check, attendance entry and closing the door. |
| TwIL ES 2 | Pass. Locates the list, records SALA-4 before opening, and hands the key to the coordinator once. | Fail. Level-one headings, an invented location, authorization list, signature and date entries. |
| Qwen EN 1 | Pass. Three distinct instructions with the supplied facts and dependency. | Fail. Plain title lines instead of level-two headings, and extra sorting. |
| Qwen EN 2 | Pass. Intake includes the supplied batch as description; recording and handoff remain distinct. | Pass. Correct headings, facts, dependency and recipient. |
| Qwen ES 1 | Pass. Localiza, Escribe and Entrega give the assigned actions and required facts once. | Fail. Opens and enters before recording, and assigns later custody. |
| Qwen ES 2 | Pass. States the list location, records the code before opening, and names the final recipient. | Fail. Adds verified-list and authorization claims and repeats verification of the entry. |

Input below is processed plus cached tokens as reported by the server; reused input is counted once per request. Output is the server's generated count. Every arm has four conversations. The totals include outlines and rejected drafts.

| Model | Passes, job / chat | Dispatches, job / chat | Input tokens, job / chat | Output tokens, job / chat |
| --- | ---: | ---: | ---: | ---: |
| TwIL-8B | 1 / 0 | 18 / 4 | 7,190 / 534 | 744 / 554 |
| Qwen 27B | 4 / 1 | 17 / 4 | 6,167 / 498 | 473 / 470 |

All 43 admission counts matched server input and kept their `estimate` labels. Both stores reopened with matching job request fingerprints and accepted sections. All dispatches respected the frozen ceilings.
