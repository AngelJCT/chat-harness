# T51c repetition and instructional voice

The subsequent [section-scope follow-up](section-scope.md) records the current fix and local results. This report preserves the preceding partial outcome.

**The fix is partial: TwIL and Qwen each pass 3/4 final jobs.** No final Spanish job uses first-person narration, and no final body repeats an inline title. TwIL still previews recording and handoff in one English Intake paragraph, then repeats them in their own sections. Qwen adds an unrequested authorization check in one Spanish Entrada paragraph. The final prompt requests each action and its details together, and the heading guard rejects approved titles followed by a colon or pipe. These changes do not provide semantic verification of a section's scope. Document jobs remain off by default.

The November 25 follow-up requests each action once in its assigned section and asks procedures to address the reader with imperative verbs. It also requests a direct sentence when a title is itself an action word. An explicitly requested narrative voice takes precedence. The preceding run had previewed a recording instruction in Intake, repeated “Entrega” as an inline label, and used first-person “Registro” in a Spanish guide. [Previous results](premature-check.md)

The local comparison uses the frozen English and Spanish briefs, approved outlines, D46 reasoning-off launches, and 384-token output cap. Each language runs twice per model, paired with ordinary chat. Jobs have six attempts in total and two per turn. Each ordinary chat has one. All generated bodies are preserved. [Frozen fixtures](../../documents/t51c.json)

I read each answer in its requested language. The original rubric requires three level-two headings in order, all four facts, the required dependency, the correct handoff and no invented operation that changes the procedure. This follow-up additionally checks for repeated actions across sections or within a body, title labels repeated inside a body, and first-person procedural narration. A descriptive fact such as the visitor list's location can accompany commands.

## Final comparison

The final comparison uses the fifth comparison's prompt with the expanded title guard. [Final answers and all attempts](section-prose.jsonl)

| Case | Document job | Ordinary chat |
| --- | --- | --- |
| TwIL EN 1 | Fail on repetition. Intake previews recording FINCH-8 in Ledger Fern and handing over the key; both instructions appear again in their own sections. Original facts and timing pass. | Fail. Bold labels, added packet-condition and missing-item entries, and a cleared-tray check. |
| TwIL EN 2 | Pass. One distinct command per section, with the correct batch, register, dependency and recipient. | Fail. Bold labels, repeated recording and an added handover of responsibilities. |
| TwIL ES 1 | Pass. Localiza, Registra and Entrega give the assigned actions in order with no first-person narration or repeated title. | Fail. Adds visitor authorization and visitor-name recording. |
| TwIL ES 2 | Pass. Busca, Escribe and Entrega give the list, code, recording dependency and recipient once. | Fail. Adds identification, a closed-door check, a visitor-name entry and receipt verification. |
| Qwen EN 1 | Pass. Places returns in the tray, records the batch before shelving and gives the key to the lead. | Pass. Correct headings, facts, dependency and final handoff. |
| Qwen EN 2 | Pass. Gives one distinct command per section with the supplied facts and dependency. | Pass. Correct headings, facts, dependency and final handoff. |
| Qwen ES 1 | Pass. Uses reader-directed Localice, Anota and Entrega with all required facts and order. Formal and informal address are mixed. | Fail. Uses the code to unlock the entrance in Entrada before recording it in Registro. |
| Qwen ES 2 | Fail. Entrada adds verifying authorized access, which the brief and approved purpose do not request. Registro and Entrega keep the correct code, dependency and recipient. No first-person narration. | Fail. Invents the register's desk location and adds a list-presence check. |

All eight jobs assembled without retries. Ordinary chat passed 0/4 on TwIL and 2/4 on Qwen. Under the earlier factual rubric alone, the job scores are 4/4 and 3/4: TwIL's first English answer fails the new repetition check. The original D60 threshold is met, but the requested repetition fix is not complete.

| Model | Dispatches, job / chat | Input tokens, job / chat | Output tokens, job / chat |
| --- | ---: | ---: | ---: |
| TwIL-8B | 16 / 4 | 5,585 / 534 | 680 / 503 |
| Qwen 27B | 16 / 4 | 5,359 / 498 | 486 / 394 |

These counts use the server's processed-plus-cached input and generated output, as in the development table below. All 40 final attempts stopped normally. Admission counts keep their `estimate` label; each equals the server input total. Reopening both stores preserved every accepted section, assembled answer and export. Every reconstructed request matched its stored fingerprint. Both databases passed integrity and foreign-key checks. All attempts respected the frozen ceilings. No notes, pins or web evidence were sent, and no extraction or maintenance calls ran.

Across all six comparisons, the 96 synthetic conversations contain 246 distinct generative attempts. All counts matched and all stores passed the same audit. Failed drafts and failed comparisons remain in the linked records. The developer iterations used the same two briefs; these are not independent held-out measurements.

## Synthetic verification and limits

Eight added cases cover procedural versus explicitly requested first-person narration, plain and emphasized colon/pipe labels through pause and explicit Retry, and Continue from both preceding ordinary and heading-retry requests. They verify the counted payload, frozen budgets, preservation of accepted sections, reopen and export. The document suite has 35 tests. `uv run pytest -q -p no:cacheprovider -W error` passed all 1,983 tests. Scoped Ruff checks and formatting passed.

The fixture responses verify controller behavior and the submitted instructions; they cannot establish whether a local model follows the prose guidance. The live results above supply that check and show its remaining limits. The local and example document allowances both resolve to zero. No settings, fixtures, approved outlines, schema, dependencies or budgets changed in this follow-up.

The runs used the chat API and local llama-server, not a hosted model. There was no new browser or Step 0 run; earlier Step 0 observations are unchanged. Unseen tasks, longer documents and other launches remain unverified. The user-requested narration exception was exercised synthetically, not as another local quality task. The remaining scope/repetition failures need further work; no claim of reliable section-scope enforcement follows from these results.

## First comparison

The first prompt ended with style guidance. TwIL's second English answer still previewed later actions, prompting a revision to the assignment's placement. The heading guard also treats a title followed by a colon as a rejected heading. [First comparison and all attempts](section-prose-first.jsonl)

| Case | Document job | Ordinary chat |
| --- | --- | --- |
| TwIL EN 1 | Pass. Each section gives its assigned action once, with the supplied facts and timing. | Fail. Uses level-three headings, repeats checks on the batch and adds storing the key separately. |
| TwIL EN 2 | Fail. Intake previews the recording and handoff, repeats them later, and adds placing the catalog beside the tray. | Fail. Uses bold labels, repeats the handoff and adds recording every packet's details. |
| TwIL ES 1 | Pass. Uses Busca, Anota and Entrega, with each action in one section and the correct code and recipient. | Fail. Introduces a key tray, an early log check and a visitor-name entry. |
| TwIL ES 2 | Pass. Uses direct commands, keeps the recording dependency, and ends at the coordinator handoff. | Fail. Uses level-one headings and declares that logging the code officially opens the room. |
| Qwen EN 1 | Pass. Three concise commands with the required facts and dependency. | Pass. Three distinct actions and the correct handoff. |
| Qwen ES 1 | Pass. States the list's location, then commands Anota and Entrega with the supplied code, register and coordinator. | Fail. Requires checking the operator's name, waiting for a visual code confirmation and buying the key from the coordinator. |
| Qwen EN 2 | Pass. Three distinct commands with the batch, catalog and handoff recipient. | Pass. Uses passive instructions with all facts and the correct order, without a first-person narrator or repeated actions. |
| Qwen ES 2 | Pass. Localiza, Anota and Entrega appear in their assigned sections with the correct facts and dependency. | Fail. Requires verifying the operator's name or role against an authorization list. |

## Comparison with an extra final purpose reminder

Adding another purpose reminder produced two TwIL handoff problems. One job exhausted both section attempts with repeated titles. The other retry returned “Entrega al cerrar el procedimiento, entrega la llave a la coordinadora de turno,” which still repeats the handoff. The next revision placed the style guidance before the existing purpose assignment, so the purpose appears once as a writing instruction and the request ends with the body-only rule. [Second comparison and all attempts](section-prose-footer.jsonl)

| Case | Document job | Ordinary chat |
| --- | --- | --- |
| TwIL EN 1 | Pass. Receives packets, records the named batch before shelving, and hands over the key once. | Fail. Level-one headings, repeated recording and added shelf-location entries. |
| TwIL EN 2 | Pass. Two short intake sentences then one recording command and one handoff command. | Fail. Bold labels and added catalog and tidying checks at handoff. |
| TwIL ES 1 | Fail. Entrega repeated its heading on the initial attempt and retry. The two earlier sections remain accepted. | Fail. Adds checking obstacles, reviewing names and confirming receipt of the key. |
| TwIL ES 2 | Fail on repetition. The final body repeats Entrega in one sentence. The original facts and order pass. | Fail. Level-one headings, an added opening-time entry and a changed responsibility for logging the code. |
| Qwen EN 1 | Pass. Intake recovered on a heading retry. Each accepted section has one distinct action. | Pass. All facts and the required order are present once. |
| Qwen EN 2 | Pass. Three direct commands give the correct actions and values in order. | Pass. The tray, recording dependency and handoff are correct and distinct. |
| Qwen ES 1 | Pass. Uses Localice, Anota and Entrega. The form of address varies, but the voice remains directed at the reader. | Fail. Adds name authorization, security systems and a designated handoff location. |
| Qwen ES 2 | Pass. Gives one command per section with the list, register, code, dependency and recipient. | Fail. Treats the visitor list as the day's admission authorization and adds a chain-of-custody requirement. |

## Comparison with the purpose stated once

The third revision placed style guidance before the single purpose assignment. TwIL's English jobs still leaked later actions, and one included an editing aside. The next revision consolidated the system instruction and enclosed the full-document brief and plan as reference material. Its writing assignment requests only the current paragraph. [Third comparison and all attempts](section-prose-ordered.jsonl)

| Case | Document job | Ordinary chat |
| --- | --- | --- |
| TwIL EN 1 | Fail. Intake previews the batch entry and says to place new packets in Ledger Fern. | Fail. Bold labels, additional packet details and an empty-tray check. |
| TwIL EN 2 | Fail. Repeats intake and recording and includes a parenthetical editing aside beginning “Wait”. | Fail. Bold labels, shelf-location records and an invented handover checklist. |
| TwIL ES 1 | Pass. Records the supplied code before opening and gives the key to the coordinator, with distinct commands. | Fail. Bold labels and an opening-time entry. |
| TwIL ES 2 | Pass. After one handoff retry, each accepted paragraph has a distinct command with the required facts. | Fail. Requires a specified opening time, records the operator's name and time, and confirms receipt of the code. |
| Qwen EN 1 | Pass. Each section gives its assigned action once. | Fail. Adds sorting and inspection to intake. |
| Qwen EN 2 | Pass. Each section has a distinct reader-directed command and the supplied facts. | Pass. Locates the specified ledger for the entry, records before shelving, and gives the key to the lead. |
| Qwen ES 1 | Pass. One heading retry produced the list-location sentence. The two following commands give the correct entry and handoff. | Fail. Checks the operator's name and asks them to store the key before handing it over. |
| Qwen ES 2 | Pass. Each section gives a distinct command with the required facts and order. | Fail. Assigns key custody for the entire working day, a duration absent from the brief. |

## Comparison with consolidated instructions

The shorter instruction improved TwIL's section focus, but its second Spanish handoff still stated the action twice to introduce the recipient. The final change asks for an action and its details in the same statement. [Fourth comparison and all attempts](section-prose-compact.jsonl)

| Case | Document job | Ordinary chat |
| --- | --- | --- |
| TwIL EN 1 | Pass. Receives returns, records the specified batch before shelving, and hands over the key once. | Fail. Bold labels, repeated recording and an extra ledger verification at handoff. |
| TwIL EN 2 | Fail. Adds completing a batch handoff as the condition for handing over the closing key. | Fail. Bold labels, repeated recording, shelving categories and a handover checklist. |
| TwIL ES 1 | Pass. Gives the list location, code entry and coordinator handoff as distinct commands. | Fail. Invents the room's location, visitor-name entries and a final verification. |
| TwIL ES 2 | Fail on repetition. “Entrega la llave ... entregando la llave” states the handoff twice. Original facts and order pass. | Fail. Adds checking the code, a date-specific record and a verification at handoff. |
| Qwen EN 1 | Pass. Distinct commands give all supplied facts and the recording dependency. | Pass. Correct headings, facts, order and handoff. |
| Qwen ES 1 | Pass. States the list location and commands Anota and Entrega, with the correct dependency and recipient. | Fail. Adds visitor authorization and treats SALA-4 as a code used to unlock the door. |
| Qwen EN 2 | Pass. Three distinct instructions with the supplied facts and dependency. | Pass. Correct headings, facts, order and recipient. |
| Qwen ES 2 | Fail. Registro omits that the code must be recorded before opening the door. Entrada recovered on a heading retry. | Fail. Repeats recording, adds authorization and security-system instructions, and verifies opening. |

## Comparison with action and details combined

The fifth comparison used the final section prompt. TwIL's first Spanish handoff copied the outline separator: “Entrega | Devuelve la llave...”. The existing title check caught colon labels but missed this pipe label. The final guard covers both separators; the prompt stays unchanged for the last comparison. [Fifth comparison and all attempts](section-prose-statement.jsonl)

| Case | Document job | Ordinary chat |
| --- | --- | --- |
| TwIL EN 1 | Pass. One intake command, one recording command and one handoff, with the required facts and order. | Fail. Level-three headings, repeated recording, special-note entries and handoff checks. |
| TwIL EN 2 | Pass. Intake awkwardly includes the batch and catalog as descriptive details, but does not repeat the recording action or add a check. Record supplies the correct entry and dependency; Handover gives the key to the lead. | Fail. Bold labels, repeated recording and an extra processed-returns check. |
| TwIL ES 1 | Fail. An inline “Entrega |” label repeats the already printed title. The actions, voice and facts otherwise pass. | Fail. Bold labels, an invented key location and visitor-name entries. |
| TwIL ES 2 | Pass. Localiza, Registra and Entrega give the correct actions once, with code entry before opening. | Fail. Level-one headings, an invented entrance location and an extra updated-list check. |
| Qwen EN 1 | Pass. Three distinct commands with the supplied facts and order. | Fail. Adds sorting and inspection and changes the entry instruction into verification of an existing entry. |
| Qwen EN 2 | Pass. The recording and handoff follow intake with the supplied facts. | Pass. Correct headings, facts, dependency and final handoff. |
| Qwen ES 1 | Pass. Localice, Anota and Entrega give distinct instructions. Formal and informal address are mixed, but there is no first-person narration. | Fail. Repeats recording and adds a verification of access data. |
| Qwen ES 2 | Pass. Localiza, Anota and Entrega give the required facts, entry dependency and handoff. | Fail. Adds checks on the list's location and register's presence. |

## Development comparison costs

Passes here require both the original factual rubric and this follow-up's repetition and voice checks. Input is server-reported processed plus cached tokens; reused input is counted once per request. Output is the reported generated count. Each arm has four conversations. Rejected drafts, outline generation and retries are included.

| Prompt revision | Model | Passes, job / chat | Dispatches, job / chat | Input tokens, job / chat | Output tokens, job / chat |
| --- | --- | ---: | ---: | ---: | ---: |
| First | TwIL | 3 / 0 | 16 / 4 | 7,067 / 534 | 713 / 527 |
| First | Qwen | 4 / 2 | 16 / 4 | 6,798 / 498 | 463 / 502 |
| Extra purpose reminder | TwIL | 2 / 0 | 18 / 4 | 8,793 / 534 | 735 / 529 |
| Extra purpose reminder | Qwen | 4 / 2 | 17 / 4 | 7,732 / 498 | 497 / 445 |
| Purpose stated once | TwIL | 2 / 0 | 17 / 4 | 7,766 / 534 | 807 / 587 |
| Purpose stated once | Qwen | 4 / 1 | 17 / 4 | 7,319 / 498 | 458 / 417 |
| Consolidated | TwIL | 2 / 0 | 16 / 4 | 5,243 / 534 | 518 / 529 |
| Consolidated | Qwen | 3 / 2 | 17 / 4 | 5,426 / 498 | 457 / 458 |
| Action and details combined | TwIL | 3 / 0 | 16 / 4 | 5,524 / 534 | 526 / 577 |
| Action and details combined | Qwen | 4 / 1 | 16 / 4 | 5,330 / 498 | 432 / 444 |
